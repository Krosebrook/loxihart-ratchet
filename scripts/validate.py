#!/usr/bin/env python3
"""Repository integrity, brand-isolation, MCP self-test, manifest parity, and link validator."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugins" / "loxihart-ratchet"
SKILLS_ROOT = PLUGIN_ROOT / "skills"
EXPECTED_SKILLS = {
    "ratchet",
    "ratchet-plan",
    "ratchet-behavior",
    "ratchet-ui-review",
    "ratchet-adversarial-review",
    "ratchet-memory",
    "ratchet-optimize",
}
REQUIRED_DOCS = (
    "docs/operator-runbook.md",
    "docs/end-user-guide.md",
    "docs/faq.md",
    "docs/method.md",
    "docs/installation.md",
    "docs/compatibility.md",
    "docs/sources.md",
)
EXCLUDED_SCAN_DIRS = {
    ".git",
    "__pycache__",
    ".ratchet",
    ".venv",
    "venv",
    ".env",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    "build",
    "dist",
}
BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".gz",
    ".tar",
    ".whl",
    ".pyc",
    ".pyo",
    ".pyd",
    ".so",
    ".dll",
    ".dylib",
    ".exe",
    ".woff",
    ".woff2",
}
FORBIDDEN_BRAND_TOKENS = ("Abstrekkt", "#EC4899", "EC4899", "Spanish editorial")
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
ACTION_USES_RE = re.compile(r"^\s*-?\s*uses:\s*([^#\s]+)", re.MULTILINE)
SHA40_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")


def fail(msg: str) -> None:
    raise ValueError(msg)


def parse_frontmatter(md_path: Path) -> tuple[dict, str]:
    raw = md_path.read_text(encoding="utf-8")
    if not raw.startswith("---\n"):
        fail(f"{md_path}: missing YAML frontmatter block")
    end = raw.find("\n---\n", 4)
    if end == -1:
        fail(f"{md_path}: unterminated YAML frontmatter block")
    data = yaml.safe_load(raw[4:end])
    if not isinstance(data, dict):
        fail(f"{md_path}: frontmatter must parse to a YAML mapping")
    body = raw[end + 5 :]
    return data, body


def check_local_links(md_path: Path) -> None:
    text = md_path.read_text(encoding="utf-8")
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in MD_LINK_RE.finditer(line):
            target = match.group(1).strip()
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            clean = target.split("#", 1)[0].split("?", 1)[0]
            if not clean:
                continue
            resolved = (md_path.parent / clean).resolve()
            if not resolved.exists():
                fail(f"{md_path}: broken relative link -> {target}")


def validate_repo() -> str:
    for doc_rel in REQUIRED_DOCS:
        if not (REPO_ROOT / doc_rel).is_file():
            fail(f"Missing required documentation file: {doc_rel}")
    if (REPO_ROOT / "README.es.md").exists():
        fail("Legacy unmaintained README.es.md must not exist in v1.0.0")

    marketplace = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    claude_manifest = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    codex_manifest = json.loads((PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))

    version = claude_manifest.get("version")
    if not version or codex_manifest.get("version") != version:
        fail("Plugin version mismatch between .claude-plugin/plugin.json and .codex-plugin/plugin.json")
    for manifest_label, manifest in (("claude", claude_manifest), ("codex", codex_manifest)):
        if manifest.get("name") != PLUGIN_ROOT.name or manifest.get("license") != "MIT":
            fail(f"Plugin identity or MIT license mismatch in {manifest_label} manifest")
    if marketplace.get("name") != "loxihart-ratchet":
        fail("Marketplace name must remain 'loxihart-ratchet'")
    mp_plugins = marketplace.get("plugins")
    if not isinstance(mp_plugins, list) or not mp_plugins:
        fail("Marketplace plugins list must be non-empty")
    for entry in mp_plugins:
        source_rel = (entry or {}).get("source", "")
        source_dir = (REPO_ROOT / source_rel).resolve()
        if not source_dir.is_relative_to(REPO_ROOT) or not (source_dir / ".claude-plugin" / "plugin.json").is_file():
            fail(f"Marketplace plugin source missing .claude-plugin/plugin.json: {source_rel}")

    found_skills = {p.name for p in SKILLS_ROOT.iterdir() if p.is_dir()}
    if found_skills != EXPECTED_SKILLS:
        fail(f"Expected skills {sorted(EXPECTED_SKILLS)}, found {sorted(found_skills)}")

    root_license = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    if "Jesus Leon" not in root_license or "Kyle Rosebrook" not in root_license:
        fail("Root LICENSE must retain both MIT copyright notices")
    if (PLUGIN_ROOT / "LICENSE").read_text(encoding="utf-8") != root_license:
        fail("Plugin LICENSE differs from root LICENSE")

    for skill_name in sorted(EXPECTED_SKILLS):
        sdir = SKILLS_ROOT / skill_name
        skill_md = sdir / "SKILL.md"
        fm, body = parse_frontmatter(skill_md)
        if fm.get("name") != skill_name:
            fail(f"{skill_md}: frontmatter name '{fm.get('name')}' != '{skill_name}'")
        desc = fm.get("description")
        if not isinstance(desc, str) or not (10 <= len(desc.strip()) <= 1024):
            fail(f"{skill_md}: invalid or missing frontmatter description")
        if not body.strip() or len(skill_md.read_text(encoding="utf-8").splitlines()) > 500:
            fail(f"{skill_md}: empty or oversized (>500 lines) instruction body")
        meta = fm.get("metadata") or {}
        if str(meta.get("version")) != version:
            fail(f"{skill_md}: metadata.version '{meta.get('version')}' != '{version}'")
        if (sdir / "LICENSE").read_text(encoding="utf-8") != root_license:
            fail(f"{sdir / 'LICENSE'}: differs from root LICENSE")
        openai_cfg = yaml.safe_load((sdir / "agents" / "openai.yaml").read_text(encoding="utf-8"))
        iface = (openai_cfg or {}).get("interface") or {}
        for field in ("display_name", "short_description", "default_prompt"):
            val = iface.get(field)
            if not isinstance(val, str) or len(val.strip()) < 10:
                fail(f"{sdir / 'agents/openai.yaml'}: invalid interface.{field}")

    for wf_path in sorted((REPO_ROOT / ".github" / "workflows-ready").glob("*.yml")):
        wf_text = wf_path.read_text(encoding="utf-8")
        for action_ref in ACTION_USES_RE.findall(wf_text):
            if not SHA40_RE.fullmatch(action_ref):
                fail(f"{wf_path}: GitHub Action must be pinned to a 40-char commit SHA, got {action_ref}")

    for path in sorted(REPO_ROOT.rglob("*")):
        rel_parts = path.relative_to(REPO_ROOT).parts
        if any(part in EXCLUDED_SCAN_DIRS for part in rel_parts) or path.is_dir():
            continue
        if path.name == "validate.py" or path.suffix.lower() in BINARY_EXTENSIONS:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            if path.suffix.lower() in {".md", ".py", ".json", ".yaml", ".yml", ".txt"} or path.name == "LICENSE":
                fail(f"{path}: expected valid UTF-8 text in repository source file")
            continue
        for forbidden in FORBIDDEN_BRAND_TOKENS:
            if forbidden in text:
                fail(f"{path}: contains forbidden cross-brand or legacy token '{forbidden}'")
        if path.suffix.lower() == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                fail(f"{path}: malformed JSON ({exc})")
        if path.suffix.lower() == ".md":
            check_local_links(path)

    mcp_launcher = REPO_ROOT / "scripts" / "pawl_mcp.py"
    proc = subprocess.run(
        [sys.executable, "-B", str(mcp_launcher), "--self-test"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        fail(f"MCP server self-test failed: {proc.stderr or proc.stdout}")

    return (
        f"Validated {len(EXPECTED_SKILLS)} skills, manifests (v{version}), "
        f"{len(REQUIRED_DOCS)} docs, MCP stdio server, SHA-pinned workflows, brand isolation, and links."
    )


def main() -> int:
    try:
        summary = validate_repo()
        print(summary)
        return 0
    except Exception as exc:
        print(f"validate: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
