#!/usr/bin/env python3
"""Root launcher for the Loxihart Ratchet Pawl Ledger Stdio MCP Server."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

CANONICAL_PATH = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "loxihart-ratchet"
    / "skills"
    / "ratchet"
    / "scripts"
    / "pawl_mcp.py"
)
_SPEC = importlib.util.spec_from_file_location("_canonical_pawl_mcp", CANONICAL_PATH)
assert _SPEC and _SPEC.loader
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

SERVER_NAME = _MOD.SERVER_NAME
SERVER_VERSION = _MOD.SERVER_VERSION
TOOLS_CATALOG = _MOD.TOOLS_CATALOG
execute_tool = _MOD.execute_tool
handle_rpc_message = _MOD.handle_rpc_message
serve_stdio = _MOD.serve_stdio
run_self_test = _MOD.run_self_test
main = _MOD.main

if __name__ == "__main__":
    sys.exit(main())
