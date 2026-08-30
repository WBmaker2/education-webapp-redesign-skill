"""Run the local UI UX Pro Max CLI when nested Skill loading is unavailable."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Iterable


class UIUXError(RuntimeError):
    """Raised when the UI UX Pro Max CLI fallback cannot be verified."""


REQUIRED_FILES = (
    "SKILL.md",
    "scripts/search.py",
    "scripts/design_system.py",
    "data/products.csv",
    "data/styles.csv",
    "data/colors.csv",
    "data/typography.csv",
    "data/ui-reasoning.csv",
)


def _unique_paths(paths: Iterable[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        resolved = path.expanduser().resolve()
        if resolved not in seen:
            seen.add(resolved)
            result.append(resolved)
    return result


def _skill_candidates(project_root: Path) -> list[Path]:
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
    agents_home = Path(os.environ.get("AGENTS_HOME", Path.home() / ".agents")).expanduser()
    roots = (
        project_root / ".agents" / "skills",
        project_root / ".codex" / "skills",
        codex_home / "skills",
        agents_home / "skills",
    )
    return _unique_paths(root / "ui-ux-pro-max" for root in roots)


def _frontmatter_name(skill_file: Path) -> str | None:
    try:
        lines = skill_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("name:"):
            return line.split(":", 1)[1].strip().strip("'\"")
    return None


def resolve_uiux_skill_dir(project_root: Path | str, skill_dir: Path | str | None = None) -> Path:
    """Resolve a complete UI UX Pro Max payload, preferring the explicit path."""

    project = Path(project_root).expanduser().resolve()
    if skill_dir is not None:
        explicit = Path(skill_dir).expanduser()
        candidates = [explicit.parent if explicit.name == "SKILL.md" else explicit]
    else:
        candidates = _skill_candidates(project)

    for candidate in _unique_paths(candidates):
        skill_file = candidate / "SKILL.md"
        if _frontmatter_name(skill_file) != "ui-ux-pro-max":
            continue
        if all((candidate / relative).is_file() for relative in REQUIRED_FILES):
            return candidate
    searched = ", ".join(str(path) for path in _unique_paths(candidates))
    raise UIUXError(f"complete ui-ux-pro-max payload was not found; searched: {searched}")


def build_search_command(
    search_script: Path,
    query: str,
    project_name: str,
    output_dir: Path,
    page: str | None = None,
) -> list[str]:
    """Build an argv list without shell interpolation or overwrite flags."""

    command = [
        sys.executable,
        str(search_script),
        query,
        "--design-system",
        "--persist",
        "--json",
        "--project-name",
        project_name,
        "--output-dir",
        str(output_dir),
    ]
    if page:
        command.extend(("--page", page))
    return command


def build_stack_command(search_script: Path, query: str, stack: str) -> list[str]:
    """Build a separate stack-guidance search; design-system mode takes priority."""

    return [sys.executable, str(search_script), query, "--stack", stack, "--json"]


def _run_json(command: list[str], project_root: Path) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    completed = subprocess.run(
        command,
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        payload = json.loads(completed.stdout) if completed.stdout.strip() else None
    except json.JSONDecodeError:
        payload = None
    return completed, payload


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_design_system(
    project_root: Path | str,
    query: str,
    project_name: str,
    skill_dir: Path | str | None = None,
    output_dir: Path | str | None = None,
    report_path: Path | str | None = None,
    page: str | None = None,
    stack: str | None = None,
    execution_mode: str = "cli-fallback",
    runtime_status: str = "unverified",
) -> dict[str, Any]:
    """Run design-system persistence and return an auditable execution report."""

    project = Path(project_root).expanduser().resolve()
    destination = Path(output_dir).expanduser().resolve() if output_dir else project
    report_file = (
        Path(report_path).expanduser().resolve()
        if report_path
        else project / "work" / "education-webapp-redesign-uiux-report.json"
    )
    if execution_mode == "runtime-cli" and runtime_status != "available":
        raise UIUXError("runtime-cli requires runtime_status=available")

    resolved_skill = resolve_uiux_skill_dir(project, skill_dir)
    search_script = resolved_skill / "scripts" / "search.py"
    command = build_search_command(search_script, query, project_name, destination, page)
    completed, payload = _run_json(command, project)
    report: dict[str, Any] = {
        "generatedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "skillName": "ui-ux-pro-max",
        "skillFile": str(resolved_skill / "SKILL.md"),
        "searchScript": str(search_script),
        "executionMode": execution_mode,
        "runtimeStatus": runtime_status,
        "projectRoot": str(project),
        "outputDir": str(destination),
        "query": query,
        "projectName": project_name,
        "command": command,
        "exitCode": completed.returncode,
    }

    if completed.returncode != 0 or payload is None:
        report.update(
            status="failed",
            stderr=completed.stderr[-4000:],
            stdout=completed.stdout[-4000:],
        )
        _write_report(report_file, report)
        raise UIUXError(f"ui-ux-pro-max search failed; see {report_file}")

    persistence = payload.get("persistence") or {}
    master_value = persistence.get("master_file")
    master_file = Path(master_value).expanduser().resolve() if master_value else None
    if master_file is None:
        report.update(status="failed", persistence=persistence)
        _write_report(report_file, report)
        raise UIUXError(f"ui-ux-pro-max returned no MASTER.md path; see {report_file}")
    if not master_file.is_file():
        report.update(status="failed", persistence=persistence, masterFile=str(master_file))
        _write_report(report_file, report)
        raise UIUXError(f"expected design system file was not created: {master_file}")

    stack_search = None
    if stack:
        stack_command = build_stack_command(search_script, query, stack)
        stack_completed, stack_payload = _run_json(stack_command, project)
        stack_search = {
            "command": stack_command,
            "exitCode": stack_completed.returncode,
            "result": stack_payload,
        }
        if stack_completed.returncode != 0 or stack_payload is None:
            report.update(
                status="failed",
                persistence=persistence,
                masterFile=str(master_file),
                stackSearch=stack_search,
                stderr=stack_completed.stderr[-4000:],
            )
            _write_report(report_file, report)
            raise UIUXError(f"ui-ux-pro-max stack search failed; see {report_file}")

    report.update(
        status="success",
        persistence=persistence,
        masterFile=str(master_file),
        masterExists=True,
    )
    if stack_search is not None:
        report["stackSearch"] = stack_search
    _write_report(report_file, report)
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--query", required=True)
    parser.add_argument("--project-name", required=True)
    parser.add_argument("--skill-dir", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--page")
    parser.add_argument("--stack")
    parser.add_argument("--execution-mode", choices=("runtime-cli", "cli-fallback"), default="cli-fallback")
    parser.add_argument("--runtime-status", choices=("available", "missing", "unverified"), default="unverified")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = run_design_system(
            project_root=args.project_root,
            query=args.query,
            project_name=args.project_name,
            skill_dir=args.skill_dir,
            output_dir=args.output_dir,
            report_path=args.report,
            page=args.page,
            stack=args.stack,
            execution_mode=args.execution_mode,
            runtime_status=args.runtime_status,
        )
    except (UIUXError, OSError, ValueError) as exc:
        print(f"UI UX Pro Max 실행 실패: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
