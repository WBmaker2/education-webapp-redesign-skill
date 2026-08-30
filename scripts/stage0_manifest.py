"""Manifest parsing and untrusted-path validation for Stage 0 resources."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any, Iterable
from urllib.parse import urlparse


class ManifestError(ValueError):
    """Raised when a Stage 0 manifest is invalid or unsafe."""


_SHA1 = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RESOURCE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class ResourceSpec:
    resource_id: str
    skill_name: str
    repository: str
    ref: str
    archive_url: str
    archive_sha256: str
    source_prefix: str
    include: tuple[str, ...]
    required_files: tuple[str, ...]
    license_spdx: str
    license_url: str
    license_file: str
    notice_file: str | None
    metadata_overlay_file: str | None

    @classmethod
    def from_dict(cls, value: dict[str, Any], allowed_hosts: set[str]) -> "ResourceSpec":
        required = (
            "id",
            "skillName",
            "repository",
            "ref",
            "archiveUrl",
            "archiveSha256",
            "sourcePrefix",
            "include",
            "requiredFiles",
            "license",
        )
        missing = [key for key in required if key not in value]
        if missing:
            raise ManifestError(f"resource is missing keys: {', '.join(missing)}")

        resource_id = _string(value["id"], "resource id")
        skill_name = _string(value["skillName"], "skill name")
        if not _RESOURCE_ID.fullmatch(resource_id):
            raise ManifestError(f"invalid resource id: {resource_id!r}")
        if not _RESOURCE_ID.fullmatch(skill_name):
            raise ManifestError(f"invalid skill name: {skill_name!r}")

        repository = _string(value["repository"], "repository")
        if not _REPOSITORY.fullmatch(repository):
            raise ManifestError(f"invalid repository: {repository!r}")

        ref = _string(value["ref"], "ref")
        if not _SHA1.fullmatch(ref):
            raise ManifestError(f"ref must be a 40-character lowercase commit SHA: {ref!r}")

        archive_url = _string(value["archiveUrl"], "archive URL")
        parsed_url = urlparse(archive_url)
        if parsed_url.scheme != "https" or not parsed_url.hostname:
            raise ManifestError("archive URL must use HTTPS and include a host")
        if parsed_url.hostname not in allowed_hosts:
            raise ManifestError(f"archive host is not allow-listed: {parsed_url.hostname}")
        expected_suffix = f"/{repository}/tar.gz/{ref}"
        if not parsed_url.path.endswith(expected_suffix):
            raise ManifestError("archive URL must point to the declared repository and ref")

        archive_sha256 = _string(value["archiveSha256"], "archive SHA-256")
        if not _SHA256.fullmatch(archive_sha256):
            raise ManifestError("archiveSha256 must be a 64-character lowercase SHA-256")

        source_prefix = _safe_relative(_string(value["sourcePrefix"], "source prefix"), directory=True)
        include = _safe_list(value["include"], "include", allow_directories=True)
        required_files = _safe_list(value["requiredFiles"], "requiredFiles", allow_directories=False)
        if "SKILL.md" not in required_files:
            raise ManifestError("requiredFiles must include SKILL.md")

        license_value = value["license"]
        if not isinstance(license_value, dict):
            raise ManifestError("license must be an object")
        for key in ("spdx", "url", "file"):
            if key not in license_value:
                raise ManifestError(f"license is missing {key}")
        license_spdx = _string(license_value["spdx"], "license SPDX")
        license_url = _https_url(license_value["url"], "license URL")
        license_file = _safe_relative(_string(license_value["file"], "license file"))
        notice_file_value = license_value.get("noticeFile")
        notice_file = (
            _safe_relative(_string(notice_file_value, "license notice file"))
            if notice_file_value is not None
            else None
        )
        metadata_overlay_value = value.get("metadataOverlayFile")
        metadata_overlay_file = (
            _safe_relative(_string(metadata_overlay_value, "metadata overlay file"))
            if metadata_overlay_value is not None
            else None
        )
        return cls(
            resource_id=resource_id,
            skill_name=skill_name,
            repository=repository,
            ref=ref,
            archive_url=archive_url,
            archive_sha256=archive_sha256,
            source_prefix=source_prefix,
            include=tuple(include),
            required_files=tuple(required_files),
            license_spdx=license_spdx,
            license_url=license_url,
            license_file=license_file,
            notice_file=notice_file,
            metadata_overlay_file=metadata_overlay_file,
        )


@dataclass(frozen=True)
class Stage0Manifest:
    schema_version: int
    allowed_hosts: frozenset[str]
    resources: tuple[ResourceSpec, ...]


def _string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{label} must be a non-empty string")
    return value.strip()


def _https_url(value: Any, label: str) -> str:
    result = _string(value, label)
    parsed = urlparse(result)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ManifestError(f"{label} must use HTTPS and include a host")
    return result


def _safe_relative(value: str, directory: bool = False) -> str:
    if not value or value.startswith(('/', "\\")) or "\\" in value or "\x00" in value:
        raise ManifestError(f"unsafe relative path: {value!r}")
    core = value.rstrip("/") if directory else value
    if not core or any(part in ("", ".", "..") for part in core.split("/")):
        raise ManifestError(f"unsafe relative path: {value!r}")
    if directory and not value.endswith("/"):
        value += "/"
    if not directory and value.endswith("/"):
        raise ManifestError(f"file path must not end with '/': {value!r}")
    return value


def _safe_list(value: Any, label: str, allow_directories: bool) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ManifestError(f"{label} must be a non-empty list")
    result = []
    for item in value:
        if not isinstance(item, str):
            raise ManifestError(f"{label} entries must be strings")
        result.append(_safe_relative(item, directory=allow_directories and item.endswith("/")))
    if len(result) != len(set(result)):
        raise ManifestError(f"{label} contains duplicates")
    return result


def load_manifest(path: Path | str) -> Stage0Manifest:
    manifest_path = Path(path).expanduser().resolve()
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cannot read manifest {manifest_path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ManifestError("manifest root must be an object")
    if document.get("schemaVersion") != 1:
        raise ManifestError("schemaVersion must be 1")

    raw_hosts = document.get("allowedHosts", ["codeload.github.com"])
    if not isinstance(raw_hosts, list) or not raw_hosts:
        raise ManifestError("allowedHosts must be a non-empty list")
    allowed_hosts = set()
    for host in raw_hosts:
        if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.-]+", host):
            raise ManifestError(f"invalid allowed host: {host!r}")
        allowed_hosts.add(host.lower())

    raw_resources = document.get("resources")
    if not isinstance(raw_resources, list) or not raw_resources:
        raise ManifestError("resources must be a non-empty list")
    resources = tuple(ResourceSpec.from_dict(item, allowed_hosts) for item in raw_resources)
    resource_ids = [resource.resource_id for resource in resources]
    skill_names = [resource.skill_name for resource in resources]
    if len(resource_ids) != len(set(resource_ids)):
        raise ManifestError("resource ids must be unique")
    if len(skill_names) != len(set(skill_names)):
        raise ManifestError("skill names must be unique")
    return Stage0Manifest(1, frozenset(allowed_hosts), resources)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_tree(root: Path) -> dict[str, str]:
    """Return stable POSIX-relative file hashes for an extracted payload."""

    if not root.is_dir():
        return {}
    hashes: dict[str, str] = {}
    for file_path in sorted(root.rglob("*")):
        if file_path.is_symlink():
            raise ManifestError(f"symlink is not allowed in payload: {file_path}")
        if file_path.is_file():
            relative = file_path.relative_to(root).as_posix()
            hashes[relative] = sha256_file(file_path)
    return hashes


def member_relative_path(member_name: str, source_prefix: str) -> PurePosixPath | None:
    """Map an archive member to the selected source subtree, or return None."""

    if not isinstance(member_name, str) or not member_name or "\\" in member_name:
        raise ManifestError(f"unsafe archive member: {member_name!r}")
    if member_name.startswith("/") or "\x00" in member_name:
        raise ManifestError(f"unsafe archive member: {member_name!r}")
    raw_parts = member_name.split("/")
    if any(part in ("", ".", "..") for part in raw_parts):
        raise ManifestError(f"unsafe archive member: {member_name!r}")

    member_parts = tuple(raw_parts)
    prefix_parts = tuple(PurePosixPath(source_prefix.rstrip("/")).parts)
    for index in range(len(member_parts) - len(prefix_parts) + 1):
        if member_parts[index : index + len(prefix_parts)] == prefix_parts:
            remainder = member_parts[index + len(prefix_parts) :]
            if not remainder:
                return PurePosixPath(".")
            return PurePosixPath(*remainder)
    return None
