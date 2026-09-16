"""Standard-library-only runtime preflight for P4-014A.

This module is loaded by file path before the project package or its dependencies
are importable.  Keep every import in this module in the Python standard library.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import importlib.machinery
import importlib.metadata
import json
import os
import platform
import re
import stat
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

P4_014A_PYCACHE_PREFIX = "/dev/null/warehouse-vpc-p4-014a-pycache"
_PROJECT_MANIFEST_FD = "WAREHOUSE_VPC_P4_014A_PROJECT_MANIFEST_FD"
_PROJECT_MANIFEST_OBJECT_ID = "WAREHOUSE_VPC_P4_014A_PROJECT_MANIFEST_OBJECT_ID"
RUNNER_DISTRIBUTIONS = (
    "annotated-types",
    "psutil",
    "pydantic",
    "pydantic-core",
    "PyYAML",
    "rfc8785",
    "typing-extensions",
    "typing-inspection",
)
RUNNER_FIXED_PATHS = tuple(
    PurePosixPath(value)
    for value in (
        "pyproject.toml",
        "uv.lock",
        "scripts/phase4_qualify_development_evaluation.zsh",
        "scripts/phase4_qualify_development_evaluation.py",
    )
)
_MAX_RUNNER_FILE_BYTES = 4 * 1024 * 1024
_MAX_DEPENDENCY_FILE_BYTES = 64 * 1024 * 1024
_MAX_DEPENDENCY_MANIFEST_BYTES = 8 * 1024 * 1024
_MAX_STDLIB_BYTES = 512 * 1024 * 1024
_MAX_STDLIB_FILES = 10_000
_CANONICAL_NAME = re.compile(r"[-_.]+")
_IMPORTABLE_SUFFIXES = tuple(
    dict.fromkeys((".py", ".pyc", ".pyo", *importlib.machinery.EXTENSION_SUFFIXES))
)


class DevelopmentEvaluationPreflightError(ValueError):
    """The exact P4-014A source/runtime identity could not be established."""


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _signature(value: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_nlink,
    )


def _stable_file(
    path: Path,
    *,
    maximum_bytes: int,
    label: str,
    require_owner: bool,
    allow_empty: bool = False,
) -> bytes:
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(f"{label} is unavailable") from error
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink < 1
            or before.st_mode & 0o022
            or before.st_size > maximum_bytes
            or (require_owner and before.st_uid != os.geteuid())
            or (not allow_empty and before.st_size == 0)
        ):
            raise DevelopmentEvaluationPreflightError(f"{label} is unsafe")
        chunks: list[bytes] = []
        total = 0
        while total <= maximum_bytes:
            chunk = os.read(descriptor, min(1024 * 1024, maximum_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        after = os.fstat(descriptor)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(f"{label} could not be read") from error
    finally:
        os.close(descriptor)
    try:
        current = path.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(f"{label} changed") from error
    payload = b"".join(chunks)
    if (
        len(payload) != before.st_size
        or len(payload) > maximum_bytes
        or len({_signature(before), _signature(after), _signature(current)}) != 1
    ):
        raise DevelopmentEvaluationPreflightError(f"{label} changed while read")
    return payload


def canonical_repository_root(repository_root: Path) -> Path:
    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise DevelopmentEvaluationPreflightError("P4-014A repository root is invalid")
    try:
        root = repository_root.resolve(strict=True)
        value = root.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A repository root is unavailable"
        ) from error
    if (
        root != repository_root
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.geteuid()
        or value.st_mode & 0o022
    ):
        raise DevelopmentEvaluationPreflightError("P4-014A repository root is unsafe")
    return root


def canonical_dependency_root(repository_root: Path) -> Path:
    root = canonical_repository_root(repository_root)
    dependency_root = (
        root
        / ".venv"
        / "lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages"
    )
    try:
        resolved = dependency_root.resolve(strict=True)
        value = dependency_root.stat(follow_symlinks=False)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A dependency runtime is unavailable"
        ) from error
    if (
        resolved != dependency_root
        or dependency_root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.geteuid()
        or value.st_mode & 0o022
    ):
        raise DevelopmentEvaluationPreflightError("P4-014A dependency runtime is unsafe")
    return dependency_root


def _runner_source_paths(repository_root: Path) -> tuple[PurePosixPath, ...]:
    source_root = repository_root / "src" / "warehouse_vpc"
    try:
        paths = tuple(
            PurePosixPath(path.relative_to(repository_root).as_posix())
            for path in sorted(source_root.rglob("*.py"))
        )
    except (OSError, ValueError) as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A source inventory is unavailable"
        ) from error
    if not paths:
        raise DevelopmentEvaluationPreflightError("P4-014A source inventory is empty")
    return tuple(dict.fromkeys((*RUNNER_FIXED_PATHS, *paths)))


def _runner_file(repository_root: Path, relative: PurePosixPath) -> bytes:
    path = repository_root.joinpath(*relative.parts)
    try:
        resolved = path.resolve(strict=True)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError("P4-014A runner source is unavailable") from error
    if resolved != path or path.is_symlink():
        raise DevelopmentEvaluationPreflightError("P4-014A runner source is not canonical")
    return _stable_file(
        path,
        maximum_bytes=_MAX_RUNNER_FILE_BYTES,
        label="P4-014A runner source",
        require_owner=True,
        allow_empty=True,
    )


def _normalized_distribution_name(value: str) -> str:
    return _CANONICAL_NAME.sub("-", value).casefold()


def _find_distribution(name: str, dependency_root: Path) -> importlib.metadata.Distribution:
    expected = _normalized_distribution_name(name)
    matches = []
    try:
        distributions = importlib.metadata.distributions(path=[os.fspath(dependency_root)])
        for distribution in distributions:
            observed = distribution.metadata.get("Name")
            if isinstance(observed, str) and _normalized_distribution_name(observed) == expected:
                matches.append(distribution)
    except (OSError, ValueError) as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A dependency metadata is unavailable"
        ) from error
    if len(matches) != 1:
        raise DevelopmentEvaluationPreflightError("P4-014A dependency identity is ambiguous")
    return matches[0]


def _relative_dependency_path(
    distribution: importlib.metadata.Distribution,
    package_path: importlib.metadata.PackagePath,
    dependency_root: Path,
) -> tuple[PurePosixPath, Path]:
    relative = PurePosixPath(str(package_path))
    if relative.is_absolute() or ".." in relative.parts:
        raise DevelopmentEvaluationPreflightError("P4-014A dependency path is invalid")
    try:
        installed = Path(str(distribution.locate_file(package_path))).resolve(strict=True)
        observed = PurePosixPath(installed.relative_to(dependency_root).as_posix())
    except (OSError, ValueError) as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A dependency path escapes its runtime"
        ) from error
    if observed != relative or installed != dependency_root.joinpath(*relative.parts):
        raise DevelopmentEvaluationPreflightError("P4-014A dependency path is not canonical")
    return relative, installed


def _module_name_from_entry(name: str) -> str | None:
    if name.isidentifier():
        return name
    if name.endswith((".py", ".pyc", ".pyo")):
        stem = name.rsplit(".", 1)[0]
        return stem if stem.isidentifier() else None
    for suffix in importlib.machinery.EXTENSION_SUFFIXES:
        if name.endswith(suffix):
            stem = name[: -len(suffix)]
            return stem if stem.isidentifier() else None
    return None


def _declared_top_level_names(
    files: tuple[importlib.metadata.PackagePath, ...],
    payloads: dict[PurePosixPath, bytes],
) -> set[str]:
    names: set[str] = set()
    for package_path in files:
        relative = PurePosixPath(str(package_path))
        if relative.name == "top_level.txt" and relative in payloads:
            for line in payloads[relative].decode("utf-8", errors="strict").splitlines():
                candidate = line.strip()
                if candidate.isidentifier():
                    names.add(candidate)
    if names:
        return names
    for package_path in files:
        relative = PurePosixPath(str(package_path))
        first = relative.parts[0]
        if first.endswith((".dist-info", ".data")):
            continue
        fallback_name = _module_name_from_entry(first)
        if fallback_name is not None:
            names.add(fallback_name)
    if not names:
        raise DevelopmentEvaluationPreflightError("P4-014A dependency import roots are absent")
    return names


def _distribution_identity(
    name: str, dependency_root: Path
) -> tuple[dict[str, Any], set[PurePosixPath], set[str], dict[PurePosixPath, str]]:
    distribution = _find_distribution(name, dependency_root)
    raw_files = distribution.files
    if raw_files is None:
        raise DevelopmentEvaluationPreflightError("P4-014A dependency manifest is unavailable")
    files = tuple(raw_files)
    record_paths = tuple(
        path
        for path in files
        if len(path.parts) == 2
        and path.parts[0].endswith(".dist-info")
        and path.parts[1] == "RECORD"
    )
    if len(record_paths) != 1:
        raise DevelopmentEvaluationPreflightError("P4-014A dependency manifest is ambiguous")
    _, record_path = _relative_dependency_path(distribution, record_paths[0], dependency_root)
    record = _stable_file(
        record_path,
        maximum_bytes=_MAX_DEPENDENCY_MANIFEST_BYTES,
        label="P4-014A dependency manifest",
        require_owner=False,
    )
    content = hashlib.sha256()
    content_byte_size = 0
    content_file_count = 0
    allowed: set[PurePosixPath] = set()
    payloads: dict[PurePosixPath, bytes] = {}
    hashes: dict[PurePosixPath, str] = {}
    for package_path in sorted(files, key=str):
        relative, installed_path = _relative_dependency_path(
            distribution, package_path, dependency_root
        )
        allowed.add(relative)
        declared_hash = package_path.hash
        declared_size = package_path.size
        if declared_hash is None or declared_size is None:
            if relative.name == "RECORD":
                continue
            if _is_importable_path(relative):
                raise DevelopmentEvaluationPreflightError(
                    "P4-014A importable dependency file is not content-bound"
                )
            continue
        if declared_hash.mode != "sha256" or declared_size < 0:
            raise DevelopmentEvaluationPreflightError("P4-014A dependency hash is unsupported")
        installed = _stable_file(
            installed_path,
            maximum_bytes=_MAX_DEPENDENCY_FILE_BYTES,
            label="P4-014A dependency file",
            require_owner=False,
            allow_empty=True,
        )
        actual_hash = hashlib.sha256(installed).digest()
        encoded_hash = base64.urlsafe_b64encode(actual_hash).rstrip(b"=").decode("ascii")
        if len(installed) != declared_size or not hmac.compare_digest(
            encoded_hash, declared_hash.value
        ):
            raise DevelopmentEvaluationPreflightError("P4-014A dependency file is invalid")
        encoded_path = relative.as_posix().encode("utf-8")
        content.update(len(encoded_path).to_bytes(4, "big"))
        content.update(encoded_path)
        content.update(len(installed).to_bytes(8, "big"))
        content.update(actual_hash)
        content_byte_size += len(installed)
        content_file_count += 1
        payloads[relative] = installed
        hashes[relative] = actual_hash.hex()
    if content_file_count == 0:
        raise DevelopmentEvaluationPreflightError("P4-014A dependency content is unavailable")
    roots = _declared_top_level_names(files, payloads)
    return (
        {
            "content-byte-size": content_byte_size,
            "content-file-count": content_file_count,
            "content-sha256": content.hexdigest(),
            "manifest-byte-size": len(record),
            "manifest-sha256": hashlib.sha256(record).hexdigest(),
            "name": name,
            "version": distribution.version,
        },
        allowed,
        roots,
        hashes,
    )


def _is_importable_path(relative: PurePosixPath) -> bool:
    value = relative.as_posix()
    return value.endswith(_IMPORTABLE_SUFFIXES)


def _dependency_identity(
    dependency_root: Path,
) -> tuple[
    list[dict[str, Any]],
    set[PurePosixPath],
    set[str],
    dict[str, Any],
    dict[PurePosixPath, str],
]:
    try:
        distributions = tuple(importlib.metadata.distributions(path=[os.fspath(dependency_root)]))
        plugin_entry_points = tuple(
            (distribution.metadata.get("Name") or "unknown", entry_point.name)
            for distribution in distributions
            for entry_point in distribution.entry_points
            if entry_point.group == "pydantic"
        )
    except (OSError, UnicodeError, ValueError) as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A dependency plugin inventory is unavailable"
        ) from error
    if plugin_entry_points:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A dependency plugin inventory is not empty"
        )
    identities: list[dict[str, Any]] = []
    allowed: set[PurePosixPath] = set()
    roots: set[str] = set()
    hashes: dict[PurePosixPath, str] = {}
    for name in RUNNER_DISTRIBUTIONS:
        identity, paths, names, distribution_hashes = _distribution_identity(name, dependency_root)
        identities.append(identity)
        allowed.update(paths)
        roots.update(names)
        for relative_path, digest in distribution_hashes.items():
            existing = hashes.setdefault(relative_path, digest)
            if not hmac.compare_digest(existing, digest):
                raise DevelopmentEvaluationPreflightError(
                    "P4-014A dependency file ownership is ambiguous"
                )

    try:
        root_entries = tuple(dependency_root.iterdir())
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A dependency import roots are unavailable"
        ) from error
    rejected_roots: list[str] = []
    for entry in root_entries:
        import_name = _module_name_from_entry(entry.name)
        if import_name is not None and import_name not in roots:
            rejected_roots.append(entry.name)

    surface: list[str] = []
    for root_name in sorted(roots):
        candidates = [
            entry
            for entry in dependency_root.iterdir()
            if _module_name_from_entry(entry.name) == root_name
        ]
        if not candidates:
            raise DevelopmentEvaluationPreflightError(
                "P4-014A dependency import root is unavailable"
            )
        for candidate in sorted(candidates):
            candidate_paths = (
                (candidate, *sorted(candidate.rglob("*"))) if candidate.is_dir() else (candidate,)
            )
            for path in candidate_paths:
                try:
                    relative = PurePosixPath(path.relative_to(dependency_root).as_posix())
                    value = path.stat(follow_symlinks=False)
                except (OSError, ValueError) as error:
                    raise DevelopmentEvaluationPreflightError(
                        "P4-014A dependency import surface is unavailable"
                    ) from error
                if path.is_symlink():
                    raise DevelopmentEvaluationPreflightError(
                        "P4-014A dependency import surface contains a link"
                    )
                if stat.S_ISDIR(value.st_mode):
                    if path.name == "__pycache__" or "__pycache__" in path.parts:
                        continue
                    if not any(
                        item.parts[: len(relative.parts)] == relative.parts for item in allowed
                    ):
                        raise DevelopmentEvaluationPreflightError(
                            "P4-014A dependency import surface is unmanifested"
                        )
                    surface.append(f"directory:{relative.as_posix()}")
                    continue
                if "__pycache__" in relative.parts:
                    continue
                if not stat.S_ISREG(value.st_mode) or relative not in allowed:
                    raise DevelopmentEvaluationPreflightError(
                        "P4-014A dependency import surface is unmanifested"
                    )
                surface.append(f"file:{relative.as_posix()}")
    surface = sorted(set(surface))
    if not surface:
        raise DevelopmentEvaluationPreflightError("P4-014A dependency import surface is empty")
    rejected_roots = sorted(set(rejected_roots))
    surface_payload = _canonical_json_bytes(
        {"approved-entries": surface, "rejected-top-level-roots": rejected_roots}
    )
    return (
        identities,
        allowed,
        roots,
        {
            "entry-count": len(surface),
            "rejected-root-count": len(rejected_roots),
            "sha256": hashlib.sha256(surface_payload).hexdigest(),
        },
        hashes,
    )


def _stdlib_identity() -> dict[str, Any]:
    configured_root = sysconfig.get_path("stdlib")
    if configured_root is None:
        raise DevelopmentEvaluationPreflightError("P4-014A standard library is unavailable")
    try:
        root = Path(configured_root).resolve(strict=True)
        candidates = tuple(
            path
            for path in sorted(root.rglob("*"))
            if path.suffix in {".dylib", ".py", ".so"}
            and "__pycache__" not in path.parts
            and "site-packages" not in path.parts
        )
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A standard library inventory is unavailable"
        ) from error
    if not candidates or len(candidates) > _MAX_STDLIB_FILES:
        raise DevelopmentEvaluationPreflightError("P4-014A standard library inventory is invalid")
    digest = hashlib.sha256()
    total = 0
    for path in candidates:
        try:
            relative = path.relative_to(root)
        except ValueError as error:
            raise DevelopmentEvaluationPreflightError(
                "P4-014A standard library path is invalid"
            ) from error
        if path.resolve(strict=True) != path or path.is_symlink():
            raise DevelopmentEvaluationPreflightError(
                "P4-014A standard library path is not canonical"
            )
        payload = _stable_file(
            path,
            maximum_bytes=_MAX_DEPENDENCY_FILE_BYTES,
            label="P4-014A standard library file",
            require_owner=False,
            allow_empty=True,
        )
        encoded = relative.as_posix().encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(hashlib.sha256(payload).digest())
        total += len(payload)
        if total > _MAX_STDLIB_BYTES:
            raise DevelopmentEvaluationPreflightError(
                "P4-014A standard library exceeds its boundary"
            )
    return {"byte-size": total, "file-count": len(candidates), "sha256": digest.hexdigest()}


def _bootstrap_sys_path() -> list[str]:
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    standard_library = Path(sys.base_prefix) / "lib" / version
    return [os.fspath(standard_library), os.fspath(standard_library / "lib-dynload")]


def _runtime_identity_bytes(repository_root: Path) -> bytes:
    dependency_root = canonical_dependency_root(repository_root)
    dependencies, _, _, import_surface, _ = _dependency_identity(dependency_root)
    try:
        interpreter = Path(sys.executable).resolve(strict=True)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A interpreter identity is unavailable"
        ) from error
    payload = {
        "byteorder": sys.byteorder,
        "dependency-import-surface": import_surface,
        "dependency-plugin-policy": "pydantic-disabled-all-no-entry-points",
        "dependency-versions": dependencies,
        "bootstrap-sys-path": _bootstrap_sys_path(),
        "implementation": sys.implementation.name,
        "implementation-cache-tag": sys.implementation.cache_tag or "none",
        "machine": platform.machine(),
        "python-executable-sha256": hashlib.sha256(
            _stable_file(
                interpreter,
                maximum_bytes=_MAX_DEPENDENCY_FILE_BYTES,
                label="P4-014A interpreter",
                require_owner=False,
            )
        ).hexdigest(),
        "python-version": [sys.version_info.major, sys.version_info.minor, sys.version_info.micro],
        "standard-library": _stdlib_identity(),
        "system": platform.system(),
    }
    return _canonical_json_bytes(payload)


def development_evaluation_runner_digest(repository_root: Path) -> str:
    """Compute the exact source, interpreter, and dependency identity."""

    root = canonical_repository_root(repository_root)
    digest = hashlib.sha256()
    digest.update(b"p4-014a-development-evaluation-runner-v2\x00")
    runtime = _runtime_identity_bytes(root)
    digest.update(len(runtime).to_bytes(8, "big"))
    digest.update(runtime)
    for relative in _runner_source_paths(root):
        payload = _runner_file(root, relative)
        encoded = relative.as_posix().encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return digest.hexdigest()


def project_source_object_ids(repository_root: Path) -> dict[PurePosixPath, str]:
    """Load the launcher's immutable commit identities for project sources."""

    root = canonical_repository_root(repository_root)
    descriptor_text = os.environ.get(_PROJECT_MANIFEST_FD)
    expected_manifest_id = os.environ.get(_PROJECT_MANIFEST_OBJECT_ID)
    if (
        descriptor_text != "4"
        or expected_manifest_id is None
        or len(expected_manifest_id) != 40
        or any(character not in "0123456789abcdef" for character in expected_manifest_id)
    ):
        raise DevelopmentEvaluationPreflightError("P4-014A project manifest binding is unavailable")
    descriptor = os.dup(4)
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.geteuid()
            or stat.S_IMODE(before.st_mode) != 0o400
            or before.st_nlink != 0
            or before.st_size <= 0
            or before.st_size > _MAX_DEPENDENCY_MANIFEST_BYTES
        ):
            raise DevelopmentEvaluationPreflightError("P4-014A project manifest is unsafe")
        chunks: list[bytes] = []
        total = 0
        while total <= _MAX_DEPENDENCY_MANIFEST_BYTES:
            chunk = os.read(
                descriptor,
                min(1024 * 1024, _MAX_DEPENDENCY_MANIFEST_BYTES + 1 - total),
            )
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        after = os.fstat(descriptor)
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A project manifest is unavailable"
        ) from error
    finally:
        os.close(descriptor)
    payload = b"".join(chunks)
    manifest_object = hashlib.sha1(
        b"blob " + str(len(payload)).encode("ascii") + b"\0" + payload,
        usedforsecurity=False,
    ).hexdigest()
    if (
        _signature(before) != _signature(after)
        or len(payload) != before.st_size
        or not hmac.compare_digest(manifest_object, expected_manifest_id)
    ):
        raise DevelopmentEvaluationPreflightError("P4-014A project manifest binding is invalid")
    identities: dict[PurePosixPath, str] = {}
    try:
        for line in payload.decode("utf-8", errors="strict").splitlines():
            path_text, object_id = line.split("\t", 1)
            relative = PurePosixPath(path_text)
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or relative.parts[:2] != ("src", "warehouse_vpc")
                or relative.suffix != ".py"
                or len(object_id) != 40
                or any(character not in "0123456789abcdef" for character in object_id)
                or relative in identities
            ):
                raise ValueError
            identities[relative] = object_id
    except (UnicodeError, ValueError) as error:
        raise DevelopmentEvaluationPreflightError("P4-014A project manifest is invalid") from error
    expected_paths = {
        relative
        for relative in _runner_source_paths(root)
        if relative.parts[:2] == ("src", "warehouse_vpc") and relative.suffix == ".py"
    }
    if set(identities) != expected_paths:
        raise DevelopmentEvaluationPreflightError("P4-014A project manifest inventory is invalid")
    return identities


def dependency_import_policy(
    repository_root: Path,
) -> tuple[Path, frozenset[str], dict[PurePosixPath, str]]:
    """Return the exact dependency roots and file hashes permitted for imports."""

    dependency_root = canonical_dependency_root(repository_root)
    _, _, roots, _, hashes = _dependency_identity(dependency_root)
    return dependency_root, frozenset(roots), hashes


def dependency_file_sha256(path: Path) -> str:
    """Read one dependency file stably for an import-time identity check."""

    return hashlib.sha256(
        _stable_file(
            path,
            maximum_bytes=_MAX_DEPENDENCY_FILE_BYTES,
            label="P4-014A dependency import",
            require_owner=False,
            allow_empty=True,
        )
    ).hexdigest()


def open_attested_dependency_file(path: Path, expected_sha256: str) -> tuple[int, Path]:
    """Create a private, verified snapshot for descriptor-backed native loading."""

    payload = _stable_file(
        path,
        maximum_bytes=_MAX_DEPENDENCY_FILE_BYTES,
        label="P4-014A dependency extension",
        require_owner=False,
    )
    if not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), expected_sha256):
        raise DevelopmentEvaluationPreflightError("P4-014A dependency extension is invalid")
    requested_directory = os.environ.get("WAREHOUSE_VPC_P4_014A_RUNTIME_DIRECTORY")
    if requested_directory is None:
        raise DevelopmentEvaluationPreflightError("P4-014A runtime directory is unavailable")
    try:
        runtime_directory = Path(requested_directory)
        resolved_directory = runtime_directory.resolve(strict=True)
        directory_value = runtime_directory.stat(follow_symlinks=False)
        if (
            not runtime_directory.is_absolute()
            or resolved_directory != runtime_directory
            or runtime_directory.is_symlink()
            or not stat.S_ISDIR(directory_value.st_mode)
            or directory_value.st_uid != os.geteuid()
            or stat.S_IMODE(directory_value.st_mode) != 0o700
        ):
            raise DevelopmentEvaluationPreflightError("P4-014A runtime directory is unsafe")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".dependency-",
            suffix=f"-{path.name}",
            dir=runtime_directory,
        )
    except OSError as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A dependency snapshot is unavailable"
        ) from error
    source_descriptor = -1
    try:
        flags = os.O_RDONLY | os.O_NONBLOCK
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        source_descriptor = os.open(path, flags)
        try:
            copy_file = ctypes.CDLL(None, use_errno=True).fcopyfile
        except AttributeError:
            view = memoryview(payload)
            written = 0
            while written < len(payload):
                count = os.write(descriptor, view[written:])
                if count <= 0:
                    raise DevelopmentEvaluationPreflightError(
                        "P4-014A dependency snapshot write was incomplete"
                    )
                written += count
        else:
            copy_file.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint]
            copy_file.restype = ctypes.c_int
            if copy_file(source_descriptor, descriptor, None, (1 << 2) | (1 << 3)) != 0:
                raise DevelopmentEvaluationPreflightError("P4-014A dependency snapshot copy failed")
        os.fsync(descriptor)
        os.fchmod(descriptor, 0o400)
        os.lseek(descriptor, 0, os.SEEK_SET)
        snapshot_path = Path(temporary_name)
        linked_snapshot = os.fstat(descriptor)
        path_snapshot = snapshot_path.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(linked_snapshot.st_mode)
            or stat.S_IMODE(linked_snapshot.st_mode) != 0o400
            or linked_snapshot.st_nlink != 1
            or linked_snapshot.st_size != len(payload)
            or _signature(linked_snapshot) != _signature(path_snapshot)
            or not hmac.compare_digest(
                hashlib.sha256(
                    _stable_file(
                        snapshot_path,
                        maximum_bytes=_MAX_DEPENDENCY_FILE_BYTES,
                        label="P4-014A dependency snapshot",
                        require_owner=True,
                    )
                ).hexdigest(),
                expected_sha256,
            )
        ):
            raise DevelopmentEvaluationPreflightError("P4-014A dependency snapshot is unsafe")
        return descriptor, snapshot_path
    except (OSError, DevelopmentEvaluationPreflightError):
        os.close(descriptor)
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    finally:
        if source_descriptor >= 0:
            os.close(source_descriptor)


def verify_committed_runner_state(repository_root: Path, execution_commit: str) -> None:
    """Verify HEAD and raw runner bytes without invoking repository filters."""

    root = canonical_repository_root(repository_root)
    if len(execution_commit) != 40 or any(
        character not in "0123456789abcdef" for character in execution_commit
    ):
        raise DevelopmentEvaluationPreflightError("P4-014A execution commit is invalid")
    common = (
        "/usr/bin/git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.hooksPath=/dev/null",
        "-C",
        os.fspath(root),
    )
    runner_paths = _runner_source_paths(root)
    encoded_paths = tuple(path.as_posix().encode("utf-8") for path in runner_paths)
    encoded_fixed_paths = frozenset(path.as_posix().encode("utf-8") for path in RUNNER_FIXED_PATHS)
    if any(b"\n" in path or b"\x00" in path for path in encoded_paths):
        raise DevelopmentEvaluationPreflightError("P4-014A runner path is invalid")
    commands = (
        (*common, "rev-parse", "--verify", "HEAD"),
        (
            *common,
            "ls-tree",
            "-r",
            "-z",
            "--full-tree",
            execution_commit,
            "--",
            *(path.as_posix() for path in RUNNER_FIXED_PATHS),
            "src/warehouse_vpc",
        ),
        (*common, "hash-object", "--no-filters", "--stdin-paths"),
    )
    environment = {
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "LANG": "C",
        "LC_ALL": "C",
        "PATH": "/usr/bin:/bin",
        "TMPDIR": "/tmp",
    }
    try:
        results = []
        for index, command in enumerate(commands):
            results.append(
                subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    timeout=30,
                    env=environment,
                    input=(b"\n".join(encoded_paths) + b"\n" if index == 2 else None),
                )
            )
    except (OSError, subprocess.SubprocessError) as error:
        raise DevelopmentEvaluationPreflightError(
            "P4-014A repository state is unavailable"
        ) from error
    head, tree_result, worktree_result = results
    if (
        head.returncode != 0
        or head.stderr
        or tree_result.returncode != 0
        or tree_result.stderr
        or worktree_result.returncode != 0
        or worktree_result.stderr
        or not hmac.compare_digest(head.stdout, f"{execution_commit}\n".encode("ascii"))
    ):
        raise DevelopmentEvaluationPreflightError("P4-014A runner is not at the exact clean commit")
    committed: dict[bytes, tuple[bytes, bytes]] = {}
    for record in tree_result.stdout.split(b"\x00"):
        if not record:
            continue
        try:
            metadata, path = record.split(b"\t", 1)
            mode, object_type, object_id = metadata.split(b" ")
        except ValueError as error:
            raise DevelopmentEvaluationPreflightError(
                "P4-014A committed runner inventory is invalid"
            ) from error
        is_fixed = path in encoded_fixed_paths
        is_project_source = path.startswith(b"src/warehouse_vpc/") and path.endswith(b".py")
        if not (is_fixed or is_project_source):
            continue
        if (
            mode not in {b"100644", b"100755"}
            or object_type != b"blob"
            or len(object_id) != 40
            or any(character not in b"0123456789abcdef" for character in object_id)
            or path in committed
        ):
            raise DevelopmentEvaluationPreflightError(
                "P4-014A committed runner inventory is invalid"
            )
        committed[path] = (mode, object_id)
    if set(committed) != set(encoded_paths):
        raise DevelopmentEvaluationPreflightError("P4-014A runner is not at the exact clean commit")
    observed_ids = tuple(line for line in worktree_result.stdout.splitlines() if line)
    if len(observed_ids) != len(runner_paths):
        raise DevelopmentEvaluationPreflightError("P4-014A runner is not at the exact clean commit")
    for relative, encoded, observed in zip(runner_paths, encoded_paths, observed_ids, strict=True):
        mode, committed_id = committed[encoded]
        try:
            current = root.joinpath(*relative.parts).stat(follow_symlinks=False)
        except OSError as error:
            raise DevelopmentEvaluationPreflightError(
                "P4-014A runner is not at the exact clean commit"
            ) from error
        executable = bool(current.st_mode & 0o111)
        if (
            not stat.S_ISREG(current.st_mode)
            or executable != (mode == b"100755")
            or not hmac.compare_digest(observed, committed_id)
        ):
            raise DevelopmentEvaluationPreflightError(
                "P4-014A runner is not at the exact clean commit"
            )


def dependency_module_provenance_is_exact(repository_root: Path) -> bool:
    """Verify every loaded site-packages module belongs to a bound distribution file."""

    if os.environ.get("PYDANTIC_DISABLE_PLUGINS") != "__all__":
        return False
    try:
        dependency_root = canonical_dependency_root(repository_root)
        _, allowed, _, _, hashes = _dependency_identity(dependency_root)
    except (DevelopmentEvaluationPreflightError, OSError, UnicodeError):
        return False
    for module in tuple(sys.modules.values()):
        module_file = getattr(module, "__file__", None)
        if not isinstance(module_file, str):
            continue
        try:
            path = Path(module_file).resolve(strict=True)
            relative = PurePosixPath(path.relative_to(dependency_root).as_posix())
        except (OSError, ValueError):
            continue
        expected = hashes.get(relative)
        if relative not in allowed or not _is_importable_path(relative) or expected is None:
            return False
        loader = getattr(module, "__loader__", None)
        if (
            getattr(loader, "warehouse_vpc_dependency_attested", False) is not True
            or getattr(loader, "warehouse_vpc_dependency_expected_sha256", None) != expected
            or getattr(loader, "warehouse_vpc_dependency_loaded_sha256", None) != expected
        ):
            return False
        try:
            current = _stable_file(
                path,
                maximum_bytes=_MAX_DEPENDENCY_FILE_BYTES,
                label="P4-014A loaded dependency",
                require_owner=False,
                allow_empty=True,
            )
        except DevelopmentEvaluationPreflightError:
            return False
        if not hmac.compare_digest(hashlib.sha256(current).hexdigest(), expected):
            return False
    return True


__all__ = [
    "P4_014A_PYCACHE_PREFIX",
    "RUNNER_DISTRIBUTIONS",
    "RUNNER_FIXED_PATHS",
    "DevelopmentEvaluationPreflightError",
    "canonical_dependency_root",
    "canonical_repository_root",
    "dependency_file_sha256",
    "dependency_import_policy",
    "dependency_module_provenance_is_exact",
    "development_evaluation_runner_digest",
    "open_attested_dependency_file",
    "project_source_object_ids",
    "verify_committed_runner_state",
]
