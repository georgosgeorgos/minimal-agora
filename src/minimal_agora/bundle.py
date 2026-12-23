"""Reproducible, self-verifying research bundle packager for minimal-agora.

Packages a simulation run or parameter sweep directory into a portable ZIP
archive with strict path/symlink containment and a cryptographic
``repro_manifest.json`` (timestamps, versions, scenario SHA-256, and per-file
SHA-256 checksums), plus an offline integrity verifier.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import stat
import tempfile
import zipfile
import zlib
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath
from typing import Any

_MANIFEST_NAME = "repro_manifest.json"
_FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
_CHUNK_SIZE = 65_536
_MAX_MANIFEST_BYTES = 2 * 1024 * 1024  # 2 MiB
_MAX_MEMBER_BYTES = 256 * 1024 * 1024  # 256 MiB

_CURATED_FILENAMES = frozenset(
    {
        "brief.md",
        "dashboard.html",
        "explorer.html",
        "comparison_dashboard.html",
        "sweep_summary.json",
        "sweep_summary.md",
        "index.html",
        "report.json",
        "scenario.yaml",
        "scenario.yml",
        "config.yaml",
        "config.yml",
        "config.json",
    }
)

_PLOT_SUFFIXES = frozenset({".png", ".svg"})


class BundleSizeLimitError(ValueError):
    """Raised when bundle source inputs exceed the configured uncompressed byte cap."""


def _get_package_version() -> str:
    try:
        return version("minimal-agora")
    except (PackageNotFoundError, ImportError):
        return "0.0.0-dev"


def _is_safe_arcname(name: str) -> bool:
    """Return True iff ``name`` is a normalized, relative, zip-slip-safe POSIX path."""
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        return False
    if name.endswith("/"):
        return False
    parts = name.split("/")
    if any(not p or p in (".", "..") or p.startswith(".") for p in parts):
        return False
    if ":" in parts[0]:
        return False
    return str(PurePosixPath(*parts)) == name


def _is_contained_regular_file(path: Path, root_resolved: Path) -> bool:
    """Return True iff ``path`` is a real non-symlink file strictly inside ``root_resolved``."""
    if path.is_symlink():
        return False
    cur = path
    while True:
        if cur.is_symlink():
            return False
        if cur.resolve() == root_resolved:
            break
        parent = cur.parent
        if parent == cur:
            return False
        cur = parent
    try:
        resolved = path.resolve()
    except OSError:
        return False
    if not resolved.is_relative_to(root_resolved):
        return False
    return resolved.is_file()


def _collect_dir_artifacts(
    target_dir: Path,
    root_resolved: Path,
    prefix: str,
    *,
    include_trajectories: bool = False,
) -> list[tuple[str, Path]]:
    """Collect curated research artifacts from ``target_dir`` with strict containment."""
    collected: list[tuple[str, Path]] = []
    for entry in sorted(target_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".") or entry.is_symlink():
            continue
        if entry.is_file():
            if entry.name in _CURATED_FILENAMES and _is_contained_regular_file(
                entry, root_resolved
            ):
                collected.append((f"{prefix}{entry.name}", entry))
        elif entry.is_dir() and entry.name == "plots":
            for plot in sorted(entry.iterdir(), key=lambda p: p.name):
                if (
                    not plot.name.startswith(".")
                    and not plot.is_symlink()
                    and plot.suffix.lower() in _PLOT_SUFFIXES
                    and _is_contained_regular_file(plot, root_resolved)
                ):
                    collected.append((f"{prefix}plots/{plot.name}", plot))
        elif (
            include_trajectories
            and entry.is_dir()
            and entry.name.startswith("trajectory_")
            and not entry.is_symlink()
        ):
            traj_file = entry / "trajectory.json"
            if _is_contained_regular_file(traj_file, root_resolved):
                collected.append((f"{prefix}{entry.name}/trajectory.json", traj_file))
    return collected


def _discover_bundle_files(
    source_dir: Path,
    *,
    include_trajectories: bool = False,
) -> list[tuple[str, Path]]:
    """Discover all safe, curated files to include in a research bundle."""
    root_resolved = source_dir.resolve()
    files = _collect_dir_artifacts(
        source_dir,
        root_resolved,
        prefix="",
        include_trajectories=include_trajectories,
    )

    for child in sorted(source_dir.iterdir(), key=lambda p: p.name):
        if (
            child.name.startswith(".")
            or child.name == "plots"
            or child.name.startswith("trajectory_")
            or child.is_symlink()
            or not child.is_dir()
        ):
            continue
        try:
            child_resolved = child.resolve()
        except OSError:
            continue
        if not child_resolved.is_relative_to(root_resolved):
            continue
        child_files = _collect_dir_artifacts(
            child,
            root_resolved,
            prefix=f"{child.name}/",
            include_trajectories=include_trajectories,
        )
        files.extend(child_files)

    deduped: dict[str, Path] = {}
    for arcname, path in files:
        if arcname == _MANIFEST_NAME or not _is_safe_arcname(arcname):
            continue
        deduped[arcname] = path

    return sorted(deduped.items(), key=lambda kv: kv[0])


def _select_scenario_entry(manifest_files: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """Select the primary scenario/config file hash for ``repro_manifest.json``."""
    by_path = {entry["path"]: entry["sha256"] for entry in manifest_files}
    for candidate in ("scenario.yaml", "scenario.yml", "config.yaml", "config.yml", "config.json"):
        if candidate in by_path:
            return candidate, by_path[candidate]
    if "sweep_summary.json" in by_path:
        return "sweep_summary.json", by_path["sweep_summary.json"]
    return None, None


def _stream_file_into_zip(
    zf: zipfile.ZipFile,
    arcname: str,
    file_path: Path,
    *,
    remaining_bytes: int | None = None,
) -> tuple[int, str]:
    """Open ``file_path`` with ``O_NOFOLLOW``, stream into ``zf``, and return ``(size, sha256)``."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(file_path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Refusing to bundle non-regular file: {file_path}")
        if remaining_bytes is not None and st.st_size > remaining_bytes:
            raise BundleSizeLimitError("Bundle input exceeds maximum size limit")
        info = zipfile.ZipInfo(filename=arcname, date_time=_FIXED_ZIP_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        hasher = hashlib.sha256()
        total_size = 0
        with os.fdopen(fd, "rb") as src:
            fd = -1  # ownership transferred to src
            with zf.open(info, mode="w") as dst:
                while True:
                    chunk = src.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if remaining_bytes is not None and total_size > remaining_bytes:
                        raise BundleSizeLimitError("Bundle input exceeds maximum size limit")
                    hasher.update(chunk)
                    dst.write(chunk)
        return total_size, hasher.hexdigest()
    finally:
        if fd >= 0:
            os.close(fd)


def create_research_bundle(
    source_dir: Path,
    output_path: Path | None = None,
    *,
    include_trajectories: bool = False,
    max_uncompressed_bytes: int | None = None,
) -> dict[str, Any]:
    """Package ``source_dir`` into a verified ZIP archive with ``repro_manifest.json``."""
    source_dir = Path(source_dir)
    if not source_dir.exists() or not source_dir.is_dir():
        raise ValueError(f"Source directory not found: {source_dir}")
    if source_dir.is_symlink():
        raise ValueError(f"Refusing to bundle symlink directory: {source_dir}")

    root_resolved = source_dir.resolve()
    default_name = root_resolved.name or "bundle"
    out_path = Path(output_path) if output_path is not None else Path(f"{default_name}.zip")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_resolved = out_path.resolve()
    if out_resolved.is_relative_to(root_resolved):
        raise ValueError(f"Output archive must be placed outside source directory: {out_path}")

    discovered = _discover_bundle_files(
        source_dir,
        include_trajectories=include_trajectories,
    )
    if not discovered:
        raise ValueError(f"No bundleable research artifacts found in {source_dir}")

    manifest_files: list[dict[str, Any]] = []
    arc_set = {arc for arc, _ in discovered}
    if "sweep_summary.json" in arc_set:
        bundle_type = "sweep"
    elif {"report.json", "dashboard.html", "brief.md"} & arc_set:
        bundle_type = "run"
    else:
        bundle_type = "hub"

    # Atomic write using the open mkstemp descriptor (no close-then-reopen TOCTOU)
    fd, tmp_name = tempfile.mkstemp(dir=out_path.parent, suffix=".zip.tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            fd = -1  # ownership transferred to tmp_file
            with zipfile.ZipFile(tmp_file, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                cumulative_bytes = 0
                for arcname, file_path in discovered:
                    remaining = (
                        max_uncompressed_bytes - cumulative_bytes
                        if max_uncompressed_bytes is not None
                        else None
                    )
                    size, digest = _stream_file_into_zip(
                        zf,
                        arcname,
                        file_path,
                        remaining_bytes=remaining,
                    )
                    cumulative_bytes += size
                    manifest_files.append(
                        {
                            "path": arcname,
                            "size": size,
                            "sha256": digest,
                        }
                    )

                scenario_file, scenario_sha256 = _select_scenario_entry(manifest_files)
                manifest: dict[str, Any] = {
                    "schema_version": "1.0",
                    "created_at": datetime.now(UTC).isoformat(),
                    "bundle_type": bundle_type,
                    "source_name": default_name,
                    "minimal_agora_version": _get_package_version(),
                    "python_version": platform.python_version(),
                    "scenario_file": scenario_file,
                    "scenario_sha256": scenario_sha256,
                    "file_count": len(manifest_files),
                    "files": manifest_files,
                }
                manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
                m_info = zipfile.ZipInfo(filename=_MANIFEST_NAME, date_time=_FIXED_ZIP_TIME)
                m_info.compress_type = zipfile.ZIP_DEFLATED
                m_info.external_attr = 0o644 << 16
                zf.writestr(m_info, manifest_bytes)
        os.replace(tmp_path, out_path)
    except Exception:
        if fd >= 0:
            os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise

    return {
        "archive": str(out_path),
        "bundle_type": bundle_type,
        "file_count": len(manifest_files),
        "archive_size_bytes": out_path.stat().st_size,
        "scenario_file": scenario_file,
        "scenario_sha256": scenario_sha256,
        "manifest": manifest,
    }


def _stream_hash_zip_member(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_bytes: int = _MAX_MEMBER_BYTES,
) -> tuple[int, str]:
    """Stream-read a ZIP member with a byte limit and return ``(size, sha256)``."""
    hasher = hashlib.sha256()
    total = 0
    with zf.open(info, mode="r") as member:
        while True:
            chunk = member.read(_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"Archive member exceeds {max_bytes} byte safety limit")
            hasher.update(chunk)
    return total, hasher.hexdigest()


def _read_bounded_zip_member(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_bytes: int = _MAX_MANIFEST_BYTES,
) -> bytes:
    chunks: list[bytes] = []
    total = 0
    with zf.open(info, mode="r") as member:
        while True:
            chunk = member.read(_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"Manifest exceeds {max_bytes} byte safety limit")
            chunks.append(chunk)
    return b"".join(chunks)


def verify_research_bundle(archive_path: Path) -> dict[str, Any]:
    """Verify integrity, safety, and SHA-256 checksums of a research bundle ZIP."""
    archive_path = Path(archive_path)
    errors: list[str] = []
    unsafe_entries: list[str] = []
    missing_files: list[str] = []
    mismatched_files: list[dict[str, Any]] = []
    unexpected_files: list[str] = []
    manifest: dict[str, Any] | None = None
    checked_files = 0

    if not archive_path.is_file():
        return {
            "valid": False,
            "archive": str(archive_path),
            "checked_files": 0,
            "missing_files": [],
            "mismatched_files": [],
            "unexpected_files": [],
            "unsafe_entries": [],
            "errors": [f"Bundle archive not found: {archive_path}"],
            "manifest": None,
        }

    try:
        zf_ctx = zipfile.ZipFile(archive_path, mode="r")
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        return {
            "valid": False,
            "archive": str(archive_path),
            "checked_files": 0,
            "missing_files": [],
            "mismatched_files": [],
            "unexpected_files": [],
            "unsafe_entries": [],
            "errors": [f"Invalid or unreadable ZIP archive ({archive_path}): {exc}"],
            "manifest": None,
        }

    with zf_ctx as zf:
        seen_names: set[str] = set()
        info_by_name: dict[str, zipfile.ZipInfo] = {}

        for info in zf.infolist():
            name = info.filename
            orig = info.orig_filename
            if name in seen_names:
                errors.append(f"Duplicate archive entry: {name}")
            seen_names.add(name)
            info_by_name[name] = info

            if orig != name or not _is_safe_arcname(orig) or not _is_safe_arcname(name):
                unsafe_entries.append(orig)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                unsafe_entries.append(orig)

        if _MANIFEST_NAME not in info_by_name:
            errors.append(f"Missing {_MANIFEST_NAME} in archive")
        else:
            raw_manifest: Any = None
            manifest_loaded = False
            try:
                manifest_raw_bytes = _read_bounded_zip_member(
                    zf, info_by_name[_MANIFEST_NAME], max_bytes=_MAX_MANIFEST_BYTES
                )
                raw_manifest = json.loads(manifest_raw_bytes.decode("utf-8"))
                manifest_loaded = True
            except (
                OSError,
                UnicodeDecodeError,
                json.JSONDecodeError,
                zipfile.BadZipFile,
                RuntimeError,
                NotImplementedError,
                zlib.error,
                ValueError,
            ) as exc:
                errors.append(f"Failed to parse {_MANIFEST_NAME}: {exc}")

            if manifest_loaded and not isinstance(raw_manifest, dict):
                errors.append(f"{_MANIFEST_NAME} must be a JSON object")
            elif manifest_loaded and isinstance(raw_manifest, dict):
                manifest = raw_manifest
                for req_field in ("schema_version", "created_at", "bundle_type"):
                    if not isinstance(manifest.get(req_field), str) or not manifest[req_field]:
                        errors.append(f"{_MANIFEST_NAME} missing required field {req_field!r}")

                raw_files = manifest.get("files")
                if not isinstance(raw_files, list) or not raw_files:
                    errors.append(f"{_MANIFEST_NAME} missing non-empty 'files' list")
                else:
                    expected_paths: set[str] = set()
                    recorded_hashes: dict[str, str] = {}
                    for idx, entry in enumerate(raw_files):
                        if not isinstance(entry, dict):
                            errors.append(f"Manifest entry #{idx} is not an object")
                            continue
                        path = entry.get("path")
                        exp_sha = entry.get("sha256")
                        exp_size = entry.get("size")
                        if (
                            not isinstance(path, str)
                            or not isinstance(exp_sha, str)
                            or not isinstance(exp_size, int)
                            or isinstance(exp_size, bool)
                            or exp_size < 0
                        ):
                            errors.append(f"Manifest entry #{idx} has invalid fields")
                            continue
                        if not _is_safe_arcname(path) or path == _MANIFEST_NAME:
                            unsafe_entries.append(path)
                            continue
                        if path in expected_paths:
                            errors.append(f"Duplicate manifest entry: {path}")
                            continue
                        expected_paths.add(path)
                        recorded_hashes[path] = exp_sha

                        if path not in info_by_name:
                            missing_files.append(path)
                            continue
                        try:
                            actual_size, actual_sha = _stream_hash_zip_member(
                                zf, info_by_name[path], max_bytes=_MAX_MEMBER_BYTES
                            )
                        except (
                            OSError,
                            zipfile.BadZipFile,
                            RuntimeError,
                            NotImplementedError,
                            zlib.error,
                            ValueError,
                        ) as exc:
                            errors.append(f"Failed to read {path}: {exc}")
                            continue
                        checked_files += 1
                        if actual_size != exp_size or actual_sha != exp_sha:
                            mismatched_files.append(
                                {
                                    "path": path,
                                    "expected_size": exp_size,
                                    "actual_size": actual_size,
                                    "expected_sha256": exp_sha,
                                    "actual_sha256": actual_sha,
                                }
                            )

                    for name in sorted(seen_names):
                        if name != _MANIFEST_NAME and name not in expected_paths:
                            unexpected_files.append(name)

                    declared_count = manifest.get("file_count")
                    if (
                        not isinstance(declared_count, int)
                        or isinstance(declared_count, bool)
                        or declared_count != len(expected_paths)
                    ):
                        errors.append(
                            f"Manifest file_count mismatch: declared {declared_count!r}, "
                            f"found {len(expected_paths)}"
                        )

                    scen_file = manifest.get("scenario_file")
                    scen_sha = manifest.get("scenario_sha256")
                    if (scen_file is None) != (scen_sha is None):
                        errors.append(
                            "Manifest scenario_file and scenario_sha256 must both be set or both null"
                        )
                    elif scen_file is not None:
                        if not isinstance(scen_file, str) or not isinstance(scen_sha, str):
                            errors.append(
                                "Manifest scenario_file and scenario_sha256 must be strings"
                            )
                        elif scen_file not in recorded_hashes:
                            errors.append(f"Manifest scenario_file {scen_file!r} not in files list")
                        elif recorded_hashes[scen_file] != scen_sha:
                            errors.append(
                                f"Manifest scenario_sha256 does not match {scen_file!r} checksum"
                            )

    if unsafe_entries:
        errors.append(f"Unsafe archive entries detected: {', '.join(sorted(set(unsafe_entries)))}")
    if missing_files:
        errors.append(f"Missing {len(missing_files)} manifest file(s)")
    if mismatched_files:
        errors.append(f"Checksum/size mismatch on {len(mismatched_files)} file(s)")
    if unexpected_files:
        errors.append(f"Unexpected unmanifested file(s): {', '.join(unexpected_files)}")

    return {
        "valid": not errors,
        "archive": str(archive_path),
        "checked_files": checked_files,
        "missing_files": missing_files,
        "mismatched_files": mismatched_files,
        "unexpected_files": unexpected_files,
        "unsafe_entries": sorted(set(unsafe_entries)),
        "errors": errors,
        "manifest": manifest,
    }
