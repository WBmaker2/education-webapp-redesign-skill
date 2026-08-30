"""Stage 0: verify and safely materialize pinned supporting Skills."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, Callable, Iterable
import uuid

try:
    from .stage0_archive import (
        Stage0ArchiveError,
        Stage0SecurityError,
        assemble_payload,
        download_archive,
        extract_archive,
        read_declared_file,
        read_license,
    )
    from .stage0_manifest import (
        ManifestError,
        ResourceSpec,
        Stage0Manifest,
        load_manifest,
        sha256_file,
        sha256_tree,
    )
    from .stage0_paths import Stage0Roots, discover_skill, resolve_roots, skill_destinations
except ImportError:  # pragma: no cover - supports python scripts/stage0_bootstrap.py
    from stage0_archive import (  # type: ignore
        Stage0ArchiveError,
        Stage0SecurityError,
        assemble_payload,
        download_archive,
        extract_archive,
        read_declared_file,
        read_license,
    )
    from stage0_manifest import (  # type: ignore
        ManifestError,
        ResourceSpec,
        Stage0Manifest,
        load_manifest,
        sha256_file,
        sha256_tree,
    )
    from stage0_paths import Stage0Roots, discover_skill, resolve_roots, skill_destinations  # type: ignore


EXIT_OK = 0
EXIT_NEEDS_ACTION = 2
EXIT_SECURITY = 3


class Stage0Error(RuntimeError):
    """A recoverable Stage 0 failure."""


def _normalise_runtime_skill_names(names: Iterable[str] | None) -> set[str] | None:
    """Normalise a manually observed Codex Skill catalog snapshot."""

    if names is None:
        return None
    return {name.strip() for name in names if isinstance(name, str) and name.strip()}


def _runtime_status(
    skill_name: str,
    filesystem_status: str,
    runtime_skill_names: set[str] | None,
    freshly_installed: bool = False,
) -> str:
    """Return runtime evidence separately from filesystem discovery."""

    if filesystem_status in {"missing", "cached-not-installed"}:
        return "not-installed"
    if freshly_installed or filesystem_status == "installed":
        return "refresh-required"
    if runtime_skill_names is None:
        return "unverified"
    return "available" if skill_name in runtime_skill_names else "missing"


def _combined_status(filesystem_status: str, runtime_status: str, metadata_status: str) -> str:
    """Translate independent evidence into a safe human-readable status."""

    if metadata_status == "conflict":
        return "security-error"
    if filesystem_status in {"missing", "cached-not-installed"}:
        return filesystem_status
    if metadata_status in {"missing", "partial", "not-installed"}:
        return "metadata-missing"
    if runtime_status == "available":
        return "available"
    if runtime_status == "missing":
        return "runtime-missing"
    if runtime_status == "refresh-required":
        return "installed"
    return "runtime-unverified"


def _resource_ready(resource: dict[str, Any]) -> bool:
    """Require both filesystem and active-runtime evidence before proceeding."""

    return (
        resource.get("filesystemStatus")
        in {"available", "available-preserved", "provided-by-codex"}
        and resource.get("metadataStatus") in {"available", "not-required"}
        and resource.get("runtimeStatus") == "available"
    )


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _cache_paths(roots: Stage0Roots, spec: ResourceSpec) -> dict[str, Path]:
    directory = roots.cache_root / spec.resource_id / spec.ref
    return {
        "directory": directory,
        "archive": directory / f"{spec.resource_id}.tar.gz",
        "payload": directory / "payload",
        "license": directory / "LICENSE.txt",
        "notice": directory / "NOTICE.txt",
        "lock": directory / "resource.lock.json",
    }


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _cache_ready(roots: Stage0Roots, spec: ResourceSpec) -> bool:
    paths = _cache_paths(roots, spec)
    lock = _read_json(paths["lock"])
    if not lock or not paths["archive"].is_file() or not paths["payload"].is_dir():
        return False
    if (
        lock.get("schemaVersion") != 1
        or lock.get("resourceId") != spec.resource_id
        or lock.get("skillName") != spec.skill_name
        or lock.get("repository") != spec.repository
        or lock.get("ref") != spec.ref
        or lock.get("archiveUrl") != spec.archive_url
        or lock.get("archiveSha256") != spec.archive_sha256
        or lock.get("sourcePrefix") != spec.source_prefix
        or lock.get("license")
        != {
            "spdx": spec.license_spdx,
            "url": spec.license_url,
            "file": spec.license_file,
            "noticeFile": spec.notice_file,
        }
    ):
        return False
    try:
        if sha256_file(paths["archive"]) != spec.archive_sha256:
            return False
        if lock.get("files") != sha256_tree(paths["payload"]):
            return False
    except (OSError, ManifestError):
        return False
    if not paths["license"].is_file() or (spec.notice_file and not paths["notice"].is_file()):
        return False
    if not all((paths["payload"] / required).is_file() for required in spec.required_files):
        return False
    return _skill_file_is_valid(paths["payload"] / "SKILL.md", spec.skill_name)


def _write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if path.exists():
        existing = _read_json(path)
        if existing != value:
            temporary.unlink(missing_ok=True)
            raise Stage0SecurityError(f"refusing to overwrite a different file: {path}")
        temporary.unlink(missing_ok=True)
        return
    os.replace(temporary, path)


def _ensure_archive(
    roots: Stage0Roots,
    manifest: Stage0Manifest,
    spec: ResourceSpec,
    offline: bool,
    downloader: Callable[..., None] = download_archive,
) -> Path:
    paths = _cache_paths(roots, spec)
    paths["directory"].mkdir(parents=True, exist_ok=True)
    archive = paths["archive"]
    if archive.is_file():
        if sha256_file(archive) != spec.archive_sha256:
            raise Stage0SecurityError(f"cached archive hash mismatch: {archive}")
        return archive
    if offline:
        raise Stage0Error(f"offline mode: archive is not cached for {spec.skill_name}")
    try:
        downloader(
            spec.archive_url,
            archive,
            spec.archive_sha256,
            set(manifest.allowed_hosts),
        )
        if not archive.is_file() or sha256_file(archive) != spec.archive_sha256:
            raise Stage0SecurityError("downloaded archive SHA-256 does not match the manifest")
    except OSError as exc:
        raise Stage0ArchiveError(f"downloaded archive is unavailable: {exc}") from exc
    return archive


def _build_cache(
    roots: Stage0Roots,
    manifest: Stage0Manifest,
    spec: ResourceSpec,
    offline: bool,
    downloader: Callable[..., None] = download_archive,
) -> dict[str, Path]:
    paths = _cache_paths(roots, spec)
    if _cache_ready(roots, spec):
        return paths

    archive = _ensure_archive(roots, manifest, spec, offline, downloader)
    if (
        paths["payload"].exists()
        or paths["lock"].exists()
        or paths["license"].exists()
        or paths["notice"].exists()
    ):
        raise Stage0SecurityError(
            f"incomplete or conflicting immutable cache entry; refusing overwrite: {paths['directory']}"
        )

    staging = Path(tempfile.mkdtemp(prefix="stage0-", dir=paths["directory"]))
    extraction = staging / "archive"
    payload_staging = staging / "payload"
    try:
        extract_archive(archive, extraction, spec.source_prefix)
        license_text = read_license(archive, spec)
        notice_text = None
        if spec.notice_file:
            notice_text = read_declared_file(archive, spec, spec.notice_file)
        payload = assemble_payload(extraction, spec, payload_staging, license_text)
        if not _skill_file_is_valid(payload.directory / "SKILL.md", spec.skill_name):
            raise Stage0SecurityError(
                f"payload SKILL.md name or frontmatter does not match {spec.skill_name!r}"
            )
        payload_staging.rename(paths["payload"])
        paths["license"].write_text(payload.license_text, encoding="utf-8")
        if notice_text is not None:
            paths["notice"].write_text(notice_text, encoding="utf-8")
        lock = {
            "schemaVersion": 1,
            "resourceId": spec.resource_id,
            "skillName": spec.skill_name,
            "repository": spec.repository,
            "ref": spec.ref,
            "archiveUrl": spec.archive_url,
            "archiveSha256": spec.archive_sha256,
            "sourcePrefix": spec.source_prefix,
            "files": payload.file_hashes,
            "license": {
                "spdx": spec.license_spdx,
                "url": spec.license_url,
                "file": spec.license_file,
                "noticeFile": spec.notice_file,
            },
            "createdAt": _now(),
        }
        _write_json_atomic(paths["lock"], lock)
        return paths
    except (OSError, ManifestError) as exc:
        raise Stage0ArchiveError(f"could not build cache for {spec.skill_name}: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _skill_file_is_valid(skill_file: Path, skill_name: str) -> bool:
    try:
        lines = skill_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return False
    if not lines or lines[0].strip() != "---":
        return False
    closed = False
    name = None
    description = None
    for line in lines[1:]:
        if line.strip() == "---":
            closed = True
            break
        if line.startswith("name:"):
            name = line.split(":", 1)[1].strip().strip("'\"")
        if line.startswith("description:"):
            description = line.split(":", 1)[1].strip()
    return closed and name == skill_name and bool(description)


def _metadata_status(
    roots: Stage0Roots,
    spec: ResourceSpec,
    scope: str,
    overlay: str | None,
) -> str:
    """Check an optional local harness metadata overlay without changing files."""

    if overlay is None:
        return "not-required"

    destinations = skill_destinations(roots, spec.skill_name, scope)
    existing = []
    for destination in destinations:
        skill_file = destination / "SKILL.md"
        if not skill_file.is_file():
            continue
        existing.append(destination)
    if not existing:
        return "not-installed"
    if len(existing) != len(destinations):
        return "partial"

    for destination in existing:
        metadata_path = destination / "agents" / "openai.yaml"
        if metadata_path.is_symlink() or not metadata_path.is_file():
            return "missing"
        try:
            current = metadata_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return "missing"
        if current != overlay:
            return "conflict"
    return "available"


def _all_scope_skills_available(roots: Stage0Roots, spec: ResourceSpec, scope: str) -> bool:
    """Require every destination in the selected scope before skipping installation."""

    return all(
        (destination / "SKILL.md").is_file()
        and _skill_file_is_valid(destination / "SKILL.md", spec.skill_name)
        for destination in skill_destinations(roots, spec.skill_name, scope)
    )


def _ensure_metadata_overlay(
    roots: Stage0Roots,
    spec: ResourceSpec,
    scope: str,
    overlay: str | None,
) -> tuple[list[str], list[str]]:
    """Add only the declared local metadata overlay, never overwrite it."""

    if overlay is None:
        return [], []

    installed: list[str] = []
    warnings: list[str] = []
    for destination in skill_destinations(roots, spec.skill_name, scope):
        skill_file = destination / "SKILL.md"
        if not skill_file.is_file():
            continue
        agents_directory = destination / "agents"
        if agents_directory.is_symlink() or (agents_directory.exists() and not agents_directory.is_dir()):
            raise Stage0SecurityError(f"metadata directory is not a regular directory: {agents_directory}")
        agents_directory.mkdir(parents=True, exist_ok=True)
        metadata_path = agents_directory / "openai.yaml"
        if metadata_path.is_symlink() or (metadata_path.exists() and not metadata_path.is_file()):
            raise Stage0SecurityError(f"metadata path is not a regular file: {metadata_path}")
        if metadata_path.is_file():
            current = metadata_path.read_text(encoding="utf-8")
            if current != overlay:
                raise Stage0SecurityError(f"refusing to overwrite different metadata: {metadata_path}")
            warnings.append(f"existing metadata preserved without overwrite: {metadata_path}")
            continue

        temporary = metadata_path.with_name(f".{metadata_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(overlay, encoding="utf-8")
            try:
                os.link(temporary, metadata_path)
            except FileExistsError:
                current = metadata_path.read_text(encoding="utf-8")
                if current != overlay:
                    raise Stage0SecurityError(f"refusing to overwrite different metadata: {metadata_path}")
                warnings.append(f"metadata appeared concurrently and was preserved: {metadata_path}")
            else:
                installed.append(str(metadata_path))
        finally:
            temporary.unlink(missing_ok=True)
    return installed, warnings


def _install_payload(
    payload: Path,
    roots: Stage0Roots,
    spec: ResourceSpec,
    scope: str,
    metadata_overlay: str | None = None,
) -> tuple[list[str], list[str]]:
    installed: list[str] = []
    warnings: list[str] = []
    for destination in skill_destinations(roots, spec.skill_name, scope):
        skill_file = destination / "SKILL.md"
        if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
            raise Stage0SecurityError(f"destination is not a regular directory: {destination}")
        if skill_file.is_file():
            if _skill_file_is_valid(skill_file, spec.skill_name):
                warnings.append(f"existing skill preserved without overwrite: {destination}")
                metadata_installed, metadata_warnings = _ensure_metadata_overlay(
                    roots, spec, scope, metadata_overlay
                )
                installed.extend(path for path in metadata_installed if path.startswith(str(destination)))
                warnings.extend(metadata_warnings)
                continue
            raise Stage0SecurityError(f"existing destination has an invalid or different SKILL.md: {destination}")
        if destination.exists():
            raise Stage0SecurityError(f"existing non-skill directory will not be overwritten: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(payload, destination)
        installed.append(str(destination))
        metadata_installed, metadata_warnings = _ensure_metadata_overlay(
            roots, spec, scope, metadata_overlay
        )
        installed.extend(path for path in metadata_installed if path.startswith(str(destination)))
        warnings.extend(metadata_warnings)
    return installed, warnings


def _resource_entry(spec: ResourceSpec) -> dict[str, Any]:
    entry = {
        "id": spec.resource_id,
        "skillName": spec.skill_name,
        "repository": spec.repository,
        "ref": spec.ref,
        "archiveUrl": spec.archive_url,
        "archiveSha256": spec.archive_sha256,
        "license": {"spdx": spec.license_spdx, "url": spec.license_url},
    }
    if spec.notice_file:
        entry["license"]["noticeFile"] = spec.notice_file
    if spec.metadata_overlay_file:
        entry["metadataOverlayFile"] = spec.metadata_overlay_file
    return entry


def _load_metadata_overlay(manifest_path: Path, spec: ResourceSpec) -> str | None:
    """Load a package-owned metadata overlay declared by the manifest."""

    if spec.metadata_overlay_file is None:
        return None
    overlay_path = manifest_path.parent / spec.metadata_overlay_file
    try:
        overlay = overlay_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ManifestError(f"cannot read metadata overlay {overlay_path}: {exc}") from exc
    if not overlay.strip():
        raise ManifestError(f"metadata overlay is empty: {overlay_path}")
    return overlay


def _imagegen_entry(runtime_skill_names: set[str] | None) -> dict[str, Any]:
    """Represent the Codex-provided image Skill in the same runtime gate."""

    if runtime_skill_names is None:
        runtime_status = "unverified"
        status = "runtime-unverified"
    elif "imagegen" in runtime_skill_names:
        runtime_status = "available"
        status = "provided-by-codex"
    else:
        runtime_status = "missing"
        status = "runtime-missing"
    return {
        "id": "imagegen",
        "skillName": "imagegen",
        "filesystemStatus": "provided-by-codex",
        "metadataStatus": "not-required",
        "runtimeStatus": runtime_status,
        "status": status,
        "runtimeRefreshRequired": runtime_status != "available",
        "reason": "Codex-provided Skill; Stage 0 does not download it",
    }


def _check_resource(
    roots: Stage0Roots,
    spec: ResourceSpec,
    scope: str,
    runtime_skill_names: set[str] | None,
    metadata_overlay: str | None,
) -> dict[str, Any]:
    entry = _resource_entry(spec)
    discovered = discover_skill(spec.skill_name, roots, scope=scope)
    paths = _cache_paths(roots, spec)
    if discovered:
        filesystem_status = "available"
        entry["discoveredAt"] = str(discovered)
    elif _cache_ready(roots, spec):
        filesystem_status = "cached-not-installed"
        entry["cachePath"] = str(paths["directory"])
    else:
        filesystem_status = "missing"
        entry["cachePath"] = str(paths["directory"])

    metadata_status = _metadata_status(roots, spec, scope, metadata_overlay)
    runtime_status = _runtime_status(
        spec.skill_name,
        filesystem_status,
        runtime_skill_names,
    )
    entry.update(
        filesystemStatus=filesystem_status,
        metadataStatus=metadata_status,
        runtimeStatus=runtime_status,
        status=_combined_status(filesystem_status, runtime_status, metadata_status),
        runtimeRefreshRequired=runtime_status in {"unverified", "missing", "refresh-required"},
    )
    return entry


def _confirm(resources: list[ResourceSpec]) -> bool:
    print("Stage 0이 다음 고정 외부 자원을 다운로드하거나 설치할 수 있습니다:")
    for spec in resources:
        print(f"- {spec.skill_name}: {spec.repository}@{spec.ref} ({spec.archive_sha256})")
    answer = input("계속하시겠습니까? [y/N] ").strip().lower()
    return answer in {"y", "yes"}


def _render_report(report: dict[str, Any]) -> str:
    lines = [
        "# Education Web App Redesign — Stage 0 보고서",
        "",
        f"- 생성 시각(UTC): `{report['generatedAt']}`",
        f"- 모드: `{report['mode']}`",
        f"- 설치 범위: `{report['scope']}`",
        f"- 프로젝트: `{report['projectRoot']}`",
        f"- 관찰한 런타임 Skill 목록: `{', '.join(report['runtimeSkillsObserved']) if report.get('runtimeSkillsObserved') is not None else 'unverified'}`",
        "",
        "| 자원 | 저장소/버전 | 아카이브 SHA-256 | 라이선스 | 파일 시스템 | 메타데이터 | 런타임 | 결과 | 런타임 갱신 | 경로/사유 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for resource in report["resources"]:
        source = f"{resource.get('repository', 'Codex-provided')}@{resource.get('ref', '-') }"
        archive_sha256 = resource.get("archiveSha256", "-")
        license_name = resource.get("license", {}).get("spdx", "-")
        location = resource.get("discoveredAt") or resource.get("cachePath") or ", ".join(
            resource.get("installed", [])
        ) or resource.get("reason", "-")
        lines.append(
            f"| `{resource['skillName']}` | `{source}` | `{archive_sha256}` | `{license_name}` | "
            f"`{resource.get('filesystemStatus', '-')}` | `{resource.get('metadataStatus', '-')}` | "
            f"`{resource.get('runtimeStatus', '-')}` | `{resource['status']}` | "
            f"`{'yes' if resource.get('runtimeRefreshRequired') else 'no'}` | `{location}` |"
        )
    pinned_resources = [resource for resource in report["resources"] if resource.get("archiveUrl")]
    if pinned_resources:
        lines.extend(["", "## 고정 자원 상세", ""])
        for resource in pinned_resources:
            license_url = resource.get("license", {}).get("url", "-")
            lines.append(
                f"- `{resource['skillName']}` archive: `{resource['archiveUrl']}`; "
                f"license: `{license_url}`"
            )
    if report.get("warnings"):
        lines.extend(["", "## 경고", ""])
        lines.extend(f"- {warning}" for warning in report["warnings"])
    lines.extend(
        [
            "",
            "## 안전 경계",
            "",
            "- 이 단계는 외부 문서와 실행 자원을 설치할 뿐, 원격 스크립트·대상 앱의 패키지 설치·앱 코드를 실행하지 않습니다.",
            "- 기존 Skill 파일은 덮어쓰지 않습니다. 충돌은 설치 중단으로 기록합니다.",
            "- 새 Skill이 설치되면 현재 Codex 프로세스의 탐색 목록 갱신 또는 재시작 후 하위 Skill 호출을 다시 확인해야 합니다.",
        ]
    )
    return "\n".join(lines) + "\n"


def run_stage0(
    manifest_path: Path | str,
    mode: str = "check",
    scope: str = "user",
    project_root: Path | str | None = None,
    codex_home: Path | str | None = None,
    agents_home: Path | str | None = None,
    cache_root: Path | str | None = None,
    offline: bool = False,
    yes: bool = False,
    report_path: Path | str | None = None,
    runtime_skill_names: Iterable[str] | None = None,
    downloader: Callable[..., None] = download_archive,
    confirmer: Callable[[list[ResourceSpec]], bool] = _confirm,
) -> tuple[int, dict[str, Any]]:
    """Run Stage 0 and return ``(exit_code, machine-readable-report)``."""

    manifest_file = Path(manifest_path).expanduser().resolve()
    manifest = load_manifest(manifest_file)
    roots = resolve_roots(project_root, codex_home, agents_home, cache_root)
    observed_runtime = _normalise_runtime_skill_names(runtime_skill_names)
    metadata_overlays = {
        spec.resource_id: _load_metadata_overlay(manifest_file, spec)
        for spec in manifest.resources
    }
    report: dict[str, Any] = {
        "generatedAt": _now(),
        "mode": mode,
        "scope": scope,
        "projectRoot": str(roots.project_root),
        "runtimeSkillsObserved": (
            sorted(observed_runtime) if observed_runtime is not None else None
        ),
        "resources": [],
        "warnings": [],
    }
    if mode == "check":
        report["resources"] = [
            _check_resource(
                roots,
                spec,
                scope,
                observed_runtime,
                metadata_overlays[spec.resource_id],
            )
            for spec in manifest.resources
        ]
        report["resources"].append(_imagegen_entry(observed_runtime))
        exit_code = EXIT_OK if all(_resource_ready(item) for item in report["resources"]) else EXIT_NEEDS_ACTION
    elif mode == "install":
        missing = [
            spec
            for spec in manifest.resources
            if not _all_scope_skills_available(roots, spec, scope)
            or _metadata_status(
                roots,
                spec,
                scope,
                metadata_overlays[spec.resource_id],
            )
            not in {"available", "not-required"}
        ]
        if missing and not offline and not yes and not confirmer(missing):
            report["warnings"].append("사용자 확인이 없어 다운로드·설치를 취소했습니다.")
            for spec in manifest.resources:
                report["resources"].append(
                    _check_resource(
                        roots,
                        spec,
                        scope,
                        observed_runtime,
                        metadata_overlays[spec.resource_id],
                    )
                )
            report["resources"].append(_imagegen_entry(observed_runtime))
            exit_code = EXIT_NEEDS_ACTION
        else:
            exit_code = EXIT_OK
            for spec in manifest.resources:
                entry = _resource_entry(spec)
                try:
                    overlay = metadata_overlays[spec.resource_id]
                    discovered = (
                        discover_skill(spec.skill_name, roots, scope=scope)
                        if _all_scope_skills_available(roots, spec, scope)
                        else None
                    )
                    if discovered:
                        metadata_installed, metadata_warnings = _ensure_metadata_overlay(
                            roots, spec, scope, overlay
                        )
                        entry.update(
                            filesystemStatus="available",
                            metadataStatus=_metadata_status(roots, spec, scope, overlay),
                            discoveredAt=str(discovered),
                            metadataInstalled=metadata_installed,
                        )
                        report["warnings"].extend(metadata_warnings)
                        runtime_status = _runtime_status(
                            spec.skill_name,
                            "available",
                            observed_runtime,
                            freshly_installed=bool(metadata_installed),
                        )
                        entry.update(
                            runtimeStatus=runtime_status,
                            status=(
                                "metadata-installed"
                                if metadata_installed
                                else _combined_status(
                                    "available",
                                    runtime_status,
                                    entry["metadataStatus"],
                                )
                            ),
                            runtimeRefreshRequired=runtime_status
                            in {"unverified", "missing", "refresh-required"},
                        )
                    else:
                        paths = _build_cache(roots, manifest, spec, offline, downloader)
                        installed, warnings = _install_payload(
                            paths["payload"],
                            roots,
                            spec,
                            scope,
                            metadata_overlay=overlay,
                        )
                        filesystem_status = "installed" if installed else "available-preserved"
                        runtime_status = _runtime_status(
                            spec.skill_name,
                            filesystem_status,
                            observed_runtime,
                            freshly_installed=bool(installed),
                        )
                        entry.update(
                            status="installed" if installed else "available-preserved",
                            filesystemStatus=filesystem_status,
                            metadataStatus=_metadata_status(roots, spec, scope, overlay),
                            runtimeStatus=runtime_status,
                            cachePath=str(paths["directory"]),
                            installed=installed,
                            runtimeRefreshRequired=True,
                        )
                        report["warnings"].extend(warnings)
                except Stage0SecurityError as exc:
                    entry.update(
                        status="security-error",
                        reason=str(exc),
                        runtimeRefreshRequired=False,
                    )
                    exit_code = EXIT_SECURITY
                except (Stage0Error, Stage0ArchiveError, OSError, ManifestError) as exc:
                    entry.update(status="needs-action", reason=str(exc), runtimeRefreshRequired=False)
                    if exit_code == EXIT_OK:
                        exit_code = EXIT_NEEDS_ACTION
                report["resources"].append(entry)
            report["resources"].append(_imagegen_entry(observed_runtime))
            if exit_code == EXIT_OK and not all(
                _resource_ready(item) for item in report["resources"]
            ):
                exit_code = EXIT_NEEDS_ACTION
    else:
        raise ValueError(f"unsupported Stage 0 mode: {mode}")

    report["exitCode"] = exit_code
    if report_path:
        target = Path(report_path).expanduser()
    else:
        target = roots.project_root / "work" / "education-webapp-redesign-stage0-report.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_render_report(report), encoding="utf-8")
    report["reportPath"] = str(target.resolve())
    return exit_code, report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "references" / "stage-0-resources.json",
    )
    parser.add_argument("--mode", choices=("check", "install"), default="check")
    parser.add_argument("--scope", choices=("user", "project"), default="user")
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--agents-home", type=Path)
    parser.add_argument("--cache-root", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--yes", action="store_true", help="confirm downloads and installation")
    parser.add_argument("--report", type=Path)
    parser.add_argument(
        "--runtime-skill",
        action="append",
        dest="runtime_skills",
        help="exact Skill name observed in the current Codex runtime; repeat for each name",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        exit_code, report = run_stage0(
            manifest_path=args.manifest,
            mode=args.mode,
            scope=args.scope,
            project_root=args.project_root,
            codex_home=args.codex_home,
            agents_home=args.agents_home,
            cache_root=args.cache_root,
            offline=args.offline,
            yes=args.yes,
            report_path=args.report,
            runtime_skill_names=args.runtime_skills,
        )
    except (ManifestError, ValueError, OSError) as exc:
        print(f"Stage 0 실패: {exc}")
        return EXIT_NEEDS_ACTION
    print(f"Stage 0 결과: exit={exit_code}, 보고서={report['reportPath']}")
    return exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
