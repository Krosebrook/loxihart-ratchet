# Ratchet from a command line (CLI)

From the repository root, run `python3 scripts/pawl_mcp.py --self-test` to check the server. Use the README installer for the selected agent and project. The self-test alone does not verify a project checkpoint.

## Local terminal

Confirm your operating system, shell, working directory and required tools first. Enter slash commands inside the named assistant. Enter shell commands in the matching terminal. Windows PowerShell and a Linux shell in WSL have separate paths and dependencies.

## IDE terminal, browser terminal or remote shell

A graphical window can contain a terminal. Check the active machine, workspace and storage lifetime before writing files. A remote command may create output on the remote machine. Transfer it only through an approved route.

## Automation or headless use

Avoid interactive setup in unattended runs. Supply approved settings in advance or stop with missing inputs. Do not interpret an unattended prompt as consent. A demo or self-test does not establish production readiness.

The ledger requires Git and Python 3.10+ in the execution environment. A planning conversation cannot provide a passing test receipt. The stdio MCP server is a separate integration.

No terminal access? Use the [GUI guide](GUI.md).
