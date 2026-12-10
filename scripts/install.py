#!/usr/bin/env python3
"""Project-scoped multi-host skill installer for Loxihart Ratchet (stdlib only)."""
from __future__ import annotations

import argparse
import filecmp
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_SOURCE = REPO_ROOT / "plugins" / "loxihart-ratchet" / "skills"

AGENT_TARGETS: dict[str, str] = {
    "antigravity": ".agents/skills",
    "claude": ".claude/skills",
    "codex": ".agents/skills",
    "copilot": ".github/skills",
    "gemini": ".gemini/skills",
    "grok": ".grok/skills",
    "kimi": ".agents/skills",
    "opencode": ".opencode/skills",
    "qwen": ".qwen/skills",
}


class InstallError(RuntimeError):
    """Raised when preflight collision checks or arguments fail."""


def trees_match(src: Path, dst: Path) -> bool:
    if not dst.is_dir():
        return False
    cmp_res = filecmp.dircmp(src, dst, ignore=["__pycache__", ".DS_Store"])
    if cmp_res.left_only or cmp_res.right_only or cmp_res.funny_files:
        return False
    for name in cmp_res.common_files:
        if not filecmp.cmp(src / name, dst / name, shallow=False):
            return False
    return all(trees_match(src / sub, dst / sub) for sub in cmp_res.common_dirs)


def resolve_destinations(project_dir: Path, agents: list[str]) -> list[Path]:
    expanded = sorted(AGENT_TARGETS.keys()) if "all" in agents else agents
    seen: set[Path] = set()
    ordered: list[Path] = []
    for agent in expanded:
        if agent not in AGENT_TARGETS:
            raise InstallError(f"Unsupported agent target: {agent}")
        rel = AGENT_TARGETS[agent]
        dest = (project_dir / rel).resolve()
        if dest not in seen:
            seen.add(dest)
            ordered.append(dest)
    return ordered


def install_skills(project_dir: Path, agents: list[str], dry_run: bool = False, force: bool = False) -> list[str]:
    if not SKILLS_SOURCE.is_dir():
        raise InstallError(f"Canonical skills directory missing: {SKILLS_SOURCE}")
    skill_dirs = sorted(p for p in SKILLS_SOURCE.iterdir() if p.is_dir())
    destinations = resolve_destinations(project_dir, agents)

    planned_copies: list[tuple[Path, Path]] = []
    logs: list[str] = []

    for base_dest in destinations:
        for skill_src in skill_dirs:
            skill_dst = base_dest / skill_src.name
            if skill_dst.exists():
                if trees_match(skill_src, skill_dst):
                    logs.append(f"up-to-date: {skill_dst}")
                    continue
                if not force:
                    raise InstallError(
                        f"Refusing to overwrite modified skill at {skill_dst} (pass --force to replace)"
                    )
            planned_copies.append((skill_src, skill_dst))

    for skill_src, skill_dst in planned_copies:
        if dry_run:
            logs.append(f"would-install: {skill_dst}")
            continue
        if skill_dst.exists():
            shutil.rmtree(skill_dst)
        skill_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            skill_src,
            skill_dst,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )
        logs.append(f"installed: {skill_dst}")
    return logs


def build_parser() -> argparse.ArgumentParser:
    choices = sorted(AGENT_TARGETS.keys()) + ["all"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--agent",
        action="append",
        required=True,
        choices=choices,
        help="Target coding agent host (repeatable, or 'all')",
    )
    parser.add_argument("--project", required=True, help="Target project directory")
    parser.add_argument("--dry-run", action="store_true", help="Preview destinations without writing")
    parser.add_argument("--force", action="store_true", help="Overwrite existing skill directories on conflict")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    project_dir = Path(args.project).expanduser().resolve()
    if not project_dir.is_dir():
        print(f"install: target project directory does not exist: {project_dir}", file=sys.stderr)
        return 2
    selected = sorted(AGENT_TARGETS.keys()) if "all" in args.agent else args.agent
    try:
        lines = install_skills(project_dir, selected, dry_run=args.dry_run, force=args.force)
        for line in lines:
            print(line)
        return 0
    except InstallError as exc:
        print(f"install: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
