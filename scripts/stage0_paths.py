"""Filesystem locations used by the education-webapp-redesign Stage 0."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class Stage0Roots:
    """Resolved paths; keeping them explicit makes tests and audits reproducible."""

    project_root: Path
    codex_home: Path
    agents_home: Path
    cache_root: Path

    @property
    def codex_skills(self) -> Path:
        return self.codex_home / "skills"

    @property
    def agents_skills(self) -> Path:
        return self.agents_home / "skills"


def _home() -> Path:
    return Path.home().expanduser().resolve()


def _cache_default() -> Path:
    configured = os.environ.get("EDUCATION_REDESIGN_CACHE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()

    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    if xdg_cache:
        return (Path(xdg_cache).expanduser() / "education-webapp-redesign").resolve()
    return (_home() / ".cache" / "education-webapp-redesign").resolve()


def resolve_roots(
    project_root: Path | str | None = None,
    codex_home: Path | str | None = None,
    agents_home: Path | str | None = None,
    cache_root: Path | str | None = None,
) -> Stage0Roots:
    """Resolve roots without changing environment variables or the current directory."""

    resolved_project = Path(project_root or Path.cwd()).expanduser().resolve()
    resolved_codex = Path(
        codex_home or os.environ.get("CODEX_HOME") or (_home() / ".codex")
    ).expanduser().resolve()
    resolved_agents = Path(
        agents_home or os.environ.get("AGENTS_HOME") or (_home() / ".agents")
    ).expanduser().resolve()
    resolved_cache = Path(cache_root).expanduser().resolve() if cache_root else _cache_default()
    return Stage0Roots(
        project_root=resolved_project,
        codex_home=resolved_codex,
        agents_home=resolved_agents,
        cache_root=resolved_cache,
    )


def _skill_roots(roots: Stage0Roots) -> Iterable[Path]:
    """Return conventional skill roots in the order most specific to broadest."""

    yield roots.project_root / ".agents" / "skills"
    yield roots.project_root / ".codex" / "skills"
    yield roots.codex_skills
    yield roots.agents_skills


def _skill_roots_for_scope(roots: Stage0Roots, scope: str) -> Iterable[Path]:
    """Return only the roots belonging to the requested installation scope."""

    if scope == "project":
        yield roots.project_root / ".agents" / "skills"
        return
    if scope == "user":
        yield roots.codex_skills
        yield roots.agents_skills
        return
    raise ValueError(f"unsupported scope: {scope}")


def skill_destinations(roots: Stage0Roots, skill_name: str, scope: str) -> tuple[Path, ...]:
    """Return target directories for a Stage 0 installation."""

    if scope == "project":
        return (roots.project_root / ".agents" / "skills" / skill_name,)
    if scope == "user":
        return (
            roots.codex_skills / skill_name,
            roots.agents_skills / skill_name,
        )
    raise ValueError(f"unsupported scope: {scope}")


def skill_metadata_path(skill_dir: Path) -> Path:
    return skill_dir / "SKILL.md"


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


def discover_skill(skill_name: str, roots: Stage0Roots, scope: str | None = None) -> Path | None:
    """Find an installed skill whose frontmatter name matches the requested name."""

    skill_roots = _skill_roots(roots) if scope is None else _skill_roots_for_scope(roots, scope)
    for skill_root in skill_roots:
        candidate = skill_root / skill_name
        skill_file = skill_metadata_path(candidate)
        if skill_file.is_file() and _frontmatter_name(skill_file) == skill_name:
            return skill_file
    return None
