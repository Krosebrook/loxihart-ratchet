#!/usr/bin/env python3
"""Loxihart Ratchet Pawl Ledger (v1.0.0 full governance engine).

Zero-dependency Python 3.10+ checkpoint state machine featuring:
- Append-only SHA-256 hash-chained JSONL event ledger (.ratchet/checkpoints/<id>/ledger.jsonl)
  with deterministic state.json replay verification and per-checkpoint file locking
- Executable pre-gate command runner with process-tree timeout cleanup, missing-command
  blocked diagnostics, and built-in secret + prose-hygiene scanning
- 3-layer adversarial review contract ([SOURCED]/[GENERATED] claims, counterexamples,
  contradictions, Agreement Streak challenge, and cross-reviewer anti-rubber-stamp checks)
- Commit-tree-bound Git notes attestation and ledger-anchored (or HMAC) CI receipt verification
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time
from typing import Any, Iterator
from uuid import uuid4

GENESIS_HASH = "0" * 64
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
LEDGER_SCHEMA = 2
VALID_VERDICTS = ("pass", "fail", "blocked")
VALID_AUTHORITIES = ("human", "explicit-delegation")
RECEIPT_KEY_ENV = "RATCHET_RECEIPT_KEY"

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key-header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("aws-access-key-id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("stripe-live-secret", re.compile(r"\bsk_live_[A-Za-z0-9]{16,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
)

SLOP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("em-dash", re.compile(r"\u2014|&mdash;|&#8212;|&#x2014;")),
    ("unfilled-placeholder", re.compile(r"\[(?:insert|TBD|TODO|company|your name)\b[^\]]{0,30}\]", re.IGNORECASE)),
)

NODE_SEPARATE_VALUE_OPTIONS: frozenset[str] = frozenset({
    "-e",
    "--eval",
    "-p",
    "--print",
    "-r",
    "--require",
    "--import",
    "--loader",
    "--experimental-loader",
    "-C",
    "--conditions",
    "--input-type",
    "--env-file",
    "--env-file-if-exists",
    "--diagnostic-dir",
    "--watch-path",
    "--watch-kill-signal",
    "--title",
    "--redirect-warnings",
    "--openssl-config",
    "--icu-data-dir",
    "--v8-pool-size",
    "--heapsnapshot-signal",
    "--heapsnapshot-near-heap-limit",
    "--inspect-port",
    "--debug-port",
    "--inspect-publish-uid",
    "--cpu-prof-dir",
    "--cpu-prof-name",
    "--cpu-prof-interval",
    "--heap-prof-dir",
    "--heap-prof-name",
    "--heap-prof-interval",
    "--secure-heap",
    "--secure-heap-min",
    "--tls-cipher-list",
    "--tls-keylog",
    "--localstorage-file",
    "--disable-warning",
    "--unhandled-rejections",
    "--run",
    "--snapshot-blob",
    "--build-snapshot-config",
    "--experimental-sea-config",
    "--experimental-policy",
    "--policy-integrity",
    "--trace-event-categories",
    "--trace-event-file-pattern",
    "--experimental-config-file",
    "--experimental-default-type",
    "--dns-result-order",
    "--network-family-autoselection-attempt-timeout",
    "--max-http-header-size",
    "--report-directory",
    "--report-dir",
    "--report-filename",
    "--report-signal",
    "--use-largepages",
    "--allow-fs-read",
    "--allow-fs-write",
    "--test-name-pattern",
    "--test-skip-pattern",
    "--test-reporter",
    "--test-reporter-destination",
    "--test-concurrency",
    "--test-timeout",
    "--test-shard",
    "--test-isolation",
    "--test-global-setup",
    "--test-rerun-failures",
    "--test-coverage-branches",
    "--test-coverage-functions",
    "--test-coverage-lines",
    "--test-coverage-include",
    "--test-coverage-exclude",
})
POSIX_SHELL_STEMS: frozenset[str] = frozenset({"sh", "bash", "dash", "zsh", "ksh", "ash", "mksh"})
POWERSHELL_STEMS: frozenset[str] = frozenset({"powershell", "pwsh"})
KNOWN_NON_WRAPPER_STEMS: frozenset[str] = frozenset({
    "echo",
    "printf",
    "true",
    "false",
    "test",
    "[",
    "git",
    "python",
    "python3",
    "py",
    "pytest",
})
ENV_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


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


def compute_receipt_hmac(unsigned_payload: dict[str, Any], secret_key: str) -> str:
    return hmac.new(secret_key.encode("utf-8"), canonical_bytes(unsigned_payload), hashlib.sha256).hexdigest()


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PawlError(f"Missing required JSON file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PawlError(f"Malformed JSON in {path}: {exc}") from exc


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


@contextmanager
def checkpoint_lock(cp_dir: Path, timeout_sec: float = 10.0) -> Iterator[None]:
    """Acquire an exclusive cross-process lock file inside cp_dir during ledger mutations."""
    lock_file = cp_dir / ".pawl.lock"
    deadline = time.monotonic() + timeout_sec
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            break
        except FileExistsError as exc:
            if time.monotonic() >= deadline:
                raise PawlError(f"Timed out acquiring checkpoint lock: {lock_file}") from exc
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_file.unlink()
        except OSError:
            pass


def check_rule(ok: bool, message: str) -> None:
    if not ok:
        raise PawlError(message)


def is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def normalize_text(value: str) -> str:
    return " ".join(value.strip().lower().split())


def split_command_args(command_str: str, is_windows: bool | None = None) -> list[str]:
    """Tokenize an executable gate command string without stripping Windows path backslashes."""
    win_mode = (os.name == "nt") if is_windows is None else is_windows
    if not win_mode:
        try:
            return shlex.split(command_str, posix=True)
        except ValueError as exc:
            raise PawlError(f"Invalid command quoting: {exc}") from exc

    tokens: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    in_token = False
    idx = 0
    length = len(command_str)
    while idx < length:
        ch = command_str[idx]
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
    if quote is not None:
        raise PawlError(f"Unterminated quote in command string: {command_str}")
    if in_token:
        tokens.append("".join(buf))
    return tokens


@dataclass(frozen=True)
class _ShellWord:
    text: str
    literal_prefix: str
    has_exp: bool
    can_split: bool


def _binary_stem(token: str) -> str:
    if ENV_ASSIGNMENT_RE.match(token):
        return ""
    base = re.split(r"[/\\]", token)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


def _is_node_binary(token: str) -> bool:
    if ENV_ASSIGNMENT_RE.match(token):
        return False
    base = re.split(r"[/\\]", token)[-1].lower()
    return base in ("node", "node.exe")


def _is_env_assignment_word(word: _ShellWord) -> bool:
    return bool(ENV_ASSIGNMENT_RE.match(word.literal_prefix))


def _is_safe_expanded_node_option(word: _ShellWord) -> bool:
    """Allow non-splitting shell expansions confined to a fixed option's value (such as --title="$TITLE")."""
    if word.can_split:
        return False
    if "=" in word.literal_prefix:
        opt_name = word.literal_prefix.split("=", 1)[0]
        return opt_name.startswith("-") and opt_name not in ("-", "--", "--test")
    return word.literal_prefix.startswith(("-e", "-p", "-r", "-C"))


def _segment_node_options_have_test(seg: list[_ShellWord], start_idx: int) -> tuple[bool, bool]:
    """Scan options following a node binary. Returns (saw_literal_test, saw_unsafe_expansion)."""
    idx = start_idx
    while idx < len(seg):
        w = seg[idx]
        if w.has_exp:
            if _is_safe_expanded_node_option(w):
                idx += 1
                continue
            if not w.can_split and w.literal_prefix and not w.literal_prefix.startswith("-"):
                return False, False
            return False, True
        tok = w.text
        if tok == "--" or not tok.startswith("-") or tok == "-":
            return False, False
        if tok == "--test" or tok.startswith("--test="):
            return True, False
        if tok in NODE_SEPARATE_VALUE_OPTIONS:
            if idx + 1 >= len(seg):
                return False, False
            if seg[idx + 1].can_split:
                return False, True
            if tok in ("-p", "--print") and not seg[idx + 1].has_exp and seg[idx + 1].text.startswith("-"):
                idx += 1
                continue
            idx += 2
            continue
        idx += 1
    return False, False


def _unwrap_segment_command(
    seg: list[_ShellWord],
    allow_leading_assignments: bool,
) -> tuple[list[_ShellWord], int | None, list[_ShellWord], bool]:
    """Strip command wrappers (env, timeout, nice, stdbuf, sudo, time, exec, sh -c) to locate target executable."""
    cur_seg = list(seg)
    idx = 0
    n = len(cur_seg)
    nested_payloads: list[_ShellWord] = []
    allow_assign = allow_leading_assignments
    env_splits = 0

    while idx < n:
        if allow_assign:
            while idx < n and _is_env_assignment_word(cur_seg[idx]):
                idx += 1
        if idx >= n:
            return cur_seg, None, nested_payloads, False
        if cur_seg[idx].has_exp:
            return cur_seg, idx, nested_payloads, False

        stem = _binary_stem(cur_seg[idx].text)
        if stem == "env":
            idx += 1
            allow_assign = True
            while idx < n:
                w = cur_seg[idx]
                lp = w.literal_prefix
                if not w.can_split and lp.startswith("--split-string="):
                    env_splits += 1
                    if env_splits > 8:
                        return cur_seg, None, nested_payloads, True
                    raw_val = w.text.split("=", 1)[1]
                    sp_segs, sp_bad = _parse_shell_segments(raw_val, split_operators=False)
                    if sp_bad:
                        return cur_seg, None, nested_payloads, True
                    sp_words = [item for sub in sp_segs for item in sub]
                    cur_seg = [*cur_seg[:idx], *sp_words, *cur_seg[idx + 1 :]]
                    n = len(cur_seg)
                    continue
                if w.has_exp:
                    if _is_env_assignment_word(w) and not w.can_split:
                        idx += 1
                        continue
                    if lp.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t == "-" or ENV_ASSIGNMENT_RE.match(t):
                    idx += 1
                    continue
                if t in ("-S", "--split-string"):
                    env_splits += 1
                    if env_splits > 8:
                        return cur_seg, None, nested_payloads, True
                    if idx + 1 >= n:
                        return cur_seg, None, nested_payloads, False
                    op_w = cur_seg[idx + 1]
                    if op_w.can_split:
                        return cur_seg, None, nested_payloads, True
                    sp_segs, sp_bad = _parse_shell_segments(op_w.text, split_operators=False)
                    if sp_bad:
                        return cur_seg, None, nested_payloads, True
                    sp_words = [item for sub in sp_segs for item in sub]
                    cur_seg = [*cur_seg[:idx], *sp_words, *cur_seg[idx + 2 :]]
                    n = len(cur_seg)
                    continue
                if t in ("-u", "--unset", "-C", "--chdir", "-a", "--argv0", "-P"):
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    flags = t[1:]
                    consumed_next = False
                    did_split = False
                    for pos, ch in enumerate(flags):
                        if ch == "S":
                            env_splits += 1
                            if env_splits > 8:
                                return cur_seg, None, nested_payloads, True
                            rem = flags[pos + 1 :]
                            if rem:
                                sp_segs, sp_bad = _parse_shell_segments(rem, split_operators=False)
                                if sp_bad:
                                    return cur_seg, None, nested_payloads, True
                                sp_words = [item for sub in sp_segs for item in sub]
                                cur_seg = [*cur_seg[:idx], *sp_words, *cur_seg[idx + 1 :]]
                            else:
                                if idx + 1 >= n:
                                    return cur_seg, None, nested_payloads, False
                                op_w = cur_seg[idx + 1]
                                if op_w.can_split:
                                    return cur_seg, None, nested_payloads, True
                                sp_segs, sp_bad = _parse_shell_segments(op_w.text, split_operators=False)
                                if sp_bad:
                                    return cur_seg, None, nested_payloads, True
                                sp_words = [item for sub in sp_segs for item in sub]
                                cur_seg = [*cur_seg[:idx], *sp_words, *cur_seg[idx + 2 :]]
                            n = len(cur_seg)
                            did_split = True
                            break
                        if ch in ("u", "C", "a", "P"):
                            if pos == len(flags) - 1:
                                consumed_next = True
                            break
                    if did_split:
                        continue
                    if consumed_next and idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2 if consumed_next else 1
                    continue
                if t.startswith("--"):
                    idx += 1
                    continue
                break
            continue

        allow_assign = False
        if stem == "timeout":
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t in ("-k", "--kill-after", "-s", "--signal"):
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    flags = t[1:]
                    consumed_next = False
                    for pos, ch in enumerate(flags):
                        if ch in ("k", "s"):
                            if pos == len(flags) - 1:
                                consumed_next = True
                            break
                    if consumed_next and idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2 if consumed_next else 1
                    continue
                if t.startswith("--"):
                    idx += 1
                    continue
                break
            if idx < n:
                if cur_seg[idx].can_split:
                    return cur_seg, None, nested_payloads, True
                idx += 1
            continue

        if stem == "nice":
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t in ("-n", "--adjustment"):
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            continue

        if stem == "stdbuf":
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t in ("-i", "--input", "-o", "--output", "-e", "--error"):
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    flags = t[1:]
                    consumed_next = False
                    for pos, ch in enumerate(flags):
                        if ch in ("i", "o", "e"):
                            if pos == len(flags) - 1:
                                consumed_next = True
                            break
                    if consumed_next and idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2 if consumed_next else 1
                    continue
                if t.startswith("--"):
                    idx += 1
                    continue
                break
            continue

        if stem in ("sudo", "doas"):
            val_opts = (
                {"-u", "-C", "-a"}
                if stem == "doas"
                else {
                    "-u",
                    "--user",
                    "-g",
                    "--group",
                    "-C",
                    "--close-from",
                    "-D",
                    "--chdir",
                    "-h",
                    "--host",
                    "-p",
                    "--prompt",
                    "-r",
                    "--role",
                    "-t",
                    "--type",
                    "-T",
                    "--command-timeout",
                    "-U",
                    "--other-user",
                    "-R",
                    "--chroot",
                }
            )
            short_val_chars = "uCa" if stem == "doas" else "ugCDhprtTUR"
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t in val_opts:
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    flags = t[1:]
                    consumed_next = False
                    for pos, ch in enumerate(flags):
                        if ch in short_val_chars:
                            if pos == len(flags) - 1:
                                consumed_next = True
                            break
                    if consumed_next and idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2 if consumed_next else 1
                    continue
                if t.startswith("--"):
                    idx += 1
                    continue
                break
            continue

        if stem == "time":
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t in ("-f", "--format", "-o", "--output"):
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    flags = t[1:]
                    consumed_next = False
                    for pos, ch in enumerate(flags):
                        if ch in ("f", "o"):
                            if pos == len(flags) - 1:
                                consumed_next = True
                            break
                    if consumed_next and idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2 if consumed_next else 1
                    continue
                if t.startswith("--"):
                    idx += 1
                    continue
                break
            continue

        if stem == "exec":
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t == "-a":
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    flags = t[1:]
                    consumed_next = False
                    for pos, ch in enumerate(flags):
                        if ch == "a":
                            if pos == len(flags) - 1:
                                consumed_next = True
                            break
                    if consumed_next and idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2 if consumed_next else 1
                    continue
                break
            continue

        if stem == "command":
            idx += 1
            lookup_only = False
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t.startswith("-") and len(t) > 1:
                    if "v" in t[1:] or "V" in t[1:]:
                        lookup_only = True
                    idx += 1
                    continue
                break
            if lookup_only:
                return cur_seg, None, nested_payloads, False
            continue

        if stem in ("nohup", "setsid", "builtin"):
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if w.literal_prefix.startswith("-") or w.text.startswith("-"):
                        return cur_seg, None, nested_payloads, True
                    return cur_seg, idx, nested_payloads, w.can_split
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t.startswith("-") and len(t) > 1:
                    idx += 1
                    continue
                break
            continue

        if stem in POSIX_SHELL_STEMS:
            idx += 1
            has_c_flag = False
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    if has_c_flag:
                        nested_payloads.append(w)
                        return cur_seg, None, nested_payloads, False
                    return cur_seg, None, nested_payloads, True
                t = w.text
                if t == "--":
                    idx += 1
                    break
                if t in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    flags = t[1:]
                    consumed_next = False
                    for pos, ch in enumerate(flags):
                        if ch == "c":
                            has_c_flag = True
                        elif ch in ("o", "O"):
                            if pos == len(flags) - 1:
                                consumed_next = True
                            break
                    if consumed_next and idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2 if consumed_next else 1
                    continue
                if t.startswith(("+", "--")):
                    idx += 1
                    continue
                break
            if has_c_flag and idx < n:
                nested_payloads.append(cur_seg[idx])
            return cur_seg, None, nested_payloads, False

        if stem == "cmd":
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    return cur_seg, None, nested_payloads, True
                t = w.text
                tl = t.lower()
                if tl in ("/c", "/k", "-c"):
                    if idx + 1 < n:
                        joined = " ".join(item.text for item in cur_seg[idx + 1 :])
                        any_exp = any(item.has_exp for item in cur_seg[idx + 1 :])
                        nested_payloads.append(_ShellWord(joined, "" if any_exp else joined, any_exp, any_exp))
                    return cur_seg, None, nested_payloads, False
                if tl.startswith(("/c", "/k")) and len(tl) > 2:
                    joined = " ".join([t[2:], *(item.text for item in cur_seg[idx + 1 :])]).strip()
                    any_exp = any(item.has_exp for item in cur_seg[idx + 1 :])
                    nested_payloads.append(_ShellWord(joined, "" if any_exp else joined, any_exp, any_exp))
                    return cur_seg, None, nested_payloads, False
                if t.startswith(("/", "-")):
                    idx += 1
                    continue
                break
            return cur_seg, None, nested_payloads, False

        if stem in POWERSHELL_STEMS:
            idx += 1
            while idx < n:
                w = cur_seg[idx]
                if w.has_exp:
                    return cur_seg, None, nested_payloads, True
                t = w.text
                tl = t.lower()
                if tl in ("-c", "-command"):
                    if idx + 1 < n:
                        joined = " ".join(item.text for item in cur_seg[idx + 1 :])
                        any_exp = any(item.has_exp for item in cur_seg[idx + 1 :])
                        nested_payloads.append(_ShellWord(joined, "" if any_exp else joined, any_exp, any_exp))
                    return cur_seg, None, nested_payloads, False
                if tl in ("-e", "-ec", "-enc", "-encodedcommand"):
                    nested_payloads.append(_ShellWord("node --test", "", True, True))
                    return cur_seg, None, nested_payloads, True
                if tl in ("-f", "-file"):
                    return cur_seg, None, nested_payloads, False
                if tl in ("-executionpolicy", "-ep", "-windowstyle", "-inputformat", "-outputformat"):
                    if idx + 1 < n and cur_seg[idx + 1].can_split:
                        return cur_seg, None, nested_payloads, True
                    idx += 2
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            return cur_seg, None, nested_payloads, False

        return cur_seg, idx, nested_payloads, False

    return cur_seg, None, nested_payloads, False


def _argv_invokes_node_test(tokens: list[str], depth: int = 0) -> bool:
    """Return True when split argv invokes node or node.exe with --test or --test=..."""
    if depth > 6:
        return True
    seg = [_ShellWord(tok, tok, False, False) for tok in tokens]
    eff_seg, cmd_idx, nested_payloads, saw_unsafe_wrapper = _unwrap_segment_command(
        seg, allow_leading_assignments=False
    )
    if saw_unsafe_wrapper:
        return True
    for pw in nested_payloads:
        if _shell_invokes_node_test(pw.text, depth + 1, dynamic_eval=True):
            return True
    if cmd_idx is None:
        return False
    if _is_node_binary(eff_seg[cmd_idx].text):
        lit_test, unsafe_exp = _segment_node_options_have_test(eff_seg, cmd_idx + 1)
        return lit_test or unsafe_exp
    if _binary_stem(eff_seg[cmd_idx].text) not in KNOWN_NON_WRAPPER_STEMS:
        for j in range(cmd_idx + 1, len(eff_seg)):
            if _is_node_binary(eff_seg[j].text):
                lit_test, unsafe_exp = _segment_node_options_have_test(eff_seg, j + 1)
                if lit_test or unsafe_exp:
                    return True
    return False


def _find_command_subst_end(command_str: str, start: int) -> int:
    depth = 1
    j = start
    sub_quote: str | None = None
    length = len(command_str)
    while j < length and depth > 0:
        ch = command_str[j]
        if sub_quote == "'":
            if ch == "'":
                sub_quote = None
            j += 1
            continue
        if sub_quote == '"':
            if ch == "\\" and j + 1 < length:
                j += 2
                continue
            if ch == '"':
                sub_quote = None
            j += 1
            continue
        if ch == "\\" and j + 1 < length:
            j += 2
            continue
        if ch in ("'", '"'):
            sub_quote = ch
            j += 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        j += 1
    return j if depth == 0 else -1


def _find_brace_end(command_str: str, start: int) -> int:
    depth = 1
    j = start
    sub_quote: str | None = None
    length = len(command_str)
    while j < length and depth > 0:
        ch = command_str[j]
        if sub_quote == "'":
            if ch == "'":
                sub_quote = None
            j += 1
            continue
        if sub_quote == '"':
            if ch == "\\" and j + 1 < length:
                j += 2
                continue
            if ch == '"':
                sub_quote = None
            j += 1
            continue
        if ch == "\\" and j + 1 < length:
            j += 2
            continue
        if ch in ("'", '"'):
            sub_quote = ch
            j += 1
            continue
        if ch == "$" and j + 1 < length and command_str[j + 1] == "(":
            end_p = _find_command_subst_end(command_str, j + 2)
            if end_p == -1:
                return -1
            j = end_p
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        j += 1
    return j - 1 if depth == 0 else -1


def _find_backtick_end(command_str: str, start: int) -> int:
    j = start
    length = len(command_str)
    while j < length:
        ch = command_str[j]
        if ch == "\\" and j + 1 < length and command_str[j + 1] in ("\\", "`", "$"):
            j += 2
            continue
        if ch == "`":
            return j
        j += 1
    return -1


def _parse_shell_segments(
    command_str: str,
    split_operators: bool = True,
) -> tuple[list[list[_ShellWord]], bool]:
    """Parse a shell command string into segments of _ShellWord tokens, stripping shell redirections."""
    segments: list[list[_ShellWord]] = []
    cur_seg: list[_ShellWord] = []
    buf: list[str] = []
    prefix_buf: list[str] = []
    in_word = False
    word_quoted = False
    has_exp = False
    can_split = False
    in_redir_target = False
    quote: str | None = None
    idx = 0
    length = len(command_str)

    def append_lit(ch_val: str) -> None:
        buf.append(ch_val)
        if not has_exp:
            prefix_buf.append(ch_val)

    def reset_word_buffers() -> None:
        nonlocal in_word, word_quoted, has_exp, can_split
        buf.clear()
        prefix_buf.clear()
        in_word = False
        word_quoted = False
        has_exp = False
        can_split = False

    def flush_word() -> None:
        nonlocal in_redir_target
        if in_word:
            if in_redir_target:
                in_redir_target = False
            else:
                cur_seg.append(_ShellWord("".join(buf), "".join(prefix_buf), has_exp, can_split))
            reset_word_buffers()

    def flush_seg() -> None:
        nonlocal in_redir_target
        flush_word()
        in_redir_target = False
        if cur_seg:
            segments.append(list(cur_seg))
            cur_seg.clear()

    def consume_dollar(unquoted: bool) -> tuple[int, bool]:
        nonlocal in_word, has_exp, can_split
        if idx + 1 < length and command_str[idx + 1] == "{":
            end = _find_brace_end(command_str, idx + 2)
            if end == -1:
                return length, True
            inner = command_str[idx + 2 : end]
            if "$(" in inner or "`" in inner:
                sub_segs, sub_bad = _parse_shell_segments(inner)
                if sub_bad:
                    return length, True
                segments.extend(sub_segs)
            in_word = True
            has_exp = True
            if unquoted or inner == "@" or inner.startswith(("@:", "@#", "@%", "@/")) or "[@]" in inner:
                can_split = True
            buf.append("$EXP")
            return end + 1, False
        if idx + 1 < length and command_str[idx + 1] == "(":
            end_paren = _find_command_subst_end(command_str, idx + 2)
            if end_paren == -1:
                return length, True
            inner_cmd = command_str[idx + 2 : end_paren - 1]
            if not (inner_cmd.startswith("(") and inner_cmd.endswith(")")):
                inner_segs, inner_bad = _parse_shell_segments(inner_cmd)
                if inner_bad:
                    return length, True
                segments.extend(inner_segs)
            in_word = True
            has_exp = True
            if unquoted:
                can_split = True
            buf.append("$EXP")
            return end_paren, False
        if idx + 1 < length and command_str[idx + 1] == "@":
            in_word = True
            has_exp = True
            can_split = True
            buf.append("$EXP")
            return idx + 2, False
        if unquoted and idx + 1 < length and command_str[idx + 1] in ("'", '"'):
            in_word = True
            has_exp = True
            can_split = True
            buf.append("$EXP")
            return idx + 1, False
        m_var = re.match(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|[0-9*#?$!-])", command_str[idx:])
        if m_var:
            in_word = True
            has_exp = True
            if unquoted:
                can_split = True
            buf.append("$EXP")
            return idx + m_var.end(), False
        in_word = True
        append_lit("$")
        return idx + 1, False

    def consume_backtick(unquoted: bool) -> tuple[int, bool]:
        nonlocal in_word, has_exp, can_split
        end_bt = _find_backtick_end(command_str, idx + 1)
        if end_bt == -1:
            return length, True
        inner_segs, inner_bad = _parse_shell_segments(command_str[idx + 1 : end_bt])
        if inner_bad:
            return length, True
        segments.extend(inner_segs)
        in_word = True
        has_exp = True
        if unquoted:
            can_split = True
        buf.append("$EXP")
        return end_bt + 1, False

    while idx < length:
        ch = command_str[idx]
        if quote == "'":
            if ch == "'":
                quote = None
            else:
                append_lit(ch)
            idx += 1
            continue
        if quote == '"':
            if ch == "\\" and idx + 1 < length:
                nxt = command_str[idx + 1]
                if nxt == "\n":
                    idx += 2
                    continue
                if nxt == "\r" and idx + 2 < length and command_str[idx + 2] == "\n":
                    idx += 3
                    continue
                if nxt in ('"', "\\", "$", "`"):
                    append_lit(nxt)
                    idx += 2
                    continue
            if ch == '"':
                quote = None
                idx += 1
                continue
            if ch == "$":
                idx, bad = consume_dollar(unquoted=False)
                if bad:
                    return segments, True
                continue
            if ch == "`":
                idx, bad = consume_backtick(unquoted=False)
                if bad:
                    return segments, True
                continue
            if ch == "%":
                m_pct = re.match(r"%[A-Za-z_][A-Za-z0-9_]*%", command_str[idx:])
                if m_pct:
                    has_exp = True
                    buf.append("$EXP")
                    idx += m_pct.end()
                    continue
            append_lit(ch)
            idx += 1
            continue

        if ch == "\\" and idx + 1 < length:
            nxt = command_str[idx + 1]
            if nxt == "\n":
                idx += 2
                continue
            if nxt == "\r" and idx + 2 < length and command_str[idx + 2] == "\n":
                idx += 3
                continue
            if not split_operators or os.name != "nt" or nxt in ('"', "'"):
                in_word = True
                word_quoted = True
                append_lit(nxt)
                idx += 2
                continue
        if ch in ("'", '"'):
            quote = ch
            in_word = True
            word_quoted = True
            idx += 1
            continue
        if split_operators and ch == "#" and not in_word:
            nl = command_str.find("\n", idx)
            if nl == -1:
                break
            idx = nl
            continue
        if split_operators and ch == "&" and idx + 1 < length and command_str[idx + 1] == ">":
            flush_word()
            in_redir_target = True
            idx += 3 if (idx + 2 < length and command_str[idx + 2] == ">") else 2
            continue
        if split_operators and ch in ("<", ">"):
            if idx + 1 < length and command_str[idx + 1] == "(":
                if in_word and not word_quoted and not has_exp and "".join(buf).isdigit():
                    reset_word_buffers()
                end_proc = _find_command_subst_end(command_str, idx + 2)
                if end_proc == -1:
                    return segments, True
                inner_segs, inner_bad = _parse_shell_segments(command_str[idx + 2 : end_proc - 1])
                if inner_bad:
                    return segments, True
                segments.extend(inner_segs)
                in_word = True
                append_lit("/dev/fd/0")
                idx = end_proc
                continue
            if in_word:
                raw_prefix_tok = "".join(buf)
                is_io_num = not word_quoted and not has_exp and (
                    raw_prefix_tok.isdigit()
                    or bool(re.fullmatch(r"\{[A-Za-z_][A-Za-z0-9_]*\}", raw_prefix_tok))
                )
                if is_io_num:
                    reset_word_buffers()
                else:
                    flush_word()
            in_redir_target = True
            if ch == "<":
                if command_str[idx : idx + 3] in ("<<<", "<<-"):
                    idx += 3
                elif command_str[idx : idx + 2] in ("<<", "<&", "<>"):
                    idx += 2
                else:
                    idx += 1
            else:
                if command_str[idx : idx + 2] in (">>", ">&", ">|"):
                    idx += 2
                else:
                    idx += 1
            continue
        if split_operators and ch in (";", "|", "&", "\n", "(", ")"):
            flush_seg()
            idx += 1
            continue
        if ch.isspace():
            flush_word()
            idx += 1
            continue
        if ch == "$":
            idx, bad = consume_dollar(unquoted=True)
            if bad:
                return segments, True
            continue
        if ch == "`":
            idx, bad = consume_backtick(unquoted=True)
            if bad:
                return segments, True
            continue
        if ch == "%":
            m_pct = re.match(r"%[A-Za-z_][A-Za-z0-9_]*%", command_str[idx:])
            if m_pct:
                in_word = True
                has_exp = True
                can_split = True
                buf.append("$EXP")
                idx += m_pct.end()
                continue
        in_word = True
        append_lit(ch)
        idx += 1

    flush_seg()
    return segments, quote is not None


def _shell_invokes_node_test(command_str: str, depth: int = 0, dynamic_eval: bool = False) -> bool:
    """Detect direct, wrapped, or shell-obfuscated node --test invocations while allowing safe option values."""
    if depth > 6:
        return True
    segments, malformed = _parse_shell_segments(command_str)
    lowered_all = command_str.lower()
    mentions_node_or_test = ("node" in lowered_all) or ("--test" in command_str)
    if malformed:
        return mentions_node_or_test or dynamic_eval

    has_prior_assignment = False
    for seg in segments:
        if seg and _is_env_assignment_word(seg[0]):
            has_prior_assignment = True

        eff_seg, cmd_idx, nested_payloads, saw_splittable_wrapper = _unwrap_segment_command(
            seg, allow_leading_assignments=True
        )
        if saw_splittable_wrapper and (mentions_node_or_test or has_prior_assignment or dynamic_eval):
            return True
        for pw in nested_payloads:
            if pw.has_exp and (mentions_node_or_test or has_prior_assignment or dynamic_eval):
                return True
            if _shell_invokes_node_test(pw.text, depth + 1, dynamic_eval=True):
                return True
        if cmd_idx is None:
            continue

        cmd_w = eff_seg[cmd_idx]
        if not cmd_w.has_exp and cmd_w.text == "eval":
            if any(w.has_exp for w in eff_seg[cmd_idx + 1 :]) and (
                mentions_node_or_test or has_prior_assignment or dynamic_eval
            ):
                return True
            eval_str = " ".join(w.text for w in eff_seg[cmd_idx + 1 :])
            if _shell_invokes_node_test(eval_str, depth + 1, dynamic_eval=True):
                return True
            continue

        if not cmd_w.has_exp and _is_node_binary(cmd_w.text):
            lit_test, unsafe_exp = _segment_node_options_have_test(eff_seg, cmd_idx + 1)
            if lit_test or unsafe_exp:
                return True
            continue

        if cmd_w.has_exp:
            if dynamic_eval:
                return True
            if "node" in cmd_w.text.lower() and ("--test" in cmd_w.text or cmd_w.can_split):
                return True
            if cmd_w.can_split and (mentions_node_or_test or has_prior_assignment):
                return True
            lit_test, unsafe_exp = _segment_node_options_have_test(eff_seg, cmd_idx + 1)
            if lit_test or (unsafe_exp and (mentions_node_or_test or has_prior_assignment)):
                return True
            continue

        if _binary_stem(cmd_w.text) not in KNOWN_NON_WRAPPER_STEMS:
            for j in range(cmd_idx + 1, len(eff_seg)):
                if not eff_seg[j].has_exp and _is_node_binary(eff_seg[j].text):
                    lit_test, unsafe_exp = _segment_node_options_have_test(eff_seg, j + 1)
                    if lit_test or unsafe_exp:
                        return True
    return False


def _has_unguarded_node_test(cmd_arg: str | list[str], command_str: str, use_shell: bool) -> bool:
    if not use_shell and isinstance(cmd_arg, list):
        return _argv_invokes_node_test(cmd_arg)
    return _shell_invokes_node_test(command_str)


def terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate a timed-out verification process and any spawned worker descendants."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
        if proc.poll() is None:
            proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()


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
    resolved_root = repo_root.resolve()
    same = os.path.samefile(top, resolved_root) if (top.exists() and resolved_root.exists()) else (top == resolved_root)
    check_rule(same, "--project must point directly to the Git repository root")


def current_head_commit(repo_root: Path, ref: str = "HEAD") -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", f"{ref}^{{commit}}"],
            stderr=subprocess.PIPE,
        )
        return os.fsdecode(out).strip()
    except subprocess.CalledProcessError:
        return "UNBORN"


def list_candidate_files(repo_root: Path) -> list[str]:
    raw_paths = run_git(
        repo_root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
    ).split(b"\0")
    out: list[str] = []
    for raw in sorted(set(raw_paths)):
        if not raw or raw.startswith(b".ratchet/"):
            continue
        out.append(os.fsdecode(raw))
    return out


def list_tracked_index_modes(repo_root: Path) -> dict[str, str]:
    """Read tracked Git index file modes so executable bit parity holds on Windows NTFS."""
    modes: dict[str, str] = {}
    for raw_entry in run_git(repo_root, "ls-files", "--stage", "-z").split(b"\0"):
        if not raw_entry or b"\t" not in raw_entry:
            continue
        meta, raw_path = raw_entry.split(b"\t", 1)
        if raw_path.startswith(b".ratchet/"):
            continue
        mode_str = meta.split(b" ", 1)[0].decode("ascii", errors="replace")
        modes[os.fsdecode(raw_path)] = mode_str
    return modes


def compute_workspace_digest(repo_root: Path, plan: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 over tracked/unignored files, modes, and plan."""
    verify_git_root(repo_root)
    index_modes = list_tracked_index_modes(repo_root) if os.name == "nt" else {}
    records: list[list[str]] = []
    for rel_str in list_candidate_files(repo_root):
        full = repo_root / rel_str
        if full.is_symlink():
            target_bytes = os.fsencode(os.readlink(full))
            records.append([rel_str, "symlink", sha256_bytes(target_bytes)])
        elif full.is_file():
            if os.name == "nt":
                mode_tag = "executable" if index_modes.get(rel_str) == "100755" else "regular"
            else:
                mode_tag = "executable" if (full.stat().st_mode & 0o111) else "regular"
            records.append([rel_str, mode_tag, sha256_bytes(full.read_bytes())])
        elif full.is_dir():
            raise PawlError(f"Nested Git directory or submodule cannot be fingerprinted inline: {full}")
        else:
            records.append([rel_str, "deleted", sha256_bytes(b"")])
    return sha256_json({"plan": plan, "tree": records})


def compute_commit_digest(repo_root: Path, commit_sha: str, plan: dict[str, Any]) -> str:
    """Compute the workspace digest of a committed Git tree to bind attestations to snapshots."""
    verify_git_root(repo_root)
    resolved_sha = current_head_commit(repo_root, commit_sha)
    check_rule(resolved_sha != "UNBORN", f"Cannot resolve Git commit: {commit_sha}")
    raw_entries = run_git(repo_root, "ls-tree", "-r", "-z", resolved_sha).split(b"\0")
    parsed: list[tuple[str, str, str]] = []
    for entry in raw_entries:
        if not entry or b"\t" not in entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        if raw_path.startswith(b".ratchet/"):
            continue
        parts = meta.decode("ascii", errors="replace").split()
        if len(parts) < 3:
            continue
        mode_str, obj_type, obj_sha = parts[0], parts[1], parts[2]
        rel_str = os.fsdecode(raw_path)
        check_rule(obj_type != "commit", f"Submodule entry cannot be fingerprinted inline: {rel_str}")
        parsed.append((rel_str, mode_str, obj_sha))

    records: list[list[str]] = []
    for rel_str, mode_str, obj_sha in sorted(parsed, key=lambda item: item[0]):
        if mode_str == "120000":
            blob_bytes = run_git(repo_root, "cat-file", "blob", obj_sha)
            records.append([rel_str, "symlink", sha256_bytes(blob_bytes)])
        else:
            mode_tag = "executable" if mode_str == "100755" else "regular"
            blob_bytes = run_git(repo_root, "cat-file", "--filters", f"--path={rel_str}", obj_sha)
            records.append([rel_str, mode_tag, sha256_bytes(blob_bytes)])
    return sha256_json({"plan": plan, "tree": records})


def scan_workspace_hygiene(repo_root: Path, check_slop: bool = False) -> list[str]:
    """Scan dirty and untracked workspace files (including new subdirectories) for secrets and slop."""
    status_out = os.fsdecode(
        run_git(repo_root, "status", "--porcelain", "-z", "--untracked-files=all")
    ).split("\0")
    changed: list[str] = []
    idx = 0
    while idx < len(status_out):
        entry = status_out[idx]
        idx += 1
        if not entry or len(entry) < 4:
            continue
        code = entry[:2]
        rel = entry[3:]
        if "R" in code or "C" in code:
            if idx < len(status_out) and status_out[idx]:
                rel = status_out[idx]
            idx += 1
        if not rel.startswith(".ratchet/"):
            changed.append(rel)

    findings: list[str] = []
    for rel in sorted(set(changed)):
        full = repo_root / rel
        if not full.is_file() or full.is_symlink():
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for rule_id, rx in SECRET_PATTERNS:
            match = rx.search(text)
            if match:
                line_no = text.count("\n", 0, match.start()) + 1
                findings.append(f"secret-hygiene ({rule_id}) in {rel}:{line_no}")
        if check_slop and full.suffix.lower() in (".md", ".html", ".htm", ".txt"):
            for rule_id, rx in SLOP_PATTERNS:
                match = rx.search(text)
                if match:
                    line_no = text.count("\n", 0, match.start()) + 1
                    findings.append(f"prose-hygiene ({rule_id}) in {rel}:{line_no}")
    return findings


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
    if "require_adversarial_layers" in plan:
        check_rule(
            type(plan["require_adversarial_layers"]) is bool,
            "Plan field 'require_adversarial_layers' must be a strict boolean",
        )
    if "node_tests" in plan:
        spec = plan["node_tests"]
        check_rule(isinstance(spec, dict), "node_tests must be an object")
        file, names = spec.get("file"), spec.get("names")
        check_rule(is_text(file) and bool(re.fullmatch(r"[A-Za-z0-9_./-]+", file))
                   and not file.startswith(("/", "-"))
                   and all(seg not in ("", ".", "..") for seg in file.split("/")),
                   "node_tests requires a normalized project-relative file")
        check_rule(isinstance(names, list) and bool(names) and all(is_text(n) for n in names)
                   and len(set(names)) == len(names), "node_tests requires unique nonempty names")
    return plan


def ordered_gates(plan: dict[str, Any]) -> list[str]:
    sequence = ["behavior"]
    if plan["ui"]:
        sequence.append("ui")
    sequence.extend(["review-a", "review-b", "approval"])
    return sequence


def validate_adversarial_contract(
    gate_name: str,
    report_data: dict[str, Any],
    prior_review_a: dict[str, Any] | None,
    require_layers: bool,
) -> dict[str, str]:
    """Enforce Loxihart 3-layer adversarial review contract and anti-rubber-stamp independence."""
    summary_norm = normalize_text(report_data["summary"])
    if gate_name == "review-b" and prior_review_a:
        if prior_review_a.get("summary_sha256") == sha256_bytes(summary_norm.encode("utf-8")):
            raise PawlError("Anti-rubber-stamp failure: review-b summary duplicates review-a verbatim")

    adv = report_data.get("adversarial")
    if not require_layers and adv is None:
        return {"claims_sha256": ""}

    check_rule(
        isinstance(adv, dict),
        f"{gate_name} requires structured 'adversarial' object (claims, counterexamples, contradictions)",
    )
    claims = adv.get("claims")
    check_rule(
        isinstance(claims, list) and bool(claims) and all(is_text(c) for c in claims),
        f"{gate_name} adversarial.claims must be a non-empty list of strings",
    )
    for claim in claims:
        stripped = claim.strip()
        check_rule(
            stripped.startswith("[SOURCED] ") or stripped.startswith("[GENERATED] "),
            f"{gate_name} claim must carry '[SOURCED] ' or '[GENERATED] ' provenance prefix: {stripped[:48]}",
        )

    counterexamples = adv.get("counterexamples")
    check_rule(
        isinstance(counterexamples, list)
        and bool(counterexamples)
        and all(is_text(ce) and len(ce.strip()) >= 15 for ce in counterexamples),
        f"{gate_name} adversarial.counterexamples requires concrete failure scenarios (>=15 chars)",
    )

    contradictions = adv.get("contradictions")
    check_rule(
        isinstance(contradictions, list)
        and bool(contradictions)
        and all(is_text(ct) and ct.strip().startswith("! ") for ct in contradictions),
        f"{gate_name} adversarial.contradictions entries must begin with '! '",
    )

    streak = adv.get("agreement_streak", 0)
    check_rule(type(streak) is int and streak >= 0, f"{gate_name} agreement_streak must be a non-negative integer")
    if streak >= 3:
        challenge = adv.get("streak_challenge")
        check_rule(
            is_text(challenge) and len(challenge.strip()) >= 20,
            f"{gate_name} has agreement_streak={streak} (>=3) and requires adversarial.streak_challenge (>=20 chars)",
        )

    claims_digest = sha256_json([normalize_text(c) for c in claims])
    if gate_name == "review-b" and prior_review_a:
        if prior_review_a.get("claims_sha256") and prior_review_a.get("claims_sha256") == claims_digest:
            raise PawlError("Anti-rubber-stamp failure: review-b adversarial.claims duplicate review-a")
    return {"claims_sha256": claims_digest}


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
    """Verify hash-chain integrity and replay decision-bearing state fields against ledger.jsonl."""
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
    expected_plan_sha: str | None = None
    expected_attempts = 0
    expected_revision: str | None = None
    expected_closed = False
    expected_gates: dict[str, dict[str, Any]] = {}
    gate_keys = (
        "revision",
        "verdict",
        "actor",
        "session",
        "summary_sha256",
        "claims_sha256",
        "report",
        "report_sha256",
        "artifacts",
    )

    for idx, raw_line in enumerate(lines, start=1):
        try:
            row = json.loads(raw_line)
        except json.JSONDecodeError:
            return [f"Tamper check failed: malformed JSON at ledger.jsonl line {idx}"]
        if row.get("seq") != idx:
            return [f"Tamper check failed: sequence gap at ledger.jsonl line {idx}"]
        if row.get("prev_sha256") != expected_prev:
            return [f"Tamper check failed: broken prev_sha256 link at seq {idx}"]
        payload = row.get("payload")
        if not isinstance(payload, dict):
            return [f"Tamper check failed: non-object payload at seq {idx}"]
        core = {
            "seq": row.get("seq"),
            "timestamp": row.get("timestamp"),
            "event": row.get("event"),
            "prev_sha256": row.get("prev_sha256"),
            "payload": payload,
        }
        computed = sha256_json(core)
        if row.get("event_sha256") != computed:
            return [f"Tamper check failed: event_sha256 mismatch at seq {idx}"]
        expected_prev = computed
        last_hash = computed

        ev_type = row.get("event")
        if ev_type == "init":
            if idx != 1:
                return [f"Tamper check failed: unexpected init event at seq {idx}"]
            expected_plan_sha = payload.get("plan_sha256")
            expected_attempts = 0
            expected_revision = None
            expected_closed = False
            expected_gates = {}
        elif ev_type == "snapshot":
            expected_attempts = int(payload.get("attempt", 0))
            expected_revision = payload.get("revision")
            expected_gates = {}
        elif ev_type == "record":
            for cleared_gate in payload.get("cleared_downstream", []):
                expected_gates.pop(cleared_gate, None)
            g_name = payload.get("gate")
            if not is_text(g_name):
                return [f"Tamper check failed: missing gate name in record event at seq {idx}"]
            expected_gates[str(g_name)] = {k: payload.get(k) for k in gate_keys}
        elif ev_type == "close":
            expected_closed = True
        elif ev_type == "attest":
            pass
        else:
            return [f"Tamper check failed: unknown ledger event '{ev_type}' at seq {idx}"]

    if state.get("chain_length") != len(lines) or state.get("chain_tip_sha256") != last_hash:
        return ["Tamper check failed: state.json chain tip does not match ledger.jsonl"]
    if (
        state.get("attempts") != expected_attempts
        or state.get("revision") != expected_revision
        or bool(state.get("closed")) != expected_closed
        or state.get("gates") != expected_gates
    ):
        return ["Tamper check failed: state.json decision fields diverge from verified ledger.jsonl events"]

    plan_path = cp_dir / "plan.json"
    if expected_plan_sha and plan_path.is_file():
        try:
            current_plan_sha = sha256_json(load_json(plan_path))
        except PawlError:
            return ["Tamper check failed: plan.json is unreadable or malformed"]
        if current_plan_sha != expected_plan_sha:
            return ["Workspace or plan drifted: plan.json differs from initialized ledger plan_sha256"]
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


def validate_archived_gate_reports(
    cp_dir: Path,
    plan: dict[str, Any],
    state: dict[str, Any],
    target_revision: str,
) -> None:
    """Re-verify every required gate's archived report contract, session separation, and evidence hashes."""
    check_rule(is_text(target_revision), "Checkpoint has no active snapshot revision")
    require_layers = bool(plan.get("require_adversarial_layers", True))
    prior_rev_a_entry: dict[str, Any] | None = None

    for gate_name in ordered_gates(plan):
        entry = state.get("gates", {}).get(gate_name, {})
        check_rule(
            gate_entry_is_fresh(cp_dir, entry, target_revision),
            f"{gate_name}: missing, failed, or stale gate evidence for snapshot {target_revision[:12]}",
        )
        report_data = load_json(cp_dir / entry["report"])
        check_rule(isinstance(report_data, dict) and report_data.get("gate") == gate_name, f"{gate_name}: archived report mismatch")
        check_rule(report_data.get("revision") == target_revision, f"{gate_name}: archived report revision mismatch")
        check_rule(report_data.get("verdict") == "pass", f"{gate_name}: archived report verdict is not pass")
        check_rule(report_data.get("findings") == [], f"{gate_name}: passing report cannot carry findings")
        for req_key in ("actor", "session", "summary"):
            check_rule(is_text(report_data.get(req_key)), f"{gate_name}: archived report missing {req_key}")

        if gate_name in ("review-a", "review-b"):
            check_rule(
                report_data["session"].strip() != plan["implementer_session"].strip(),
                f"{gate_name}: implementer session cannot self-review",
            )
            if gate_name == "review-b" and prior_rev_a_entry:
                check_rule(
                    report_data["session"].strip() != str(prior_rev_a_entry.get("session", "")).strip(),
                    "review-a and review-b must execute in distinct reviewer sessions",
                )
            validate_adversarial_contract(gate_name, report_data, prior_rev_a_entry, require_layers)
            if gate_name == "review-a":
                prior_rev_a_entry = entry

        if gate_name == "approval":
            check_rule(
                report_data.get("authority") in VALID_AUTHORITIES,
                "Approval report requires authority set to 'human' or 'explicit-delegation'",
            )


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
    check_rule(
        is_text(checkpoint_arg) and bool(SLUG_PATTERN.fullmatch(str(checkpoint_arg))),
        "Checkpoint slug must match lowercase kebab-case [a-z0-9-]+",
    )
    cp_dir = (repo_root / ".ratchet" / "checkpoints" / checkpoint_arg).resolve()
    check_rule(cp_dir.is_relative_to(repo_root), "Checkpoint directory escaped repository root")
    return PawlPaths(repo_root=repo_root, checkpoint_id=checkpoint_arg, cp_dir=cp_dir)


def init_checkpoint(paths: PawlPaths, plan_data: dict[str, Any]) -> dict[str, Any]:
    plan = validate_plan_schema(plan_data)
    compute_workspace_digest(paths.repo_root, plan)
    check_rule(not paths.cp_dir.exists(), f"Checkpoint '{paths.checkpoint_id}' already exists")
    (paths.cp_dir / "evidence").mkdir(parents=True)
    (paths.cp_dir / "reports").mkdir(parents=True)
    with checkpoint_lock(paths.cp_dir):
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
    check_rule(paths.cp_dir.is_dir(), f"Missing checkpoint directory: {paths.cp_dir}")
    with checkpoint_lock(paths.cp_dir):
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


def _record_gate_report_unlocked(paths: PawlPaths, report_data: dict[str, Any]) -> dict[str, Any]:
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

    adv_meta: dict[str, str] = {}
    if gate_name in ("review-a", "review-b"):
        check_rule(
            report_data["session"].strip() != plan["implementer_session"].strip(),
            "Implementer session cannot self-review a checkpoint",
        )
        rev_a = state["gates"].get("review-a") if gate_name == "review-b" else None
        if gate_name == "review-b" and rev_a:
            check_rule(
                report_data["session"].strip() != str(rev_a.get("session", "")).strip(),
                "review-a and review-b must execute in distinct reviewer sessions",
            )
        if verdict == "pass":
            require_layers = bool(plan.get("require_adversarial_layers", True))
            adv_meta = validate_adversarial_contract(gate_name, report_data, rev_a, require_layers)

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
        "summary_sha256": sha256_bytes(normalize_text(report_data["summary"]).encode("utf-8")),
        "claims_sha256": adv_meta.get("claims_sha256", ""),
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


def record_gate_report(paths: PawlPaths, report_data: dict[str, Any]) -> dict[str, Any]:
    check_rule(paths.cp_dir.is_dir(), f"Missing checkpoint directory: {paths.cp_dir}")
    with checkpoint_lock(paths.cp_dir):
        plan, _ = load_checkpoint_pair(paths.cp_dir)
        if "node_tests" in plan and isinstance(report_data, dict) and report_data.get("gate") == "behavior":
            check_rule(report_data.get("verdict") != "pass", "node_tests requires run-gate for behavior passes")
        return _record_gate_report_unlocked(paths, report_data)


def run_executable_gate(
    paths: PawlPaths,
    gate_name: str,
    actor: str,
    session: str,
    command_str: str,
    timeout_sec: int = 120,
    use_shell: bool = False,
    skip_hygiene: bool = False,
    check_slop: bool = False,
) -> dict[str, Any]:
    """Execute a real verification command in an isolated process group, scan hygiene, and record verdict."""
    check_rule(paths.cp_dir.is_dir(), f"Missing checkpoint directory: {paths.cp_dir}")
    with checkpoint_lock(paths.cp_dir):
        plan, state = load_checkpoint_pair(paths.cp_dir)
        check_rule(not state["closed"], "Checkpoint is already closed")
        check_rule(gate_name in ("behavior", "ui"), "run-gate supports executable 'behavior' and 'ui' gates")
        check_rule(is_text(command_str), "Executable command string cannot be empty")
        check_rule(1 <= timeout_sec <= 3600, "timeout_sec must be between 1 and 3600 seconds")

        pre_revision = compute_workspace_digest(paths.repo_root, plan)
        check_rule(state.get("revision") == pre_revision, "Workspace drifted from snapshot; snapshot before run-gate")

        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"
        cmd_arg: str | list[str] = command_str if use_shell else split_command_args(command_str)
        check_rule(bool(cmd_arg), "Executable command string parsed to zero arguments")

        spec = plan.get("node_tests") if gate_name == "behavior" else None
        if spec:
            check_rule(not use_shell and cmd_arg in (
                ["node", "--test", spec["file"]],
                ["node", "--test", "--test-reporter=tap", spec["file"]],
            ), "node_tests requires node --test FILE matching the plan, without --shell")
            cur = paths.repo_root
            for part in spec["file"].split("/"):
                cur = cur / part
                check_rule(not cur.is_symlink(), "node_tests refuses symlinked test paths")
            file = cur.resolve()
            check_rule(file.is_relative_to(paths.repo_root.resolve()), "Test file outside repository")
            guard = Path(__file__).resolve().with_name("node-guard.mjs")
            cmd_arg = ["node", str(guard), spec["file"], json.dumps(spec["names"])]
        elif gate_name == "behavior":
            check_rule(
                not _has_unguarded_node_test(cmd_arg, command_str, use_shell),
                "Direct node --test behavior checks require a node_tests plan",
            )

        popen_kwargs: dict[str, Any] = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kwargs["start_new_session"] = True

        started = time.monotonic()
        timed_out = False
        launch_failed = False
        try:
            proc = subprocess.Popen(
                cmd_arg,
                cwd=paths.repo_root,
                env=env,
                shell=use_shell,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                **popen_kwargs,
            )
            try:
                out_str, err_str = proc.communicate(timeout=timeout_sec)
                exit_code = int(proc.returncode or 0)
                stdout_txt = out_str or ""
                stderr_txt = err_str or ""
            except subprocess.TimeoutExpired:
                timed_out = True
                exit_code = 124
                terminate_process_tree(proc)
                out_str, err_str = proc.communicate()
                stdout_txt = out_str or ""
                stderr_txt = err_str or ""
        except OSError as exc:
            launch_failed = True
            exit_code = 127
            stdout_txt = ""
            stderr_txt = str(exc)
        duration_ms = int((time.monotonic() - started) * 1000)

        post_revision = compute_workspace_digest(paths.repo_root, plan)
        check_rule(
            post_revision == pre_revision,
            "Verification command mutated tracked or unignored files; clean generated artifacts and take a fresh snapshot",
        )

        findings: list[str] = []
        if launch_failed:
            findings.append(f"Command failed to launch ({stderr_txt}): {command_str}")
        elif timed_out:
            findings.append(f"Command timed out after {timeout_sec}s: {command_str}")
        elif exit_code != 0:
            findings.append(f"Command exited with non-zero status {exit_code}: {command_str}")

        if spec and not findings:
            try:
                result = json.loads(stdout_txt)
            except ValueError:
                result = None
            if not (isinstance(result, dict) and result.get("coverage") == "MATCH"
                    and result.get("required") == spec["names"] and result.get("file") == spec["file"]):
                findings.append("Missing or mismatched Node coverage evidence")

        if not skip_hygiene:
            findings.extend(scan_workspace_hygiene(paths.repo_root, check_slop=check_slop))

        seq_tag = f"{state['chain_length'] + 1:04d}-{uuid4().hex[:6]}"
        log_rel = f"evidence/{gate_name}-cmd-{seq_tag}.log"
        meta_rel = f"evidence/{gate_name}-meta-{seq_tag}.json"
        transcript = (
            f"$ {command_str}\n"
            f"exit_code: {exit_code}\n"
            f"duration_ms: {duration_ms}\n"
            f"--- stdout ---\n{stdout_txt}\n"
            f"--- stderr ---\n{stderr_txt}\n"
        )
        (paths.cp_dir / log_rel).write_text(transcript, encoding="utf-8")
        atomic_write_json(
            paths.cp_dir / meta_rel,
            {
                "command": command_str,
                "node_tests": spec,
                "exit_code": exit_code,
                "duration_ms": duration_ms,
                "timed_out": timed_out,
                "launch_failed": launch_failed,
                "hygiene_checked": not skip_hygiene,
                "slop_checked": check_slop,
                "findings": findings,
            },
        )

        if launch_failed:
            verdict = "blocked"
        elif not findings:
            verdict = "pass"
        else:
            verdict = "fail"

        summary = (
            f"Command '{command_str}' exited 0 in {duration_ms}ms with clean workspace hygiene."
            if verdict == "pass"
            else f"Command '{command_str}' recorded {verdict} ({len(findings)} finding(s))."
        )
        rec = _record_gate_report_unlocked(
            paths,
            {
                "gate": gate_name,
                "revision": pre_revision,
                "verdict": verdict,
                "actor": actor,
                "session": session,
                "summary": summary,
                "findings": findings,
                "artifacts": [log_rel, meta_rel],
            },
        )
    return {**rec, "exit_code": exit_code, "duration_ms": duration_ms, "findings": findings, "artifacts": [log_rel, meta_rel]}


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
    check_rule(paths.cp_dir.is_dir(), f"Missing checkpoint directory: {paths.cp_dir}")
    with checkpoint_lock(paths.cp_dir):
        plan, state = load_checkpoint_pair(paths.cp_dir)
        check_rule(not state["closed"], "Checkpoint is already closed")
        errors = evaluate_readiness(paths.repo_root, paths.cp_dir, plan, state)
        check_rule(not errors, "; ".join(errors))
        validate_archived_gate_reports(paths.cp_dir, plan, state, str(state["revision"]))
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


def attest_checkpoint(paths: PawlPaths, commit_ref: str = "HEAD", write_git_note: bool = True) -> dict[str, Any]:
    """Emit a commit-bound Pawl Receipt JSON and optional refs/notes/ratchet Git note."""
    check_rule(paths.cp_dir.is_dir(), f"Missing checkpoint directory: {paths.cp_dir}")
    with checkpoint_lock(paths.cp_dir):
        plan, state = load_checkpoint_pair(paths.cp_dir)
        check_rule(bool(state.get("closed")), "Checkpoint must be closed before generating a commit attestation receipt")
        sealed_revision = str(state.get("revision") or "")
        validate_archived_gate_reports(paths.cp_dir, plan, state, sealed_revision)

        commit_sha = current_head_commit(paths.repo_root, commit_ref)
        check_rule(commit_sha != "UNBORN", f"Cannot resolve Git commit for attestation: {commit_ref}")
        commit_tree_digest = compute_commit_digest(paths.repo_root, commit_sha, plan)
        check_rule(
            commit_tree_digest == sealed_revision,
            "Target commit tree does not match verified checkpoint snapshot; commit the exact reviewed workspace before attesting",
        )

        receipt_payload: dict[str, Any] = {
            "schema": LEDGER_SCHEMA,
            "checkpoint": paths.checkpoint_id,
            "title": plan["title"],
            "plan": plan,
            "revision": sealed_revision,
            "attempts": state["attempts"],
            "chain_length": state["chain_length"],
            "chain_tip_sha256": state["chain_tip_sha256"],
            "gates_passed": ordered_gates(plan),
            "attested_commit": commit_sha,
            "attested_at": utc_now(),
        }
        signing_key = os.environ.get(RECEIPT_KEY_ENV, "").strip()
        if signing_key:
            receipt_payload["hmac_sha256"] = compute_receipt_hmac(receipt_payload, signing_key)
        receipt_payload["receipt_sha256"] = sha256_json(
            {k: v for k, v in receipt_payload.items() if k not in ("receipt_sha256", "hmac_sha256")}
        )

        receipt_dir = paths.repo_root / ".ratchet" / "receipts"
        receipt_path = receipt_dir / f"{paths.checkpoint_id}.json"
        atomic_write_json(receipt_path, receipt_payload)

        note_attached = False
        if write_git_note:
            run_git(
                paths.repo_root,
                "notes",
                "--ref=refs/notes/ratchet",
                "add",
                "-f",
                "-m",
                json.dumps(receipt_payload, sort_keys=True),
                commit_sha,
            )
            note_attached = True

        append_ledger_event(
            paths.cp_dir,
            state,
            "attest",
            {
                "attested_commit": commit_sha,
                "receipt_sha256": receipt_payload["receipt_sha256"],
                "git_note": note_attached,
            },
        )
        atomic_write_json(paths.cp_dir / "state.json", state)
    return {
        "receipt_path": str(receipt_path),
        "receipt_sha256": receipt_payload["receipt_sha256"],
        "attested_commit": commit_sha,
        "git_note": note_attached,
        "hmac_signed": bool(signing_key),
    }


def verify_receipt_file(
    repo_root: Path,
    receipt_file: Path,
    require_git_note: bool = False,
    require_hmac: bool = False,
) -> dict[str, Any]:
    """Verify a Pawl Receipt against the committed Git tree and trusted checkpoint ledger (or CI HMAC)."""
    data = load_json(receipt_file)
    check_rule(isinstance(data, dict) and data.get("schema") == LEDGER_SCHEMA, "Unsupported receipt schema")
    claimed_sha = data.get("receipt_sha256")
    check_rule(is_text(claimed_sha) and len(str(claimed_sha)) == 64, "Missing 64-hex receipt_sha256")
    unsigned = {k: v for k, v in data.items() if k not in ("receipt_sha256", "hmac_sha256")}
    check_rule(sha256_json(unsigned) == claimed_sha, "Receipt SHA-256 digest mismatch (tampered receipt)")

    receipt_plan = validate_plan_schema(data.get("plan"))
    expected_gate_order = ordered_gates(receipt_plan)
    check_rule(
        data.get("gates_passed") == expected_gate_order,
        f"Receipt gates_passed must equal plan gate sequence {expected_gate_order}",
    )

    commit_sha = str(data.get("attested_commit", ""))
    check_rule(bool(re.fullmatch(r"[0-9a-f]{40}", commit_sha)), "Invalid 40-hex attested_commit in receipt")
    claimed_revision = str(data.get("revision", ""))
    check_rule(
        compute_commit_digest(repo_root, commit_sha, receipt_plan) == claimed_revision,
        "Attested commit tree does not match receipt revision digest",
    )

    paths = resolve_paths(str(repo_root), str(data.get("checkpoint", "")))
    hmac_verified = False
    if require_hmac:
        signing_key = os.environ.get(RECEIPT_KEY_ENV, "").strip()
        check_rule(bool(signing_key), f"{RECEIPT_KEY_ENV} must be set when --require-hmac is enabled")
        claimed_hmac = str(data.get("hmac_sha256", ""))
        expected_hmac = compute_receipt_hmac(unsigned, signing_key)
        check_rule(
            bool(claimed_hmac) and hmac.compare_digest(claimed_hmac, expected_hmac),
            "Receipt HMAC signature verification failed",
        )
        hmac_verified = True

    if paths.cp_dir.is_dir() or not hmac_verified:
        check_rule(
            paths.cp_dir.is_dir(),
            f"Trusted checkpoint ledger missing at {paths.cp_dir} (cannot verify unanchored receipt without --require-hmac)",
        )
        plan, state = load_checkpoint_pair(paths.cp_dir)
        check_rule(plan == receipt_plan, "Receipt plan differs from trusted checkpoint plan.json")
        check_rule(bool(state.get("closed")), "Trusted checkpoint ledger is not closed")
        check_rule(state.get("revision") == claimed_revision, "Receipt revision differs from trusted checkpoint ledger")
        validate_archived_gate_reports(paths.cp_dir, plan, state, claimed_revision)

        ledger_rows = [
            json.loads(ln)
            for ln in (paths.cp_dir / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        close_hashes = {row.get("event_sha256") for row in ledger_rows if row.get("event") == "close"}
        check_rule(
            data.get("chain_tip_sha256") in close_hashes,
            "Receipt chain_tip_sha256 does not match a verified close event in ledger.jsonl",
        )

    if require_git_note:
        verify_git_root(repo_root)
        raw_note = os.fsdecode(run_git(repo_root, "notes", "--ref=refs/notes/ratchet", "show", commit_sha)).strip()
        note_obj = json.loads(raw_note)
        check_rule(note_obj.get("receipt_sha256") == claimed_sha, "Git note receipt_sha256 does not match receipt file")

    return {
        "valid": True,
        "checkpoint": data.get("checkpoint"),
        "attested_commit": commit_sha,
        "receipt_sha256": claimed_sha,
        "hmac_verified": hmac_verified,
    }


def dispatch_cli(ns: argparse.Namespace) -> dict[str, Any]:
    if ns.command == "verify-receipt":
        root = Path(ns.project).expanduser().resolve()
        return verify_receipt_file(
            root,
            Path(ns.receipt).expanduser().resolve(),
            require_git_note=ns.require_git_note,
            require_hmac=ns.require_hmac,
        )

    paths = resolve_paths(ns.project, ns.checkpoint)
    if ns.command == "init":
        return init_checkpoint(paths, load_json(Path(ns.plan)))
    if ns.command == "snapshot":
        return snapshot_checkpoint(paths)
    if ns.command == "record":
        return record_gate_report(paths, load_json(Path(ns.report)))
    if ns.command == "run-gate":
        return run_executable_gate(
            paths,
            gate_name=ns.gate,
            actor=ns.actor,
            session=ns.session,
            command_str=ns.cmd,
            timeout_sec=ns.timeout,
            use_shell=ns.shell,
            skip_hygiene=ns.skip_hygiene,
            check_slop=ns.check_slop,
        )
    if ns.command in ("status", "check"):
        return status_checkpoint(paths)
    if ns.command == "close":
        return close_checkpoint(paths)
    if ns.command == "attest":
        return attest_checkpoint(paths, commit_ref=ns.commit, write_git_note=not ns.no_git_note)
    raise PawlError(f"Unsupported subcommand: {ns.command}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Loxihart Ratchet Pawl Ledger CLI (v1.0.0)")
    parser.add_argument("--project", default=".", help="Path to target Git repository root")
    parser.add_argument("--checkpoint", help="Lowercase kebab-case checkpoint slug")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Create a new checkpoint from a JSON plan")
    p_init.add_argument("--plan", required=True, help="Path to plan JSON file")

    sub.add_parser("snapshot", help="Fingerprint workspace and increment attempt counter")

    p_rec = sub.add_parser("record", help="Validate and append a gate report")
    p_rec.add_argument("--report", required=True, help="Path to gate report JSON file")

    p_run = sub.add_parser("run-gate", help="Execute a command, scan diff hygiene, archive output, and record gate")
    p_run.add_argument("--gate", default="behavior", choices=["behavior", "ui"], help="Executable gate name")
    p_run.add_argument("--actor", required=True, help="Executing agent or engineer identifier")
    p_run.add_argument("--session", required=True, help="Active execution session identifier")
    p_run.add_argument("--cmd", required=True, help="Verification command to execute")
    p_run.add_argument("--timeout", type=int, default=120, help="Timeout in seconds (1..3600)")
    p_run.add_argument("--shell", action="store_true", help="Run command through system shell")
    p_run.add_argument("--skip-hygiene", action="store_true", help="Skip built-in secret hygiene scan")
    p_run.add_argument("--check-slop", action="store_true", help="Block em-dashes and placeholders in changed prose")

    sub.add_parser("status", help="Inspect checkpoint state without failing exit code")
    sub.add_parser("check", help="Exit 1 when any gate or hash-chain invariant is unmet")
    sub.add_parser("close", help="Seal checkpoint once every required gate is fresh")

    p_att = sub.add_parser("attest", help="Emit commit-bound Pawl Receipt JSON and optional refs/notes/ratchet Git note")
    p_att.add_argument("--commit", default="HEAD", help="Git commit ref to attest (default: HEAD)")
    p_att.add_argument("--no-git-note", action="store_true", help="Write receipt file without mutating Git notes")

    p_ver = sub.add_parser("verify-receipt", help="Verify a Pawl Receipt against commit tree and checkpoint ledger")
    p_ver.add_argument("--receipt", required=True, help="Path to receipt JSON file")
    p_ver.add_argument("--require-git-note", action="store_true", help="Require matching refs/notes/ratchet Git note")
    p_ver.add_argument("--require-hmac", action="store_true", help=f"Verify HMAC-SHA256 using {RECEIPT_KEY_ENV} in stateless CI")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    ns = parser.parse_args(argv)
    try:
        if ns.command != "verify-receipt" and not ns.checkpoint:
            raise PawlError("--checkpoint is required for checkpoint commands")
        payload = dispatch_cli(ns)
        print(json.dumps(payload, indent=2))
        if ns.command == "check" and not payload.get("ready"):
            return 1
        if ns.command == "run-gate" and payload.get("verdict") != "pass":
            return 1
        return 0
    except (OSError, PawlError, KeyError, TypeError) as exc:
        print(f"ratchet: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
