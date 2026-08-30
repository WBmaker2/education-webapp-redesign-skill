"""Small dependency-free package validator used by local checks and CI."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

try:
    from .stage0_manifest import ManifestError, load_manifest
except ImportError:  # pragma: no cover
    from stage0_manifest import ManifestError, load_manifest  # type: ignore


NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
LINK_PATTERN = re.compile(r"\]\(([^)]+)\)")


def _frontmatter(skill_file: Path) -> tuple[str, str]:
    lines = skill_file.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md must start with YAML frontmatter")
    name = ""
    description = ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("name:"):
            name = line.split(":", 1)[1].strip().strip("'\"")
        elif line.startswith("description:"):
            description = line.split(":", 1)[1].strip().strip("'\"")
    else:
        raise ValueError("SKILL.md frontmatter is not closed")
    if not NAME_PATTERN.fullmatch(name):
        raise ValueError(f"invalid Skill name: {name!r}")
    if not description:
        raise ValueError("SKILL.md description is empty")
    return name, description


def validate(package_root: Path) -> list[str]:
    errors: list[str] = []
    required = (
        "SKILL.md",
        "agents/openai.yaml",
        "references/asset-safety.md",
        "references/stage-0.md",
        "references/stage-0-resources.json",
        "references/ui-ux-pro-max-openai.yaml",
        "scripts/stage0_bootstrap.py",
        "scripts/stage0_manifest.py",
        "scripts/stage0_paths.py",
        "scripts/stage0_archive.py",
        "scripts/uiux_design_system.py",
    )
    for relative in required:
        if not (package_root / relative).is_file():
            errors.append(f"missing required package file: {relative}")

    skill_file = package_root / "SKILL.md"
    if skill_file.is_file():
        try:
            name, _ = _frontmatter(skill_file)
            if name != "education-webapp-redesign":
                errors.append(f"unexpected package Skill name: {name}")
            content = skill_file.read_text(encoding="utf-8")
            if "TODO" in content or "TBD" in content:
                errors.append("SKILL.md contains an unfinished TODO/TBD marker")
            for link in LINK_PATTERN.findall(content):
                relative_link = link.split("#", 1)[0]
                if relative_link.startswith(("http://", "https://", "mailto:")):
                    continue
                if not (package_root / relative_link).exists():
                    errors.append(f"broken local reference in SKILL.md: {relative_link}")
        except (OSError, UnicodeError, ValueError) as exc:
            errors.append(str(exc))

    manifest_file = package_root / "references/stage-0-resources.json"
    if manifest_file.is_file():
        try:
            manifest = load_manifest(manifest_file)
            if len(manifest.resources) != 3:
                errors.append("Stage 0 manifest must pin exactly three external support Skills")
            for resource in manifest.resources:
                if resource.metadata_overlay_file:
                    overlay = manifest_file.parent / resource.metadata_overlay_file
                    if not overlay.is_file():
                        errors.append(
                            f"missing metadata overlay for {resource.skill_name}: "
                            f"{resource.metadata_overlay_file}"
                        )
        except (ManifestError, OSError) as exc:
            errors.append(f"invalid Stage 0 manifest: {exc}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package_root", nargs="?", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    errors = validate(args.package_root.expanduser().resolve())
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"valid Skill package: {args.package_root.resolve()}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
