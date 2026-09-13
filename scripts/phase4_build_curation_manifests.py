#!/usr/bin/env python3
"""Build restartable P4-012D source shards from exact protected metadata."""

from __future__ import annotations

import argparse
import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import os
import sys
import types
from pathlib import Path
from typing import cast

_SAFE_FAILURE = (
    b'{"failure_code":"source-shard-build-failed","outcome":"FAILED","schema_version":1}'
)


def _write_safe_failure() -> int:
    sys.stdout.buffer.write(_SAFE_FAILURE)
    return 1


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inside-network-sandbox", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--action", choices=("shards", "combine"), required=True)
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--storage-volume", type=Path, required=True)
    return parser.parse_args()


def _enter_isolated_runtime() -> None:
    if sys.flags.isolated == 1:
        return
    try:
        entry_point = Path(__file__).resolve(strict=True)
        repository_root = entry_point.parents[1]
        interpreter = repository_root / ".venv" / "bin" / "python"
        interpreter.resolve(strict=True)
        os.execve(
            interpreter,
            [os.fspath(interpreter), "-I", "-B", os.fspath(entry_point), *sys.argv[1:]],
            {"LANG": "C", "LC_ALL": "C"},
        )
    except OSError as error:
        del error
        _write_safe_failure()
        raise SystemExit(1) from None


class _SourceOnlyProjectLoader(importlib.machinery.SourceFileLoader):
    warehouse_vpc_source_only = True
    warehouse_vpc_source_sha256: str | None = None

    def get_code(self, fullname: str) -> types.CodeType:
        source_path = self.get_filename(fullname)
        source = self.get_data(source_path)
        self.warehouse_vpc_source_sha256 = hashlib.sha256(source).hexdigest()
        return self.source_to_code(source, source_path)


class _SourceOnlyProjectFinder(importlib.abc.MetaPathFinder):
    def __init__(self, repository_root: Path, package_name: str) -> None:
        if not package_name.isidentifier():
            raise ValueError("source-only package name is invalid")
        package_root = repository_root / "src" / package_name
        resolved_root = package_root.resolve(strict=True)
        if resolved_root != package_root or not resolved_root.is_dir():
            raise ValueError("source-only package root is not canonical")
        self._package_name = package_name
        self._package_root = resolved_root

    def find_spec(
        self,
        fullname: str,
        path: object = None,
        target: types.ModuleType | None = None,
    ) -> importlib.machinery.ModuleSpec | None:
        del path, target
        if fullname == self._package_name:
            components: tuple[str, ...] = ()
        elif fullname.startswith(f"{self._package_name}."):
            components = tuple(fullname.split(".")[1:])
        else:
            return None
        if any(not component.isidentifier() for component in components):
            raise ModuleNotFoundError(fullname)
        base = self._package_root.joinpath(*components)
        package_source = base / "__init__.py"
        module_source = base.with_suffix(".py")
        if package_source.is_file():
            source = package_source
            search_locations = [os.fspath(base)]
        elif module_source.is_file():
            source = module_source
            search_locations = None
        else:
            raise ModuleNotFoundError(fullname)
        try:
            resolved_source = source.resolve(strict=True)
            resolved_source.relative_to(self._package_root)
        except (OSError, ValueError) as error:
            raise ModuleNotFoundError(fullname) from error
        if resolved_source != source or not resolved_source.is_file():
            raise ModuleNotFoundError(fullname)
        loader = _SourceOnlyProjectLoader(fullname, os.fspath(resolved_source))
        return importlib.util.spec_from_file_location(
            fullname,
            resolved_source,
            loader=loader,
            submodule_search_locations=search_locations,
        )


def main() -> int:
    _enter_isolated_runtime()
    arguments = _arguments()
    try:
        repository_root = Path(__file__).resolve(strict=True).parents[1]
        sys.meta_path.insert(0, _SourceOnlyProjectFinder(repository_root, "warehouse_vpc"))
        from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
        from warehouse_vpc.modeling.curation import build_current_source_aware_curation_policy
        from warehouse_vpc.modeling.curation_manifests import (
            build_source_shard,
            curation_module_provenance_is_exact,
            curation_network_sandbox_is_active,
            curation_runner_digest,
            current_curation_bindings,
            current_curation_source_ids,
            load_current_curation_evidence,
            load_current_source_shards,
            persist_curation_bundle,
            persist_source_shard,
            reduce_source_shards,
            run_sandboxed_curation_action,
        )

        requested_root = arguments.repository_root.resolve(strict=True)
        storage_volume = arguments.storage_volume.resolve(strict=True)
        if requested_root != repository_root:
            raise ValueError("repository root is not canonical")
        if not arguments.inside_network_sandbox:
            result = run_sandboxed_curation_action(
                action=arguments.action,
                python_executable=Path(sys.executable),
                entry_point=Path(__file__).resolve(strict=True),
                repository_root=requested_root,
                storage_volume=storage_volume,
            )
            sys.stdout.buffer.write(result)
            return 0
        if not curation_network_sandbox_is_active():
            raise ValueError("curation network sandbox marker is absent")
        runner_before = curation_runner_digest(requested_root)
        if not curation_module_provenance_is_exact(requested_root):
            raise ValueError("curation module provenance is invalid")
        evidence = load_current_curation_evidence(
            repository_root=requested_root, storage_volume=storage_volume
        )
        policy = build_current_source_aware_curation_policy()
        bindings = current_curation_bindings(runner_before)
        if arguments.action == "shards":
            receipts: list[dict[str, object]] = []
            for source_id in current_curation_source_ids():
                shard = build_source_shard(
                    evidence.records,
                    source_id=source_id,
                    policy=policy,
                    dependency=evidence.dependency,
                    bindings=bindings,
                )
                persisted = persist_source_shard(
                    shard,
                    characterization_records=evidence.records,
                    dependency=evidence.dependency,
                    repository_root=requested_root,
                    storage_volume=storage_volume,
                )
                counts: dict[str, int] = {}
                for record in shard.records:
                    counts[record.outcome.value] = counts.get(record.outcome.value, 0) + 1
                receipts.append(
                    {
                        "byte_size": persisted.byte_size,
                        "outcome_counts": counts,
                        "record_count": persisted.record_count,
                        "sha256": persisted.sha256,
                        "source_id": persisted.source_id,
                    }
                )
            output = {
                "action": "shards",
                "outcome": "COMPLETE",
                "runner_bundle_sha256": runner_before,
                "schema_version": 1,
                "sources": receipts,
            }
        else:
            shards = load_current_source_shards(
                repository_root=requested_root,
                storage_volume=storage_volume,
                bindings=bindings,
            )
            artifacts = reduce_source_shards(
                shards,
                characterization_records=evidence.records,
                dependency=evidence.dependency,
            )
            persist_curation_bundle(
                artifacts,
                characterization_records=evidence.records,
                dependency=evidence.dependency,
                repository_root=requested_root,
                storage_volume=storage_volume,
            )
            output = {
                "action": "combine",
                "candidate_records": artifacts.report.candidates.row_count,
                "disposition_records": artifacts.report.dispositions.row_count,
                "outcome": "COMPLETE",
                "report_sha256": artifacts.report.content_digest,
                "runner_bundle_sha256": runner_before,
                "schema_version": 1,
                "similarity_relationships": artifacts.report.unresolved_similarity.row_count,
                "total_records": artifacts.report.total_records,
            }
        runner_after = curation_runner_digest(requested_root)
        if runner_after != runner_before or not curation_module_provenance_is_exact(requested_root):
            raise ValueError("curation runner changed during execution")
        sys.stdout.buffer.write(canonical_bytes(cast(JsonValue, output), max_bytes=64 * 1024))
        return 0
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        return _write_safe_failure()


if __name__ == "__main__":
    raise SystemExit(main())
