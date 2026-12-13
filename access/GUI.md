# Ratchet in a graphical interface (GUI)

Read the ratchet-plan workflow under plugins/loxihart-ratchet/skills. Draft scope, expected behavior and a failure test. Mark execution pending until the authorized runner supplies evidence for the exact revision.

## Web browser

Use the open chat or workspace. A browser on a phone is still the web interface. If import is unavailable, use text. Keep private data out of shared chats.

## Desktop app

Check the selected workspace and any visible import or connector controls. Use only explicitly selected files. Confirm the runtime and permissions before relying on local integrations.

## Mobile app or tablet

Choose one task and give a short, redacted example. Ask for tap-by-tap guidance. If a required control is absent, continue in text or hand off the task and remaining checks to a supported environment. Do not assume anything synced.

## IDE or editor panel

Check which project is open and whether the editor is attached to a local folder, WSL, a container or a remote workspace. Use the [CLI guide](CLI.md) only when you have a terminal in the intended environment.

## Where work runs

The ledger requires Git and Python 3.10+ in the execution environment. A planning conversation cannot provide a passing test receipt. The stdio MCP server is a separate integration.

These are manual usage paths. Native app availability, file imports and account permissions require a check in the specific client.
