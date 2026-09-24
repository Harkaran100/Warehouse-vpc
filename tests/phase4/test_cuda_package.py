from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from warehouse_vpc.modeling.cuda_package import (
    CudaPackageMembershipV1,
    CudaPackagePreparationError,
    _copy_media,
    cuda_dataset_yaml_bytes,
)
from warehouse_vpc.modeling.partial_label import P4_014B_CLASS_ORDER


def _membership(**updates: object) -> CudaPackageMembershipV1:
    values: dict[str, object] = {
        "record_id": "record-001",
        "partition": "train",
        "source_id": "source-001",
        "source_sample_id": "sample-001",
        "dependency_component_id": "component-001",
        "media_relative_path": "images/train/record-001.jpg",
        "label_relative_path": "labels/train/record-001.txt",
        "media_sha256": "a" * 64,
        "label_sha256": "b" * 64,
        "supervision_sha256": "c" * 64,
    }
    values.update(updates)
    return CudaPackageMembershipV1.model_validate(values)


def test_cuda_dataset_yaml_is_cloud_relative_and_class_ordered() -> None:
    payload = cuda_dataset_yaml_bytes()
    document = yaml.safe_load(payload)

    assert document == {
        "path": "/opt/ml/input/data/training",
        "train": "images/train",
        "val": "images/validation",
        "names": {
            index: class_id.value for index, class_id in enumerate(P4_014B_CLASS_ORDER)
        },
    }
    assert b"/Volumes/" not in payload
    assert b"blind-final" not in payload


def test_cuda_membership_binds_record_partition_and_artifact_paths() -> None:
    assert _membership().partition == "train"

    with pytest.raises(ValidationError, match="media path changed"):
        _membership(media_relative_path="images/validation/record-001.jpg")
    with pytest.raises(ValidationError, match="label path changed"):
        _membership(label_relative_path="labels/train/record-002.txt")
    with pytest.raises(ValidationError):
        _membership(record_id=True)


def test_cuda_media_copy_hashes_while_writing_and_rejects_mutation(tmp_path: Path) -> None:
    source = tmp_path / "source.jpg"
    destination = tmp_path / "copy.jpg"
    source.write_bytes(b"exact-media")
    source.chmod(0o600)
    identity = _copy_media(
        source,
        destination,
        expected_sha256="7d4f457b5ea64a38a838a34a50792f2997f7787ca5f7a819400204082af80ade",
    )

    assert destination.read_bytes() == b"exact-media"
    assert identity.byte_size == len(b"exact-media")
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    assert destination.stat().st_uid == os.geteuid()

    with pytest.raises(CudaPackagePreparationError, match="identity changed"):
        _copy_media(
            source,
            tmp_path / "wrong.jpg",
            expected_sha256="0" * 64,
        )
