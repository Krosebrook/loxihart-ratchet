#!/usr/bin/env python3
"""Loxihart Ratchet Stdio Model Context Protocol (MCP) Server (v1.0.0).

Pure Python 3.10+ standard-library JSON-RPC 2.0 MCP server exposing the Pawl
Ledger state machine to Claude Code, Gemini CLI, Codex, and Conductor agents.
Supports both newline-delimited JSON-RPC (MCP 2024-11-05 / 2025-06-18 stdio)
and Content-Length header framing.
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import checkpoint  # noqa: E402

SERVER_NAME = "loxihart-ratchet-pawl"
SERVER_VERSION = "1.0.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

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
        "description": "Generate a signed Pawl Receipt JSON and optional refs/notes/ratchet Git commit note.",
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
]


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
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


def handle_rpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if msg_id is None:
        return None

    if method == "initialize":
        requested_proto = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": requested_proto,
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
        tool_args = params.get("arguments") or {}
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
            length = int(stripped.split(b":", 1)[1].strip())
            while True:
                hdr = in_stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            raw_body = in_stream.read(length)
        else:
            raw_body = stripped

        try:
            request = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
        else:
            resp = handle_rpc_message(request)

        if resp is not None:
            encoded = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            if use_framing:
                out_stream.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
            else:
                out_stream.write(encoded + b"\n")
            out_stream.flush()


def run_self_test() -> int:
    init_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
    assert init_resp and init_resp["result"]["serverInfo"]["name"] == SERVER_NAME
    list_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp and len(list_resp["result"]["tools"]) == 7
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
