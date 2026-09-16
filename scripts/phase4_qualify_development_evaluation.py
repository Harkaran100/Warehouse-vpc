"""Run P4-014A through an isolated, deny-network aggregate-only wrapper."""

from __future__ import annotations

import argparse
import errno
import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import os
import socket
import stat
import sys
import types
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Never

_SAFE_FAILURE = (
    b'{"failure_code":"development-evaluation-qualification-failed",'
    b'"outcome":"FAILED","schema_version":1}'
)
_PYCACHE_PREFIX = "/dev/null/warehouse-vpc-p4-014a-pycache"
_NETWORK_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_014A_NETWORK_SANDBOX"
_PYDANTIC_PLUGIN_POLICY = "__all__"
_BOOTSTRAP_MARKER = "_warehouse_vpc_p4_014a_bootstrap"
_BOOTSTRAP_CODE = (
    "import hashlib,sys; p=sys.argv[1]; f=sys.argv[2]; e=sys.argv[3]; "
    "sys.argv=[f,*sys.argv[4:]]; "
    'v=f"{sys.version_info.major}.{sys.version_info.minor}"; '
    's=f"{sys.base_prefix}/lib/python{v}"; '
    'sys.path[:]=[s,f"{s}/lib-dynload"]; '
    "sys._warehouse_vpc_p4_014a_bootstrap=True; "
    'b=open(p,"rb").read(); '
    'o=hashlib.sha1(b"blob "+str(len(b)).encode("ascii")+b"\\0"+b,'
    "usedforsecurity=False).hexdigest(); "
    "o==e or sys.exit(1); "
    'exec(compile(b,f,"exec"),'
    '{"__name__":"__main__","__file__":f,"__builtins__":__builtins__})'
)
_PREFLIGHT_FD = "WAREHOUSE_VPC_P4_014A_PREFLIGHT_FD"
_PREFLIGHT_OBJECT_ID = "WAREHOUSE_VPC_P4_014A_PREFLIGHT_OBJECT_ID"
_MAX_PREFLIGHT_BYTES = 4 * 1024 * 1024


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        del message
        raise ValueError("invalid P4-014A arguments")


def _stat_signature(value: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_nlink,
    )


def _write_safe_failure() -> int:
    sys.stdout.buffer.write(_SAFE_FAILURE)
    return 1


def _arguments() -> argparse.Namespace:
    parser = _SafeArgumentParser()
    parser.add_argument("--inside-network-sandbox", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--proposal-only", action="store_true")
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--storage-volume", type=Path)
    parser.add_argument("--approved-action-proposal-sha256")
    parser.add_argument("--approved-runner-bundle-sha256")
    parser.add_argument("--execution-repository-commit", required=True)
    parser.add_argument("--attempt-number", type=int)
    return parser.parse_args()


def _require_isolated_runtime() -> None:
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    standard_library = os.fspath(Path(sys.base_prefix) / "lib" / version)
    expected_path = [standard_library, os.fspath(Path(standard_library) / "lib-dynload")]
    if (
        sys.flags.isolated == 1
        and sys.flags.no_site == 1
        and sys.pycache_prefix == _PYCACHE_PREFIX
        and getattr(sys, _BOOTSTRAP_MARKER, False) is True
        and sys.path == expected_path
    ):
        return
    _write_safe_failure()
    raise SystemExit(1)


def _canonical_repository_root(requested: Path) -> Path:
    repository_root = Path(__file__).resolve(strict=True).parents[1]
    if requested.resolve(strict=True) != repository_root or requested != repository_root:
        raise ValueError("repository root is not canonical")
    return repository_root


def _load_preflight(repository_root: Path) -> types.ModuleType:
    path = (
        repository_root
        / "src"
        / "warehouse_vpc"
        / "modeling"
        / "development_evaluation_preflight.py"
    )
    if path.resolve(strict=True) != path or path.is_symlink():
        raise ValueError("P4-014A preflight is not canonical")
    descriptor_text = os.environ.get(_PREFLIGHT_FD)
    expected_object_id = os.environ.get(_PREFLIGHT_OBJECT_ID)
    if (
        descriptor_text != "6"
        or expected_object_id is None
        or len(expected_object_id) != 40
        or any(character not in "0123456789abcdef" for character in expected_object_id)
    ):
        raise ValueError("P4-014A preflight snapshot binding is unavailable")
    descriptor = os.dup(6)
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.geteuid()
            or stat.S_IMODE(before.st_mode) != 0o400
            or before.st_nlink != 0
            or before.st_size <= 0
            or before.st_size > _MAX_PREFLIGHT_BYTES
        ):
            raise ValueError("P4-014A preflight snapshot is unsafe")
        chunks: list[bytes] = []
        total = 0
        while total <= _MAX_PREFLIGHT_BYTES:
            chunk = os.read(descriptor, min(1024 * 1024, _MAX_PREFLIGHT_BYTES + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    payload = b"".join(chunks)
    object_payload = b"blob " + str(len(payload)).encode("ascii") + b"\0" + payload
    observed_object_id = hashlib.sha1(object_payload, usedforsecurity=False).hexdigest()
    if (
        _stat_signature(before) != _stat_signature(after)
        or len(payload) != before.st_size
        or observed_object_id != expected_object_id
    ):
        raise ValueError("P4-014A preflight snapshot binding is invalid")
    module = types.ModuleType("_warehouse_vpc_p4_014a_preflight")
    module.__file__ = os.fspath(path)
    module.__package__ = ""
    exec(  # noqa: S102 - executes the exact Git-bound preflight snapshot.
        compile(payload, os.fspath(path), "exec"), module.__dict__
    )
    return module


def _install_attested_dependency_path(repository_root: Path, preflight: types.ModuleType) -> None:
    dependency_root, roots, hashes = preflight.dependency_import_policy(repository_root)
    sys.meta_path.insert(
        0,
        _AttestedDependencyFinder(
            dependency_root,
            roots,
            hashes,
            preflight.open_attested_dependency_file,
        ),
    )
    sys.path.append(os.fspath(dependency_root))


class _AttestedDependencySourceLoader(importlib.machinery.SourceFileLoader):
    warehouse_vpc_dependency_attested = True

    def __init__(self, fullname: str, path: str, expected_sha256: str) -> None:
        super().__init__(fullname, path)
        self.warehouse_vpc_dependency_expected_sha256 = expected_sha256
        self.warehouse_vpc_dependency_loaded_sha256: str | None = None

    def get_code(self, fullname: str) -> types.CodeType:
        source_path = self.get_filename(fullname)
        source = self.get_data(source_path)
        observed = hashlib.sha256(source).hexdigest()
        if observed != self.warehouse_vpc_dependency_expected_sha256:
            raise ImportError("P4-014A dependency changed during import")
        self.warehouse_vpc_dependency_loaded_sha256 = observed
        return self.source_to_code(source, source_path)


class _AttestedDependencyExtensionLoader(importlib.machinery.ExtensionFileLoader):
    warehouse_vpc_dependency_attested = True

    def __init__(
        self,
        fullname: str,
        original_path: str,
        expected_sha256: str,
        open_attested_file: Callable[[Path, str], tuple[int, Path]],
    ) -> None:
        super().__init__(fullname, original_path)
        self._descriptor = -1
        self._snapshot_path: Path | None = None
        self._original_path = original_path
        self._open_attested_file = open_attested_file
        self.warehouse_vpc_dependency_expected_sha256 = expected_sha256
        self.warehouse_vpc_dependency_loaded_sha256: str | None = None

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> types.ModuleType:
        descriptor, snapshot_path = self._open_attested_file(
            Path(self._original_path),
            self.warehouse_vpc_dependency_expected_sha256,
        )
        self._descriptor = descriptor
        self._snapshot_path = snapshot_path
        self.path = f"/dev/fd/{descriptor}"
        spec.origin = self.path
        try:
            before = os.fstat(self._descriptor)
            path_value = self._snapshot_path.stat(follow_symlinks=False)
            os.lseek(self._descriptor, 0, os.SEEK_SET)
            digest = hashlib.sha256()
            while chunk := os.read(self._descriptor, 1024 * 1024):
                digest.update(chunk)
            after = os.fstat(self._descriptor)
            expected = self.warehouse_vpc_dependency_expected_sha256
            if (
                len(
                    {
                        _stat_signature(before),
                        _stat_signature(after),
                        _stat_signature(path_value),
                    }
                )
                != 1
                or before.st_nlink != 1
                or digest.hexdigest() != expected
            ):
                raise ImportError("P4-014A dependency changed during native import")
            self.warehouse_vpc_dependency_loaded_sha256 = expected
            return super().create_module(spec)
        finally:
            self._remove_snapshot()
            self.path = self._original_path
            spec.origin = self._original_path

    def exec_module(self, module: types.ModuleType) -> None:
        super().exec_module(module)
        module.__file__ = self._original_path
        if module.__spec__ is not None:
            module.__spec__.origin = self._original_path

    def _remove_snapshot(self) -> None:
        try:
            if self._snapshot_path is not None:
                self._snapshot_path.unlink(missing_ok=True)
                self._snapshot_path = None
        finally:
            self._close_descriptor()

    def _close_descriptor(self) -> None:
        if self._descriptor >= 0:
            os.close(self._descriptor)
            self._descriptor = -1


class _AttestedDependencyFinder(importlib.abc.MetaPathFinder):
    def __init__(
        self,
        dependency_root: Path,
        roots: frozenset[str],
        hashes: dict[object, str],
        open_attested_file: Callable[[Path, str], tuple[int, Path]],
    ) -> None:
        self._dependency_root = dependency_root
        self._roots = roots
        self._hashes = {str(path): digest for path, digest in hashes.items()}
        self._open_attested_file = open_attested_file

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,
        target: types.ModuleType | None = None,
    ) -> importlib.machinery.ModuleSpec | None:
        del target
        root_name = fullname.partition(".")[0]
        if root_name not in self._roots:
            if (
                path is None
                and importlib.machinery.PathFinder.find_spec(
                    fullname, [os.fspath(self._dependency_root)]
                )
                is not None
            ):
                raise ModuleNotFoundError(f"P4-014A dependency import is not approved: {fullname}")
            return None
        search_path = [os.fspath(self._dependency_root)] if path is None else path
        specification = importlib.machinery.PathFinder.find_spec(fullname, search_path)
        if specification is None or specification.origin is None:
            return specification
        try:
            origin = Path(specification.origin).resolve(strict=True)
            relative = origin.relative_to(self._dependency_root).as_posix()
        except (OSError, ValueError) as error:
            raise ModuleNotFoundError(fullname) from error
        expected = self._hashes.get(relative)
        if expected is None:
            raise ModuleNotFoundError(f"P4-014A dependency file is not approved: {fullname}")
        loader: importlib.abc.Loader
        if origin.suffix == ".py":
            loader = _AttestedDependencySourceLoader(fullname, os.fspath(origin), expected)
        elif any(
            os.fspath(origin).endswith(suffix) for suffix in importlib.machinery.EXTENSION_SUFFIXES
        ):
            loader = _AttestedDependencyExtensionLoader(
                fullname,
                os.fspath(origin),
                expected,
                self._open_attested_file,
            )
        else:
            raise ModuleNotFoundError(f"P4-014A dependency file is not importable: {fullname}")
        return importlib.util.spec_from_file_location(
            fullname,
            origin,
            loader=loader,
            submodule_search_locations=specification.submodule_search_locations,
        )


class _SourceOnlyProjectLoader(importlib.machinery.SourceFileLoader):
    warehouse_vpc_source_only = True

    def __init__(self, fullname: str, path: str, expected_object_id: str) -> None:
        super().__init__(fullname, path)
        self._expected_object_id = expected_object_id
        self.warehouse_vpc_source_object_id: str | None = None

    def get_code(self, fullname: str) -> types.CodeType:
        source_path = self.get_filename(fullname)
        source = self.get_data(source_path)
        observed = hashlib.sha1(
            b"blob " + str(len(source)).encode("ascii") + b"\0" + source,
            usedforsecurity=False,
        ).hexdigest()
        if observed != self._expected_object_id:
            raise ImportError("P4-014A project source changed during import")
        self.warehouse_vpc_source_object_id = observed
        return self.source_to_code(source, source_path)


class _SourceOnlyProjectFinder(importlib.abc.MetaPathFinder):
    def __init__(
        self,
        repository_root: Path,
        package_name: str,
        hashes: dict[object, str],
    ) -> None:
        if not package_name.isidentifier():
            raise ValueError("source-only package name is invalid")
        package_root = repository_root / "src" / package_name
        resolved_root = package_root.resolve(strict=True)
        if resolved_root != package_root or not resolved_root.is_dir():
            raise ValueError("source-only package root is not canonical")
        self._package_name = package_name
        self._repository_root = repository_root
        self._package_root = resolved_root
        self._hashes = {str(path): digest for path, digest in hashes.items()}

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
        relative = resolved_source.relative_to(self._repository_root).as_posix()
        expected = self._hashes.get(relative)
        if expected is None:
            raise ModuleNotFoundError(fullname)
        loader = _SourceOnlyProjectLoader(fullname, os.fspath(resolved_source), expected)
        return importlib.util.spec_from_file_location(
            fullname,
            resolved_source,
            loader=loader,
            submodule_search_locations=search_locations,
        )


def _network_is_denied() -> bool:
    if os.environ.get(_NETWORK_SANDBOX_MARKER) != "1":
        return False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.setblocking(False)
            result = client.connect_ex(("127.0.0.1", 9))
    except PermissionError:
        return True
    except OSError:
        return False
    return result in {errno.EACCES, errno.EPERM}


def _aggregate_sandbox_is_active(storage_volume: Path) -> bool:
    if not _network_is_denied():
        return False
    workspace = storage_volume / "warehouse-vpc-modeling"
    try:
        with os.scandir(workspace) as entries:
            next(entries, None)
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def _validate_execution_arguments(arguments: argparse.Namespace) -> None:
    if arguments.proposal_only:
        if (
            arguments.storage_volume is not None
            or arguments.approved_action_proposal_sha256 is not None
            or arguments.approved_runner_bundle_sha256 is not None
            or arguments.attempt_number is not None
        ):
            raise ValueError("proposal mode cannot receive execution inputs")
        return
    if (
        arguments.storage_volume is None
        or arguments.approved_action_proposal_sha256 is None
        or arguments.approved_runner_bundle_sha256 is None
        or arguments.attempt_number not in (1, 2)
        or len(arguments.approved_action_proposal_sha256) != 64
        or len(arguments.approved_runner_bundle_sha256) != 64
    ):
        raise ValueError("execution mode requires exact approved bounded inputs")


def _run_project(arguments: argparse.Namespace, repository_root: Path) -> bytes:
    if os.environ.get("PYDANTIC_DISABLE_PLUGINS") != _PYDANTIC_PLUGIN_POLICY:
        raise ValueError("P4-014A dependency plugin policy is absent")
    preflight = _load_preflight(repository_root)
    if arguments.proposal_only:
        if not _network_is_denied():
            raise ValueError("P4-014A proposal sandbox attestation failed")
    else:
        storage_volume = arguments.storage_volume.resolve(strict=True)
        if not _aggregate_sandbox_is_active(storage_volume):
            raise ValueError("P4-014A aggregate sandbox attestation failed")
    preflight.verify_committed_runner_state(repository_root, arguments.execution_repository_commit)
    before_import = preflight.development_evaluation_runner_digest(repository_root)
    if not arguments.proposal_only and before_import != arguments.approved_runner_bundle_sha256:
        raise ValueError("P4-014A approved runner binding is stale")

    project_object_ids = preflight.project_source_object_ids(repository_root)
    _install_attested_dependency_path(repository_root, preflight)
    sys.meta_path.insert(
        0,
        _SourceOnlyProjectFinder(repository_root, "warehouse_vpc", project_object_ids),
    )
    from warehouse_vpc.modeling.development_evaluation import (
        AttemptOutcome,
        P4014AAttemptRecordV1,
    )
    from warehouse_vpc.modeling.development_evaluation_runner import (
        acquire_p4_014a_attempt_lease,
        build_current_p4_014a_action_proposal,
        build_verified_p4_014a_report,
        claim_p4_014a_attempt,
        development_evaluation_module_provenance_is_exact,
        development_evaluation_runner_digest,
        persist_p4_014a_aborted_attempt,
        persist_p4_014a_attempt_and_report,
        verify_p4_014a_persistence,
    )
    from warehouse_vpc.modeling.final_data_disposition import ArtifactIdentityV1

    if arguments.proposal_only:
        proposal = build_current_p4_014a_action_proposal(
            repository_root=repository_root,
            execution_repository_commit=arguments.execution_repository_commit,
        )
        if (
            proposal.runner_bundle_sha256 != before_import
            or not development_evaluation_module_provenance_is_exact(repository_root)
        ):
            raise ValueError("P4-014A proposal runtime changed during import")
        return proposal.canonical_bytes()

    runner_before = development_evaluation_runner_digest(repository_root)
    if (
        runner_before != arguments.approved_runner_bundle_sha256
        or not development_evaluation_module_provenance_is_exact(repository_root)
    ):
        raise ValueError("P4-014A imported runtime provenance is invalid")
    lease = acquire_p4_014a_attempt_lease(
        repository_root=repository_root,
        storage_volume=storage_volume,
        attempt_number=arguments.attempt_number,
    )
    reservation_claimed = False
    try:
        existing = claim_p4_014a_attempt(
            repository_root=repository_root,
            storage_volume=storage_volume,
            approved_action_proposal_sha256=arguments.approved_action_proposal_sha256,
            execution_repository_commit=arguments.execution_repository_commit,
            runner_bundle_sha256=runner_before,
            attempt_number=arguments.attempt_number,
            lease=lease,
        )
        if existing is not None:
            return existing.canonical_bytes()
        reservation_claimed = True
        report = build_verified_p4_014a_report(
            repository_root=repository_root,
            storage_volume=storage_volume,
            approved_action_proposal_sha256=arguments.approved_action_proposal_sha256,
            execution_repository_commit=arguments.execution_repository_commit,
            attempt_number=arguments.attempt_number,
        )
        attempt = P4014AAttemptRecordV1(
            attempt_number=arguments.attempt_number,
            approved_action_proposal_sha256=arguments.approved_action_proposal_sha256,
            execution_repository_commit=arguments.execution_repository_commit,
            runner_bundle_sha256=runner_before,
            outcome=AttemptOutcome.DERIVED,
            report=ArtifactIdentityV1(
                sha256=report.content_digest,
                byte_size=len(report.canonical_bytes()),
            ),
        )
        persist_p4_014a_attempt_and_report(
            report,
            attempt,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
        verify_p4_014a_persistence(
            report,
            attempt,
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
        if development_evaluation_runner_digest(
            repository_root
        ) != runner_before or not development_evaluation_module_provenance_is_exact(
            repository_root
        ):
            raise ValueError("P4-014A runner changed during execution")
        return report.canonical_bytes()
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        if reservation_claimed:
            try:
                persist_p4_014a_aborted_attempt(
                    P4014AAttemptRecordV1(
                        attempt_number=arguments.attempt_number,
                        approved_action_proposal_sha256=arguments.approved_action_proposal_sha256,
                        execution_repository_commit=arguments.execution_repository_commit,
                        runner_bundle_sha256=runner_before,
                        outcome=AttemptOutcome.ABORTED,
                        failure_code="qualification-failed",
                    ),
                    repository_root=repository_root,
                    storage_volume=storage_volume,
                )
            except (ImportError, OSError, RuntimeError, TypeError, ValueError):
                pass
        raise
    finally:
        lease.close()


def main() -> int:
    _require_isolated_runtime()
    try:
        arguments = _arguments()
        repository_root = _canonical_repository_root(arguments.repository_root)
        arguments.repository_root = repository_root
        _validate_execution_arguments(arguments)
        if not arguments.inside_network_sandbox:
            raise ValueError("P4-014A must start inside its sandbox")
        output = _run_project(arguments, repository_root)
        sys.stdout.buffer.write(output)
        return 0
    except (
        ImportError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        return _write_safe_failure()


if __name__ == "__main__":
    raise SystemExit(main())
