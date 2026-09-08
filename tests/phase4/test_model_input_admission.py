from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import stat
import struct
import subprocess
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import psutil
import pytest

from scripts.scan_repository_secrets import (
    scan_generated_artifacts,
    scan_repository,
    validate_modeling_workspace_boundary,
)
from warehouse_vpc.modeling import intake
from warehouse_vpc.modeling.intake import (
    AdmissionErrorCode,
    AdmissionLimits,
    AdmittedInputRecord,
    ArchiveMemberPolicy,
    InputDeclaration,
    InputMediaProfile,
    ModelInputAdmissionError,
    admit_local_input,
    initialize_modeling_workspace,
    open_modeling_workspace,
    verify_admitted_input,
    verify_modeling_repository_boundary,
)
from warehouse_vpc.modeling.manifests import (
    AssetPurpose,
    BlobIdentity,
    ManifestDocumentV1,
    SourceAssetManifestBody,
    SourceAssetRole,
)


class _SyntheticDiskUsage(NamedTuple):
    total: int
    used: int
    free: int


class _SyntheticPartition(NamedTuple):
    device: str
    mountpoint: str
    fstype: str
    opts: str


def _repository(root: Path, *, ignored: bool = True) -> Path:
    subprocess.run(["git", "init", "--quiet", root], check=True)
    if ignored:
        (root / ".gitignore").write_text("/data/modeling/\n")
    return root


def _workspace(root: Path) -> intake.ModelingWorkspace:
    return initialize_modeling_workspace(_repository(root))


def _blob(path: Path, media_type: str) -> BlobIdentity:
    content = path.read_bytes()
    return BlobIdentity(
        sha256=hashlib.sha256(content).hexdigest(),
        byte_size=len(content),
        media_type=media_type,
    )


def _source_manifest(
    blob: BlobIdentity, *, role: SourceAssetRole = SourceAssetRole.ARCHIVE
) -> ManifestDocumentV1:
    purpose = (
        AssetPurpose.BASE_MODEL if role is SourceAssetRole.BASE_MODEL else AssetPurpose.TRAINING
    )
    return ManifestDocumentV1.create(
        SourceAssetManifestBody(
            source_asset_id="synthetic-source",
            source_name="Synthetic local source",
            source_version="v1",
            source_locator_digest=hashlib.sha256(b"synthetic-local-locator").hexdigest(),
            role=role,
            blob=blob,
            purposes=(purpose,),
            approval_reference="synthetic-test-approval",
        )
    )


def _zip(
    path: Path,
    members: list[tuple[str, bytes]],
    *,
    modes: dict[str, int] | None = None,
) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = ((modes or {}).get(name, stat.S_IFREG | 0o600)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)


def _zip_declaration(
    path: Path,
    *,
    extensions: tuple[str, ...] = (".jpg", ".txt"),
    expected: BlobIdentity | None = None,
) -> InputDeclaration:
    return InputDeclaration(
        source_asset=_source_manifest(expected or _blob(path, "application/zip")),
        media_profile=InputMediaProfile.ZIP_ARCHIVE,
        member_policy=ArchiveMemberPolicy(allowed_extensions=extensions),
    )


def _json_annotation_declaration(path: Path) -> InputDeclaration:
    blob = _blob(path, "application/json")
    return InputDeclaration(
        source_asset=ManifestDocumentV1.create(
            SourceAssetManifestBody(
                source_asset_id="synthetic-annotations",
                source_name="Synthetic annotations",
                source_version="v1",
                source_locator_digest=hashlib.sha256(b"synthetic-json-locator").hexdigest(),
                role=SourceAssetRole.ANNOTATIONS,
                blob=blob,
                purposes=(AssetPurpose.TRAINING,),
                approval_reference="synthetic-test-approval",
            )
        ),
        media_profile=InputMediaProfile.JSON_ANNOTATIONS,
    )


def _assert_code(
    error: pytest.ExceptionInfo[ModelInputAdmissionError], code: AdmissionErrorCode
) -> None:
    assert error.value.code is code
    assert str(error.value) == f"model input admission failed: {code.value}"


def test_workspace_is_fixed_ignored_untracked_and_owner_only(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    assert workspace.root == tmp_path / "data/modeling"
    for name in intake.MODELING_WORKSPACE_DIRECTORIES:
        directory = getattr(workspace, name)
        assert directory.is_dir()
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    verify_modeling_repository_boundary(tmp_path)


def _mock_external_mount(
    monkeypatch: pytest.MonkeyPatch,
    volume: Path,
    *,
    device: str = "/dev/synthetic-external",
    fstype: str = "apfs",
    options: str = "rw,local",
    block_device: bool = True,
) -> None:
    monkeypatch.setattr(
        "warehouse_vpc.modeling.intake.os.path.ismount",
        lambda candidate: Path(candidate) == volume,
    )
    monkeypatch.setattr(intake, "_storage_devices_differ", lambda _left, _right: True)
    monkeypatch.setattr(intake, "_external_device_is_block", lambda _device: block_device)
    monkeypatch.setattr("warehouse_vpc.modeling.intake.sys.platform", "darwin")
    monkeypatch.setattr(
        "warehouse_vpc.modeling.intake.psutil.disk_partitions",
        lambda **_kwargs: [
            _SyntheticPartition(
                device=device,
                mountpoint=str(volume),
                fstype=fstype,
                opts=options,
            )
        ],
    )


def _external_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path, intake.ModelingWorkspace]:
    repository = tmp_path / "repository"
    volume = tmp_path / "external-volume"
    volume.mkdir(mode=0o700)
    _repository(repository)
    _mock_external_mount(monkeypatch, volume)
    workspace = initialize_modeling_workspace(repository, storage_volume=volume)
    return repository, volume, workspace


def test_external_workspace_is_explicit_mounted_distinct_and_owner_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, volume, workspace = _external_workspace(tmp_path, monkeypatch)

    assert workspace.root == volume / intake.EXTERNAL_MODELING_WORKSPACE_NAME
    assert workspace.storage_volume == volume
    assert workspace.storage_device_id == volume.stat().st_dev
    for name in intake.MODELING_WORKSPACE_DIRECTORIES:
        directory = getattr(workspace, name)
        assert directory.is_dir()
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700

    assert open_modeling_workspace(repository, storage_volume=volume) == workspace


def test_external_workspace_admits_and_reverifies_one_declared_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repository_root, _volume, workspace = _external_workspace(tmp_path, monkeypatch)
    source = workspace.incoming / "external-source.zip"
    _zip(source, [("images/sample.jpg", b"\xff\xd8\xffexternal")])

    admitted = admit_local_input(workspace, source, _zip_declaration(source))

    assert admitted.record.blob.sha256
    assert verify_admitted_input(workspace, admitted.record.blob.sha256) == admitted


def test_external_workspace_rejects_relative_symlink_and_unmounted_volumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    _repository(repository)
    volume = tmp_path / "external-volume"
    volume.mkdir(mode=0o700)

    for candidate in (Path("relative-volume"), volume):
        with pytest.raises(ModelInputAdmissionError) as error:
            initialize_modeling_workspace(repository, storage_volume=candidate)
        _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)

    monkeypatch.setattr(
        "warehouse_vpc.modeling.intake.os.path.ismount",
        lambda candidate: Path(candidate) == volume,
    )
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(repository, storage_volume=volume)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)

    alias = tmp_path / "volume-alias"
    alias.symlink_to(volume, target_is_directory=True)
    _mock_external_mount(monkeypatch, alias)
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(repository, storage_volume=alias)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)


@pytest.mark.parametrize(
    ("options", "device", "fstype", "block_device"),
    [
        ("rw,local,noowners", "/dev/synthetic-external", "apfs", True),
        ("rw", "/dev/synthetic-external", "apfs", True),
        ("ro,local", "/dev/synthetic-external", "apfs", True),
        ("rw,local", "server:/warehouse", "nfs", True),
        ("rw,local", "/dev/fuse", "fuse.unknown", False),
    ],
)
def test_external_workspace_rejects_ownership_disabled_read_only_and_non_local_mounts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: str,
    device: str,
    fstype: str,
    block_device: bool,
) -> None:
    repository = _repository(tmp_path / "repository")
    volume = tmp_path / "external-volume"
    volume.mkdir(mode=0o700)
    _mock_external_mount(
        monkeypatch,
        volume,
        device=device,
        fstype=fstype,
        options=options,
        block_device=block_device,
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(repository, storage_volume=volume)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)


def test_external_workspace_normalizes_mount_inventory_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = _repository(tmp_path / "repository")
    volume = tmp_path / "external-volume"
    volume.mkdir(mode=0o700)
    monkeypatch.setattr(
        "warehouse_vpc.modeling.intake.os.path.ismount",
        lambda candidate: Path(candidate) == volume,
    )
    monkeypatch.setattr(intake, "_storage_devices_differ", lambda _left, _right: True)

    def unavailable_mount_inventory(**_kwargs: object) -> list[_SyntheticPartition]:
        raise psutil.AccessDenied(pid=1)

    monkeypatch.setattr(
        "warehouse_vpc.modeling.intake.psutil.disk_partitions",
        unavailable_mount_inventory,
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(repository, storage_volume=volume)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)


def test_external_workspace_rejects_world_writable_and_repository_related_mounts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = _repository(tmp_path / "repository")
    world_writable = tmp_path / "world-writable"
    world_writable.mkdir(mode=0o707)
    world_writable.chmod(0o707)
    _mock_external_mount(monkeypatch, world_writable)
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(repository, storage_volume=world_writable)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)

    for candidate in (repository, repository / "nested-mount", tmp_path):
        candidate.mkdir(mode=0o700, exist_ok=True)
        _mock_external_mount(monkeypatch, candidate)
        with pytest.raises(ModelInputAdmissionError) as error:
            initialize_modeling_workspace(repository, storage_volume=candidate)
        _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)


def test_external_workspace_open_fails_closed_for_missing_or_replaced_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, volume, workspace = _external_workspace(tmp_path, monkeypatch)

    shutil.rmtree(workspace.root)
    with pytest.raises(ModelInputAdmissionError) as error:
        open_modeling_workspace(repository, storage_volume=volume)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)

    recreated = initialize_modeling_workspace(repository, storage_volume=volume)
    assert recreated.storage_device_id is not None
    replaced = replace(recreated, storage_device_id=recreated.storage_device_id + 1)
    with pytest.raises(ModelInputAdmissionError) as error:
        verify_admitted_input(replaced, "0" * 64)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)

    monkeypatch.setattr(
        "warehouse_vpc.modeling.intake.os.path.ismount",
        lambda _candidate: False,
    )
    with pytest.raises(ModelInputAdmissionError) as error:
        verify_admitted_input(recreated, "0" * 64)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)


def test_external_workspace_does_not_require_writable_volume_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, volume, workspace = _external_workspace(tmp_path, monkeypatch)

    volume.chmod(0o500)
    try:
        assert open_modeling_workspace(repository, storage_volume=volume) == workspace
    finally:
        volume.chmod(0o700)


def test_workspace_rejects_missing_ignore_tracked_content_and_unsafe_mode(tmp_path: Path) -> None:
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(tmp_path / "missing-repository")
    _assert_code(error, AdmissionErrorCode.REPOSITORY_BOUNDARY)

    missing_ignore = tmp_path / "missing-ignore"
    missing_ignore.mkdir()
    _repository(missing_ignore, ignored=False)
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(missing_ignore)
    _assert_code(error, AdmissionErrorCode.REPOSITORY_BOUNDARY)

    tracked = tmp_path / "tracked"
    tracked.mkdir()
    _repository(tracked)
    tracked_file = tracked / "data/modeling/tracked.txt"
    tracked_file.parent.mkdir(parents=True)
    tracked_file.write_text("synthetic")
    subprocess.run(["git", "-C", tracked, "add", "-f", tracked_file], check=True)
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(tracked)
    _assert_code(error, AdmissionErrorCode.REPOSITORY_BOUNDARY)

    unsafe = tmp_path / "unsafe"
    unsafe.mkdir()
    workspace = _workspace(unsafe)
    workspace.root.chmod(0o755)
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(unsafe)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)


def test_workspace_rejects_gitignore_subtree_exceptions(tmp_path: Path) -> None:
    _repository(tmp_path)
    (tmp_path / ".gitignore").write_text(
        "/data/modeling/*\n!/data/modeling/incoming/\n!/data/modeling/incoming/**\n"
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(tmp_path)

    _assert_code(error, AdmissionErrorCode.REPOSITORY_BOUNDARY)

    substituted = tmp_path / "substituted-parent"
    substituted.mkdir()
    workspace = _workspace(substituted)
    actual_data = substituted / "actual-data"
    workspace.root.parent.rename(actual_data)
    workspace.root.parent.symlink_to(actual_data, target_is_directory=True)
    with pytest.raises(ModelInputAdmissionError) as error:
        initialize_modeling_workspace(substituted)
    _assert_code(error, AdmissionErrorCode.WORKSPACE_UNSAFE)


def test_security_scan_rejects_broken_modeling_workspace_symlink(tmp_path: Path) -> None:
    _repository(tmp_path)
    (tmp_path / "src/warehouse_vpc/modeling").mkdir(parents=True)
    workspace = tmp_path / "data/modeling"
    workspace.parent.mkdir()
    workspace.symlink_to(tmp_path / "missing-private-workspace", target_is_directory=True)

    with pytest.raises(ValueError, match="protected modeling workspace boundary is unsafe"):
        scan_repository(tmp_path, gitleaks_runner=lambda _root: 0)


def test_security_scan_rejects_substituted_modeling_workspace_parent(tmp_path: Path) -> None:
    _repository(tmp_path)
    (tmp_path / "src/warehouse_vpc/modeling").mkdir(parents=True)
    actual_data = tmp_path / "actual-data"
    actual_data.mkdir(mode=0o755)
    (tmp_path / "data").symlink_to(actual_data, target_is_directory=True)

    with pytest.raises(ValueError, match="protected modeling workspace parent is unsafe"):
        scan_repository(tmp_path, gitleaks_runner=lambda _root: 0)


@pytest.mark.parametrize("unsafe_kind", ["mode", "symlink"])
def test_security_scan_rejects_unsafe_modeling_workspace_children(
    tmp_path: Path, unsafe_kind: str
) -> None:
    workspace = _workspace(tmp_path)
    (tmp_path / "src/warehouse_vpc/modeling").mkdir(parents=True)
    if unsafe_kind == "mode":
        workspace.incoming.chmod(0o755)
    else:
        workspace.incoming.rmdir()
        outside = tmp_path / "outside-incoming"
        outside.mkdir()
        workspace.incoming.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="protected modeling workspace child is unsafe"):
        validate_modeling_workspace_boundary(tmp_path)


def test_benign_zip_admits_deterministically_without_logging_content(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "private-source-name.zip"
    private_marker = "private-source-marker"
    _zip(
        source,
        [
            ("labels/frame-001.txt", b"0 0.5 0.5 0.2 0.2\n"),
            ("images/frame-001.jpg", b"\xff\xd8\xff" + private_marker.encode()),
        ],
    )
    declaration = _zip_declaration(source)

    with caplog.at_level(logging.INFO, logger="warehouse_vpc.modeling.intake"):
        first = admit_local_input(workspace, source, declaration)
        second = admit_local_input(workspace, source, declaration)

    assert first == second
    assert first.directory.name == declaration.expected_blob.sha256
    assert first.record.archive_member_count == 2
    assert first.record.extracted_byte_size == sum(
        path.stat().st_size for path in (first.directory / "payload").rglob("*") if path.is_file()
    )
    assert (first.directory / "payload/images/frame-001.jpg").read_bytes().startswith(b"\xff\xd8")
    assert verify_admitted_input(workspace, first.record.blob.sha256) == first
    assert source.name not in caplog.text
    assert private_marker not in caplog.text
    assert stat.S_IMODE((first.directory / "source.blob").stat().st_mode) == 0o600
    assert stat.S_IMODE((first.directory / "payload").stat().st_mode) == 0o700


def test_json_annotations_admit_as_an_opaque_non_executable_source(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "annotations.json"
    source.write_text('{"annotations": [], "images": []}', encoding="utf-8")

    admitted = admit_local_input(workspace, source, _json_annotation_declaration(source))

    assert admitted.record.media_profile is InputMediaProfile.JSON_ANNOTATIONS
    assert isinstance(admitted.record.source_asset.body, SourceAssetManifestBody)
    assert admitted.record.source_asset.body.role is SourceAssetRole.ANNOTATIONS
    assert {path.name for path in admitted.directory.iterdir()} == {"record.json", "source.blob"}
    assert verify_admitted_input(workspace, admitted.record.blob.sha256) == admitted


@pytest.mark.parametrize(
    "content",
    [b"[]", b'{"annotations": []}\x00', b'\xff{"annotations": []}'],
)
def test_json_annotation_profile_rejects_non_object_or_non_utf8_content(
    tmp_path: Path, content: bytes
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "annotations.json"
    source.write_bytes(content)

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _json_annotation_declaration(source))

    _assert_code(error, AdmissionErrorCode.MEDIA_TYPE_MISMATCH)


def test_json_annotation_profile_rejects_a_non_annotation_role(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "annotations.json"
    source.write_text("{}", encoding="utf-8")
    blob = _blob(source, "application/json")

    with pytest.raises(ValueError, match="annotations source role"):
        InputDeclaration(
            source_asset=_source_manifest(blob, role=SourceAssetRole.ARCHIVE),
            media_profile=InputMediaProfile.JSON_ANNOTATIONS,
        )


@pytest.mark.parametrize(
    ("field", "code"),
    [
        ("size", AdmissionErrorCode.SIZE_MISMATCH),
        ("digest", AdmissionErrorCode.DIGEST_MISMATCH),
    ],
)
def test_identity_mismatch_quarantines_idempotently(
    tmp_path: Path, field: str, code: AdmissionErrorCode
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    _zip(source, [("labels/frame.txt", b"")])
    actual = _blob(source, "application/zip")
    expected = BlobIdentity(
        sha256="0" * 64 if field == "digest" else actual.sha256,
        byte_size=actual.byte_size + 1 if field == "size" else actual.byte_size,
        media_type=actual.media_type,
    )
    declaration = _zip_declaration(source, extensions=(".txt",), expected=expected)

    with pytest.raises(ModelInputAdmissionError) as first_error:
        admit_local_input(workspace, source, declaration)
    with pytest.raises(ModelInputAdmissionError) as second_error:
        admit_local_input(workspace, source, declaration)

    _assert_code(first_error, code)
    _assert_code(second_error, code)
    assert first_error.value.quarantine_id == second_error.value.quarantine_id
    profile = InputMediaProfile.ZIP_ARCHIVE.value
    reason = workspace.quarantine / actual.sha256 / profile / code.value
    assert {path.name for path in reason.iterdir()} == {"record.json", "source.blob"}
    assert {path.name for path in (workspace.quarantine / actual.sha256).iterdir()} == {profile}


def test_archive_member_order_does_not_change_the_content_inventory(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    members = [("labels/frame.txt", b"synthetic"), ("images/frame.jpg", b"\xff\xd8\xffdata")]
    first_source = workspace.incoming / "first.zip"
    second_source = workspace.incoming / "second.zip"
    _zip(first_source, members)
    _zip(second_source, list(reversed(members)))

    first = admit_local_input(workspace, first_source, _zip_declaration(first_source))
    second = admit_local_input(workspace, second_source, _zip_declaration(second_source))

    assert first.record.blob.sha256 != second.record.blob.sha256
    assert first.record.content_inventory_sha256 == second.record.content_inventory_sha256


def test_admission_retains_exact_source_manifest_and_rejects_conflicting_identity(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "identity.zip"
    _zip(source, [("labels/frame.txt", b"0 0.5 0.5 0.2 0.2\n")])
    declaration = _zip_declaration(source, extensions=(".txt",))

    admitted = admit_local_input(workspace, source, declaration)

    assert admitted.record.source_asset == declaration.source_asset
    assert admitted.record.member_policy == declaration.member_policy
    assert admitted.record.admission_limits == AdmissionLimits()
    assert verify_admitted_input(workspace, admitted.record.blob.sha256).record.source_asset == (
        declaration.source_asset
    )

    body = declaration.source_asset.body
    assert isinstance(body, SourceAssetManifestBody)
    conflicting_manifest = ManifestDocumentV1.create(
        body.model_copy(update={"source_asset_id": "conflicting-source"})
    )
    conflicting = InputDeclaration(
        source_asset=conflicting_manifest,
        media_profile=declaration.media_profile,
        member_policy=declaration.member_policy,
    )
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, conflicting)
    _assert_code(error, AdmissionErrorCode.ADMISSION_IDENTITY_CONFLICT)

    broader_policy = InputDeclaration(
        source_asset=declaration.source_asset,
        media_profile=declaration.media_profile,
        member_policy=ArchiveMemberPolicy(allowed_extensions=(".jpg", ".txt")),
    )
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, broader_policy)
    _assert_code(error, AdmissionErrorCode.ADMISSION_IDENTITY_CONFLICT)

    tighter_limits = AdmissionLimits(max_input_bytes=10_000)
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration, limits=tighter_limits)
    _assert_code(error, AdmissionErrorCode.ADMISSION_IDENTITY_CONFLICT)

    assert verify_admitted_input(workspace, admitted.record.blob.sha256).record.source_asset == (
        declaration.source_asset
    )

    with pytest.raises(ValueError, match="source-asset role"):
        admitted.record.__class__.model_validate(
            {
                **admitted.record.model_dump(mode="python"),
                "source_asset": _source_manifest(admitted.record.blob, role=SourceAssetRole.MEDIA),
            }
        )


def test_source_must_be_owned_regular_and_directly_inside_incoming(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    outside = tmp_path / "outside.zip"
    _zip(outside, [("frame.txt", b"")])
    declaration = _zip_declaration(outside, extensions=(".txt",))
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, outside, declaration)
    _assert_code(error, AdmissionErrorCode.SOURCE_OUTSIDE_INCOMING)

    target = workspace.incoming / "target.zip"
    _zip(target, [("frame.txt", b"")])
    link = workspace.incoming / "link.zip"
    link.symlink_to(target)
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, link, _zip_declaration(target, extensions=(".txt",)))
    _assert_code(error, AdmissionErrorCode.SOURCE_NOT_REGULAR)


def test_extension_magic_and_corruption_are_rejected(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    wrong_extension = workspace.incoming / "source.ZIP"
    _zip(wrong_extension, [("frame.txt", b"")])
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace, wrong_extension, _zip_declaration(wrong_extension, extensions=(".txt",))
        )
    _assert_code(error, AdmissionErrorCode.EXTENSION_MISMATCH)

    wrong_magic = workspace.incoming / "wrong.zip"
    wrong_magic.write_bytes(b"not a zip archive")
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace, wrong_magic, _zip_declaration(wrong_magic, extensions=(".txt",))
        )
    _assert_code(error, AdmissionErrorCode.MEDIA_TYPE_MISMATCH)

    corrupt = workspace.incoming / "corrupt.zip"
    _zip(corrupt, [("frame.txt", b"valid")])
    corrupt.write_bytes(corrupt.read_bytes()[:-8])
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, corrupt, _zip_declaration(corrupt, extensions=(".txt",)))
    _assert_code(error, AdmissionErrorCode.ARCHIVE_CORRUPT)


def test_corrupt_deflate_stream_is_safely_quarantined(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "corrupt-deflate.zip"
    _zip(source, [("frame.txt", b"a" * 1_000)])
    content = bytearray(source.read_bytes())
    local_header = content.find(b"PK\x03\x04")
    assert local_header >= 0
    name_size, extra_size = struct.unpack_from("<HH", content, local_header + 26)
    data_offset = local_header + 30 + name_size + extra_size
    content[data_offset] = content[data_offset] & 0xF8 | 0x06
    source.write_bytes(content)

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))

    _assert_code(error, AdmissionErrorCode.ARCHIVE_CORRUPT)
    assert error.value.quarantine_id is not None


def test_invalid_utf8_zip_member_is_safely_quarantined(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "invalid-utf8.zip"
    _zip(source, [("a.txt", b"synthetic")])
    content = bytearray(source.read_bytes())
    local_header = content.find(b"PK\x03\x04")
    central_header = content.find(b"PK\x01\x02")
    assert local_header >= 0 and central_header >= 0
    local_flags = struct.unpack_from("<H", content, local_header + 6)[0] | 0x800
    central_flags = struct.unpack_from("<H", content, central_header + 8)[0] | 0x800
    struct.pack_into("<H", content, local_header + 6, local_flags)
    struct.pack_into("<H", content, central_header + 8, central_flags)
    content[local_header + 30] = 0xFF
    content[central_header + 46] = 0xFF
    source.write_bytes(content)

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))

    _assert_code(error, AdmissionErrorCode.ARCHIVE_CORRUPT)
    assert error.value.quarantine_id is not None


@pytest.mark.parametrize(
    "member_name",
    [
        "../escape.txt",
        "/absolute.txt",
        "C:/drive.txt",
        "nested\\escape.txt",
        "CON.txt",
        "CONIN$.txt",
        "COM¹.txt",
    ],
)
def test_zip_rejects_nonportable_or_escaping_paths(tmp_path: Path, member_name: str) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "unsafe.zip"
    _zip(source, [(member_name, b"synthetic")])

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))
    _assert_code(error, AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    assert not (tmp_path / "escape.txt").exists()


def test_zip_rejects_nul_truncated_member_identity(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "nul-name.zip"
    _zip(source, [("a.txtx", b"synthetic")])
    content = bytearray(source.read_bytes())
    local_name = content.find(b"a.txtx", content.find(b"PK\x03\x04"))
    central_name = content.find(b"a.txtx", content.find(b"PK\x01\x02"))
    assert local_name >= 0 and central_name >= 0
    content[local_name + 5] = 0
    content[central_name + 5] = 0
    source.write_bytes(content)

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))

    _assert_code(error, AdmissionErrorCode.ARCHIVE_PATH_UNSAFE)
    assert error.value.quarantine_id is not None


@pytest.mark.parametrize(
    "members",
    [
        [("Frame.txt", b"first"), ("frame.txt", b"second")],
        [("parent/one.txt", b"first"), ("Parent/two.txt", b"second")],
        [("parent.txt", b"file"), ("parent.txt/child.txt", b"child")],
    ],
)
def test_zip_rejects_duplicate_and_file_directory_collisions(
    tmp_path: Path, members: list[tuple[str, bytes]]
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "duplicate.zip"
    _zip(source, members)
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace,
            source,
            _zip_declaration(
                source, extensions=(".txt",), expected=_blob(source, "application/zip")
            ),
        )
    _assert_code(error, AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)


def test_identical_duplicate_files_require_explicit_collapse(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "identical-duplicate.zip"
    with pytest.warns(UserWarning, match="Duplicate name"):
        _zip(source, [("data.yaml", b"names: [person]\n"), ("data.yaml", b"names: [person]\n")])

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace,
            source,
            _zip_declaration(source, extensions=(".yaml",)),
        )
    _assert_code(error, AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)

    declaration = _zip_declaration(source, extensions=(".yaml",))
    declaration = declaration.model_copy(
        update={
            "member_policy": ArchiveMemberPolicy(
                allowed_extensions=(".yaml",), collapse_identical_duplicate_files=True
            )
        }
    )
    admitted = admit_local_input(workspace, source, declaration)

    assert admitted.record.archive_member_count == 1
    assert (admitted.directory / "payload/data.yaml").read_bytes() == b"names: [person]\n"
    assert admitted.record.member_policy == declaration.member_policy


def test_duplicate_collapse_rejects_conflicting_bytes(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "conflicting-duplicate.zip"
    with pytest.warns(UserWarning, match="Duplicate name"):
        _zip(source, [("data.yaml", b"first\n"), ("data.yaml", b"second\n")])
    declaration = _zip_declaration(source, extensions=(".yaml",))
    declaration = declaration.model_copy(
        update={
            "member_policy": ArchiveMemberPolicy(
                allowed_extensions=(".yaml",), collapse_identical_duplicate_files=True
            )
        }
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)

    _assert_code(error, AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)


def test_zip_rejects_links_executable_material_and_undeclared_types(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    link_archive = workspace.incoming / "link.zip"
    _zip(
        link_archive,
        [("linked.txt", b"target")],
        modes={"linked.txt": stat.S_IFLNK | 0o777},
    )
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace, link_archive, _zip_declaration(link_archive, extensions=(".txt",))
        )
    _assert_code(error, AdmissionErrorCode.ARCHIVE_LINK)

    executable = workspace.incoming / "executable.zip"
    _zip(executable, [("labels.txt", b"#!/bin/sh\n")])
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, executable, _zip_declaration(executable, extensions=(".txt",)))
    _assert_code(error, AdmissionErrorCode.ARCHIVE_EXECUTABLE)

    undeclared = workspace.incoming / "undeclared.zip"
    _zip(undeclared, [("notes.md", b"synthetic")])
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, undeclared, _zip_declaration(undeclared, extensions=(".txt",)))
    _assert_code(error, AdmissionErrorCode.ARCHIVE_UNDECLARED_TYPE)


def test_image_execute_bits_require_explicit_normalization_and_are_not_preserved(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "publisher-images.zip"
    _zip(
        source,
        [("images/frame.jpg", b"\xff\xd8\xffsynthetic")],
        modes={"images/frame.jpg": stat.S_IFREG | 0o755},
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _zip_declaration(source))
    _assert_code(error, AdmissionErrorCode.ARCHIVE_EXECUTABLE)

    declaration = _zip_declaration(source)
    declaration = declaration.model_copy(
        update={
            "member_policy": ArchiveMemberPolicy(
                allowed_extensions=(".jpg",), normalize_image_execute_bits=True
            )
        }
    )
    admitted = admit_local_input(workspace, source, declaration)

    extracted = admitted.directory / "payload/images/frame.jpg"
    assert stat.S_IMODE(extracted.stat().st_mode) == 0o600


def test_execute_bit_normalization_never_applies_to_text_members(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "publisher-text.zip"
    _zip(
        source,
        [("labels/frame.txt", b"0 0.5 0.5 0.2 0.2\n")],
        modes={"labels/frame.txt": stat.S_IFREG | 0o755},
    )
    declaration = _zip_declaration(source, extensions=(".txt",))
    declaration = declaration.model_copy(
        update={
            "member_policy": ArchiveMemberPolicy(
                allowed_extensions=(".txt",), normalize_image_execute_bits=True
            )
        }
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)

    _assert_code(error, AdmissionErrorCode.ARCHIVE_EXECUTABLE)


def test_explicit_jpeg_named_png_normalization_is_signature_bound(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "mislabeled.zip"
    jpeg = b"\xff\xd8\xffsynthetic-jpeg"
    png = b"\x89PNG\r\n\x1a\nsynthetic-png"
    _zip(
        source,
        [
            ("images/mislabeled.png", jpeg),
            ("images/actual.png", png),
        ],
    )
    declaration = InputDeclaration(
        source_asset=_source_manifest(_blob(source, "application/zip")),
        media_profile=InputMediaProfile.ZIP_ARCHIVE,
        member_policy=ArchiveMemberPolicy(
            allowed_extensions=(".jpg", ".png"), normalize_jpeg_named_png=True
        ),
    )

    result = admit_local_input(workspace, source, declaration)

    assert not (result.directory / "payload/images/mislabeled.png").exists()
    assert (result.directory / "payload/images/mislabeled.jpg").read_bytes() == jpeg
    assert (result.directory / "payload/images/actual.png").read_bytes() == png
    assert result.record.member_policy == declaration.member_policy


def test_jpeg_named_png_normalization_is_opt_in(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "mislabeled.zip"
    _zip(source, [("images/mislabeled.png", b"\xff\xd8\xffsynthetic-jpeg")])

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace,
            source,
            _zip_declaration(source, extensions=(".jpg", ".png")),
        )

    _assert_code(error, AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)


def test_jpeg_named_png_normalization_rejects_destination_collision(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "collision.zip"
    jpeg = b"\xff\xd8\xffsynthetic-jpeg"
    _zip(
        source,
        [
            ("images/example.png", jpeg),
            ("images/example.jpg", jpeg),
        ],
    )
    declaration = InputDeclaration(
        source_asset=_source_manifest(_blob(source, "application/zip")),
        media_profile=InputMediaProfile.ZIP_ARCHIVE,
        member_policy=ArchiveMemberPolicy(
            allowed_extensions=(".jpg", ".png"), normalize_jpeg_named_png=True
        ),
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)

    _assert_code(error, AdmissionErrorCode.ARCHIVE_DUPLICATE_PATH)


def test_jpeg_named_png_normalization_requires_declared_source_and_target_types() -> None:
    with pytest.raises(ValueError, match="requires both .jpg and .png"):
        ArchiveMemberPolicy(allowed_extensions=(".png",), normalize_jpeg_named_png=True)


def test_encrypted_zip_member_is_rejected_before_extraction(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "encrypted.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    content = bytearray(source.read_bytes())
    local_header = content.find(b"PK\x03\x04")
    central_header = content.find(b"PK\x01\x02")
    assert local_header >= 0 and central_header >= 0
    content[local_header + 6] |= 0x1
    content[central_header + 8] |= 0x1
    source.write_bytes(content)

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))
    _assert_code(error, AdmissionErrorCode.ARCHIVE_ENCRYPTED)


def test_member_extension_must_match_bounded_content_type(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "mismatch.zip"
    _zip(source, [("image.jpg", b"plain text")])
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, _zip_declaration(source, extensions=(".jpg",)))
    _assert_code(error, AdmissionErrorCode.ARCHIVE_TYPE_MISMATCH)


@pytest.mark.parametrize("limit_name", ["count", "member", "total", "ratio"])
def test_archive_bounds_fail_closed(tmp_path: Path, limit_name: str) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / f"{limit_name}.zip"
    _zip(source, [("one.txt", b"a" * 100), ("two.txt", b"b" * 100)])
    values = {
        "max_input_bytes": 10_000,
        "max_archive_members": 10,
        "max_member_bytes": 1_000,
        "max_extracted_bytes": 2_000,
        "max_compression_ratio": 1_000,
        "max_path_bytes": 1_024,
        "max_path_depth": 32,
    }
    if limit_name == "count":
        values["max_archive_members"] = 1
    elif limit_name == "member":
        values["max_member_bytes"] = 99
    elif limit_name == "total":
        values["max_extracted_bytes"] = 199
        values["max_member_bytes"] = 199
    else:
        values["max_compression_ratio"] = 1
    limits = AdmissionLimits(**values)

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace,
            source,
            _zip_declaration(source, extensions=(".txt",)),
            limits=limits,
        )
    _assert_code(error, AdmissionErrorCode.ARCHIVE_LIMIT)


def test_archive_member_limit_uses_parsed_directory_not_only_advertised_count(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "forged-count.zip"
    directory_names = [f"directory-{index}/" for index in range(20)]
    modes = {name: stat.S_IFDIR | 0o700 for name in directory_names}
    _zip(source, [(name, b"") for name in directory_names] + [("frame.txt", b"data")], modes=modes)
    content = bytearray(source.read_bytes())
    end_record = content.rfind(b"PK\x05\x06")
    assert end_record >= 0
    struct.pack_into("<HH", content, end_record + 8, 1, 1)
    source.write_bytes(content)
    limits = AdmissionLimits(
        max_input_bytes=10_000,
        max_archive_members=2,
        max_member_bytes=1_000,
        max_extracted_bytes=2_000,
    )

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(
            workspace,
            source,
            _zip_declaration(source, extensions=(".txt",)),
            limits=limits,
        )

    _assert_code(error, AdmissionErrorCode.ARCHIVE_LIMIT)
    assert error.value.quarantine_id is not None


def test_callers_can_tighten_but_not_widen_absolute_limits() -> None:
    with pytest.raises(ValueError, match="absolute bounds"):
        AdmissionLimits(max_input_bytes=(64 * 1024 * 1024 * 1024) + 1)

    with pytest.raises(ValueError, match="bounded validator"):
        ArchiveMemberPolicy(allowed_extensions=(".unreviewed",))

    with pytest.raises(ValueError, match="bounded validator"):
        ArchiveMemberPolicy(allowed_extensions=(".npz",))


def test_admission_preserves_disk_reserve_before_copy_and_extraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "capacity.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    declaration = _zip_declaration(source, extensions=(".txt",))
    observed = shutil.disk_usage(workspace.root)
    available = _SyntheticDiskUsage(observed.total, observed.used, observed.free)

    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _path: available._replace(free=0),
    )
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)
    _assert_code(error, AdmissionErrorCode.INSUFFICIENT_STORAGE)
    assert not any(path.name.startswith(".p4-intake-") for path in workspace.incoming.iterdir())

    calls = 0

    def capacity_after_copy(_path: Path) -> _SyntheticDiskUsage:
        nonlocal calls
        calls += 1
        return available if calls == 1 else available._replace(free=0)

    monkeypatch.setattr(shutil, "disk_usage", capacity_after_copy)
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)
    _assert_code(error, AdmissionErrorCode.INSUFFICIENT_STORAGE)
    assert error.value.quarantine_id is not None


def test_source_identity_is_bound_before_staging_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    replacement = workspace.incoming / "replacement.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    declaration = _zip_declaration(source, extensions=(".txt",))
    _zip(replacement, [("frame.txt", b"different")])
    observed_size = source.stat().st_size
    capacity_checks: list[int] = []

    def replace_after_capacity(_path: Path, required_bytes: int) -> None:
        capacity_checks.append(required_bytes)
        replacement.replace(source)

    monkeypatch.setattr(intake, "_require_storage_capacity", replace_after_capacity)
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)

    _assert_code(error, AdmissionErrorCode.SOURCE_MUTATED)
    assert capacity_checks == [observed_size]
    assert not any(workspace.quarantine.iterdir())


def test_source_mutation_during_hashing_is_quarantined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    declaration = _zip_declaration(source, extensions=(".txt",))
    original = intake._source_signature
    calls = 0

    def changed(path: Path) -> intake._FileSignature:
        nonlocal calls
        calls += 1
        observed = original(path)
        return replace(observed, modified_ns=observed.modified_ns + 1) if calls == 2 else observed

    monkeypatch.setattr(intake, "_source_signature", changed)
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)
    _assert_code(error, AdmissionErrorCode.SOURCE_MUTATED)
    assert error.value.quarantine_id is not None


def test_short_source_read_is_reported_as_mutation_without_raw_validation_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    declaration = _zip_declaration(source, extensions=(".txt",))
    original_read = os.read
    source_identity = (source.stat().st_dev, source.stat().st_ino)
    first_read = True

    def short_read(descriptor: int, maximum: int) -> bytes:
        nonlocal first_read
        descriptor_stat = os.fstat(descriptor)
        if first_read and (descriptor_stat.st_dev, descriptor_stat.st_ino) == source_identity:
            first_read = False
            return b""
        return original_read(descriptor, maximum)

    monkeypatch.setattr(os, "read", short_read)
    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, declaration)

    _assert_code(error, AdmissionErrorCode.SOURCE_MUTATED)
    assert error.value.quarantine_id is None


def test_admission_revalidates_the_exact_source_manifest(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    declaration = _zip_declaration(source, extensions=(".txt",))
    unsafe_manifest = declaration.source_asset.model_copy(update={"manifest_digest": "0" * 64})
    unsafe_declaration = declaration.model_copy(update={"source_asset": unsafe_manifest})

    with pytest.raises(ModelInputAdmissionError) as error:
        admit_local_input(workspace, source, unsafe_declaration)
    _assert_code(error, AdmissionErrorCode.DECLARATION_INVALID)


def test_opaque_model_artifact_is_stored_but_never_loaded(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "synthetic.pt"
    source.write_bytes(b"PK\x03\x04synthetic-model-bytes")
    declaration = InputDeclaration(
        source_asset=_source_manifest(
            _blob(source, "application/vnd.pytorch"), role=SourceAssetRole.BASE_MODEL
        ),
        media_profile=InputMediaProfile.PYTORCH_ARTIFACT,
    )

    result = admit_local_input(workspace, source, declaration)

    assert result.record.archive_member_count == 0
    assert result.record.extracted_byte_size == 0
    assert not (result.directory / "payload").exists()
    assert (result.directory / "source.blob").read_bytes() == source.read_bytes()


def test_quarantine_identity_separates_declared_media_profiles(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    content = b"MZsynthetic-rejected-content"
    observed_ids: list[str] = []
    for suffix, profile, media_type in (
        (".pt", InputMediaProfile.PYTORCH_ARTIFACT, "application/vnd.pytorch"),
        (".onnx", InputMediaProfile.ONNX_ARTIFACT, "application/onnx"),
    ):
        source = workspace.incoming / f"rejected{suffix}"
        source.write_bytes(content)
        declaration = InputDeclaration(
            source_asset=_source_manifest(
                _blob(source, media_type), role=SourceAssetRole.BASE_MODEL
            ),
            media_profile=profile,
        )
        with pytest.raises(ModelInputAdmissionError) as error:
            admit_local_input(workspace, source, declaration)
        _assert_code(error, AdmissionErrorCode.MEDIA_TYPE_MISMATCH)
        assert error.value.quarantine_id is not None
        observed_ids.append(error.value.quarantine_id)

    digest = hashlib.sha256(content).hexdigest()
    assert len(set(observed_ids)) == 2
    assert {path.name for path in (workspace.quarantine / digest).iterdir()} == {
        InputMediaProfile.PYTORCH_ARTIFACT.value,
        InputMediaProfile.ONNX_ARTIFACT.value,
    }


def test_tampered_admitted_payload_fails_reverification(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    result = admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))
    payload = result.directory / "payload/frame.txt"
    payload.write_bytes(b"changed")
    payload.chmod(0o600)

    with pytest.raises(ModelInputAdmissionError) as error:
        verify_admitted_input(workspace, result.record.blob.sha256)
    _assert_code(error, AdmissionErrorCode.ADMITTED_STATE_CORRUPT)


def test_admitted_record_enforces_its_aggregate_compression_ratio() -> None:
    blob = BlobIdentity(sha256="1" * 64, byte_size=100, media_type="application/zip")

    with pytest.raises(ValueError, match="recorded compression bound"):
        AdmittedInputRecord(
            source_asset=_source_manifest(blob),
            blob=blob,
            media_profile=InputMediaProfile.ZIP_ARCHIVE,
            member_policy=ArchiveMemberPolicy(allowed_extensions=(".txt",)),
            admission_limits=AdmissionLimits(
                max_input_bytes=1_000,
                max_archive_members=2,
                max_member_bytes=1_000,
                max_extracted_bytes=1_000,
                max_compression_ratio=1,
            ),
            archive_member_count=1,
            extracted_byte_size=101,
            content_inventory_sha256="2" * 64,
        )


def test_reverification_rejects_recorded_compression_ratio_tampering(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "compressed.zip"
    _zip(source, [("frame.txt", b"a" * 10_000)])
    result = admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))
    assert result.record.extracted_byte_size > result.record.blob.byte_size
    record_path = result.directory / "record.json"
    record = result.record.model_dump(mode="json")
    record["admission_limits"]["max_compression_ratio"] = 1
    record_path.write_text(json.dumps(record))
    record_path.chmod(0o600)

    with pytest.raises(ModelInputAdmissionError) as error:
        verify_admitted_input(workspace, result.record.blob.sha256)

    _assert_code(error, AdmissionErrorCode.ADMITTED_STATE_CORRUPT)


def test_reverification_rejects_empty_directories_and_oversize_before_hashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    result = admit_local_input(
        workspace,
        source,
        _zip_declaration(source, extensions=(".txt",)),
        limits=AdmissionLimits(
            max_input_bytes=10_000,
            max_archive_members=10,
            max_member_bytes=100,
            max_extracted_bytes=100,
        ),
    )
    empty = result.directory / "payload/extra-empty"
    empty.mkdir(mode=0o700)
    with pytest.raises(ModelInputAdmissionError) as error:
        verify_admitted_input(workspace, result.record.blob.sha256)
    _assert_code(error, AdmissionErrorCode.ADMITTED_STATE_CORRUPT)
    empty.rmdir()

    payload = result.directory / "payload/frame.txt"
    payload.write_bytes(b"x" * 101)
    payload.chmod(0o600)
    original = intake._stable_existing_file

    def guarded(path: Path, *, max_bytes: int) -> tuple[str, int, bytes]:
        if path == payload:
            raise AssertionError("oversized payload must be rejected before hashing")
        return original(path, max_bytes=max_bytes)

    monkeypatch.setattr(intake, "_stable_existing_file", guarded)
    with pytest.raises(ModelInputAdmissionError) as error:
        verify_admitted_input(workspace, result.record.blob.sha256)
    _assert_code(error, AdmissionErrorCode.ADMITTED_STATE_CORRUPT)


def test_special_file_cannot_replace_an_admitted_payload(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.incoming / "source.zip"
    _zip(source, [("frame.txt", b"synthetic")])
    result = admit_local_input(workspace, source, _zip_declaration(source, extensions=(".txt",)))
    payload = result.directory / "payload/frame.txt"
    payload.unlink()
    os.mkfifo(payload, mode=0o600)

    with pytest.raises(ModelInputAdmissionError) as error:
        verify_admitted_input(workspace, result.record.blob.sha256)
    _assert_code(error, AdmissionErrorCode.ADMITTED_STATE_CORRUPT)


def test_intake_module_has_no_network_or_model_loading_imports() -> None:
    source = Path(intake.__file__).read_text()
    forbidden = ("urllib", "requests", "httpx", "socket", "boto", "ultralytics", "torch")
    assert all(
        f"import {name}" not in source and f"from {name}" not in source for name in forbidden
    )


def test_repository_and_generated_scans_enforce_the_ignored_workspace_boundary(
    tmp_path: Path,
) -> None:
    _repository(tmp_path, ignored=False)
    (tmp_path / "src/warehouse_vpc/modeling").mkdir(parents=True)

    with pytest.raises(RuntimeError, match="secret-scan inputs"):
        scan_repository(tmp_path, gitleaks_runner=lambda _root: 0)
    with pytest.raises(RuntimeError, match="secret-scan inputs"):
        scan_generated_artifacts(tmp_path, gitleaks_runner=lambda _root: 0)


def test_repository_and_generated_scans_reject_unignored_private_workspace_content(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    (tmp_path / "src/warehouse_vpc/modeling").mkdir(parents=True)
    (tmp_path / ".gitignore").write_text(
        "/data/modeling/*\n"
        "!/data/modeling/incoming/\n"
        "/data/modeling/incoming/*\n"
        "!/data/modeling/incoming/private.txt\n"
    )
    (workspace.incoming / "private.txt").write_text("private synthetic content")
    runner_calls = 0

    def runner(_root: Path) -> int:
        nonlocal runner_calls
        runner_calls += 1
        return 0

    with pytest.raises(ModelInputAdmissionError) as error:
        verify_modeling_repository_boundary(tmp_path)
    _assert_code(error, AdmissionErrorCode.REPOSITORY_BOUNDARY)
    with pytest.raises(ValueError, match="unignored content"):
        scan_repository(tmp_path, gitleaks_runner=runner)
    with pytest.raises(ValueError, match="unignored content"):
        scan_generated_artifacts(tmp_path, gitleaks_runner=runner)
    assert runner_calls == 0
