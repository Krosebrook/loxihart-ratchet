#!/usr/bin/env python3
"""Loxihart Ratchet Pawl Ledger (v1.0.0 core engine).

Zero-dependency Python 3.10+ checkpoint state machine backed by Git workspace
fingerprinting and an append-only SHA-256 hash-chained JSONL event log.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
from uuid import uuid4

GENESIS_HASH = "0" * 64
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
LEDGER_SCHEMA = 2
VALID_VERDICTS = ("pass", "fail", "blocked")
VALID_AUTHORITIES = ("human", "explicit-delegation")


class PawlError(ValueError):
    """Deterministic domain validation or state-transition failure."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_json(obj: Any) -> str:
    return sha256_bytes(canonical_bytes(obj))


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PawlError(f"Missing required JSON file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PawlError(f"Malformed JSON in {path}: {exc}") from exc


def atomic_write_json(path: Path, payload: Any) -> None:
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def check_rule(ok: bool, message: str) -> None:
    if not ok:
        raise PawlError(message)


def is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def run_git(repo_root: Path, *git_args: str) -> bytes:
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo_root), *git_args],
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode("utf-8", errors="replace").strip()
        raise PawlError(f"Git command failed ({' '.join(git_args)}): {stderr or exc.returncode}") from exc


def verify_git_root(repo_root: Path) -> None:
    top = Path(os.fsdecode(run_git(repo_root, "rev-parse", "--show-toplevel")).strip()).resolve()
    check_rule(top == repo_root, "--project must point directly to the Git repository root")


def current_head_commit(repo_root: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            stderr=subprocess.PIPE,
        )
        return os.fsdecode(out).strip()
    except subprocess.CalledProcessError:
        return "UNBORN"


def compute_workspace_digest(repo_root: Path, plan: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 over tracked/unignored files, modes, and plan."""
    verify_git_root(repo_root)
    raw_paths = run_git(
        repo_root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
    ).split(b"\0")
    records: list[list[str]] = []
    for raw in sorted(set(raw_paths)):
        if not raw or raw.startswith(b".ratchet/"):
            continue
        rel_str = os.fsdecode(raw)
        full = repo_root / rel_str
        if full.is_symlink():
            target_bytes = os.fsencode(os.readlink(full))
            records.append([rel_str, "symlink", sha256_bytes(target_bytes)])
        elif full.is_file():
            mode_tag = "executable" if (full.stat().st_mode & 0o111) else "regular"
            records.append([rel_str, mode_tag, sha256_bytes(full.read_bytes())])
        elif full.is_dir():
            raise PawlError(f"Nested Git directory or submodule cannot be fingerprinted inline: {full}")
        else:
            records.append([rel_str, "deleted", sha256_bytes(b"")])
    return sha256_json({"plan": plan, "tree": records})


def validate_plan_schema(plan: Any) -> dict[str, Any]:
    check_rule(isinstance(plan, dict), "Checkpoint plan must be a JSON object")
    for key in ("title", "reference", "implementer_session"):
        check_rule(is_text(plan.get(key)), f"Plan missing required string field: {key}")
    criteria = plan.get("acceptance")
    check_rule(
        isinstance(criteria, list) and bool(criteria) and all(is_text(item) for item in criteria),
        "Plan requires a non-empty acceptance array of observable criteria",
    )
    check_rule(type(plan.get("ui")) is bool, "Plan field 'ui' must be a strict boolean")
    if not plan["ui"]:
        check_rule(is_text(plan.get("ui_skip_reason")), "Logic-only checkpoints must state ui_skip_reason")
    attempts = plan.get("max_attempts")
    check_rule(
        type(attempts) is int and 1 <= attempts <= 20,
        "Plan field 'max_attempts' must be an integer between 1 and 20",
    )
    return plan


def ordered_gates(plan: dict[str, Any]) -> list[str]:
    sequence = ["behavior"]
    if plan["ui"]:
        sequence.append("ui")
    sequence.extend(["review-a", "review-b", "approval"])
    return sequence


def append_ledger_event(cp_dir: Path, state: dict[str, Any], event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    ledger_path = cp_dir / "ledger.jsonl"
    prev_hash = state.get("chain_tip_sha256") or GENESIS_HASH
    seq = int(state.get("chain_length", 0)) + 1
    ts = utc_now()
    core = {
        "seq": seq,
        "timestamp": ts,
        "event": event_type,
        "prev_sha256": prev_hash,
        "payload": payload,
    }
    event_hash = sha256_json(core)
    envelope = {**core, "event_sha256": event_hash}
    with ledger_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(envelope, sort_keys=True, ensure_ascii=False) + "\n")
    state["chain_tip_sha256"] = event_hash
    state["chain_length"] = seq
    state["updated_at"] = ts
    state.setdefault("history", []).append({"seq": seq, "event": event_type, "event_sha256": event_hash, **payload})
    return envelope


def verify_ledger_chain(cp_dir: Path, state: dict[str, Any]) -> list[str]:
    """Verify hash-chain integrity between ledger.jsonl and state.json."""
    if state.get("schema") == 1:
        return []
    ledger_path = cp_dir / "ledger.jsonl"
    if not ledger_path.is_file():
        return ["Tamper check failed: ledger.jsonl is missing"]
    lines = [ln for ln in ledger_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return ["Tamper check failed: ledger.jsonl is empty"]
    expected_prev = GENESIS_HASH
    last_hash = GENESIS_HASH
    for idx, raw_line in enumerate(lines, start=1):
        try:
            row = json.loads(raw_line)
        except json.JSONDecodeError:
            return [f"Tamper check failed: malformed JSON at ledger.jsonl line {idx}"]
        if row.get("seq") != idx:
            return [f"Tamper check failed: sequence gap at ledger.jsonl line {idx}"]
        if row.get("prev_sha256") != expected_prev:
            return [f"Tamper check failed: broken prev_sha256 link at seq {idx}"]
        core = {
            "seq": row.get("seq"),
            "timestamp": row.get("timestamp"),
            "event": row.get("event"),
            "prev_sha256": row.get("prev_sha256"),
            "payload": row.get("payload"),
        }
        computed = sha256_json(core)
        if row.get("event_sha256") != computed:
            return [f"Tamper check failed: event_sha256 mismatch at seq {idx}"]
        expected_prev = computed
        last_hash = computed
    if state.get("chain_length") != len(lines) or state.get("chain_tip_sha256") != last_hash:
        return ["Tamper check failed: state.json chain tip does not match ledger.jsonl"]
    return []


def resolve_evidence_artifact(cp_dir: Path, rel_path: str) -> Path:
    check_rule(is_text(rel_path), "Artifact relative path must be a non-empty string")
    evidence_root = (cp_dir / "evidence").resolve()
    candidate = (cp_dir / rel_path).resolve()
    check_rule(
        candidate.is_relative_to(evidence_root) and candidate.is_file(),
        f"Evidence file must reside inside checkpoint evidence/: {rel_path}",
    )
    check_rule(candidate.stat().st_size > 0, f"Evidence file cannot be zero bytes: {rel_path}")
    return candidate


def gate_entry_is_fresh(cp_dir: Path, entry: dict[str, Any], active_revision: str) -> bool:
    if not entry or entry.get("revision") != active_revision or entry.get("verdict") != "pass":
        return False
    try:
        report_file = (cp_dir / entry["report"]).resolve()
        if not report_file.is_relative_to((cp_dir / "reports").resolve()):
            return False
        if sha256_bytes(report_file.read_bytes()) != entry["report_sha256"]:
            return False
        artifacts = entry.get("artifacts")
        if not isinstance(artifacts, dict) or not artifacts:
            return False
        return all(
            sha256_bytes(resolve_evidence_artifact(cp_dir, rel).read_bytes()) == expected_sha
            for rel, expected_sha in artifacts.items()
        )
    except (OSError, PawlError, KeyError, TypeError):
        return False


def evaluate_readiness(repo_root: Path, cp_dir: Path, plan: dict[str, Any], state: dict[str, Any]) -> list[str]:
    problems = verify_ledger_chain(cp_dir, state)
    live_revision = compute_workspace_digest(repo_root, plan)
    if state.get("revision") != live_revision:
        problems.append("Workspace or plan drifted from active snapshot; take a fresh snapshot and rerun gates")
    for gate_name in ordered_gates(plan):
        recorded = state.get("gates", {}).get(gate_name, {})
        if not gate_entry_is_fresh(cp_dir, recorded, live_revision):
            problems.append(f"{gate_name}: missing, failed, or stale gate evidence")
    return problems


@dataclass
class PawlPaths:
    repo_root: Path
    checkpoint_id: str
    cp_dir: Path


def resolve_paths(project_arg: str, checkpoint_arg: str) -> PawlPaths:
    repo_root = Path(project_arg).expanduser().resolve()
    check_rule(bool(SLUG_PATTERN.fullmatch(checkpoint_arg)), "Checkpoint slug must match lowercase kebab-case [a-z0-9-]+")
    cp_dir = (repo_root / ".ratchet" / "checkpoints" / checkpoint_arg).resolve()
    check_rule(cp_dir.is_relative_to(repo_root), "Checkpoint directory escaped repository root")
    return PawlPaths(repo_root=repo_root, checkpoint_id=checkpoint_arg, cp_dir=cp_dir)


def init_checkpoint(paths: PawlPaths, plan_data: dict[str, Any]) -> dict[str, Any]:
    plan = validate_plan_schema(plan_data)
    compute_workspace_digest(paths.repo_root, plan)
    check_rule(not paths.cp_dir.exists(), f"Checkpoint '{paths.checkpoint_id}' already exists")
    (paths.cp_dir / "evidence").mkdir(parents=True)
    (paths.cp_dir / "reports").mkdir(parents=True)
    atomic_write_json(paths.cp_dir / "plan.json", plan)
    state: dict[str, Any] = {
        "schema": LEDGER_SCHEMA,
        "checkpoint": paths.checkpoint_id,
        "attempts": 0,
        "revision": None,
        "head_commit": current_head_commit(paths.repo_root),
        "closed": False,
        "chain_length": 0,
        "chain_tip_sha256": GENESIS_HASH,
        "gates": {},
        "history": [],
    }
    append_ledger_event(
        paths.cp_dir,
        state,
        "init",
        {"plan_sha256": sha256_json(plan), "gates": ordered_gates(plan)},
    )
    atomic_write_json(paths.cp_dir / "state.json", state)
    return {
        "checkpoint": str(paths.cp_dir),
        "schema": LEDGER_SCHEMA,
        "chain_tip_sha256": state["chain_tip_sha256"],
        "next": "Implement bounded slice, then run snapshot before collecting gate evidence",
    }


def load_checkpoint_pair(cp_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = validate_plan_schema(load_json(cp_dir / "plan.json"))
    state = load_json(cp_dir / "state.json")
    check_rule(isinstance(state, dict) and state.get("schema") in (1, LEDGER_SCHEMA), "Unsupported Pawl state schema")
    chain_errors = verify_ledger_chain(cp_dir, state)
    check_rule(not chain_errors, "; ".join(chain_errors))
    return plan, state


def snapshot_checkpoint(paths: PawlPaths) -> dict[str, Any]:
    plan, state = load_checkpoint_pair(paths.cp_dir)
    check_rule(not state["closed"], "Checkpoint is already closed; initialize a new checkpoint slug")
    check_rule(
        state["attempts"] < plan["max_attempts"],
        f"Retry budget exhausted ({state['attempts']}/{plan['max_attempts']}); stop and request a scoped decision",
    )
    digest_hex = compute_workspace_digest(paths.repo_root, plan)
    state["attempts"] += 1
    state["revision"] = digest_hex
    state["head_commit"] = current_head_commit(paths.repo_root)
    state["gates"] = {}
    append_ledger_event(
        paths.cp_dir,
        state,
        "snapshot",
        {"attempt": state["attempts"], "revision": digest_hex, "head_commit": state["head_commit"]},
    )
    atomic_write_json(paths.cp_dir / "state.json", state)
    return {
        "revision": state["revision"],
        "attempts": state["attempts"],
        "closed": state["closed"],
        "chain_tip_sha256": state["chain_tip_sha256"],
    }


def record_gate_report(paths: PawlPaths, report_data: dict[str, Any]) -> dict[str, Any]:
    plan, state = load_checkpoint_pair(paths.cp_dir)
    check_rule(not state["closed"], "Checkpoint is already closed; initialize a new checkpoint slug")
    live_revision = compute_workspace_digest(paths.repo_root, plan)
    check_rule(state.get("revision") == live_revision, "Workspace drifted from snapshot; snapshot again and rerun gates")
    check_rule(isinstance(report_data, dict), "Gate report must be a JSON object")

    gate_list = ordered_gates(plan)
    gate_name = report_data.get("gate")
    check_rule(gate_name in gate_list, f"Unknown or inapplicable gate for this plan: {gate_name}")
    check_rule(report_data.get("revision") == live_revision, "Report revision does not match current workspace snapshot")

    gate_idx = gate_list.index(gate_name)
    for earlier_gate in gate_list[:gate_idx]:
        check_rule(
            gate_entry_is_fresh(paths.cp_dir, state["gates"].get(earlier_gate, {}), live_revision),
            f"Prerequisite gate must pass first: {earlier_gate}",
        )

    verdict = report_data.get("verdict")
    check_rule(verdict in VALID_VERDICTS, f"Verdict must be one of {VALID_VERDICTS}")
    for req_key in ("actor", "session", "summary"):
        check_rule(is_text(report_data.get(req_key)), f"Report missing required string field: {req_key}")

    findings = report_data.get("findings")
    check_rule(isinstance(findings, list), "Report field 'findings' must be a list")
    check_rule(verdict != "pass" or len(findings) == 0, "Passing verdict cannot carry unresolved findings")

    if gate_name in ("review-a", "review-b"):
        check_rule(
            report_data["session"].strip() != plan["implementer_session"].strip(),
            "Implementer session cannot self-review a checkpoint",
        )
        if gate_name == "review-b":
            rev_a = state["gates"].get("review-a", {})
            check_rule(
                report_data["session"].strip() != str(rev_a.get("session", "")).strip(),
                "review-a and review-b must execute in distinct reviewer sessions",
            )

    if gate_name == "approval":
        check_rule(
            report_data.get("authority") in VALID_AUTHORITIES,
            "Approval requires authority set to 'human' or 'explicit-delegation'",
        )

    artifact_list = report_data.get("artifacts")
    check_rule(isinstance(artifact_list, list) and bool(artifact_list), "Report must attach at least one evidence file")
    artifact_hashes = {
        rel: sha256_bytes(resolve_evidence_artifact(paths.cp_dir, rel).read_bytes())
        for rel in artifact_list
    }

    report_rel = f"reports/{gate_name}-{state['chain_length'] + 1:04d}-{uuid4().hex[:8]}.json"
    report_dest = paths.cp_dir / report_rel
    atomic_write_json(report_dest, report_data)
    report_sha = sha256_bytes(report_dest.read_bytes())

    cleared = []
    for downstream_gate in gate_list[gate_idx:]:
        if downstream_gate in state["gates"]:
            state["gates"].pop(downstream_gate, None)
            cleared.append(downstream_gate)

    gate_record = {
        "revision": live_revision,
        "verdict": verdict,
        "actor": report_data["actor"],
        "session": report_data["session"],
        "summary_sha256": sha256_bytes(report_data["summary"].strip().lower().encode("utf-8")),
        "report": report_rel,
        "report_sha256": report_sha,
        "artifacts": artifact_hashes,
    }
    state["gates"][gate_name] = gate_record
    append_ledger_event(
        paths.cp_dir,
        state,
        "record",
        {"gate": gate_name, "cleared_downstream": cleared, **gate_record},
    )
    atomic_write_json(paths.cp_dir / "state.json", state)
    return {
        "revision": state["revision"],
        "attempts": state["attempts"],
        "closed": state["closed"],
        "gate": gate_name,
        "verdict": verdict,
        "chain_tip_sha256": state["chain_tip_sha256"],
    }


def status_checkpoint(paths: PawlPaths) -> dict[str, Any]:
    plan = validate_plan_schema(load_json(paths.cp_dir / "plan.json"))
    state = load_json(paths.cp_dir / "state.json")
    check_rule(isinstance(state, dict) and state.get("schema") in (1, LEDGER_SCHEMA), "Unsupported Pawl state schema")
    errors = evaluate_readiness(paths.repo_root, paths.cp_dir, plan, state)
    return {
        "ready": len(errors) == 0,
        "closed": bool(state.get("closed")),
        "revision": state.get("revision"),
        "attempts": state.get("attempts", 0),
        "chain_length": state.get("chain_length", 0),
        "chain_tip_sha256": state.get("chain_tip_sha256"),
        "errors": errors,
    }


def close_checkpoint(paths: PawlPaths) -> dict[str, Any]:
    plan, state = load_checkpoint_pair(paths.cp_dir)
    check_rule(not state["closed"], "Checkpoint is already closed")
    errors = evaluate_readiness(paths.repo_root, paths.cp_dir, plan, state)
    check_rule(not errors, "; ".join(errors))
    state["closed"] = True
    append_ledger_event(
        paths.cp_dir,
        state,
        "close",
        {"revision": state["revision"], "attempts": state["attempts"]},
    )
    atomic_write_json(paths.cp_dir / "state.json", state)
    return {
        "revision": state["revision"],
        "attempts": state["attempts"],
        "closed": True,
        "chain_tip_sha256": state["chain_tip_sha256"],
    }


def dispatch_cli(ns: argparse.Namespace) -> dict[str, Any]:
    paths = resolve_paths(ns.project, ns.checkpoint)
    if ns.command == "init":
        return init_checkpoint(paths, load_json(Path(ns.plan)))
    if ns.command == "snapshot":
        return snapshot_checkpoint(paths)
    if ns.command == "record":
        return record_gate_report(paths, load_json(Path(ns.report)))
    if ns.command in ("status", "check"):
        return status_checkpoint(paths)
    if ns.command == "close":
        return close_checkpoint(paths)
    raise PawlError(f"Unsupported subcommand: {ns.command}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Loxihart Ratchet Pawl Ledger CLI")
    parser.add_argument("--project", default=".", help="Path to target Git repository root")
    parser.add_argument("--checkpoint", required=True, help="Lowercase kebab-case checkpoint slug")
    sub = parser.add_subparsers(dest="command", required=True)
    p_init = sub.add_parser("init", help="Create a new checkpoint from a JSON plan")
    p_init.add_argument("--plan", required=True, help="Path to plan JSON file")
    sub.add_parser("snapshot", help="Fingerprint workspace and increment attempt counter")
    p_rec = sub.add_parser("record", help="Validate and append a gate report")
    p_rec.add_argument("--report", required=True, help="Path to gate report JSON file")
    sub.add_parser("status", help="Inspect checkpoint state without failing exit code")
    sub.add_parser("check", help="Exit 1 when any gate or hash-chain invariant is unmet")
    sub.add_parser("close", help="Seal checkpoint once every required gate is fresh")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    ns = parser.parse_args(argv)
    try:
        payload = dispatch_cli(ns)
        print(json.dumps(payload, indent=2))
        if ns.command == "check" and not payload.get("ready"):
            return 1
        return 0
    except (OSError, PawlError, KeyError, TypeError) as exc:
        print(f"ratchet: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
