#!/usr/bin/env python3
"""Install or package Absurd Research Lab without network access."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path


SKILL_NAME = "absurd-research-lab"
PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE_DIR = PROJECT_ROOT / SKILL_NAME
DEFAULT_TARGETS = {
    "codex": Path.home() / ".codex" / "skills" / SKILL_NAME,
    "claude-code": Path.home() / ".claude" / "skills" / SKILL_NAME,
    "qwen-code": Path.home() / ".qwen" / "skills" / SKILL_NAME,
    "qwenwork": Path.home() / ".qwenworkcn" / "skills" / SKILL_NAME,
}


class InstallError(ValueError):
    pass


def ignored(path: Path) -> bool:
    return path.name == "__pycache__" or path.suffix in {".pyc", ".pyo"}


def source_files() -> list[Path]:
    if not (SOURCE_DIR / "SKILL.md").is_file():
        raise InstallError(f"Skill source is incomplete: {SOURCE_DIR}")
    return sorted(path for path in SOURCE_DIR.rglob("*") if path.is_file() and not ignored(path))


def backup_path(path: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    candidate = path.with_name(f"{path.name}.backup-{stamp}")
    counter = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.backup-{stamp}-{counter}")
        counter += 1
    return candidate


def install_to(destination: Path, force: bool, dry_run: bool) -> dict[str, str | int | None]:
    destination = destination.expanduser().resolve()
    if destination.is_relative_to(SOURCE_DIR) or SOURCE_DIR.is_relative_to(destination):
        raise InstallError("Destination must not contain, equal, or sit inside the source skill")
    files = source_files()
    existing_backup: Path | None = None
    if destination.exists():
        if not force:
            raise InstallError(f"Destination exists; rerun with --force: {destination}")
        existing_backup = backup_path(destination)
    if not dry_run:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if existing_backup:
            destination.rename(existing_backup)
        try:
            shutil.copytree(
                SOURCE_DIR,
                destination,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
        except Exception:
            if existing_backup and existing_backup.exists() and not destination.exists():
                existing_backup.rename(destination)
            raise
    return {
        "destination": str(destination),
        "files": len(files),
        "backup": str(existing_backup) if existing_backup else None,
        "dry_run": dry_run,
    }


def package_to(output: Path, force: bool, dry_run: bool) -> dict[str, str | int | None]:
    output = output.expanduser().resolve()
    if output.is_relative_to(SOURCE_DIR):
        raise InstallError("Package output must be outside the source skill")
    files = source_files()
    existing_backup: Path | None = None
    if output.exists():
        if not force:
            raise InstallError(f"Package exists; rerun with --force: {output}")
        existing_backup = backup_path(output)
    if not dry_run:
        output.parent.mkdir(parents=True, exist_ok=True)
        if existing_backup:
            output.rename(existing_backup)
        try:
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for path in files:
                    archive.write(path, Path(SKILL_NAME) / path.relative_to(SOURCE_DIR))
        except Exception:
            if output.exists():
                output.unlink()
            if existing_backup and existing_backup.exists():
                existing_backup.rename(output)
            raise
    return {
        "package": str(output),
        "files": len(files),
        "backup": str(existing_backup) if existing_backup else None,
        "dry_run": dry_run,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install Absurd Research Lab locally or create a portable ZIP"
    )
    parser.add_argument(
        "--target",
        action="append",
        choices=[*DEFAULT_TARGETS, "workbuddy", "custom"],
        help="Repeat to install into multiple supported hosts",
    )
    parser.add_argument("--dest", help="Exact destination for one workbuddy/custom target")
    parser.add_argument("--package", metavar="ZIP", help="Create a UI-importable ZIP")
    parser.add_argument("--force", action="store_true", help="Back up an existing target first")
    parser.add_argument("--dry-run", action="store_true", help="Show actions without writing")
    return parser


def run(args: argparse.Namespace) -> list[dict[str, str | int | None]]:
    targets = args.target or []
    if not targets and not args.package:
        raise InstallError("Choose --target or --package")
    if args.dest and len(targets) != 1:
        raise InstallError("--dest requires exactly one --target")
    if any(target in {"workbuddy", "custom"} for target in targets) and not args.dest:
        raise InstallError("workbuddy/custom needs --dest, or use --package for UI import")
    if args.dest and targets[0] not in {"workbuddy", "custom"}:
        raise InstallError("--dest is only valid with workbuddy or custom")
    results: list[dict[str, str | int | None]] = []
    for target in targets:
        destination = Path(args.dest) if args.dest else DEFAULT_TARGETS[target]
        result = install_to(destination, args.force, args.dry_run)
        result["target"] = target
        results.append(result)
    if args.package:
        results.append(package_to(Path(args.package), args.force, args.dry_run))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(args), ensure_ascii=False, indent=2))
        return 0
    except InstallError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
