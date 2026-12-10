---
name: ratchet-behavior
description: Collect reproducible runtime and test evidence for an active Ratchet checkpoint snapshot. Use after taking a workspace snapshot to substantiate the behavior gate.
license: MIT
metadata:
  author: Loxihart
  version: "1.0.0"
---

# Runtime behavior verification (`ratchet-behavior`)

Prove every acceptance criterion in `plan.json` against the exact snapshot revision recorded in `.ratchet/checkpoints/<id>/state.json`.

## Verification protocol

1. Confirm `checkpoint.py status` shows a current `revision` with zero workspace drift before executing tests.
2. Execute real unit tests, integration suites, CLI invocations, or HTTP probes covering every acceptance line, including error paths and boundary inputs.
3. Save raw command transcripts, exit codes, or structured test outputs into `.ratchet/checkpoints/<id>/evidence/` as non-empty files.
4. If tests modify tracked files or generate unignored artifacts, fix ignore rules or clean temporary outputs, take a fresh `snapshot`, and re-run so workspace hashes stay clean.
5. Record `"verdict": "pass"` only when every acceptance criterion has direct artifact proof and `findings` is empty. Record `"fail"` when behavior diverges, or `"blocked"` when a required runtime service or fixture is unavailable.
