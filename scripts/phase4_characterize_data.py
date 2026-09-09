#!/usr/bin/env python3
"""Run P4-010 exact-data characterization through a deny-network wrapper."""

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


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inside-network-sandbox", action="store_true", help=argparse.SUPPRESS)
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
        raise SystemExit("P4-010 isolated runtime is unavailable.") from error


class _SourceOnlyProjectLoader(importlib.machinery.SourceFileLoader):
    """Compile project source directly without consulting bytecode caches."""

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


def _install_source_only_project_importer(
    repository_root: Path,
    *,
    package_name: str = "warehouse_vpc",
) -> _SourceOnlyProjectFinder:
    finder = _SourceOnlyProjectFinder(repository_root, package_name)
    sys.meta_path.insert(0, finder)
    return finder


def main() -> int:
    _enter_isolated_runtime()
    _install_source_only_project_importer(Path(__file__).resolve(strict=True).parents[1])
    from warehouse_vpc.modeling.characterization import (
        CharacterizationOutcome,
        execute_network_denied_characterization,
        run_sandboxed_characterization,
    )

    arguments = _arguments()
    repository_root = arguments.repository_root.resolve(strict=True)
    storage_volume = arguments.storage_volume.resolve(strict=True)
    if arguments.inside_network_sandbox:
        report = execute_network_denied_characterization(
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
    else:
        report = run_sandboxed_characterization(
            python_executable=Path(sys.executable),
            entry_point=Path(__file__).resolve(strict=True),
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
    sys.stdout.buffer.write(report.canonical_bytes())
    return 0 if report.outcome is CharacterizationOutcome.COMPLETE else 1


if __name__ == "__main__":
    raise SystemExit(main())
