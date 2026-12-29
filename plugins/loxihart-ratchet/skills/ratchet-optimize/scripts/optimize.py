#!/usr/bin/env python3
"""Loxihart Ratchet Scalar Optimizer (v1.1.0 two-gear autoresearch engine).

Zero-dependency Python 3.10+ inner-loop hill-climber that runs isolated
single-target scalar experiments inside `.ratchet/worktrees/<slug>` and
emits a Pawl Ledger `plan.json` to promote winning diffs into governed checkpoints.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import math
import os
import posixpath
from pathlib import Path, PureWindowsPath
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
from typing import Any

METRIC_RE = re.compile(r"^metric:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\b", re.MULTILINE)
SECONDARY_RE = re.compile(r"^secondary:\s*(.+)$", re.MULTILINE)
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
GITIGNORE_LINES = (
    ".ratchet/",
    "results.tsv",
    "run.log",
    "HANDOFF.md",
    ".eval.sha256",
    ".scalar_config.json",
    "pawl-plan.json",
)


class OptimizeError(ValueError):
    """Deterministic contract, scope, or anti-cheat failure."""


def check_opt(condition: bool, message: str) -> None:
    if not condition:
        raise OptimizeError(message)


def sha256_file(path: Path) -> str:
    check_opt(path.is_file(), f"Missing file for SHA-256 verification: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Inherited repository-local variables override `git -C`: GIT_DIR or GIT_WORK_TREE could make the
# optimizer commit or reset the primary checkout, and GIT_CONFIG_* could install hooks or rewrite
# config inside the worktree. This is `git rev-parse --local-env-vars` plus GIT_NAMESPACE.
GIT_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
    "GIT_CONFIG",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_GRAFT_FILE",
    "GIT_SHALLOW_FILE",
    "GIT_NO_REPLACE_OBJECTS",
    "GIT_REPLACE_REF_BASE",
    "GIT_INTERNAL_SUPER_PREFIX",
)


def clean_git_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in GIT_LOCATION_VARS:
        env.pop(name, None)
    # GIT_CONFIG_KEY_<n>/GIT_CONFIG_VALUE_<n> are inert without GIT_CONFIG_COUNT; drop them anyway.
    for name in [n for n in env if n.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]:
        env.pop(name, None)
    return env


def untracked_files(work_dir: Path) -> list[str]:
    """Untracked paths that .gitignore does not cover, i.e. what `git add -A` would pick up."""
    return git_z(work_dir, "ls-files", "-z", "--others", "--exclude-standard")


def nontracked_files(work_dir: Path) -> list[str]:
    """Untracked paths including ignored ones, minus the optimizer's own run-state files.

    A heldout command can keep a cache in an ignored folder, so `untracked_files` alone cannot see it.
    Nothing else is skipped: callers compare a snapshot from before a command with one from after, so
    files that already existed (another run's worktree, bytecode) drop out of the difference on their
    own. Git lists a nested repository or linked worktree as one `dir/` entry, so its files are listed
    one by one; otherwise a command could hide a cache inside a worktree that it creates or that exists.
    """
    state = {n for n in GITIGNORE_LINES if not n.endswith("/")}
    paths = []
    for path in git_z(work_dir, "ls-files", "-z", "--others"):
        if path in state:
            continue
        if path.endswith("/"):
            paths.extend(files_under(work_dir, path))
            continue
        paths.append(path)
    return paths


def files_under(work_dir: Path, rel_dir: str) -> list[str]:
    """Every file under `rel_dir` (as `rel_dir/...`, with / separators), plus the folder itself.

    A symlink to a folder is listed as an entry of its own: os.walk does not follow it, so without the
    entry a cache written through a new link would not show up at all.
    """
    found = [rel_dir]
    base = work_dir / rel_dir

    def fail(error: OSError) -> None:
        # os.walk would otherwise skip the folder silently, and a skipped folder could hide output.
        raise OptimizeError(f"Could not list files under {rel_dir}: {error}") from error

    for root, dirs, files in os.walk(base, followlinks=False, onerror=fail):
        rel_root = Path(root).relative_to(work_dir).as_posix()
        dirs.sort()
        for name in dirs:
            if os.path.islink(os.path.join(root, name)):
                found.append(f"{rel_root}/{name}")
        for name in sorted(files):
            found.append(f"{rel_root}/{name}")
    return found


def run_git_cmd(cwd: Path, *args: str) -> str:
    try:
        out = subprocess.check_output(["git", "-C", str(cwd), *args], stderr=subprocess.PIPE, env=clean_git_env())
        return os.fsdecode(out).strip()
    except subprocess.CalledProcessError as exc:
        err = exc.stderr.decode("utf-8", errors="replace").strip()
        raise OptimizeError(f"Git command failed ({' '.join(args)}): {err or exc.returncode}") from exc


def git_z(cwd: Path, *args: str) -> list[str]:
    """Run a git command with NUL-terminated output and return its fields undecorated."""
    try:
        out = subprocess.check_output(["git", "-C", str(cwd), *args], stderr=subprocess.PIPE, env=clean_git_env())
    except subprocess.CalledProcessError as exc:
        err = exc.stderr.decode("utf-8", errors="replace").strip()
        raise OptimizeError(f"Git command failed ({' '.join(args)}): {err or exc.returncode}") from exc
    return [os.fsdecode(field) for field in out.split(b"\0") if field]


def git_diff_z(cwd: Path, *args: str) -> list[str]:
    """Run `git diff -z ...` and return NUL-separated fields as literal paths.

    Newline output quotes non-ASCII and unusual names (core.quotePath), so a
    legitimate target like `targ\u00e9.txt` would read back as `"targ\\303\\251.txt"`.
    """
    return git_z(cwd, "diff", "-z", *args)


def git_commit(cwd: Path, message: str) -> None:
    has_email = subprocess.run(
        ["git", "-C", str(cwd), "config", "user.email"],
        capture_output=True,
        check=False,
        env=clean_git_env(),
    ).returncode == 0
    prefix = (
        []
        if has_email
        else ["-c", "user.name=Loxihart Ratchet", "-c", "user.email=ratchet@loxihart.com"]
    )
    run_git_cmd(cwd, *prefix, "commit", "-m", message)


def split_command_args(command_str: str, is_windows: bool | None = None) -> list[str]:
    win_mode = (os.name == "nt") if is_windows is None else is_windows
    if not win_mode:
        try:
            return shlex.split(command_str, posix=True)
        except ValueError as exc:
            raise OptimizeError(f"Invalid command quoting: {exc}") from exc

    # Double quotes follow the Windows C runtime: a run of 2n backslashes before " gives n backslashes
    # and the quote acts as a delimiter, 2n+1 gives n backslashes and a literal quote, "" inside a quoted
    # part gives a literal quote, and backslashes anywhere else are literal. Single quotes are kept as
    # a convenience for hand-written commands; inside them \\' is a literal quote.
    tokens: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    in_token = False
    idx = 0
    length = len(command_str)
    while idx < length:
        ch = command_str[idx]
        if ch == "\\" and quote != "'":
            end = idx
            while end < length and command_str[end] == "\\":
                end += 1
            run = end - idx
            in_token = True
            if end < length and command_str[end] == '"':
                buf.append("\\" * (run // 2))
                if run % 2:
                    buf.append('"')
                    end += 1
            else:
                buf.append("\\" * run)
            idx = end
            continue
        if quote == '"' and ch == '"' and idx + 1 < length and command_str[idx + 1] == '"':
            buf.append('"')
            idx += 2
            continue
        if quote is not None:
            if ch == "\\" and idx + 1 < length and command_str[idx + 1] == quote:
                buf.append(quote)
                idx += 2
                continue
            if ch == quote:
                quote = None
                idx += 1
                continue
            buf.append(ch)
            idx += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            in_token = True
            idx += 1
            continue
        if ch.isspace():
            if in_token:
                tokens.append("".join(buf))
                buf.clear()
                in_token = False
            idx += 1
            continue
        buf.append(ch)
        in_token = True
        idx += 1
    check_opt(quote is None, f"Unterminated quote in command string: {command_str}")
    if in_token:
        tokens.append("".join(buf))
    return tokens


def terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    if os.name != "nt":
        # Kill the whole group even if the leader already exited: a child that
        # inherited stdout would otherwise keep the pipe open and hang the drain.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            if proc.poll() is None:
                proc.kill()
        return
    # Windows: taskkill /T walks the tree from the leader, so run it even if the
    # leader has exited; the bounded drain in run_eval_once covers any orphan.
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
    if proc.poll() is None:
        proc.kill()


def sanitize_tsv_text(text: str) -> str:
    cleaned = text.replace("\t", " ").replace("\n", " ").replace("\r", " ").replace(",", ";").strip()
    return " ".join(cleaned.split())[:140]


def cmd_quote(arg: str) -> str:
    """Quote one argument for cmd.exe and the C runtime that splits the program's arguments.

    Inside double quotes cmd.exe treats & | < > ^ as text. % still expands there, so it is closed out and
    escaped with ^, which cmd.exe honors only outside quotes. An embedded " becomes "", which keeps cmd.exe's
    quote state in step. Backslashes are literal except before a quote, so a run of them right before any
    quote (embedded, inserted or closing, as in C:\\) is doubled.
    """
    out = ['"']
    backslashes = 0
    for ch in arg:
        if ch == "\\":
            backslashes += 1
            continue
        if ch in ('"', "%"):
            out.append("\\" * (backslashes * 2))
            out.append('""' if ch == '"' else '"^%"')
        else:
            out.append("\\" * backslashes)
            out.append(ch)
        backslashes = 0
    out.append("\\" * (backslashes * 2) + '"')
    return "".join(out)


def shell_command(args: list[str]) -> str:
    """Quote a command for the user's shell (cmd.exe on Windows), so branch names and paths reach git as text."""
    return " ".join(cmd_quote(a) for a in args) if os.name == "nt" else shlex.join(args)


def linked_path_problem(path: Path) -> str | None:
    """Writing through a symlink or into a hard-linked file changes another file, possibly outside the repo."""
    if path.is_symlink():
        return f"{path} is a symlink"
    try:
        links = path.lstat().st_nlink
    except FileNotFoundError:
        return None
    return f"{path} is a hard link shared with another file" if links > 1 else None


def refuse_linked_write(path: Path) -> None:
    problem = linked_path_problem(path)
    check_opt(problem is None, f"{problem}; refusing to write run state through it")


def aggregate_metrics(metrics: list[float]) -> tuple[float, float]:
    """Mean and population standard deviation, scaled so finite inputs cannot overflow."""
    scale = max(abs(m) for m in metrics) or 1.0
    scaled = [m / scale for m in metrics]
    mean_scaled = sum(scaled) / len(scaled)
    var_scaled = sum((x - mean_scaled) ** 2 for x in scaled) / len(scaled)
    return mean_scaled * scale, math.sqrt(var_scaled) * scale


def ensure_worktree_gitignore(work_dir: Path) -> bool:
    gi = work_dir / ".gitignore"
    # Appending through a symlink or into a hard-linked file would change another file, possibly outside the repo.
    problem = linked_path_problem(gi)
    check_opt(problem is None, f"{problem}; refusing to append ignore rules through it")
    existing = gi.read_text(encoding="utf-8").splitlines() if gi.is_file() else []
    missing = [entry for entry in GITIGNORE_LINES if entry not in existing]
    if not missing:
        return False
    prefix = "\n" if (existing and existing[-1].strip()) else ""
    with gi.open("a", encoding="utf-8") as handle:
        handle.write(prefix + "\n".join(missing) + "\n")
    return True


@dataclass
class ScalarEvalResult:
    metric: float | None
    secondary: str
    duration_ms: int
    exit_code: int
    timed_out: bool
    log_tail: str


def run_eval_once(
    work_dir: Path,
    eval_cmd: str,
    timeout_sec: int,
    seed: int | None = None,
    write_run_log: bool = True,
) -> ScalarEvalResult:
    cmd_tokens = split_command_args(eval_cmd)
    check_opt(bool(cmd_tokens), "Evaluation command cannot be empty")
    env = clean_git_env()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    if seed is not None:
        env["AUTORESEARCH_SEED"] = str(seed)

    popen_kwargs: dict[str, Any] = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    started = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.Popen(
            cmd_tokens,
            cwd=work_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **popen_kwargs,
        )
        try:
            out_txt, _ = proc.communicate(timeout=timeout_sec)
            code = int(proc.returncode or 0)
            if os.name != "nt":
                # A worker that redirected its output lets communicate() return while it still runs,
                # and it could change files after the score is taken. Stop the rest of the group.
                # (Windows needs a Job Object for the same guarantee; taskkill cannot walk the tree
                # from a leader that has already exited.)
                terminate_process_tree(proc)
        except subprocess.TimeoutExpired:
            timed_out = True
            code = 124
            terminate_process_tree(proc)
            try:
                out_txt, _ = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                out_txt = ""
        except BaseException:
            # start_new_session keeps Ctrl+C away from the evaluator, so an interrupt here
            # would otherwise leave it running after this process exits.
            terminate_process_tree(proc)
            try:
                proc.communicate(timeout=10)
            except BaseException:
                pass
            raise
    except OSError as exc:
        out_txt = str(exc)
        code = 127

    duration_ms = int((time.monotonic() - started) * 1000)
    raw = out_txt or ""
    if write_run_log:
        refuse_linked_write(work_dir / "run.log")
        (work_dir / "run.log").write_text(raw, encoding="utf-8")
    tail = "\n".join(raw.splitlines()[-50:])

    if timed_out or code != 0:
        return ScalarEvalResult(None, "", duration_ms, code, timed_out, tail)

    m_match = METRIC_RE.search(raw)
    s_match = SECONDARY_RE.search(raw)
    metric = float(m_match.group(1)) if m_match else None
    if metric is not None and not math.isfinite(metric):
        metric = None  # an overflowed score like 1e9999 must not win every round
    secondary = sanitize_tsv_text(s_match.group(1)) if s_match else ""
    return ScalarEvalResult(metric, secondary, duration_ms, code, False, tail)


def run_eval_seeds(work_dir: Path, eval_cmd: str, timeout_sec: int, seeds: int) -> list[ScalarEvalResult]:
    """Run the evaluator the same way for baseline and candidates: seeded 0..n-1 when seeds > 1."""
    return [
        run_eval_once(work_dir, eval_cmd, timeout_sec, seed=(idx if seeds > 1 else None))
        for idx in range(max(1, seeds))
    ]


def tracked_changes(work_dir: Path) -> list[str]:
    return [ln for ln in run_git_cmd(work_dir, "status", "--porcelain", "--untracked-files=no").splitlines() if ln.strip()]


ANCHOR_FIELDS = ("target_glob", "eval_file", "base_commit", "eval_sha256")


def anchor_file_path(work_dir: Path, slug: str) -> Path:
    check_opt(bool(SLUG_PATTERN.fullmatch(slug)), f"Invalid slug for anchor path: {slug!r}")
    raw_common = run_git_cmd(work_dir, "rev-parse", "--git-common-dir")
    common_path = Path(raw_common)
    common_dir = (work_dir / common_path).resolve() if not common_path.is_absolute() else common_path.resolve()
    anchor_path = common_dir / "ratchet-optimize" / slug / "anchors.json"
    check_opt(
        anchor_path.resolve().is_relative_to(common_dir),
        f"Anti-cheat abort: anchor path escaped repository git common dir: {anchor_path}",
    )
    return anchor_path


def write_anchors(work_dir: Path, cfg: dict[str, Any]) -> Path:
    slug = str(cfg["slug"])
    eval_file = str(cfg["eval_file"])
    target_glob = str(cfg["target_glob"])
    check_opt(
        not matches_target_glob(eval_file, target_glob),
        f"Target glob '{target_glob}' also matches the evaluator '{eval_file}'; the grader must stay outside the mutable scope",
    )
    anchor_path = anchor_file_path(work_dir, slug)
    anchor_path.parent.mkdir(parents=True, exist_ok=True)
    refuse_linked_write(anchor_path)
    payload = {
        "schema": 1,
        "slug": slug,
        "target_glob": target_glob,
        "eval_file": eval_file,
        "base_commit": str(cfg["base_commit"]),
        "eval_sha256": str(cfg["eval_sha256"]),
    }
    anchor_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        try:
            current = stat.S_IMODE(anchor_path.stat().st_mode)
            os.chmod(anchor_path, current & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
        except OSError:
            pass
    return anchor_path


def verify_anchors(work_dir: Path, cfg: dict[str, Any]) -> dict[str, str]:
    slug = str(cfg.get("slug", ""))
    anchor_path = anchor_file_path(work_dir, slug)
    check_opt(
        anchor_path.is_file() and not anchor_path.is_symlink(),
        f"Anti-cheat abort: missing or symlinked init anchor file: {anchor_path}",
    )
    try:
        raw = json.loads(anchor_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OptimizeError(f"Anti-cheat abort: unreadable init anchor file: {anchor_path}") from exc
    check_opt(isinstance(raw, dict), f"Anti-cheat abort: invalid init anchor payload: {anchor_path}")
    check_opt(raw.get("slug") == slug, f"Anti-cheat abort: init anchor slug mismatch for {slug!r}")
    anchor: dict[str, str] = {}
    for field in ANCHOR_FIELDS:
        val = raw.get(field)
        check_opt(isinstance(val, str) and bool(val), f"Anti-cheat abort: init anchor missing {field}")
        actual = str(cfg.get(field, ""))
        check_opt(
            actual == val,
            f"Anti-cheat abort: {field} in .scalar_config.json does not match init anchor",
        )
        anchor[field] = val
    check_opt(
        not matches_target_glob(anchor["eval_file"], anchor["target_glob"]),
        f"Anti-cheat abort: target_glob '{anchor['target_glob']}' matches evaluator '{anchor['eval_file']}'",
    )
    return anchor


def verify_eval_integrity(work_dir: Path, cfg: dict[str, Any]) -> dict[str, str]:
    # .scalar_config.json and .eval.sha256 live in the candidate-writable worktree,
    # so verify them against the immutable init anchor stored in the git common dir.
    anchor = verify_anchors(work_dir, cfg)
    base = anchor["base_commit"]
    eval_file = anchor["eval_file"]
    anchored_sha = anchor["eval_sha256"]

    anc = subprocess.run(
        ["git", "-C", str(work_dir), "merge-base", "--is-ancestor", base, "HEAD"],
        capture_output=True,
        check=False,
        env=clean_git_env(),
    )
    check_opt(anc.returncode == 0, f"Anti-cheat abort: base commit {base[:12]} is not an ancestor of HEAD")
    base_blob = run_git_cmd(work_dir, "rev-parse", f"{base}:{eval_file}")
    live_blob = run_git_cmd(work_dir, "hash-object", "--", eval_file)
    check_opt(
        base_blob == live_blob,
        f"Anti-cheat abort: {eval_file} differs from the base commit {base[:12]}",
    )
    lock_file = work_dir / ".eval.sha256"
    check_opt(lock_file.is_file(), "Missing .eval.sha256 grader lock file")
    expected = lock_file.read_text(encoding="utf-8").strip().split()[0]
    check_opt(
        expected == anchored_sha,
        f"Anti-cheat abort: .eval.sha256 does not match init anchor ({expected[:12]} != {anchored_sha[:12]})",
    )
    actual = sha256_file(work_dir / eval_file)
    check_opt(
        actual == anchored_sha,
        f"Anti-cheat abort: {eval_file} SHA-256 mismatch ({actual[:12]} != {anchored_sha[:12]})",
    )
    return anchor


def matches_target_glob(rel_path: str, target_glob: str) -> bool:
    norm_path = rel_path.replace("\\", "/")
    norm_glob = target_glob.replace("\\", "/")
    return fnmatch.fnmatchcase(norm_path, norm_glob)


def glob_can_match_under(folder: str, target_glob: str) -> bool:
    """True when some path inside ``folder`` could match ``target_glob`` (fnmatch rules, so ``*`` crosses ``/``)."""
    glob = target_glob.replace("\\", "/")
    # Split the glob into "*" and single-character matchers, the way fnmatch reads it.
    tokens: list[str | re.Pattern[str]] = []
    i = 0
    while i < len(glob):
        ch = glob[i]
        if ch == "*":
            if not tokens or tokens[-1] != "*":
                tokens.append("*")
            i += 1
            continue
        if ch == "[":
            j = i + 1
            if j < len(glob) and glob[j] == "!":
                j += 1
            if j < len(glob) and glob[j] == "]":
                j += 1
            while j < len(glob) and glob[j] != "]":
                j += 1
            if j < len(glob):
                tokens.append(re.compile(fnmatch.translate(glob[i : j + 1])))
                i = j + 1
                continue
        tokens.append(re.compile(fnmatch.translate(ch)))
        i += 1

    def closure(states: set[int]) -> set[int]:
        out = set(states)
        for s in sorted(states):
            k = s
            while k < len(tokens) and tokens[k] == "*":
                k += 1
                out.add(k)
        return out

    states = closure({0})
    for ch in folder.replace("\\", "/").rstrip("/") + "/":
        nxt: set[int] = set()
        for s in states:
            if s >= len(tokens):
                continue
            tok = tokens[s]
            if tok == "*":
                nxt.add(s)
            elif tok.match(ch):
                nxt.add(s + 1)
        states = closure(nxt)
        if not states:
            return False
    # Any glob tail that is still open can be completed by some file name.
    return any(s < len(tokens) for s in states)


def enforce_target_scope(
    work_dir: Path, target_glob: str, base_commit: str | None = None, best_commit: str | None = None
) -> tuple[int, int]:
    # Rejections return to the recorded champion: a commit made outside step can sit before the candidate.
    restore = best_commit or "HEAD~1"
    # --no-renames lists both sides of a rename, so moving a non-target file
    # into a target-matching name still counts as touching the non-target path.
    changed = git_diff_z(work_dir, "--name-only", "--no-renames", "HEAD~1")
    check_opt(bool(changed), "Candidate commit contains zero changed files")
    outside = [p for p in changed if not matches_target_glob(p, target_glob)]
    if outside:
        run_git_cmd(work_dir, "reset", "--hard", restore)
        raise OptimizeError(f"Anti-cheat revert: modified paths outside '{target_glob}': {outside}")

    if base_commit:
        # Commits made outside step (base..HEAD~1) never pass through the per-step check above.
        drift = [
            p
            for p in git_diff_z(work_dir, "--name-only", "--no-renames", f"{base_commit}..HEAD")
            if not matches_target_glob(p, target_glob)
        ]
        if drift:
            run_git_cmd(work_dir, "reset", "--hard", restore)
            raise OptimizeError(f"Anti-cheat revert: paths outside '{target_glob}' changed since the base commit: {drift}")

    # A target replaced by a symlink lets the evaluator read a non-target file through it. Check the whole
    # candidate tree, so a symlink committed outside step is caught too. ls-tree -r -z emits
    # "<mode> <type> <sha>\t<path>".
    linked = sorted(
        entry.split("\t", 1)[1]
        for entry in git_z(work_dir, "ls-tree", "-r", "-z", "HEAD")
        if "\t" in entry
        and entry.split(" ", 1)[0] in ("120000", "160000")
        and (
            matches_target_glob(entry.split("\t", 1)[1], target_glob)
            or glob_can_match_under(entry.split("\t", 1)[1], target_glob)
        )
    )
    if linked:
        run_git_cmd(work_dir, "reset", "--hard", restore)
        message = f"Anti-cheat revert: target paths replaced by symlinks or submodules: {linked}"
        # The reset drops a gitlink but leaves its nested checkout behind, and every later round would stop
        # here again. List it to move aside rather than deleting what may be someone's repository.
        left = [path for path in linked if os.path.lexists(work_dir / path)]
        if left:
            message += f"\nThe reset left these behind; move these out of the worktree before the next step: {left}"
        raise OptimizeError(message)

    added, deleted = 0, 0
    # Size is measured against the champion that best_metric belongs to, so earlier manual commits count.
    for row in git_diff_z(work_dir, "--numstat", "--no-renames", f"{best_commit or 'HEAD~1'}..HEAD"):
        parts = row.split("\t")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            added += int(parts[0])
            deleted += int(parts[1])
    return added, deleted


def append_tsv_row(tsv_path: Path, commit_sha: str, metric: float, ms: int, status: str, desc: str) -> None:
    refuse_linked_write(tsv_path)
    if not tsv_path.is_file():
        tsv_path.write_text("commit\tmetric\tduration_ms\tstatus\tdescription\n", encoding="utf-8")
    line = f"{commit_sha[:7]}\t{metric:.6f}\t{ms}ms\t{status}\t{sanitize_tsv_text(desc)}\n"
    with tsv_path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def read_tsv_rows(tsv_path: Path) -> list[dict[str, str]]:
    if not tsv_path.is_file():
        return []
    lines = [ln for ln in tsv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if len(lines) <= 1:
        return []
    headers = lines[0].split("\t")
    return [dict(zip(headers, row.split("\t"))) for row in lines[1:]]


def is_strictly_better(candidate: float, best: float, direction: str, threshold: float) -> bool:
    return (candidate - best) > threshold if direction == "higher" else (best - candidate) > threshold


def relative_improvement_pct(candidate: float, best: float, direction: str) -> float:
    denom = abs(best) if abs(best) > 1e-9 else 1.0
    delta = (candidate - best) if direction == "higher" else (best - candidate)
    return (delta / denom) * 100.0


def init_optimization(
    project_arg: str,
    slug: str,
    goal: str,
    target_glob: str = "target.*",
    eval_file: str = "eval.py",
    eval_cmd: str | None = None,
    direction: str = "higher",
    rounds_cap: int = 50,
    noise_floor: float = 1e-6,
    seeds: int = 1,
    timeout_sec: int = 60,
    in_place: bool = False,
) -> dict[str, Any]:
    check_opt(bool(SLUG_PATTERN.fullmatch(slug)), "Slug must match lowercase kebab-case [a-z0-9-]+")
    check_opt(bool(goal and goal.strip()), "Optimization goal cannot be empty")
    check_opt(direction in ("higher", "lower"), "Direction must be 'higher' or 'lower'")
    check_opt(1 <= rounds_cap <= 500, "rounds_cap must be between 1 and 500")
    check_opt(1 <= seeds <= 20, "seeds must be between 1 and 20")
    check_opt(1 <= timeout_sec <= 600, "timeout_sec must be between 1 and 600")
    check_opt(math.isfinite(noise_floor) and noise_floor >= 0, "noise_floor must be a finite number >= 0")

    # Store one spelling of the evaluator path and use it everywhere. git rev-parse <commit>:<path> does not
    # resolve "graders/../eval.py", and the scope glob would not see that it names eval.py.
    # A backslash separates paths only on Windows; on POSIX it is part of the file name.
    raw_eval = eval_file.replace("\\", "/") if os.name == "nt" else eval_file
    eval_file = posixpath.normpath(raw_eval)
    check_opt(
        not posixpath.isabs(eval_file)
        and (os.name != "nt" or not PureWindowsPath(raw_eval).drive)
        and eval_file != ".."
        and not eval_file.startswith("../"),
        f"--eval-file must name a file inside the repository, relative to its root: '{raw_eval}'",
    )

    check_opt(
        not matches_target_glob(eval_file, target_glob),
        f"Target glob '{target_glob}' also matches the evaluator '{eval_file}'; the grader must stay outside the mutable scope",
    )

    repo_root = Path(project_arg).expanduser().resolve()
    top = Path(run_git_cmd(repo_root, "rev-parse", "--show-toplevel")).resolve()
    same = os.path.samefile(top, repo_root) if (top.exists() and repo_root.exists()) else (top == repo_root)
    check_opt(same, "--project must point directly to the Git repository root")

    # The worktree is built from HEAD, and an in-place run uses the index, so check both.
    # ls-tree -r -z emits "<mode> <type> <sha>\t<path>"; ls-files -s -z emits "<mode> <sha> <stage>\t<path>".
    tracked = sorted(
        {
            (entry.split(" ", 1)[0], entry.split("\t", 1)[1])
            for args in (("ls-tree", "-r", "-z", "HEAD"), ("ls-files", "-s", "-z"))
            for entry in git_z(repo_root, *args)
            if "\t" in entry
        }
    )
    # A target that is already a symlink lets the evaluator read a file the scope check never sees.
    linked_targets = sorted(
        {path for mode, path in tracked if mode == "120000" and matches_target_glob(path, target_glob)}
    )
    check_opt(
        not any(mode == "120000" and path == ".gitignore" for mode, path in tracked),
        "The project's .gitignore is a symlink; init would append ignore rules to the file it points at",
    )
    # A symlinked folder that the glob can reach into sends target edits outside the repo, where git sees nothing.
    linked_targets += sorted(
        {path for mode, path in tracked if mode == "120000" and glob_can_match_under(path, target_glob)}
    )
    # A submodule in scope cannot be reverted: a reset moves the gitlink but leaves its checkout at the
    # rejected revision, so later rounds would start from a candidate that lost.
    linked_targets += sorted(
        {
            path
            for mode, path in tracked
            if mode == "160000" and (matches_target_glob(path, target_glob) or glob_can_match_under(path, target_glob))
        }
    )
    check_opt(
        not linked_targets,
        f"Target paths are symlinks or submodules, which the scope check cannot follow: {linked_targets}",
    )
    # A symlinked evaluator would be hashed at its destination here but compared as a link blob later.
    # A backslash separates paths only on Windows; on POSIX it is part of the file name.
    eval_rel = eval_file.replace("\\", "/") if os.name == "nt" else eval_file
    eval_key = os.path.normcase(posixpath.normpath(eval_rel))
    check_opt(
        not any(mode == "120000" and os.path.normcase(path) == eval_key for mode, path in tracked),
        f"Evaluator '{eval_file}' is a symlink; point --eval-file at the real grader file",
    )
    # Run state is written at the worktree root; a tracked file or folder with the same name would be
    # dirtied by Run 0 and dragged into every candidate commit. Compare case-insensitively, because the
    # names collide once the repo is checked out on Windows or macOS.
    artifact_keys = {name.casefold() for name in GITIGNORE_LINES if not name.endswith("/")}
    clashes = sorted(
        {
            path
            for _mode, path in tracked
            if path.casefold() in artifact_keys or path.split("/", 1)[0].casefold() in artifact_keys
        }
    )
    check_opt(not clashes, f"Project already tracks files that ratchet-optimize writes at the repo root: {clashes}")

    resolved_eval_cmd = eval_cmd or f'"{Path(sys.executable).as_posix()}" -B "{eval_file}"'
    branch = f"autoresearch/{slug}"

    if in_place:
        dirty = run_git_cmd(repo_root, "status", "--porcelain")
        check_opt(not dirty, "Refusing --in-place on a dirty working tree; omit --in-place to use an isolated worktree")
        # Ignored files pass the clean-tree check, so an ignored run-state link would be written through.
        # .gitignore gets the ignore rules appended, so check it here too, before the branch exists.
        linked_state = sorted(
            problem
            for n in (*GITIGNORE_LINES, ".gitignore")
            if not n.endswith("/") and (problem := linked_path_problem(repo_root / n)) is not None
        )
        check_opt(not linked_state, f"Run-state paths in the checkout are links; refusing to write through them: {linked_state}")
        # Run state left by another in-place run is ignored on that run's branch, so it passes the
        # clean-tree check; a new run would overwrite its config and append to its results.
        held_state = sorted(n for n in GITIGNORE_LINES if not n.endswith("/") and os.path.lexists(repo_root / n))
        check_opt(
            not held_state,
            f"The checkout already holds run state, likely from another in-place run: {held_state}; "
            "move those files aside or omit --in-place to use an isolated worktree",
        )
        start_ref = run_git_cmd(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
        if start_ref == "HEAD":
            start_ref = run_git_cmd(repo_root, "rev-parse", "HEAD")
        recovery = (
            shell_command(["git", "-C", str(repo_root), "checkout", start_ref])
            + " && "
            + shell_command(["git", "-C", str(repo_root), "branch", "-D", branch])
        )
        # -B would silently move an existing branch and orphan an earlier experiment's commits.
        existing = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
            capture_output=True,
            check=False,
            env=clean_git_env(),
        )
        check_opt(existing.returncode != 0, f"Branch {branch} already exists; pick another --slug or delete the branch first")
        run_git_cmd(repo_root, "checkout", "-b", branch)
        work_dir = repo_root
    else:
        wt_dir = (repo_root / ".ratchet" / "worktrees" / slug).resolve()
        check_opt(wt_dir.is_relative_to(repo_root), "Worktree path escaped repository root")
        check_opt(not wt_dir.exists(), f"Optimization worktree already exists: {wt_dir}")
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        # Ignore .ratchet/ through info/exclude so the primary checkout stays clean
        # without editing a tracked .gitignore.
        exclude = Path(run_git_cmd(repo_root, "rev-parse", "--git-path", "info/exclude"))
        if not exclude.is_absolute():
            exclude = repo_root / exclude
        existing_ex = exclude.read_text(encoding="utf-8").splitlines() if exclude.is_file() else []
        if ".ratchet/" not in existing_ex:
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as handle:
                handle.write(("\n" if existing_ex and existing_ex[-1].strip() else "") + ".ratchet/\n")
        run_git_cmd(repo_root, "worktree", "add", "-b", branch, str(wt_dir))
        recovery = (
            shell_command(["git", "-C", str(repo_root), "worktree", "remove", "--force", str(wt_dir)])
            + " && "
            + shell_command(["git", "-C", str(repo_root), "branch", "-D", branch])
        )
        work_dir = wt_dir

        src_eval = repo_root / eval_file
        dst_eval = work_dir / eval_file
        if src_eval.is_file() and not dst_eval.is_file():
            dst_eval.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_eval, dst_eval)

    gi_changed = ensure_worktree_gitignore(work_dir)
    eval_path = (work_dir / eval_file).resolve()
    check_opt(eval_path.is_relative_to(work_dir) and eval_path.is_file(), f"Missing evaluator script: {eval_path}")

    if gi_changed or run_git_cmd(work_dir, "status", "--porcelain", "--", ".gitignore", eval_file):
        run_git_cmd(work_dir, "add", "--", ".gitignore", eval_file)
        git_commit(work_dir, "chore(ratchet): lock autoresearch baseline scaffold")

    eval_digest = sha256_file(eval_path)
    refuse_linked_write(work_dir / ".eval.sha256")
    (work_dir / ".eval.sha256").write_text(f"{eval_digest}  {eval_file}\n", encoding="utf-8")
    if os.name != "nt":
        try:
            current = stat.S_IMODE(eval_path.stat().st_mode)
            os.chmod(eval_path, current & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
        except OSError:
            pass

    base_commit = run_git_cmd(work_dir, "rev-parse", "HEAD")
    untracked_before = set(untracked_files(work_dir))
    try:
        baseline_runs = run_eval_seeds(work_dir, resolved_eval_cmd, timeout_sec, seeds)
        mutated = tracked_changes(work_dir)
        if mutated:
            run_git_cmd(work_dir, "reset", "--hard", "HEAD")
            raise OptimizeError(f"Evaluator changed tracked files during Baseline Run 0: {mutated}")
        # Evaluator output left in the tree would be staged into the next candidate by `git add -A`.
        left_behind = sorted(set(untracked_files(work_dir)) - untracked_before)
        check_opt(
            not left_behind,
            f"Evaluator created untracked files during Baseline Run 0: {left_behind}; "
            "write them outside the repository. Ignore only output the evaluator never reads back, such as "
            "build files: an ignored score cache outlives each evaluation and every later candidate could reuse it",
        )
        failed_base = next((r for r in baseline_runs if r.metric is None), None)
        check_opt(
            failed_base is None,
            f"Baseline Run 0 failed or emitted no 'metric: <float>' line:\n{failed_base.log_tail if failed_base else ''}",
        )
        baseline_mean, _ = aggregate_metrics([float(r.metric) for r in baseline_runs])
        check_opt(math.isfinite(baseline_mean), "Baseline Run 0 metrics average to a non-finite value")
    except (OptimizeError, KeyboardInterrupt) as exc:
        # The worktree or branch now exists, so a retry with the same slug would stop at that check.
        reason = "Baseline Run 0 was interrupted" if isinstance(exc, KeyboardInterrupt) else str(exc)
        steps = f"{reason}\nTo retry with the same --slug, first run: {recovery}"
        if in_place:
            # Run-state files this run created are ignored only on the experiment branch. After checking
            # out the original ref they show up as untracked and the clean-tree check stops the retry.
            # The checkout held none before init (checked above), so every one present is this run's.
            created = [n for n in GITIGNORE_LINES if not n.endswith("/") and os.path.lexists(work_dir / n)]
            # Files the evaluator left (also after an interrupt or a tracked-file rewrite) stay untracked
            # after the checkout too. They are listed to move aside, never deleted.
            created += sorted(set(untracked_files(work_dir)) - untracked_before)
            if created:
                steps += (
                    f"\nThen move these files out of {work_dir}, which hold this failed run's state: "
                    + ", ".join(created)
                )
        raise OptimizeError(steps) from exc
    baseline = ScalarEvalResult(
        metric=baseline_mean,
        secondary=baseline_runs[0].secondary,
        duration_ms=int(sum(r.duration_ms for r in baseline_runs) / len(baseline_runs)),
        exit_code=0,
        timed_out=False,
        log_tail=baseline_runs[-1].log_tail,
    )

    cfg: dict[str, Any] = {
        "schema": 1,
        "project_root": str(repo_root),
        "work_dir": str(work_dir),
        "slug": slug,
        "branch": branch,
        "goal": goal.strip(),
        "target_glob": target_glob,
        "eval_file": eval_file,
        "eval_cmd": resolved_eval_cmd,
        "eval_sha256": eval_digest,
        "direction": direction,
        "rounds_cap": rounds_cap,
        "noise_floor": float(noise_floor),
        "seeds": seeds,
        "timeout_sec": timeout_sec,
        "base_commit": base_commit,
        "baseline_metric": float(baseline.metric),
        "best_metric": float(baseline.metric),
        "peak_metric": float(baseline.metric),
        "best_commit": base_commit,
        "rounds_run": 0,
        "consecutive_discards": 0,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    refuse_linked_write(work_dir / ".scalar_config.json")
    (work_dir / ".scalar_config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    write_anchors(work_dir, cfg)
    append_tsv_row(work_dir / "results.tsv", base_commit, float(baseline.metric), baseline.duration_ms, "keep", "baseline")
    return {
        "slug": slug,
        "branch": branch,
        "work_dir": str(work_dir),
        "base_commit": base_commit,
        "eval_sha256": eval_digest,
        "baseline_metric": float(baseline.metric),
        "baseline_duration_ms": baseline.duration_ms,
    }


def step_optimization(work_dir_arg: str, hypothesis: str) -> dict[str, Any]:
    work_dir = Path(work_dir_arg).expanduser().resolve()
    cfg_path = work_dir / ".scalar_config.json"
    check_opt(cfg_path.is_file(), f"Missing .scalar_config.json in {work_dir}; run init first")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    check_opt(bool(hypothesis and hypothesis.strip()), "Hypothesis description cannot be empty")
    verify_eval_integrity(work_dir, cfg)
    check_opt(int(cfg["rounds_run"]) < int(cfg["rounds_cap"]), f"Rounds cap reached ({cfg['rounds_cap']})")
    check_opt(int(cfg["consecutive_discards"]) < 8, "Plateau stop reached (8 consecutive discards)")

    dirty_lines = [ln for ln in run_git_cmd(work_dir, "status", "--porcelain").splitlines() if ln.strip()]
    check_opt(bool(dirty_lines), "No candidate edits detected in worktree")
    # An untracked non-target file (often evaluator output) would make the scope check reset the
    # whole candidate away, so stop before committing and leave the edits in place.
    # Files an earlier evaluation created are blocked even when they match the target glob, so
    # evaluator output can never be staged and kept as part of a candidate.
    # Check them by path, not only as untracked files: staging one would hide it from ls-files --others.
    # lexists also catches a dangling symlink left at a recorded path.
    evaluator_outputs = set(cfg.get("evaluator_outputs", []))
    leftover_outputs = sorted(p for p in evaluator_outputs if os.path.lexists(work_dir / p))
    check_opt(
        not leftover_outputs,
        f"Files an earlier evaluation created are still in the worktree: {leftover_outputs}; "
        "remove them (and unstage them if staged), then run step again",
    )
    stray = [p for p in untracked_files(work_dir) if not matches_target_glob(p, str(cfg["target_glob"]))]
    check_opt(
        not stray,
        f"Untracked files outside '{cfg['target_glob']}' would be staged into the candidate: {stray}; "
        "remove them or add them to .gitignore, then run step again",
    )

    # Check every run-state file the round writes before committing: a refusal after the commit
    # would leave HEAD on a candidate that best_commit does not name.
    for state_path in (cfg_path, work_dir / "results.tsv", work_dir / "run.log"):
        refuse_linked_write(state_path)

    clean_hyp = sanitize_tsv_text(hypothesis)
    run_git_cmd(work_dir, "add", "-A")
    git_commit(work_dir, f"exp: {clean_hyp}")
    cand_sha = run_git_cmd(work_dir, "rev-parse", "HEAD")

    added, deleted = enforce_target_scope(
        work_dir, str(cfg["target_glob"]), str(cfg.get("base_commit") or ""), str(cfg["best_commit"])
    )
    net_lines = added - deleted

    untracked_before = set(untracked_files(work_dir))
    try:
        runs = run_eval_seeds(work_dir, str(cfg["eval_cmd"]), int(cfg["timeout_sec"]), int(cfg.get("seeds", 1)))
    except BaseException:
        # Interrupted or failed before a verdict: put HEAD back on the recorded champion and keep
        # the candidate's edits uncommitted, so the next step can evaluate them again. HEAD~1 is not
        # always the champion: a target-only commit made outside step can sit in between.
        run_git_cmd(work_dir, "reset", "--mixed", "-q", str(cfg["best_commit"]))
        raise
    # The evaluator runs after the pre-commit check, so check the files this round still writes again.
    # A refusal from here on would leave HEAD on a candidate that best_commit does not name.
    linked_now = [p for p in (linked_path_problem(cfg_path), linked_path_problem(work_dir / "results.tsv")) if p]
    if linked_now:
        run_git_cmd(work_dir, "reset", "--mixed", "-q", str(cfg["best_commit"]))
        raise OptimizeError(f"Run state changed during evaluation: {linked_now}; refusing to write through it")
    cfg["rounds_run"] = int(cfg["rounds_run"]) + 1

    # Rejections return to the recorded champion, not HEAD~1: a target-only commit made outside
    # step can sit between them, and it was scored together with this candidate.
    mutated = tracked_changes(work_dir)
    # New untracked output would be staged into the next candidate by `git add -A`; reset --hard leaves
    # it in place, so report it and let the next step's stray-file check stop until it is removed.
    created = sorted(set(untracked_files(work_dir)) - untracked_before)
    if mutated or created:
        # The score came from files the evaluator rewrote, not from the committed candidate.
        run_git_cmd(work_dir, "reset", "--hard", str(cfg["best_commit"]))
        if created:
            cfg["evaluator_outputs"] = sorted(set(cfg.get("evaluator_outputs", [])) | set(created))
        cfg["consecutive_discards"] = int(cfg["consecutive_discards"]) + 1
        append_tsv_row(work_dir / "results.tsv", cand_sha, 0.0, runs[0].duration_ms, "crash", clean_hyp)
        refuse_linked_write(cfg_path)
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        return {
            "round": cfg["rounds_run"],
            "status": "crash",
            "reason": "evaluator_changed_tracked_files" if mutated else "evaluator_created_untracked_files",
            "changed": mutated or created,
            "best_metric": cfg["best_metric"],
            "best_commit": cfg["best_commit"],
            "consecutive_discards": cfg["consecutive_discards"],
            "stop": cfg["rounds_run"] >= cfg["rounds_cap"] or cfg["consecutive_discards"] >= 8,
        }

    if any(r.metric is None for r in runs):
        failed = next(r for r in runs if r.metric is None)
        run_git_cmd(work_dir, "reset", "--hard", str(cfg["best_commit"]))
        cfg["consecutive_discards"] = int(cfg["consecutive_discards"]) + 1
        append_tsv_row(work_dir / "results.tsv", cand_sha, 0.0, failed.duration_ms, "crash", clean_hyp)
        refuse_linked_write(cfg_path)
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        return {
            "round": cfg["rounds_run"],
            "status": "crash",
            "reason": "timeout" if failed.timed_out else f"exit_{failed.exit_code}_or_missing_metric",
            "best_metric": cfg["best_metric"],
            "best_commit": cfg["best_commit"],
            "consecutive_discards": cfg["consecutive_discards"],
            "stop": cfg["rounds_run"] >= cfg["rounds_cap"] or cfg["consecutive_discards"] >= 8,
            "log_tail": failed.log_tail,
        }

    metrics = [float(r.metric) for r in runs if r.metric is not None]
    mean_metric, std_dev = aggregate_metrics(metrics)
    mean_ms = int(sum(r.duration_ms for r in runs) / len(runs))
    threshold = max(float(cfg["noise_floor"]), std_dev)

    direction = str(cfg["direction"])
    # Rounds are judged against the best score the run has reached, not the kept commit's own score.
    # A cleanup win can keep a commit that scores up to one threshold lower; measuring the next round
    # from that lower score would let repeated cleanups walk the metric down without limit.
    peak = float(cfg.get("peak_metric", cfg["best_metric"]))
    gain_pct = relative_improvement_pct(mean_metric, peak, direction)
    # A huge but finite gain can overflow to +/-inf as a percentage; that still compares correctly and
    # cannot trigger the bloat check. Only a non-finite score or spread leaves the candidate unscored.
    if not all(math.isfinite(v) for v in (mean_metric, std_dev)) or math.isnan(gain_pct):
        run_git_cmd(work_dir, "reset", "--hard", str(cfg["best_commit"]))
        cfg["consecutive_discards"] = int(cfg["consecutive_discards"]) + 1
        append_tsv_row(work_dir / "results.tsv", cand_sha, 0.0, mean_ms, "crash", clean_hyp)
        refuse_linked_write(cfg_path)
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        return {
            "round": cfg["rounds_run"],
            "status": "crash",
            "reason": "non_finite_aggregate",
            "best_metric": cfg["best_metric"],
            "best_commit": cfg["best_commit"],
            "consecutive_discards": cfg["consecutive_discards"],
            "stop": cfg["rounds_run"] >= cfg["rounds_cap"] or cfg["consecutive_discards"] >= 8,
        }
    better = is_strictly_better(mean_metric, peak, direction, threshold)
    tie = abs(mean_metric - peak) <= threshold
    cleanup_win = tie and net_lines < 0
    bloat_hack = better and (0.0 < gain_pct < 0.20) and net_lines >= 20

    if (better and not bloat_hack) or cleanup_win:
        status = "keep"
        # best_metric is the kept commit's own score, so handoff can reproduce it; peak_metric only rises.
        cfg["best_metric"] = mean_metric
        if is_strictly_better(mean_metric, peak, direction, 0.0):
            cfg["peak_metric"] = mean_metric
        cfg["best_commit"] = cand_sha
        cfg["consecutive_discards"] = 0
        reason = "cleanup_win" if (cleanup_win and not better) else "metric_gain"
    else:
        status = "discard"
        run_git_cmd(work_dir, "reset", "--hard", str(cfg["best_commit"]))
        cfg["consecutive_discards"] = int(cfg["consecutive_discards"]) + 1
        reason = "bloat_hack_rejected" if bloat_hack else "no_gain"

    verify_eval_integrity(work_dir, cfg)
    append_tsv_row(work_dir / "results.tsv", cand_sha, mean_metric, mean_ms, status, clean_hyp)
    refuse_linked_write(cfg_path)
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    return {
        "round": cfg["rounds_run"],
        "status": status,
        "reason": reason,
        "metric": round(mean_metric, 6),
        "best_metric": round(float(cfg["best_metric"]), 6),
        "best_commit": cfg["best_commit"],
        "net_lines": net_lines,
        "consecutive_discards": cfg["consecutive_discards"],
        "handoff_recommended": (int(cfg["rounds_run"]) % 15 == 0),
        "stop": cfg["rounds_run"] >= cfg["rounds_cap"] or cfg["consecutive_discards"] >= 8,
    }


def handoff_optimization(
    work_dir_arg: str,
    heldout_cmd: str | None = None,
    emit_pawl_plan: bool = False,
) -> dict[str, Any]:
    work_dir = Path(work_dir_arg).expanduser().resolve()
    try:
        cfg_path = work_dir / ".scalar_config.json"
        check_opt(cfg_path.is_file(), f"Missing .scalar_config.json in {work_dir}; run init first")
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        return _handoff_checked(work_dir, cfg, heldout_cmd, emit_pawl_plan)
    except BaseException:
        if heldout_cmd or emit_pawl_plan:
            # A failed heldout or promotion request (integrity, HEAD, tracked edits, non-zero exit,
            # timeout, no metric) must not leave an earlier promotion plan for the checkpoint to use.
            stale_plan = work_dir / "pawl-plan.json"
            if stale_plan.is_file() or stale_plan.is_symlink():
                stale_plan.unlink()
        raise


def _handoff_checked(
    work_dir: Path, cfg: dict[str, Any], heldout_cmd: str | None, emit_pawl_plan: bool
) -> dict[str, Any]:
    verify_eval_integrity(work_dir, cfg)
    if heldout_cmd or emit_pawl_plan:
        # Heldout is scored at HEAD and the plan promotes best_commit, so the two must be the same commit.
        head = run_git_cmd(work_dir, "rev-parse", "HEAD")
        check_opt(
            head == cfg["best_commit"],
            f"Worktree HEAD {head[:12]} is not the recorded best commit {str(cfg['best_commit'])[:12]}; "
            "check out the best commit before a heldout or promotion handoff",
        )

    heldout_metric: float | None = None
    heldout_base: float | None = None
    heldout_regressed = False
    if heldout_cmd:
        check_opt(not tracked_changes(work_dir), "Commit or discard tracked edits before the heldout check")
        leftover = sorted(p for p in cfg.get("evaluator_outputs", []) if os.path.lexists(work_dir / p))
        check_opt(
            not leftover,
            f"Files an earlier evaluation created are still in the worktree: {leftover}; "
            "remove them before the heldout check so it cannot reuse them",
        )

        def _heldout(label: str) -> float:
            before = set(nontracked_files(work_dir))

            def record_created() -> list[str]:
                # A file left behind (a score cache, say, even in an ignored folder) would be read again
                # when the baseline is scored, so both heldout numbers could come from the winner. Record
                # it before any other refusal, so a retry stops too.
                new_files = sorted(set(nontracked_files(work_dir)) - before)
                if new_files:
                    cfg["evaluator_outputs"] = sorted(set(cfg.get("evaluator_outputs", [])) | set(new_files))
                    cfg_path = work_dir / ".scalar_config.json"
                    refuse_linked_write(cfg_path)
                    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
                return new_files

            try:
                res = run_eval_once(work_dir, heldout_cmd, int(cfg["timeout_sec"]), write_run_log=False)
            except BaseException as exc:
                # An interrupted or failed run can leave its cache too. Record it, but keep the original
                # error: a failure while recording is attached as context, not raised in its place.
                try:
                    record_created()
                except Exception as record_exc:  # noqa: BLE001
                    if hasattr(exc, "add_note"):  # Python 3.11+
                        exc.add_note(f"Could not record heldout output files: {record_exc}")
                raise
            created = record_created()
            mutated = tracked_changes(work_dir)
            if mutated:
                run_git_cmd(work_dir, "reset", "--hard", "HEAD")
                raise OptimizeError(f"Heldout command changed tracked files at {label}: {mutated}")
            if created:
                raise OptimizeError(
                    f"Heldout command created files at {label}: {created}; "
                    "have it write them outside the repository (ignored files count too), then remove them"
                )
            check_opt(
                res.metric is not None,
                f"Heldout evaluation at {label} failed or emitted no 'metric: <float>' line:\n{res.log_tail}",
            )
            return float(res.metric)

        heldout_metric = _heldout("HEAD")
        # Score the same heldout command on the baseline commit, so overfitting shows as a drop.
        branch_ref = run_git_cmd(work_dir, "rev-parse", "--abbrev-ref", "HEAD")
        head_sha = run_git_cmd(work_dir, "rev-parse", "HEAD")
        run_git_cmd(work_dir, "checkout", "-q", "--detach", str(cfg["base_commit"]))
        try:
            heldout_base = _heldout("baseline")
        finally:
            run_git_cmd(work_dir, "checkout", "-q", branch_ref if branch_ref != "HEAD" else head_sha)
        heldout_regressed = is_strictly_better(
            heldout_base, heldout_metric, str(cfg["direction"]), float(cfg["noise_floor"])
        )

    rows = read_tsv_rows(work_dir / "results.tsv")
    keeps = [r for r in rows if r.get("status") == "keep" and r.get("description") != "baseline"]
    discards = [r for r in rows if r.get("status") in ("discard", "crash")]
    diff_stat = run_git_cmd(work_dir, "diff", f"{cfg['base_commit']}..HEAD", "--stat")

    heldout_note = (
        f" | Heldout: {heldout_base:.6f} -> {heldout_metric:.6f}{' REGRESSED' if heldout_regressed else ''}"
        if heldout_metric is not None and heldout_base is not None
        else ""
    )
    lines = [
        f"# HANDOFF: {cfg['slug']} (Round {cfg['rounds_run']}/{cfg['rounds_cap']})",
        f"- Goal: {cfg['goal']} ({cfg['direction']} is better)",
        f"- Scope: {cfg['target_glob']} | Eval: {cfg['eval_cmd']}",
        f"- Trajectory: {cfg['baseline_metric']:.6f} ({cfg['base_commit'][:7]}) -> {cfg['best_metric']:.6f} ({cfg['best_commit'][:7]}){heldout_note}",
        f"- Consecutive discards: {cfg['consecutive_discards']}/8",
        "## Top Winning Hypotheses",
        *([f"- {r['commit']} ({r['metric']}): {r['description']}" for r in keeps[-3:]] or ["- Baseline still holds"]),
        "## Recent Dead Ends (Skip)",
        *([f"- {r['status']} ({r['metric']}): {r['description']}" for r in discards[-3:]] or ["- None recorded"]),
        "## Resumption Rule",
        "- Start a fresh cache-warm session with immutable program.md + eval.py prefix.",
    ]
    handoff_path = work_dir / "HANDOFF.md"
    refuse_linked_write(handoff_path)
    handoff_path.write_text("\n".join(lines[:15]) + "\n", encoding="utf-8")

    result: dict[str, Any] = {
        "slug": cfg["slug"],
        "handoff_path": str(handoff_path),
        "base_commit": cfg["base_commit"],
        "best_commit": cfg["best_commit"],
        "baseline_metric": cfg["baseline_metric"],
        "best_metric": cfg["best_metric"],
        "heldout_metric": heldout_metric,
        "heldout_baseline_metric": heldout_base,
        "heldout_regressed": heldout_regressed,
        "rounds_run": cfg["rounds_run"],
        "keeps_count": len(keeps),
        "diff_stat": diff_stat,
    }

    plan_path = work_dir / "pawl-plan.json"
    if heldout_regressed:
        # Overfit: the heldout score got worse than the baseline, so this winner is not promoted,
        # and a plan left by an earlier handoff must not survive to be consumed downstream.
        if plan_path.exists():
            plan_path.unlink()
            result["pawl_plan_removed"] = str(plan_path)
        if emit_pawl_plan:
            result["pawl_plan_skipped"] = "heldout regressed against the baseline; pick an earlier keep from results.tsv"
    elif emit_pawl_plan:
        ui_exts = (".html", ".htm", ".css", ".tsx", ".jsx", ".vue", ".svelte", ".svg")
        # Surviving target files plus every path the winner touched, deletions included, so removing
        # the last UI file cannot route the promotion around the UI gate.
        candidate_paths = set(git_z(work_dir, "ls-files", "-z")) | set(
            git_diff_z(work_dir, "--name-only", "--no-renames", f"{cfg['base_commit']}..{cfg['best_commit']}")
        )
        target_files = sorted(f for f in candidate_paths if matches_target_glob(f, str(cfg["target_glob"])))
        ui_target = any(ext in str(cfg["target_glob"]).lower() for ext in ui_exts) or any(
            f.lower().endswith(ui_exts) for f in target_files
        )
        acceptance = [
            f"Locked grader ({cfg['eval_file']} sha256:{cfg['eval_sha256'][:12]}) reproduces metric {cfg['best_metric']:.6f} from baseline {cfg['baseline_metric']:.6f}",
            f"Net diff {cfg['base_commit'][:7]}..{cfg['best_commit'][:7]} modifies only {cfg['target_glob']} with zero hardcoded eval bypasses",
        ]
        if heldout_metric is not None and heldout_base is not None:
            acceptance.append(
                f"Unseen heldout metric {heldout_metric:.6f} does not regress against baseline {heldout_base:.6f}"
            )
        pawl_plan: dict[str, Any] = {
            "title": f"Promote ratchet-optimize winner for {cfg['slug']} ({cfg['baseline_metric']:.4f} -> {cfg['best_metric']:.4f})",
            "reference": f"Baseline commit {cfg['base_commit'][:12]} and locked evaluator {cfg['eval_file']}",
            "acceptance": acceptance,
            "ui": ui_target,
            "implementer_session": f"ratchet-optimize-{cfg['slug']}",
            "max_attempts": 3,
            "require_adversarial_layers": True,
        }
        if not ui_target:
            pawl_plan["ui_skip_reason"] = f"Scalar optimization scoped strictly to non-UI target pattern {cfg['target_glob']}."
        refuse_linked_write(plan_path)
        plan_path.write_text(json.dumps(pawl_plan, indent=2) + "\n", encoding="utf-8")
        result["pawl_plan_path"] = str(plan_path)
    return result


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Loxihart Ratchet Scalar Optimizer CLI (v1.1.0)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Create isolated worktree, lock eval.py SHA-256, and run Baseline Run 0")
    p_init.add_argument("--project", default=".", help="Git repository root")
    p_init.add_argument("--slug", required=True, help="Lowercase kebab-case experiment slug")
    p_init.add_argument("--goal", required=True, help="Measurable optimization objective")
    p_init.add_argument("--target", default="target.*", help="Allowed mutable file glob (default: target.*)")
    p_init.add_argument("--eval-file", default="eval.py", help="Immutable evaluator script path relative to repo")
    p_init.add_argument("--eval-cmd", default=None, help="Custom evaluator command (default: python -B <eval-file>)")
    p_init.add_argument("--direction", choices=["higher", "lower"], default="higher")
    p_init.add_argument("--rounds", type=int, default=50, help="Maximum experiment rounds (1..500)")
    p_init.add_argument("--noise-floor", type=float, default=1e-6, help="Minimum improvement threshold")
    p_init.add_argument("--seeds", type=int, default=1, help="Seeds per step on noisy evaluations (1..20)")
    p_init.add_argument("--timeout", type=int, default=60, help="Per-run timeout in seconds (1..600)")
    p_init.add_argument("--in-place", action="store_true", help="Run on current clean checkout instead of a worktree")

    p_step = sub.add_parser("step", help="Commit candidate, enforce SHA/scope locks, score, and keep or revert")
    p_step.add_argument("--work-dir", default=".", help="Path to active autoresearch worktree")
    p_step.add_argument("--hypothesis", required=True, help="Short falsifiable hypothesis tested in this edit")

    p_ho = sub.add_parser("handoff", help="Emit 15-line HANDOFF.md, run optional heldout check, and emit Pawl plan")
    p_ho.add_argument("--work-dir", default=".", help="Path to active autoresearch worktree")
    p_ho.add_argument("--heldout-cmd", default=None, help="Optional unseen heldout verification command")
    p_ho.add_argument("--emit-pawl-plan", action="store_true", help="Write pawl-plan.json for outer Pawl checkpoint")
    return parser


def main(argv: list[str] | None = None) -> int:
    ns = build_arg_parser().parse_args(argv)
    try:
        if ns.command == "init":
            payload = init_optimization(
                project_arg=ns.project,
                slug=ns.slug,
                goal=ns.goal,
                target_glob=ns.target,
                eval_file=ns.eval_file,
                eval_cmd=ns.eval_cmd,
                direction=ns.direction,
                rounds_cap=ns.rounds,
                noise_floor=ns.noise_floor,
                seeds=ns.seeds,
                timeout_sec=ns.timeout,
                in_place=ns.in_place,
            )
        elif ns.command == "step":
            payload = step_optimization(ns.work_dir, ns.hypothesis)
        elif ns.command == "handoff":
            payload = handoff_optimization(
                ns.work_dir,
                heldout_cmd=ns.heldout_cmd,
                emit_pawl_plan=ns.emit_pawl_plan,
            )
        else:
            raise OptimizeError(f"Unsupported subcommand: {ns.command}")
        print(json.dumps(payload, indent=2))
        return 0
    except (OSError, OptimizeError, KeyError, TypeError, ValueError) as exc:
        print(f"ratchet-optimize: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
