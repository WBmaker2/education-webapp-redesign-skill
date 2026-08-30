"""Safe archive download, extraction, and selected-payload assembly."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile
from typing import Iterable
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

try:
    from .stage0_manifest import ManifestError, ResourceSpec, member_relative_path, sha256_file, sha256_tree
except ImportError:  # pragma: no cover - supports direct script execution
    from stage0_manifest import ManifestError, ResourceSpec, member_relative_path, sha256_file, sha256_tree


class Stage0SecurityError(RuntimeError):
    """Raised when an archive or transport violates the Stage 0 security contract."""


class Stage0ArchiveError(RuntimeError):
    """Raised when a pinned archive cannot be materialized."""


MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
MAX_MEMBER_COUNT = 20_000
MAX_EXTRACTED_BYTES = 100 * 1024 * 1024


@dataclass(frozen=True)
class Payload:
    directory: Path
    file_hashes: dict[str, str]
    license_text: str


class _AllowListedRedirect(HTTPRedirectHandler):
    def __init__(self, allowed_hosts: set[str]):
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        hostname = urlparse(newurl).hostname
        if not hostname or hostname.lower() not in self.allowed_hosts:
            raise Stage0SecurityError(f"redirect host is not allow-listed: {hostname!r}")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def download_archive(
    url: str,
    destination: Path,
    expected_sha256: str,
    allowed_hosts: set[str],
    timeout: int = 30,
) -> None:
    """Download one pinned archive without executing anything from it."""

    destination.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix="download-", suffix=".tmp", dir=destination.parent
    )
    os.close(file_descriptor)
    temporary = Path(temporary_name)
    try:
        request = Request(url, headers={"User-Agent": "education-webapp-redesign-stage0/1"})
        opener = build_opener(_AllowListedRedirect({host.lower() for host in allowed_hosts}))
        with opener.open(request, timeout=timeout) as response, temporary.open("wb") as output:
            final_host = urlparse(response.geturl()).hostname
            if not final_host or final_host.lower() not in {host.lower() for host in allowed_hosts}:
                raise Stage0SecurityError(f"final download host is not allow-listed: {final_host!r}")
            declared_size = response.headers.get("Content-Length")
            if declared_size and int(declared_size) > MAX_DOWNLOAD_BYTES:
                raise Stage0SecurityError("archive exceeds the maximum download size")
            total = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise Stage0SecurityError("archive exceeds the maximum download size")
                output.write(chunk)
        if sha256_file(temporary) != expected_sha256:
            raise Stage0SecurityError("downloaded archive SHA-256 does not match the manifest")
        _install_immutable_file(temporary, destination)
    except (OSError, URLError, ValueError) as exc:
        raise Stage0ArchiveError(f"archive download failed: {exc}") from exc
    finally:
        if temporary.exists():
            temporary.unlink()


def _install_immutable_file(source: Path, destination: Path) -> None:
    if destination.exists():
        if sha256_file(destination) != sha256_file(source):
            raise Stage0SecurityError(f"refusing to overwrite a different file: {destination}")
        return
    os.replace(source, destination)


def _validate_members(archive: tarfile.TarFile, source_prefix: str) -> list[tarfile.TarInfo]:
    members = archive.getmembers()
    if len(members) > MAX_MEMBER_COUNT:
        raise Stage0SecurityError("archive contains too many members")
    selected: list[tarfile.TarInfo] = []
    extracted_bytes = 0
    for member in members:
        try:
            relative = member_relative_path(member.name, source_prefix)
        except ManifestError as exc:
            raise Stage0SecurityError(f"unsafe archive member: {member.name}") from exc
        if member.issym() or member.islnk() or member.isdev() or member.isfifo():
            # Unselected repository content is never extracted. A link or special
            # file inside the selected subtree is still a hard failure.
            if relative is not None:
                raise Stage0SecurityError(f"links and special files are not allowed: {member.name}")
            continue
        if not member.isdir() and not member.isfile():
            raise Stage0SecurityError(f"unsupported archive member type: {member.name}")
        if member.size < 0:
            raise Stage0SecurityError(f"negative archive member size: {member.name}")
        extracted_bytes += member.size
        if extracted_bytes > MAX_EXTRACTED_BYTES:
            raise Stage0SecurityError("archive expands beyond the maximum size")
        if relative is not None:
            selected.append(member)
    return selected


def _safe_destination(root: Path, member_name: str) -> Path:
    if "\\" in member_name or member_name.startswith("/"):
        raise Stage0SecurityError(f"unsafe archive member: {member_name}")
    parts = member_name.split("/")
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise Stage0SecurityError(f"unsafe archive member: {member_name}")
    destination = root.joinpath(*parts)
    try:
        destination.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise Stage0SecurityError(f"archive member escapes extraction root: {member_name}") from exc
    return destination


def extract_archive(archive_path: Path, extraction_root: Path, source_prefix: str) -> None:
    """Extract regular files/directories only, after validating every member."""

    extraction_root.mkdir(parents=True, exist_ok=False)
    try:
        with tarfile.open(archive_path, mode="r:*") as archive:
            members = _validate_members(archive, source_prefix)
            for member in members:
                destination = _safe_destination(extraction_root, member.name)
                if member.isdir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is None:
                    raise Stage0ArchiveError(f"cannot read archive member: {member.name}")
                with source, destination.open("wb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
    except tarfile.TarError as exc:
        raise Stage0ArchiveError(f"invalid tar archive: {exc}") from exc


def _find_source_root(extraction_root: Path, source_prefix: str) -> Path:
    prefix_parts = tuple(PurePosixPath(source_prefix.rstrip("/")).parts)
    candidates = []
    direct = extraction_root.joinpath(*prefix_parts)
    if direct.is_dir():
        candidates.append(direct)
    for child in extraction_root.iterdir():
        if child.is_dir():
            candidate = child.joinpath(*prefix_parts)
            if candidate.is_dir() and candidate not in candidates:
                candidates.append(candidate)
    if len(candidates) != 1:
        raise Stage0ArchiveError(
            f"expected one source subtree for {source_prefix!r}, found {len(candidates)}"
        )
    return candidates[0]


def _copy_file(source: Path, destination: Path) -> None:
    if source.is_symlink() or not source.is_file():
        raise Stage0SecurityError(f"selected payload contains a non-regular file: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _iter_files(directory: Path) -> Iterable[Path]:
    for item in sorted(directory.rglob("*")):
        if item.is_symlink():
            raise Stage0SecurityError(f"symlink is not allowed in payload: {item}")
        if item.is_file():
            yield item


def assemble_payload(
    extraction_root: Path,
    spec: ResourceSpec,
    payload_directory: Path,
    license_text: str,
) -> Payload:
    """Copy only manifest-selected files into an immutable cache payload."""

    source_root = _find_source_root(extraction_root, spec.source_prefix)
    payload_directory.mkdir(parents=True, exist_ok=False)
    for include in spec.include:
        relative = PurePosixPath(include.rstrip("/"))
        source = source_root.joinpath(*relative.parts)
        if include.endswith("/"):
            if not source.is_dir():
                raise Stage0ArchiveError(f"manifest directory is missing: {include}")
            for file_path in _iter_files(source):
                target_relative = file_path.relative_to(source_root)
                _copy_file(file_path, payload_directory / target_relative)
        else:
            if not source.is_file():
                raise Stage0ArchiveError(f"manifest file is missing: {include}")
            _copy_file(source, payload_directory / relative)

    for required in spec.required_files:
        if not (payload_directory / required).is_file():
            raise Stage0ArchiveError(f"required payload file is missing: {required}")
    return Payload(payload_directory, sha256_tree(payload_directory), license_text)


def _archive_path_matches(member_name: str, relative_path: str) -> bool:
    """Match a file under the archive's single generated top-level directory."""

    member_parts = tuple(member_name.split("/"))
    target_parts = tuple(PurePosixPath(relative_path).parts)
    return member_parts[-len(target_parts) :] == target_parts and len(member_parts) in (
        len(target_parts),
        len(target_parts) + 1,
    )


def read_declared_file(archive_path: Path, spec: ResourceSpec, relative_path: str) -> str:
    """Read one declared root-level text file directly from the archive."""

    try:
        with tarfile.open(archive_path, mode="r:*") as archive:
            _validate_members(archive, spec.source_prefix)
            candidates = [
                member
                for member in archive.getmembers()
                if member.isfile() and _archive_path_matches(member.name, relative_path)
            ]
            if len(candidates) != 1:
                raise Stage0ArchiveError(
                    f"declared archive file is ambiguous or missing: {relative_path}"
                )
            source = archive.extractfile(candidates[0])
            if source is None:
                raise Stage0ArchiveError(f"cannot read archive file: {relative_path}")
            with source:
                return source.read().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Stage0ArchiveError(f"archive file is not UTF-8: {relative_path}") from exc
    except tarfile.TarError as exc:
        raise Stage0ArchiveError(f"invalid tar archive: {exc}") from exc


def read_license(archive_path: Path, spec: ResourceSpec) -> str:
    return read_declared_file(archive_path, spec, spec.license_file)
