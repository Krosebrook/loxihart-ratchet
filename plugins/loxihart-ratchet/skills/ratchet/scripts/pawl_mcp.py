#!/usr/bin/env python3
"""Loxihart Ratchet Stdio Model Context Protocol (MCP) Server (v1.1.0).

Pure Python 3.10+ standard-library JSON-RPC 2.0 MCP server exposing the Pawl
Ledger state machine and isolated Scalar Optimizer (`ratchet-optimize`) to
Claude Code, Claude Desktop/Cowork, Gemini CLI, Codex, and Conductor agents.
Supports both newline-delimited JSON-RPC (MCP 2024-11-05 / 2025-06-18 stdio)
and Content-Length header framing, including JSON-RPC 2.0 envelope validation
and batch dispatch.
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
from pathlib import Path
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
OPTIMIZE_DIR = SCRIPT_DIR.parent.parent / "ratchet-optimize" / "scripts"
# Only ratchet's own folder goes on sys.path, and always first, so nothing in the sibling
# skill or earlier on an embedding process's path can shadow checkpoint.
while str(SCRIPT_DIR) in sys.path:
    sys.path.remove(str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR))

import checkpoint  # noqa: E402



def _load_optimize() -> Any:
    """Load optimize.py from the sibling ratchet-optimize skill only, never another module named optimize."""
    path = OPTIMIZE_DIR / "optimize.py"
    if not path.is_file():
        return None  # ratchet-optimize not installed beside ratchet: keep the Pawl Ledger tools working
    spec = importlib.util.spec_from_file_location("_ratchet_optimize", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(module)
    return module


optimize = _load_optimize()

SERVER_NAME = "loxihart-ratchet-pawl"
SERVER_VERSION = "1.1.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")

TOOLS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "pawl_init",
        "description": "Initialize a new hash-chained Pawl Ledger checkpoint from a plan object.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Absolute path to Git repository root."},
                "checkpoint": {"type": "string", "description": "Lowercase kebab-case checkpoint slug."},
                "plan": {"type": "object", "description": "Checkpoint plan JSON object."},
            },
            "required": ["project", "checkpoint", "plan"],
        },
    },
    {
        "name": "pawl_snapshot",
        "description": "Fingerprint the Git workspace and plan, incrementing the bounded attempt counter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "checkpoint": {"type": "string"},
            },
            "required": ["project", "checkpoint"],
        },
    },
    {
        "name": "pawl_run_gate",
        "description": "Execute a test/verification command, scan diff hygiene, archive output, and record behavior/ui verdict.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "checkpoint": {"type": "string"},
                "gate": {"type": "string", "enum": ["behavior", "ui"], "default": "behavior"},
                "actor": {"type": "string"},
                "session": {"type": "string"},
                "command": {"type": "string"},
                "timeout_sec": {"type": "integer", "default": 120},
                "check_slop": {"type": "boolean", "default": False},
            },
            "required": ["project", "checkpoint", "actor", "session", "command"],
        },
    },
    {
        "name": "pawl_record",
        "description": "Record a structured gate report (behavior, ui, review-a, review-b, or approval).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "checkpoint": {"type": "string"},
                "report": {"type": "object"},
            },
            "required": ["project", "checkpoint", "report"],
        },
    },
    {
        "name": "pawl_status",
        "description": "Check hash-chain integrity, workspace freshness, and remaining gates for a checkpoint.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "checkpoint": {"type": "string"},
            },
            "required": ["project", "checkpoint"],
        },
    },
    {
        "name": "pawl_close",
        "description": "Seal a checkpoint once every required gate is fresh against the current snapshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "checkpoint": {"type": "string"},
            },
            "required": ["project", "checkpoint"],
        },
    },
    {
        "name": "pawl_attest",
        "description": "Generate a commit-bound Pawl Receipt JSON and optional refs/notes/ratchet Git commit note.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "checkpoint": {"type": "string"},
                "commit": {"type": "string", "default": "HEAD"},
                "write_git_note": {"type": "boolean", "default": True},
            },
            "required": ["project", "checkpoint"],
        },
    },
    {
        "name": "pawl_optimize_init",
        "description": "Initialize an isolated autoresearch scalar optimization worktree, lock eval.py SHA-256, and record Baseline Run 0.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Absolute path to Git repository root."},
                "slug": {"type": "string", "description": "Lowercase kebab-case experiment slug."},
                "goal": {"type": "string", "description": "Measurable scalar objective."},
                "target": {"type": "string", "default": "target.*", "description": "Allowed mutable file glob."},
                "eval_file": {"type": "string", "default": "eval.py"},
                "eval_cmd": {"type": "string"},
                "direction": {"type": "string", "enum": ["higher", "lower"], "default": "higher"},
                "rounds": {"type": "integer", "default": 50},
                "noise_floor": {"type": "number", "default": 1e-6},
                "seeds": {"type": "integer", "default": 1},
                "timeout_sec": {"type": "integer", "default": 60},
            },
            "required": ["project", "slug", "goal"],
        },
    },
    {
        "name": "pawl_optimize_step",
        "description": "Commit one candidate edit in an autoresearch worktree, verify eval.py SHA-256 and target scope, evaluate metric, and keep or auto-revert.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string", "description": "Path to active autoresearch worktree."},
                "hypothesis": {"type": "string", "description": "Falsifiable single-edit hypothesis tested."},
            },
            "required": ["work_dir", "hypothesis"],
        },
    },
    {
        "name": "pawl_optimize_handoff",
        "description": "Emit a 15-line cache-warm HANDOFF.md packet, run optional unseen heldout verification, and emit pawl-plan.json for Pawl Ledger closeout.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string"},
                "heldout_cmd": {"type": "string"},
                "emit_pawl_plan": {"type": "boolean", "default": True},
            },
            "required": ["work_dir"],
        },
    },
]

OPTIMIZE_TOOL_NAMES = frozenset({"pawl_optimize_init", "pawl_optimize_step", "pawl_optimize_handoff"})
if optimize is None:
    TOOLS_CATALOG = [tool for tool in TOOLS_CATALOG if tool["name"] not in OPTIMIZE_TOOL_NAMES]


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name in OPTIMIZE_TOOL_NAMES and optimize is None:
        raise ValueError(f"{name} needs the ratchet-optimize skill installed beside ratchet")
    if name == "pawl_optimize_init":
        return optimize.init_optimization(
            project_arg=arguments["project"],
            slug=arguments["slug"],
            goal=arguments["goal"],
            target_glob=arguments.get("target", "target.*"),
            eval_file=arguments.get("eval_file", "eval.py"),
            eval_cmd=arguments.get("eval_cmd"),
            direction=arguments.get("direction", "higher"),
            rounds_cap=int(arguments.get("rounds", 50)),
            noise_floor=float(arguments.get("noise_floor", 1e-6)),
            seeds=int(arguments.get("seeds", 1)),
            timeout_sec=int(arguments.get("timeout_sec", 60)),
        )
    if name == "pawl_optimize_step":
        return optimize.step_optimization(
            work_dir_arg=arguments["work_dir"],
            hypothesis=arguments["hypothesis"],
        )
    if name == "pawl_optimize_handoff":
        return optimize.handoff_optimization(
            work_dir_arg=arguments["work_dir"],
            heldout_cmd=arguments.get("heldout_cmd"),
            emit_pawl_plan=bool(arguments.get("emit_pawl_plan", True)),
        )

    paths = checkpoint.resolve_paths(arguments["project"], arguments["checkpoint"])
    if name == "pawl_init":
        return checkpoint.init_checkpoint(paths, arguments["plan"])
    if name == "pawl_snapshot":
        return checkpoint.snapshot_checkpoint(paths)
    if name == "pawl_run_gate":
        return checkpoint.run_executable_gate(
            paths,
            gate_name=arguments.get("gate", "behavior"),
            actor=arguments["actor"],
            session=arguments["session"],
            command_str=arguments["command"],
            timeout_sec=int(arguments.get("timeout_sec", 120)),
            check_slop=bool(arguments.get("check_slop", False)),
        )
    if name == "pawl_record":
        return checkpoint.record_gate_report(paths, arguments["report"])
    if name == "pawl_status":
        return checkpoint.status_checkpoint(paths)
    if name == "pawl_close":
        return checkpoint.close_checkpoint(paths)
    if name == "pawl_attest":
        return checkpoint.attest_checkpoint(
            paths,
            commit_ref=arguments.get("commit", "HEAD"),
            write_git_note=bool(arguments.get("write_git_note", True)),
        )
    raise ValueError(f"Unknown MCP tool: {name}")


def handle_rpc_message(msg: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
    if isinstance(msg, list):
        if not msg:
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: empty batch"}}
        batch_out = [res for item in msg if (res := handle_rpc_message(item)) is not None]
        return batch_out if batch_out else None

    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        err_id = msg.get("id") if isinstance(msg, dict) else None
        return {"jsonrpc": "2.0", "id": err_id, "error": {"code": -32600, "message": "Invalid Request"}}

    method = msg["method"]
    has_id = "id" in msg
    msg_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    if not has_id:
        return None

    if method == "initialize":
        requested_proto = str(params.get("protocolVersion") or "")
        negotiated = requested_proto if requested_proto in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS_CATALOG}}
    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            payload = execute_tool(tool_name, tool_args)
            is_err = tool_name == "pawl_run_gate" and payload.get("verdict") != "pass"
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                    "isError": is_err,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"ratchet-mcp: {exc}"}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def _write_rpc_response(out_stream: io.BufferedWriter, resp: Any, use_framing: bool) -> None:
    encoded = json.dumps(resp, ensure_ascii=False).encode("utf-8")
    if use_framing:
        out_stream.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
    else:
        out_stream.write(encoded + b"\n")
    out_stream.flush()


def serve_stdio(in_stream: io.BufferedReader, out_stream: io.BufferedWriter) -> None:
    while True:
        first_line = in_stream.readline()
        if not first_line:
            break
        stripped = first_line.strip()
        if not stripped:
            continue

        use_framing = False
        if stripped.lower().startswith(b"content-length:"):
            use_framing = True
            try:
                length = int(stripped.split(b":", 1)[1].strip())
                if length < 0:
                    raise ValueError("negative Content-Length")
            except ValueError as exc:
                while True:
                    hdr = in_stream.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                _write_rpc_response(
                    out_stream,
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Framing error: {exc}"}},
                    use_framing,
                )
                continue
            while True:
                hdr = in_stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            raw_body = in_stream.read(length)
        else:
            raw_body = stripped

        try:
            request = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            resp: Any = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
        else:
            resp = handle_rpc_message(request)

        if resp is not None:
            _write_rpc_response(out_stream, resp, use_framing)


def run_self_test() -> int:
    init_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
    assert isinstance(init_resp, dict) and init_resp["result"]["serverInfo"]["name"] == SERVER_NAME
    fallback_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert isinstance(fallback_resp, dict) and fallback_resp["result"]["protocolVersion"] == DEFAULT_PROTOCOL_VERSION
    list_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert isinstance(list_resp, dict) and len(list_resp["result"]["tools"]) == (7 if optimize is None else 10)
    print(f"MCP self-test passed: {SERVER_NAME} v{SERVER_VERSION} ({len(TOOLS_CATALOG)} tools).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="Run fast JSON-RPC protocol smoke check")
    args = parser.parse_args(argv)
    if args.self_test:
        return run_self_test()
    serve_stdio(sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
