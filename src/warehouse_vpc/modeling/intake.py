"""Safe, local-only admission for untrusted model-development inputs."""

from __future__ import annotations

import codecs
import hashlib
import hmac
import logging
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import IO, Annotated, Literal, cast

import psutil
from pydantic import Field, Strict, StrictBool, StringConstraints, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.manifests import (
    AssetPurpose,
    BlobIdentity,
    ManifestDocumentV1,
    SourceAssetManifestBody,
    SourceAssetRole,
)

MODEL_INPUT_ADMISSION_SCHEMA_VERSION = 1
MODELING_WORKSPACE_RELATIVE = Path("data/modeling")
EXTERNAL_MODELING_WORKSPACE_NAME = "warehouse-vpc-modeling"
MODELING_WORKSPACE_DIRECTORIES = (
    "incoming",
    "quarantine",
    "admitted",
    "derived",
    "splits",
    "runs",
    "releases",
)

_READ_CHUNK_BYTES = 1024 * 1024
_RECORD_MAX_BYTES = 64 * 1024
_MAX_ZIP_CENTRAL_DIRECTORY_BYTES = 128 * 1024 * 1024
_MINIMUM_STORAGE_RESERVE_BYTES = 512 * 1024 * 1024
_MAXIMUM_STORAGE_RESERVE_BYTES = 8 * 1024 * 1024 * 1024
_LOGGER = logging.getLogger(__name__)
_NON_LOCAL_FILE_SYSTEM_TYPES = frozenset(
    {"9p", "afpfs", "cifs", "davfs", "davfs2", "fuse.sshfs", "nfs", "nfs4", "smbfs"}
)
_ABSOLUTE_LIMITS = {
    "max_input_bytes": 64 * 1024 * 1024 * 1024,
    "max_archive_members": 500_000,
    "max_member_bytes": 16 * 1024 * 1024 * 1024,
    "max_extracted_bytes": 512 * 1024 * 1024 * 1024,
    "max_compression_ratio": 1_000,
    "max_path_bytes": 1_024,
    "max_path_depth": 32,
}
_EMPTY_INVENTORY_SHA256 = hashlib.sha256(b"warehouse-vpc-model-input-inventory-v1\x00").hexdigest()

type SafeExtension = Annotated[
    str,
    StringConstraints(strict=True, pattern=r"^\.[a-z0-9]+(?:[._-][a-z0-9]+)*$"),
]
type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeInt = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]


class InputMediaProfile(StrEnum):
    ZIP_ARCHIVE = "zip-archive"
    JSON_ANNOTATIONS = "json-annotations"
    PYTORCH_ARTIFACT = "pytorch-artifact"
    ONNX_ARTIFACT = "onnx-artifact"


class AdmissionErrorCode(StrEnum):
    DECLARATION_INVALID = "declaration-invalid"
    REPOSITORY_BOUNDARY = "repository-boundary"
    WORKSPACE_UNSAFE = "workspace-unsafe"
    SOURCE_OUTSIDE_INCOMING = "source-outside-incoming"
    SOURCE_NOT_REGULAR = "source-not-regular"
    SOURCE_MUTATED = "source-mutated"
    INPUT_LIMIT = "input-limit"
    INSUFFICIENT_STORAGE = "insufficient-storage"
    SIZE_MISMATCH = "size-mismatch"
    DIGEST_MISMATCH = "digest-mismatch"
    MEDIA_TYPE_MISMATCH = "media-type-mismatch"
    EXTENSION_MISMATCH = "extension-mismatch"
    ARCHIVE_ENCRYPTED = "archive-encrypted"
    ARCHIVE_PATH_UNSAFE = "archive-path-unsafe"
    ARCHIVE_DUPLICATE_PATH = "archive-duplicate-path"
    ARCHIVE_LINK = "archive-link"
    ARCHIVE_SPECIAL_FILE = "archive-special-file"
    ARCHIVE_EXECUTABLE = "archive-executable"
    ARCHIVE_UNDECLARED_TYPE = "archive-undeclared-type"
    ARCHIVE_TYPE_MISMATCH = "archive-type-mismatch"
    ARCHIVE_LIMIT = "archive-limit"
    ARCHIVE_CORRUPT = "archive-corrupt"
    ADMISSION_IDENTITY_CONFLICT = "admission-identity-conflict"
    ADMITTED_STATE_CORRUPT = "admitted-state-corrupt"
    LOCAL_IO_FAILURE = "local-io-failure"


@dataclass(frozen=True, slots=True)
class _ProfileDefinition:
    media_type: str
    suffixes: tuple[str, ...]
    archive: bool


_PROFILE_DEFINITIONS = {
    InputMediaProfile.ZIP_ARCHIVE: _ProfileDefinition("application/zip", (".zip",), True),
    InputMediaProfile.JSON_ANNOTATIONS: _ProfileDefinition("application/json", (".json",), False),
    InputMediaProfile.PYTORCH_ARTIFACT: _ProfileDefinition(
        "application/vnd.pytorch", (".pt",), False
    ),
    InputMediaProfile.ONNX_ARTIFACT: _ProfileDefinition("application/onnx", (".onnx",), False),
}

_FORBIDDEN_MEMBER_EXTENSIONS = frozenset(
    {
        ".app",
        ".bash",
        ".bat",
        ".bin",
        ".class",
        ".cmd",
        ".com",
        ".csh",
        ".deb",
        ".dll",
        ".dylib",
        ".exe",
        ".fish",
        ".gz",
        ".h5",
        ".ipynb",
        ".jar",
        ".js",
        ".joblib",
        ".mjs",
        ".msi",
        ".onnx",
        ".pickle",
        ".pkl",
        ".ps1",
        ".pt",
        ".py",
        ".pyc",
        ".rpm",
        ".run",
        ".safetensors",
        ".scr",
        ".sh",
        ".so",
        ".tar",
        ".tgz",
        ".wasm",
        ".zsh",
        ".zip",
    }
)
_TEXT_EXTENSIONS = frozenset({".csv", ".json", ".jsonl", ".md", ".txt", ".xml", ".yaml", ".yml"})
_SUPPORTED_MEMBER_EXTENSIONS = _TEXT_EXTENSIONS | frozenset(
    {
        ".avi",
        ".bmp",
        ".jpeg",
        ".jpg",
        ".mkv",
        ".mov",
        ".mp4",
        ".npy",
        ".parquet",
        ".pdf",
        ".png",
        ".tif",
        ".tiff",
        ".webm",
        ".webp",
    }
)
_SIGNED_IMAGE_EXTENSIONS = frozenset({".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"})
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {
        f"{prefix}{index}"
        for prefix in ("COM", "LPT")
        for index in (*map(str, range(1, 10)), "¹", "²", "³")
    }
)


def _source_asset_body_for_profile(
    source_asset: ManifestDocumentV1, media_profile: InputMediaProfile
) -> SourceAssetManifestBody:
    if not isinstance(source_asset.body, SourceAssetManifestBody):
        raise TypeError("input requires a source-asset manifest")
    body = source_asset.body
    definition = _PROFILE_DEFINITIONS[media_profile]
    if body.blob.media_type != definition.media_type:
        raise ValueError("source-asset media type does not match the input profile")
    if media_profile is InputMediaProfile.JSON_ANNOTATIONS:
        if body.role is not SourceAssetRole.ANNOTATIONS:
            raise ValueError("JSON annotation inputs require the annotations source role")
        if AssetPurpose.BASE_MODEL in body.purposes:
            raise ValueError("JSON annotation inputs cannot declare the base-model purpose")
        return body
    expected_role = SourceAssetRole.ARCHIVE if definition.archive else SourceAssetRole.BASE_MODEL
    if body.role is not expected_role:
        raise ValueError("input profile does not match the source-asset role")
    if definition.archive and AssetPurpose.BASE_MODEL in body.purposes:
        raise ValueError("dataset archives cannot declare the base-model purpose")
    if not definition.archive and body.purposes != (AssetPurpose.BASE_MODEL,):
        raise ValueError("model artifacts require exactly the base-model purpose")
    return body


class ArchiveMemberPolicy(ContractModel):
    """Exact non-executable file types expected inside one archive."""

    allowed_extensions: tuple[SafeExtension, ...]
    allow_extensionless_files: StrictBool = False
    collapse_identical_duplicate_files: StrictBool = False
    normalize_image_execute_bits: StrictBool = False
    normalize_jpeg_named_png: StrictBool = False

    @model_validator(mode="after")
    def _validate_extensions(self) -> ArchiveMemberPolicy:
        values = tuple(sorted(self.allowed_extensions))
        if not values and not self.allow_extensionless_files:
            raise ValueError("at least one archive member type must be declared")
        if len(set(values)) != len(values):
            raise ValueError("archive member extensions must be unique")
        if any(value in _FORBIDDEN_MEMBER_EXTENSIONS for value in values):
            raise ValueError("executable, nested archive and model member types are forbidden")
        if any(value not in _SUPPORTED_MEMBER_EXTENSIONS for value in values):
            raise ValueError("archive member type has no approved bounded validator")
        if self.normalize_jpeg_named_png and not {".jpg", ".png"}.issubset(values):
            raise ValueError("JPEG-named-PNG normalization requires both .jpg and .png")
        object.__setattr__(self, "allowed_extensions", values)
        return self


class InputDeclaration(ContractModel):
    """Expected identity and safe shape for one locally supplied input."""

    source_asset: ManifestDocumentV1
    media_profile: InputMediaProfile
    member_policy: ArchiveMemberPolicy | None = None

    @property
    def expected_blob(self) -> BlobIdentity:
        body = cast(SourceAssetManifestBody, self.source_asset.body)
        return body.blob

    @model_validator(mode="after")
    def _validate_profile(self) -> InputDeclaration:
        definition = _PROFILE_DEFINITIONS[self.media_profile]
        _source_asset_body_for_profile(self.source_asset, self.media_profile)
        if definition.archive != (self.member_policy is not None):
            raise ValueError("archive profiles require exactly one member policy")
        return self


class AdmissionLimits(ContractModel):
    """Absolute local bounds; callers may tighten but not disable them."""

    max_input_bytes: PositiveInt = 64 * 1024 * 1024 * 1024
    max_archive_members: PositiveInt = 500_000
    max_member_bytes: PositiveInt = 16 * 1024 * 1024 * 1024
    max_extracted_bytes: PositiveInt = 512 * 1024 * 1024 * 1024
    max_compression_ratio: PositiveInt = 1_000
    max_path_bytes: PositiveInt = 1_024
    max_path_depth: PositiveInt = 32

    @model_validator(mode="after")
    def _validate_relative_bounds(self) -> AdmissionLimits:
        if any(
            cast(int, getattr(self, field_name)) > maximum
            for field_name, maximum in _ABSOLUTE_LIMITS.items()
        ):
            raise ValueError("admission limits may tighten but not exceed absolute bounds")
        if self.max_member_bytes > self.max_extracted_bytes:
            raise ValueError("member-byte bound cannot exceed the extracted-byte bound")
        return self


class AdmittedInputRecord(ContractModel):
    schema_version: Literal[1] = 1
    source_asset: ManifestDocumentV1
    blob: BlobIdentity
    media_profile: InputMediaProfile
    member_policy: ArchiveMemberPolicy | None = None
    admission_limits: AdmissionLimits
    archive_member_count: NonNegativeInt
    extracted_byte_size: NonNegativeInt
    content_inventory_sha256: Sha256Digest

    @model_validator(mode="after")
    def _validate_shape(self) -> AdmittedInputRecord:
        body = _source_asset_body_for_profile(self.source_asset, self.media_profile)
        if body.blob != self.blob:
            raise ValueError("admitted blob must match the exact source-asset manifest")
        is_archive = _PROFILE_DEFINITIONS[self.media_profile].archive
        if is_archive != (self.member_policy is not None):
            raise ValueError("admitted archive records require exactly one member policy")
        if self.blob.byte_size > self.admission_limits.max_input_bytes:
            raise ValueError("admitted blob exceeds its recorded input bound")
        if self.archive_member_count > self.admission_limits.max_archive_members:
            raise ValueError("admitted member count exceeds its recorded bound")
        if self.extracted_byte_size > self.admission_limits.max_extracted_bytes:
            raise ValueError("admitted extracted bytes exceed their recorded bound")
        if (
            is_archive
            and self.extracted_byte_size
            > self.blob.byte_size * self.admission_limits.max_compression_ratio
        ):
            raise ValueError("admitted extracted bytes exceed their recorded compression bound")
        if is_archive and self.archive_member_count < 1:
            raise ValueError("admitted archives must contain at least one regular file")
        if not is_archive and (self.archive_member_count != 0 or self.extracted_byte_size != 0):
            raise ValueError("opaque artifacts cannot claim extracted archive content")
        if not is_archive and not hmac.compare_digest(
            self.content_inventory_sha256, _EMPTY_INVENTORY_SHA256
        ):
            raise ValueError("opaque artifacts require the empty inventory digest")
        return self


class QuarantineRecord(ContractModel):
    schema_version: Literal[1] = 1
    blob: BlobIdentity
    media_profile: InputMediaProfile
    reason_code: AdmissionErrorCode

    @model_validator(mode="after")
    def _validate_media_type(self) -> QuarantineRecord:
        if self.blob.media_type != _PROFILE_DEFINITIONS[self.media_profile].media_type:
            raise ValueError("quarantined blob media type must match its profile")
        return self


@dataclass(frozen=True, slots=True)
class ModelingWorkspace:
    repository_root: Path
    root: Path
    incoming: Path
    quarantine: Path
    admitted: Path
    derived: Path
    splits: Path
    runs: Path
    releases: Path
    storage_volume: Path | None = None
    storage_device_id: int | None = None


@dataclass(frozen=True, slots=True)
class AdmissionResult:
    record: AdmittedInputRecord
    directory: Path


@dataclass(frozen=True, slots=True)
class _FileSignature:
    device: int
    inode: int
    mode: int
    size: int
    modified_ns: int
    changed_ns: int
    owner: int
    links: int


@dataclass(frozen=True, slots=True)
class _CopiedSource:
    blob: BlobIdentity
    before: _FileSignature
    after: _FileSignature
    path_after: _FileSignature


@dataclass(frozen=True, slots=True)
class _MemberIdentity:
    relative_path: str
    sha256: str
    byte_size: int


class _AdmissionFailure(Exception):
    def __init__(
        self, code: AdmissionErrorCode, *, actual_blob: BlobIdentity | None = None
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.actual_blob = actual_blob


class ModelInputAdmissionError(RuntimeError):
    """A bounded admission failure that never includes source paths or content."""

    def __init__(self, code: AdmissionErrorCode, *, quarantine_id: str | None = None) -> None:
        super().__init__(f"model input admission failed: {code.value}")
        self.code = code
        self.quarantine_id = quarantine_id


def _require_storage_capacity(path: Path, required_bytes: int) -> None:
    try:
        usage = shutil.disk_usage(path)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    reserve = min(
        _MAXIMUM_STORAGE_RESERVE_BYTES,
        max(_MINIMUM_STORAGE_RESERVE_BYTES, usage.total // 100),
    )
    if required_bytes > max(0, usage.free - reserve):
        raise _AdmissionFailure(AdmissionErrorCode.INSUFFICIENT_STORAGE)


def _run_git(repository_root: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            ["git", "-C", os.fspath(repository_root), *arguments],
            check=False,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY) from error


def verify_modeling_repository_boundary(repository_root: Path) -> None:
    """Prove the fixed workspace is in this worktree, ignored, and untracked."""

    try:
        root = repository_root.resolve(strict=True)
    except OSError as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY) from error
    top = _run_git(root, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY)
    try:
        git_root = Path(top.stdout.decode("utf-8", errors="strict").strip()).resolve(strict=True)
    except (OSError, UnicodeError):
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY) from None
    if git_root != root:
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY)

    probes = (
        MODELING_WORKSPACE_RELATIVE / ".p4-boundary-check",
        *(
            MODELING_WORKSPACE_RELATIVE / name / ".p4-boundary-check"
            for name in MODELING_WORKSPACE_DIRECTORIES
        ),
    )
    if any(
        _run_git(root, "check-ignore", "--quiet", "--no-index", "--", probe.as_posix()).returncode
        != 0
        for probe in probes
    ):
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY)
    tracked = _run_git(root, "ls-files", "-z", "--", MODELING_WORKSPACE_RELATIVE.as_posix())
    if tracked.returncode != 0 or tracked.stdout:
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY)
    unignored = _run_git(
        root,
        "ls-files",
        "-z",
        "--others",
        "--exclude-standard",
        "--",
        MODELING_WORKSPACE_RELATIVE.as_posix(),
    )
    if unignored.returncode != 0 or unignored.stdout:
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY)


def _signature(value: os.stat_result) -> _FileSignature:
    return _FileSignature(
        device=value.st_dev,
        inode=value.st_ino,
        mode=value.st_mode,
        size=value.st_size,
        modified_ns=value.st_mtime_ns,
        changed_ns=value.st_ctime_ns,
        owner=value.st_uid,
        links=value.st_nlink,
    )


def _require_secure_directory(path: Path, *, create: bool) -> None:
    created = False
    try:
        if create:
            path.mkdir(mode=0o700)
            created = True
        value = path.lstat()
    except FileExistsError:
        value = path.lstat()
    except OSError as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    if not stat.S_ISDIR(value.st_mode) or path.is_symlink():
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
    if created:
        try:
            path.chmod(0o700)
            value = path.lstat()
        except OSError as error:
            raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    if value.st_uid != os.geteuid() or stat.S_IMODE(value.st_mode) != 0o700:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)


def _require_workspace_parent(repository_root: Path, *, create: bool) -> Path:
    data = repository_root / "data"
    try:
        if create:
            data.mkdir(mode=0o755)
        value = data.lstat()
    except FileExistsError:
        value = data.lstat()
    except OSError as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    if (
        not stat.S_ISDIR(value.st_mode)
        or data.is_symlink()
        or value.st_uid != os.geteuid()
        or stat.S_IMODE(value.st_mode) & 0o022
    ):
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
    return data


def _storage_devices_differ(repository: os.stat_result, volume: os.stat_result) -> bool:
    return repository.st_dev != volume.st_dev


def _external_device_is_block(device: str) -> bool:
    return stat.S_ISBLK(os.stat(device).st_mode)


def _require_supported_external_mount(volume: Path) -> None:
    """Require one writable local block-device mount with enforced ownership."""

    try:
        matches = [
            partition
            for partition in psutil.disk_partitions(all=True)
            if Path(partition.mountpoint) == volume
        ]
    except (OSError, RuntimeError, psutil.Error) as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    if len(matches) != 1:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
    partition = matches[0]
    options = {option.casefold() for option in partition.opts.split(",") if option}
    try:
        block_device = _external_device_is_block(partition.device)
    except OSError as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    if (
        not block_device
        or not partition.fstype
        or partition.fstype.casefold() in _NON_LOCAL_FILE_SYSTEM_TYPES
        or "rw" not in options
        or "ro" in options
        or "noowners" in options
        or (sys.platform == "darwin" and "local" not in options)
    ):
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)


def _require_external_storage_volume(
    repository_root: Path, storage_volume: Path
) -> tuple[Path, int]:
    """Validate one explicit, mounted storage volume outside the repository."""

    requested = Path(storage_volume)
    if not requested.is_absolute():
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
    try:
        value = requested.lstat()
        volume = requested.resolve(strict=True)
        repository_value = repository_root.lstat()
    except OSError as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    if (
        requested != volume
        or not stat.S_ISDIR(value.st_mode)
        or requested.is_symlink()
        or not os.path.ismount(volume)
        or not _storage_devices_differ(repository_value, value)
        or volume == repository_root
        or repository_root in volume.parents
        or volume in repository_root.parents
        or stat.S_IMODE(value.st_mode) & stat.S_IWOTH
    ):
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
    if not os.access(volume, os.R_OK | os.X_OK):
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
    _require_supported_external_mount(volume)
    return volume, value.st_dev


def _modeling_workspace(
    repository_root: Path,
    *,
    storage_volume: Path | None,
    create: bool,
) -> ModelingWorkspace:
    """Build or reopen one validated internal or external modeling workspace."""

    try:
        root = repository_root.resolve(strict=True)
    except OSError as error:
        raise ModelInputAdmissionError(AdmissionErrorCode.REPOSITORY_BOUNDARY) from error
    volume: Path | None = None
    device_id: int | None = None
    if storage_volume is None:
        data = root / "data"
        if data.is_symlink() or data.exists():
            _require_workspace_parent(root, create=False)
        verify_modeling_repository_boundary(root)
        _require_workspace_parent(root, create=create)
        workspace_root = root / MODELING_WORKSPACE_RELATIVE
    else:
        verify_modeling_repository_boundary(root)
        volume, device_id = _require_external_storage_volume(root, storage_volume)
        workspace_root = volume / EXTERNAL_MODELING_WORKSPACE_NAME

    _require_secure_directory(workspace_root, create=create)
    directories: dict[str, Path] = {}
    for name in MODELING_WORKSPACE_DIRECTORIES:
        directory = workspace_root / name
        _require_secure_directory(directory, create=create)
        directories[name] = directory
    return ModelingWorkspace(
        repository_root=root,
        root=workspace_root,
        storage_volume=volume,
        storage_device_id=device_id,
        **directories,
    )


def initialize_modeling_workspace(
    repository_root: Path, *, storage_volume: Path | None = None
) -> ModelingWorkspace:
    """Create an owner-only workspace internally or on one explicit mounted volume."""

    return _modeling_workspace(repository_root, storage_volume=storage_volume, create=True)


def open_modeling_workspace(
    repository_root: Path, *, storage_volume: Path | None = None
) -> ModelingWorkspace:
    """Open an existing workspace without recreating missing external state."""

    return _modeling_workspace(repository_root, storage_volume=storage_volume, create=False)


def _validate_workspace(workspace: ModelingWorkspace) -> None:
    if workspace.storage_volume is None:
        if workspace.storage_device_id is not None:
            raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
        expected_root = workspace.repository_root / MODELING_WORKSPACE_RELATIVE
        _require_workspace_parent(workspace.repository_root, create=False)
        verify_modeling_repository_boundary(workspace.repository_root)
    else:
        volume, device_id = _require_external_storage_volume(
            workspace.repository_root,
            workspace.storage_volume,
        )
        if workspace.storage_device_id != device_id:
            raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
        expected_root = volume / EXTERNAL_MODELING_WORKSPACE_NAME
    if workspace.root != expected_root:
        raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
    _require_secure_directory(workspace.root, create=False)
    for name in MODELING_WORKSPACE_DIRECTORIES:
        expected = workspace.root / name
        if getattr(workspace, name) != expected:
            raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE)
        _require_secure_directory(expected, create=False)


def _source_signature(path: Path) -> _FileSignature:
    try:
        return _signature(path.lstat())
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.SOURCE_NOT_REGULAR) from error


def _validate_source_path(workspace: ModelingWorkspace, source: Path) -> _FileSignature:
    if source.parent != workspace.incoming or source.name in {"", ".", ".."}:
        raise _AdmissionFailure(AdmissionErrorCode.SOURCE_OUTSIDE_INCOMING)
    value = _source_signature(source)
    if not stat.S_ISREG(value.mode) or source.is_symlink() or value.owner != os.geteuid():
        raise _AdmissionFailure(AdmissionErrorCode.SOURCE_NOT_REGULAR)
    return value


def _copy_and_hash_source(
    source: Path,
    destination: Path,
    *,
    media_type: str,
    max_bytes: int,
    expected_source: _FileSignature,
) -> _CopiedSource:
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(source, flags)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.SOURCE_NOT_REGULAR) from error
    digest = hashlib.sha256()
    total = 0
    try:
        before = _signature(os.fstat(descriptor))
        if not stat.S_ISREG(before.mode) or before.owner != os.geteuid():
            raise _AdmissionFailure(AdmissionErrorCode.SOURCE_NOT_REGULAR)
        if before != expected_source:
            raise _AdmissionFailure(AdmissionErrorCode.SOURCE_MUTATED)
        if before.size > max_bytes:
            raise _AdmissionFailure(AdmissionErrorCode.INPUT_LIMIT)
        output_descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            while True:
                chunk = os.read(descriptor, _READ_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise _AdmissionFailure(AdmissionErrorCode.INPUT_LIMIT)
                digest.update(chunk)
                view = memoryview(chunk)
                while view:
                    written = os.write(output_descriptor, view)
                    if written < 1:
                        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE)
                    view = view[written:]
            os.fsync(output_descriptor)
        finally:
            os.close(output_descriptor)
        os.chmod(destination, 0o600)
        after = _signature(os.fstat(descriptor))
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    finally:
        os.close(descriptor)

    partial_blob = (
        BlobIdentity(sha256=digest.hexdigest(), byte_size=total, media_type=media_type)
        if total > 0
        else None
    )
    try:
        path_after = _source_signature(source)
    except _AdmissionFailure as error:
        raise _AdmissionFailure(
            AdmissionErrorCode.SOURCE_MUTATED, actual_blob=partial_blob
        ) from error
    if before != after or before != path_after or total != before.size:
        raise _AdmissionFailure(AdmissionErrorCode.SOURCE_MUTATED, actual_blob=partial_blob)
    if partial_blob is None:
        raise _AdmissionFailure(AdmissionErrorCode.MEDIA_TYPE_MISMATCH)
    copied = _CopiedSource(
        blob=partial_blob,
        before=before,
        after=after,
        path_after=path_after,
    )
    return copied


def _has_suffix(name: str, suffixes: tuple[str, ...]) -> bool:
    return any(name.endswith(suffix) for suffix in suffixes)


def _is_executable_signature(prefix: bytes) -> bool:
    return prefix.startswith((b"#!", b"\x7fELF", b"MZ", b"\x00asm")) or prefix[:4] in {
        b"\xca\xfe\xba\xbe",
        b"\xce\xfa\xed\xfe",
        b"\xcf\xfa\xed\xfe",
        b"\xfe\xed\xfa\xce",
        b"\xfe\xed\xfa\xcf",
    }


def _validate_top_level_profile(
    path: Path, *, source_name: str, declaration: InputDeclaration
) -> None:
    definition = _PROFILE_DEFINITIONS[declaration.media_profile]
    if not _has_suffix(source_name, definition.suffixes):
        raise _AdmissionFailure(AdmissionErrorCode.EXTENSION_MISMATCH)
    try:
        with path.open("rb") as handle:
            prefix = handle.read(512)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    if not prefix or _is_executable_signature(prefix):
        raise _AdmissionFailure(AdmissionErrorCode.MEDIA_TYPE_MISMATCH)
    if declaration.media_profile is InputMediaProfile.ZIP_ARCHIVE and not prefix.startswith(
        (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
    ):
        raise _AdmissionFailure(AdmissionErrorCode.MEDIA_TYPE_MISMATCH)
    if declaration.media_profile is InputMediaProfile.JSON_ANNOTATIONS:
        _validate_json_annotation_envelope(path)


def _validate_json_annotation_envelope(path: Path) -> None:
    decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    first_non_whitespace: str | None = None
    last_non_whitespace: str | None = None
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(_READ_CHUNK_BYTES):
                if b"\x00" in chunk:
                    raise UnicodeError("null bytes are forbidden")
                text = decoder.decode(chunk)
                non_whitespace = text.strip()
                if non_whitespace:
                    first_non_whitespace = first_non_whitespace or non_whitespace[0]
                    last_non_whitespace = non_whitespace[-1]
            tail = decoder.decode(b"", final=True).strip()
            if tail:
                first_non_whitespace = first_non_whitespace or tail[0]
                last_non_whitespace = tail[-1]
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    except UnicodeError as error:
        raise _AdmissionFailure(AdmissionErrorCode.MEDIA_TYPE_MISMATCH) from error
    if first_non_whitespace != "{" or last_non_whitespace != "}":
        raise _AdmissionFailure(AdmissionErrorCode.MEDIA_TYPE_MISMATCH)


def _safe_member_path(name: str, *, is_directory: bool, limits: AdmissionLimits) -> Path:
    if not name or "\x00" in name or "\\" in name or unicodedata.normalize("NFC", name) != name:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    rendered = name[:-1] if is_directory and name.endswith("/") else name
    if not rendered or rendered.startswith("/") or rendered.endswith("/"):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    raw_parts = rendered.split("/")
    windows = PureWindowsPath(rendered)
    if windows.is_absolute() or windows.drive:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    if any(part in {"", ".", ".."} for part in raw_parts):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    if len(raw_parts) > limits.max_path_depth:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
    if len(rendered.encode("utf-8")) > limits.max_path_bytes:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
    for part in raw_parts:
        if (
            any(ord(character) < 32 or ord(character) == 127 for character in part)
            or any(character in '<>:"|?*' for character in part)
            or part.endswith((" ", "."))
            or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES
        ):
            raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    pure = PurePosixPath(*raw_parts)
    if pure.is_absolute():
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    return Path(*pure.parts)


def _register_member_path(
    relative: Path,
    *,
    is_directory: bool,
    seen: set[str],
    files: set[str],
    required_directories: set[str],
    canonical_spellings: dict[str, str],
) -> None:
    parts = relative.parts
    key = "/".join(part.casefold() for part in parts)
    for index in range(1, len(parts) + 1):
        spelling = "/".join(parts[:index])
        spelling_key = "/".join(part.casefold() for part in parts[:index])
        previous = canonical_spellings.setdefault(spelling_key, spelling)
        if previous != spelling:
            raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)
    if key in seen:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)
    ancestors = [
        "/".join(part.casefold() for part in parts[:index]) for index in range(1, len(parts))
    ]
    if any(ancestor in files for ancestor in ancestors):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)
    if not is_directory and key in required_directories:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)
    seen.add(key)
    required_directories.update(ancestors)
    if not is_directory:
        files.add(key)


def _declared_extension(relative: Path, policy: ArchiveMemberPolicy) -> str:
    suffix = relative.suffix.casefold()
    if not suffix:
        if policy.allow_extensionless_files:
            return ""
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_UNDECLARED_TYPE)
    if suffix in _FORBIDDEN_MEMBER_EXTENSIONS:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_EXECUTABLE)
    if suffix not in policy.allowed_extensions:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_UNDECLARED_TYPE)
    return suffix


def _validate_member_prefix(suffix: str, prefix: bytes) -> None:
    if _is_executable_signature(prefix):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_EXECUTABLE)
    signatures: dict[str, tuple[bytes, ...]] = {
        ".bmp": (b"BM",),
        ".jpg": (b"\xff\xd8\xff",),
        ".jpeg": (b"\xff\xd8\xff",),
        ".png": (b"\x89PNG\r\n\x1a\n",),
        ".tif": (b"II*\x00", b"MM\x00*"),
        ".tiff": (b"II*\x00", b"MM\x00*"),
        ".npy": (b"\x93NUMPY",),
        ".parquet": (b"PAR1",),
        ".pdf": (b"%PDF-",),
    }
    expected = signatures.get(suffix)
    if expected is not None and not prefix.startswith(expected):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)
    if suffix in {".mp4", ".mov"} and (len(prefix) < 12 or prefix[4:8] != b"ftyp"):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)
    if suffix == ".webp" and not (
        prefix.startswith(b"RIFF") and len(prefix) >= 12 and prefix[8:12] == b"WEBP"
    ):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)
    if suffix == ".avi" and not (
        prefix.startswith(b"RIFF") and len(prefix) >= 12 and prefix[8:12] == b"AVI "
    ):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)
    if suffix in {".mkv", ".webm"} and not prefix.startswith(b"\x1aE\xdf\xa3"):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)


def _normalize_member_identity(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    relative: Path,
    suffix: str,
    policy: ArchiveMemberPolicy,
) -> tuple[Path, str]:
    """Apply one explicitly declared, signature-proven archive-name correction."""

    if not policy.normalize_jpeg_named_png or suffix != ".png":
        return relative, suffix
    try:
        with archive.open(info, "r") as reader:
            prefix = reader.read(3)
    except (OSError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT) from error
    if prefix.startswith(b"\xff\xd8\xff"):
        return relative.with_suffix(".jpg"), ".jpg"
    return relative, suffix


def _zip_member_sha256(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo, *, limits: AdmissionLimits
) -> bytes:
    """Hash one bounded member fully so identical duplicate bytes can be proven."""

    digest = hashlib.sha256()
    total = 0
    try:
        with archive.open(info, "r") as reader:
            while chunk := reader.read(_READ_CHUNK_BYTES):
                total += len(chunk)
                if total > info.file_size:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                if total > limits.max_member_bytes:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
                digest.update(chunk)
    except _AdmissionFailure:
        raise
    except (OSError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT) from error
    if total != info.file_size:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
    return digest.digest()


def _secure_parent(root: Path, relative: Path) -> Path:
    current = root
    for part in relative.parts[:-1]:
        current = current / part
        try:
            current.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as error:
            raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
        try:
            value = current.lstat()
        except OSError as error:
            raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
        if not stat.S_ISDIR(value.st_mode) or current.is_symlink():
            raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
        try:
            os.chmod(current, 0o700)
        except OSError as error:
            raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    return current / relative.name


def _write_archive_member(
    reader: IO[bytes],
    destination: Path,
    *,
    relative: Path,
    suffix: str,
    declared_size: int,
    limits: AdmissionLimits,
) -> _MemberIdentity:
    target = _secure_parent(destination, relative)
    digest = hashlib.sha256()
    prefix = bytearray()
    total = 0
    decoder = (
        codecs.getincrementaldecoder("utf-8")("strict")
        if suffix in _TEXT_EXTENSIONS or not suffix
        else None
    )
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            while True:
                chunk = reader.read(_READ_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > declared_size:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                if total > limits.max_member_bytes:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
                if len(prefix) < 512:
                    prefix.extend(chunk[: 512 - len(prefix)])
                if decoder is not None:
                    if b"\x00" in chunk:
                        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)
                    try:
                        decoder.decode(chunk, final=False)
                    except UnicodeDecodeError as error:
                        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH) from error
                digest.update(chunk)
                view = memoryview(chunk)
                while view:
                    written = os.write(descriptor, view)
                    if written < 1:
                        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE)
                    view = view[written:]
            if decoder is not None:
                try:
                    decoder.decode(b"", final=True)
                except UnicodeDecodeError as error:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH) from error
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    if total != declared_size:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
    _validate_member_prefix(suffix, bytes(prefix))
    try:
        os.chmod(target, 0o600)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    return _MemberIdentity(relative.as_posix(), digest.hexdigest(), total)


def _enforce_archive_totals(
    *,
    file_count: int,
    total_bytes: int,
    source_bytes: int,
    limits: AdmissionLimits,
) -> None:
    if file_count > limits.max_archive_members or total_bytes > limits.max_extracted_bytes:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
    if total_bytes > source_bytes * limits.max_compression_ratio:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)


def _preflight_zip_directory(source: Path, *, limits: AdmissionLimits) -> int:
    """Bound ZIP central-directory parsing before ZipFile allocates its member list."""

    try:
        source_size = source.stat().st_size
        tail_size = min(source_size, 65_557)
        with source.open("rb") as handle:
            handle.seek(source_size - tail_size)
            tail = handle.read(tail_size)
            end_offset = tail.rfind(b"PK\x05\x06")
            if end_offset < 0 or len(tail) - end_offset < 22:
                raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
            (
                disk_number,
                directory_disk,
                disk_entries,
                total_entries,
                directory_size,
                directory_offset,
                comment_size,
            ) = struct.unpack_from("<4H2LH", tail, end_offset + 4)
            if end_offset + 22 + comment_size != len(tail):
                raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
            if disk_number != 0 or directory_disk != 0 or disk_entries != total_entries:
                raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
            directory_end_limit = source_size - tail_size + end_offset
            if (
                total_entries == 0xFFFF
                or directory_size == 0xFFFFFFFF
                or directory_offset == 0xFFFFFFFF
            ):
                locator_offset = tail.rfind(b"PK\x06\x07", 0, end_offset)
                if locator_offset < 0 or end_offset - locator_offset != 20:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                zip64_disk, zip64_offset, disk_count = struct.unpack_from(
                    "<LQL", tail, locator_offset + 4
                )
                if zip64_disk != 0 or disk_count != 1:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                handle.seek(zip64_offset)
                zip64 = handle.read(56)
                if len(zip64) != 56 or not zip64.startswith(b"PK\x06\x06"):
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                record_size = struct.unpack_from("<Q", zip64, 4)[0]
                zip64_disk_number, zip64_directory_disk = struct.unpack_from("<LL", zip64, 16)
                zip64_disk_entries = struct.unpack_from("<Q", zip64, 24)[0]
                total_entries = struct.unpack_from("<Q", zip64, 32)[0]
                directory_size = struct.unpack_from("<Q", zip64, 40)[0]
                directory_offset = struct.unpack_from("<Q", zip64, 48)[0]
                if (
                    record_size < 44
                    or zip64_disk_number != 0
                    or zip64_directory_disk != 0
                    or zip64_disk_entries != total_entries
                ):
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                directory_end_limit = zip64_offset
    except _AdmissionFailure:
        raise
    except (OSError, struct.error) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT) from error
    if (
        total_entries > limits.max_archive_members
        or directory_size > _MAX_ZIP_CENTRAL_DIRECTORY_BYTES
    ):
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
    if directory_offset + directory_size > directory_end_limit:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
    return int(total_entries)


def _extract_zip(
    source: Path,
    destination: Path,
    *,
    policy: ArchiveMemberPolicy,
    limits: AdmissionLimits,
    source_bytes: int,
) -> list[_MemberIdentity]:
    advertised_entry_count = _preflight_zip_directory(source, limits=limits)
    seen: set[str] = set()
    files: set[str] = set()
    required_directories: set[str] = set()
    canonical_spellings: dict[str, str] = {}
    entries: list[tuple[zipfile.ZipInfo, Path, str]] = []
    exact_files: dict[str, zipfile.ZipInfo] = {}
    duplicate_digests: dict[str, bytes] = {}
    file_count = 0
    total_bytes = 0
    try:
        with zipfile.ZipFile(source) as archive:
            archive_entries = archive.infolist()
            if len(archive_entries) > limits.max_archive_members:
                raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
            if len(archive_entries) != advertised_entry_count:
                raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
            for info in archive_entries:
                if info.flag_bits & 0x1:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_ENCRYPTED)
                if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                is_directory = info.is_dir()
                mode = info.external_attr >> 16
                file_type = stat.S_IFMT(mode)
                if file_type == stat.S_IFLNK:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LINK)
                if file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_SPECIAL_FILE)
                if file_type != 0 and (file_type == stat.S_IFDIR) != is_directory:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                if info.create_system == 0 and info.external_attr & 0x0400:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LINK)
                if info.orig_filename != info.filename:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
                relative = _safe_member_path(
                    info.filename, is_directory=is_directory, limits=limits
                )
                if is_directory:
                    _register_member_path(
                        relative,
                        is_directory=True,
                        seen=seen,
                        files=files,
                        required_directories=required_directories,
                        canonical_spellings=canonical_spellings,
                    )
                    if info.file_size:
                        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
                    continue
                suffix = _declared_extension(relative, policy)
                relative, suffix = _normalize_member_identity(
                    archive, info, relative, suffix, policy
                )
                if mode & 0o111 and not (
                    policy.normalize_image_execute_bits and suffix in _SIGNED_IMAGE_EXTENSIONS
                ):
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_EXECUTABLE)
                file_count += 1
                total_bytes += info.file_size
                if info.file_size > limits.max_member_bytes:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
                if info.file_size > max(1, info.compress_size) * limits.max_compression_ratio:
                    raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_LIMIT)
                _enforce_archive_totals(
                    file_count=file_count,
                    total_bytes=total_bytes,
                    source_bytes=source_bytes,
                    limits=limits,
                )
                rendered = relative.as_posix()
                previous = exact_files.get(rendered)
                if previous is not None:
                    if (
                        not policy.collapse_identical_duplicate_files
                        or previous.filename != info.filename
                        or previous.file_size != info.file_size
                    ):
                        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)
                    previous_digest = duplicate_digests.get(rendered)
                    if previous_digest is None:
                        previous_digest = _zip_member_sha256(archive, previous, limits=limits)
                        duplicate_digests[rendered] = previous_digest
                    if not hmac.compare_digest(
                        previous_digest, _zip_member_sha256(archive, info, limits=limits)
                    ):
                        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)
                    continue
                _register_member_path(
                    relative,
                    is_directory=False,
                    seen=seen,
                    files=files,
                    required_directories=required_directories,
                    canonical_spellings=canonical_spellings,
                )
                exact_files[rendered] = info
                entries.append((info, relative, suffix))
            if not entries:
                raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
            _require_storage_capacity(destination, total_bytes)
            result: list[_MemberIdentity] = []
            for info, relative, suffix in sorted(entries, key=lambda item: item[1].as_posix()):
                with archive.open(info, "r") as reader:
                    result.append(
                        _write_archive_member(
                            reader,
                            destination,
                            relative=relative,
                            suffix=suffix,
                            declared_size=info.file_size,
                            limits=limits,
                        )
                    )
            return result
    except _AdmissionFailure:
        raise
    except (
        OSError,
        RuntimeError,
        EOFError,
        UnicodeError,
        ValueError,
        OverflowError,
        zipfile.BadZipFile,
        zlib.error,
    ) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT) from error


def _inventory_digest(members: Iterable[_MemberIdentity]) -> str:
    digest = hashlib.sha256(b"warehouse-vpc-model-input-inventory-v1\x00")
    for member in sorted(members, key=lambda item: item.relative_path):
        path = member.relative_path.encode("utf-8")
        digest.update(len(path).to_bytes(4, "big"))
        digest.update(path)
        digest.update(bytes.fromhex(member.sha256))
        digest.update(member.byte_size.to_bytes(8, "big"))
    return digest.hexdigest()


def _write_record(path: Path, record: ContractModel) -> None:
    payload = cast(JsonValue, record.model_dump(mode="json"))
    content = canonical_bytes(payload, max_bytes=_RECORD_MAX_BYTES)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            view = memoryview(content)
            while view:
                written = os.write(descriptor, view)
                if written < 1:
                    raise OSError("short record write")
                view = view[written:]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
    try:
        path.chmod(0o600)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error


def _read_record[RecordT: ContractModel](path: Path, record_type: type[RecordT]) -> RecordT:
    try:
        raw = _read_stable_private_bytes(path, max_bytes=_RECORD_MAX_BYTES)
        parsed = parse_json_strict(raw, max_bytes=_RECORD_MAX_BYTES)
        return record_type.model_validate(parsed)
    except (OSError, ValueError, _AdmissionFailure) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error


def _hash_existing_file(path: Path, *, expected: BlobIdentity) -> None:
    digest, size, _prefix = _stable_existing_file(path, max_bytes=expected.byte_size)
    if size != expected.byte_size or not hmac.compare_digest(digest, expected.sha256):
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)


def _stable_existing_file(path: Path, *, max_bytes: int) -> tuple[str, int, bytes]:
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    try:
        before = _signature(os.fstat(descriptor))
        if (
            not stat.S_ISREG(before.mode)
            or stat.S_IMODE(before.mode) != 0o600
            or before.owner != os.geteuid()
            or before.links != 1
            or before.size > max_bytes
        ):
            raise ValueError("unsafe admitted source")
        digest = hashlib.sha256()
        prefix = bytearray()
        total = 0
        while True:
            chunk = os.read(descriptor, _READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("admitted source exceeds its bound")
            if len(prefix) < 512:
                prefix.extend(chunk[: 512 - len(prefix)])
            digest.update(chunk)
        after = _signature(os.fstat(descriptor))
    except (OSError, ValueError) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    finally:
        os.close(descriptor)
    try:
        path_after = _signature(path.lstat())
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    if before != after or before != path_after or total != before.size:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    return digest.hexdigest(), before.size, bytes(prefix)


def _read_stable_private_bytes(path: Path, *, max_bytes: int) -> bytes:
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    chunks: list[bytes] = []
    total = 0
    try:
        before = _signature(os.fstat(descriptor))
        if (
            not stat.S_ISREG(before.mode)
            or stat.S_IMODE(before.mode) != 0o600
            or before.owner != os.geteuid()
            or before.links != 1
            or before.size > max_bytes
        ):
            raise ValueError("unsafe private record")
        while True:
            chunk = os.read(descriptor, min(_READ_CHUNK_BYTES, max_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("private record exceeds bound")
        after = _signature(os.fstat(descriptor))
    except (OSError, ValueError) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    finally:
        os.close(descriptor)
    try:
        path_after = _signature(path.lstat())
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    if before != after or before != path_after or total != before.size:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    return b"".join(chunks)


def _scan_payload(payload: Path, *, record: AdmittedInputRecord) -> list[_MemberIdentity]:
    try:
        root_stat = payload.lstat()
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    if (
        not stat.S_ISDIR(root_stat.st_mode)
        or payload.is_symlink()
        or stat.S_IMODE(root_stat.st_mode) != 0o700
        or root_stat.st_uid != os.geteuid()
    ):
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    policy = record.member_policy
    if policy is None:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    limits = record.admission_limits
    members: list[_MemberIdentity] = []
    seen: set[str] = set()
    files: set[str] = set()
    required_directories: set[str] = set()
    actual_directories: set[str] = set()
    canonical_spellings: dict[str, str] = {}
    file_count = 0
    total_bytes = 0
    entry_count = 0
    maximum_entries = record.archive_member_count * limits.max_path_depth
    pending = [payload]
    try:
        while pending:
            directory = pending.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    entry_count += 1
                    if entry_count > maximum_entries:
                        raise ValueError("payload entry count")
                    path = Path(entry.path)
                    value = entry.stat(follow_symlinks=False)
                    relative_text = path.relative_to(payload).as_posix()
                    is_directory = stat.S_ISDIR(value.st_mode)
                    if stat.S_ISLNK(value.st_mode):
                        raise ValueError("payload link")
                    if not is_directory and not stat.S_ISREG(value.st_mode):
                        raise ValueError("payload special file")
                    relative = _safe_member_path(
                        relative_text,
                        is_directory=is_directory,
                        limits=limits,
                    )
                    _register_member_path(
                        relative,
                        is_directory=is_directory,
                        seen=seen,
                        files=files,
                        required_directories=required_directories,
                        canonical_spellings=canonical_spellings,
                    )
                    if is_directory:
                        if stat.S_IMODE(value.st_mode) != 0o700 or value.st_uid != os.geteuid():
                            raise ValueError("payload directory mode")
                        actual_directories.add(relative_text.casefold())
                        pending.append(path)
                        continue

                    file_count += 1
                    if file_count > record.archive_member_count:
                        raise ValueError("payload file count")
                    if value.st_size > limits.max_member_bytes:
                        raise ValueError("payload member size")
                    total_bytes += value.st_size
                    if (
                        total_bytes > record.extracted_byte_size
                        or total_bytes > limits.max_extracted_bytes
                        or total_bytes > record.blob.byte_size * limits.max_compression_ratio
                    ):
                        raise ValueError("payload total size")
                    suffix = _declared_extension(relative, policy)
                    file_digest, file_size, prefix = _stable_existing_file(
                        path, max_bytes=limits.max_member_bytes
                    )
                    if file_size != value.st_size:
                        raise ValueError("payload file identity")
                    _validate_member_prefix(suffix, prefix)
                    members.append(_MemberIdentity(relative_text, file_digest, file_size))
        if actual_directories != required_directories:
            raise ValueError("payload contains an empty or ambiguous directory")
    except (OSError, ValueError, _AdmissionFailure) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    return members


def _remove_private_tree(path: Path, *, expected_parent: Path) -> None:
    if path.parent != expected_parent:
        raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE)
    try:
        value = path.lstat()
    except FileNotFoundError:
        return
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    if not stat.S_ISDIR(value.st_mode) or path.is_symlink() or value.st_uid != os.geteuid():
        raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE)
    try:
        shutil.rmtree(path)
    except OSError as error:
        raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE) from error


def _bounded_child_names(directory: Path, *, maximum: int) -> set[str]:
    names: set[str] = set()
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                names.add(entry.name)
                if len(names) > maximum:
                    raise ValueError("unexpected child count")
    except (OSError, ValueError) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    return names


def _validate_admitted_directory(directory: Path) -> AdmittedInputRecord:
    try:
        value = directory.lstat()
        if (
            not stat.S_ISDIR(value.st_mode)
            or directory.is_symlink()
            or stat.S_IMODE(value.st_mode) != 0o700
            or value.st_uid != os.geteuid()
        ):
            raise ValueError("unsafe admitted directory")
        names = _bounded_child_names(directory, maximum=3)
    except (OSError, ValueError) as error:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT) from error
    record = _read_record(directory / "record.json", AdmittedInputRecord)
    if directory.name != record.blob.sha256:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    _hash_existing_file(directory / "source.blob", expected=record.blob)
    if _PROFILE_DEFINITIONS[record.media_profile].archive:
        if names != {"payload", "record.json", "source.blob"}:
            raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
        members = _scan_payload(directory / "payload", record=record)
        if (
            len(members) != record.archive_member_count
            or sum(member.byte_size for member in members) != record.extracted_byte_size
            or not hmac.compare_digest(_inventory_digest(members), record.content_inventory_sha256)
        ):
            raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    elif names != {"record.json", "source.blob"}:
        raise _AdmissionFailure(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    return record


def verify_admitted_input(workspace: ModelingWorkspace, digest: str) -> AdmissionResult:
    """Re-hash one admitted source and its extracted inventory before reuse."""

    _validate_workspace(workspace)
    if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
        raise ModelInputAdmissionError(AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    directory = workspace.admitted / digest
    try:
        record = _validate_admitted_directory(directory)
    except _AdmissionFailure as failure:
        raise ModelInputAdmissionError(failure.code) from None
    return AdmissionResult(record, directory)


def _commit_admitted(
    staging: Path, workspace: ModelingWorkspace, record: AdmittedInputRecord
) -> Path:
    _write_record(staging / "record.json", record)
    destination = workspace.admitted / record.blob.sha256
    try:
        staging.rename(destination)
        return destination
    except FileExistsError:
        existing = _validate_admitted_directory(destination)
        if existing != record:
            raise _AdmissionFailure(AdmissionErrorCode.ADMISSION_IDENTITY_CONFLICT)
        return destination
    except OSError as error:
        if destination.exists():
            existing = _validate_admitted_directory(destination)
            if existing == record:
                return destination
            raise _AdmissionFailure(AdmissionErrorCode.ADMISSION_IDENTITY_CONFLICT) from error
        raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error


def _validate_quarantine_directory(directory: Path, expected: QuarantineRecord) -> None:
    try:
        value = directory.lstat()
        names = _bounded_child_names(directory, maximum=2)
        if (
            not stat.S_ISDIR(value.st_mode)
            or directory.is_symlink()
            or stat.S_IMODE(value.st_mode) != 0o700
            or value.st_uid != os.geteuid()
            or names != {"record.json", "source.blob"}
        ):
            raise ValueError("unsafe quarantine directory")
    except (OSError, ValueError) as error:
        raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    record = _read_record(directory / "record.json", QuarantineRecord)
    if record != expected:
        raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE)
    _hash_existing_file(directory / "source.blob", expected=expected.blob)


def _quarantine(
    staging: Path,
    workspace: ModelingWorkspace,
    *,
    blob: BlobIdentity,
    profile: InputMediaProfile,
    reason: AdmissionErrorCode,
) -> str:
    payload = staging / "payload"
    if payload.exists() or payload.is_symlink():
        _remove_private_tree(payload, expected_parent=staging)
    record_path = staging / "record.json"
    if record_path.exists() or record_path.is_symlink():
        try:
            value = record_path.lstat()
            if not stat.S_ISREG(value.st_mode) or record_path.is_symlink():
                raise OSError("unsafe staging record")
            record_path.unlink()
        except OSError as error:
            raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    record = QuarantineRecord(blob=blob, media_profile=profile, reason_code=reason)
    _write_record(record_path, record)
    digest_root = workspace.quarantine / blob.sha256
    try:
        _require_secure_directory(digest_root, create=True)
        profile_root = digest_root / profile.value
        _require_secure_directory(profile_root, create=True)
    except ModelInputAdmissionError as error:
        raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    destination = profile_root / reason.value
    try:
        staging.rename(destination)
    except FileExistsError:
        _validate_quarantine_directory(destination, record)
    except OSError as error:
        if destination.exists():
            _validate_quarantine_directory(destination, record)
        else:
            raise _AdmissionFailure(AdmissionErrorCode.WORKSPACE_UNSAFE) from error
    return f"{blob.sha256}:{profile.value}:{reason.value}"


def admit_local_input(
    workspace: ModelingWorkspace,
    source: Path,
    declaration: InputDeclaration,
    *,
    limits: AdmissionLimits | None = None,
) -> AdmissionResult:
    """Admit one exact local input; this boundary has no network/download path."""

    _validate_workspace(workspace)
    try:
        declaration = InputDeclaration.model_validate(declaration.model_dump(mode="python"))
        selected_limits = AdmissionLimits.model_validate(
            (limits or AdmissionLimits()).model_dump(mode="python")
        )
    except (TypeError, ValueError):
        raise ModelInputAdmissionError(AdmissionErrorCode.DECLARATION_INVALID) from None
    try:
        source_signature = _validate_source_path(workspace, source)
    except _AdmissionFailure as failure:
        raise ModelInputAdmissionError(failure.code) from None
    if declaration.expected_blob.byte_size > selected_limits.max_input_bytes:
        raise ModelInputAdmissionError(AdmissionErrorCode.INPUT_LIMIT)
    if source_signature.size > selected_limits.max_input_bytes:
        raise ModelInputAdmissionError(AdmissionErrorCode.INPUT_LIMIT)
    try:
        _require_storage_capacity(workspace.incoming, source_signature.size)
    except _AdmissionFailure as failure:
        raise ModelInputAdmissionError(failure.code) from None

    try:
        raw_staging = tempfile.mkdtemp(prefix=".p4-intake-", dir=workspace.incoming)
        staging = Path(raw_staging)
        os.chmod(staging, 0o700)
    except OSError:
        raise ModelInputAdmissionError(AdmissionErrorCode.LOCAL_IO_FAILURE) from None
    actual_blob: BlobIdentity | None = None
    try:
        copied = _copy_and_hash_source(
            source,
            staging / "source.blob",
            media_type=declaration.expected_blob.media_type,
            max_bytes=selected_limits.max_input_bytes,
            expected_source=source_signature,
        )
        actual_blob = copied.blob
        if actual_blob.byte_size != declaration.expected_blob.byte_size:
            raise _AdmissionFailure(AdmissionErrorCode.SIZE_MISMATCH, actual_blob=actual_blob)
        if not hmac.compare_digest(actual_blob.sha256, declaration.expected_blob.sha256):
            raise _AdmissionFailure(AdmissionErrorCode.DIGEST_MISMATCH, actual_blob=actual_blob)
        _validate_top_level_profile(
            staging / "source.blob", source_name=source.name, declaration=declaration
        )

        members: list[_MemberIdentity] = []
        definition = _PROFILE_DEFINITIONS[declaration.media_profile]
        if definition.archive:
            policy = declaration.member_policy
            if policy is None:  # Defensive recheck for unsafe model construction.
                raise _AdmissionFailure(AdmissionErrorCode.ARCHIVE_CORRUPT)
            payload = staging / "payload"
            try:
                payload.mkdir(mode=0o700)
                payload.chmod(0o700)
            except OSError as error:
                raise _AdmissionFailure(AdmissionErrorCode.LOCAL_IO_FAILURE) from error
            members = _extract_zip(
                staging / "source.blob",
                payload,
                policy=policy,
                limits=selected_limits,
                source_bytes=actual_blob.byte_size,
            )
        record = AdmittedInputRecord(
            source_asset=declaration.source_asset,
            blob=actual_blob,
            media_profile=declaration.media_profile,
            member_policy=declaration.member_policy,
            admission_limits=selected_limits,
            archive_member_count=len(members),
            extracted_byte_size=sum(member.byte_size for member in members),
            content_inventory_sha256=_inventory_digest(members),
        )
        destination = _commit_admitted(staging, workspace, record)
        _LOGGER.info("model_input_admitted sha256=%s", actual_blob.sha256)
        return AdmissionResult(record, destination)
    except _AdmissionFailure as failure:
        quarantined = failure.actual_blob or actual_blob
        quarantine_id: str | None = None
        if quarantined is not None and (staging / "source.blob").is_file():
            try:
                quarantine_id = _quarantine(
                    staging,
                    workspace,
                    blob=quarantined,
                    profile=declaration.media_profile,
                    reason=failure.code,
                )
            except _AdmissionFailure:
                raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from None
            _LOGGER.warning(
                "model_input_quarantined sha256=%s reason=%s",
                quarantined.sha256,
                failure.code.value,
            )
        raise ModelInputAdmissionError(failure.code, quarantine_id=quarantine_id) from None
    finally:
        if staging.exists() or staging.is_symlink():
            try:
                _remove_private_tree(staging, expected_parent=workspace.incoming)
            except _AdmissionFailure:
                raise ModelInputAdmissionError(AdmissionErrorCode.WORKSPACE_UNSAFE) from None
