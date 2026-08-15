"""Structurally validate immutable GitHub Actions references and permissions."""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

_PINNED_ACTION = re.compile(r"^[^/@\s]+/[^@\s]+@[0-9a-f]{40}$")
_PINNED_DOCKER = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")
_PINNED_SERVICE_IMAGE = re.compile(r"^[^\s@]+@sha256:[0-9a-f]{64}$")
_READ_ONLY = frozenset({"read", "none"})


class WorkflowSecurityError(ValueError):
    pass


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """Safe loader which rejects mappings whose effective value is ambiguous."""


_UniqueKeySafeLoader.yaml_implicit_resolvers = {
    key: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:bool"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_UniqueKeySafeLoader.add_implicit_resolver(  # type: ignore[no-untyped-call]
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|false)$", re.IGNORECASE),
    list("tTfF"),
)


def _construct_unique_mapping(
    loader: _UniqueKeySafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[object, object]:
    loader.flatten_mapping(node)
    result: dict[object, object] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in result
        except TypeError as error:
            raise WorkflowSecurityError("workflow contains an invalid mapping key") from error
        if duplicate:
            raise WorkflowSecurityError(f"workflow contains duplicate mapping key: {key!r}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _mapping(value: object, *, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or not all(isinstance(key, str) for key in value):
        raise WorkflowSecurityError(f"{label} must be a mapping")
    return value


def _validate_permissions(value: object, *, label: str, top_level: bool = False) -> None:
    if isinstance(value, str):
        if value != "read-all" or top_level:
            raise WorkflowSecurityError(f"{label} requests non-read-only permissions")
        return
    permissions = _mapping(value, label=label)
    if top_level and permissions.get("contents") != "read":
        raise WorkflowSecurityError(
            "workflow requires explicit top-level contents: read permission"
        )
    for scope, access in permissions.items():
        if not isinstance(scope, str) or access not in _READ_ONLY:
            raise WorkflowSecurityError(f"{label} requests non-read-only permissions")


def _validate_uses(reference: object, *, source: str, location: str) -> None:
    if not isinstance(reference, str):
        raise WorkflowSecurityError(f"{source}: {location} uses reference must be a string")
    if reference.startswith("./"):
        return
    if reference.startswith("docker://"):
        if _PINNED_DOCKER.fullmatch(reference) is None:
            raise WorkflowSecurityError(f"{source}: Docker action is not pinned by SHA-256 digest")
        return
    if _PINNED_ACTION.fullmatch(reference) is None:
        raise WorkflowSecurityError(
            f"{source}: external action or reusable workflow is not pinned to a commit SHA"
        )


def validate_workflow(source: str, workflow: str) -> None:
    try:
        parsed = yaml.load(workflow, Loader=_UniqueKeySafeLoader)  # noqa: S506 - SafeLoader subclass
    except WorkflowSecurityError:
        raise
    except yaml.YAMLError as error:
        raise WorkflowSecurityError(f"{source}: workflow YAML is invalid") from error

    document = _mapping(parsed, label=f"{source}: workflow")
    if "permissions" not in document:
        raise WorkflowSecurityError(
            f"{source}: workflow requires explicit top-level read-only permissions"
        )
    _validate_permissions(document["permissions"], label="workflow", top_level=True)
    jobs = _mapping(document.get("jobs"), label=f"{source}: jobs")
    if not jobs:
        raise WorkflowSecurityError(f"{source}: workflow contains no jobs")

    uses_count = 0
    for job_name, raw_job in jobs.items():
        job = _mapping(raw_job, label=f"{source}: job {job_name!r}")
        if "permissions" in job:
            _validate_permissions(job["permissions"], label=f"job {job_name!r}")
        if "uses" in job:
            uses_count += 1
            _validate_uses(job["uses"], source=source, location=f"job {job_name!r}")
        if "services" in job:
            services = _mapping(job["services"], label=f"{source}: job {job_name!r} services")
            for service_name, raw_service in services.items():
                service = _mapping(
                    raw_service,
                    label=f"{source}: job {job_name!r} service {service_name!r}",
                )
                image = service.get("image")
                if not isinstance(image, str) or _PINNED_SERVICE_IMAGE.fullmatch(image) is None:
                    raise WorkflowSecurityError(
                        f"{source}: service {service_name!r} image is not pinned by SHA-256 digest"
                    )
        if "steps" not in job:
            continue
        steps = job["steps"]
        if not isinstance(steps, list):
            raise WorkflowSecurityError(f"{source}: job {job_name!r} steps must be a list")
        for index, raw_step in enumerate(steps):
            step = _mapping(raw_step, label=f"{source}: job {job_name!r} step {index}")
            if "uses" in step:
                uses_count += 1
                _validate_uses(
                    step["uses"],
                    source=source,
                    location=f"job {job_name!r} step {index}",
                )
    if uses_count == 0:
        raise WorkflowSecurityError(f"{source}: workflow contains no auditable uses references")


def validate_workflow_directory(root: Path) -> None:
    directory = root / ".github" / "workflows"
    workflows = sorted((*directory.glob("*.yml"), *directory.glob("*.yaml")))
    if not workflows:
        raise WorkflowSecurityError("no GitHub workflows were available to inspect")
    for path in workflows:
        validate_workflow(str(path.relative_to(root)), path.read_text())


def main() -> int:
    try:
        validate_workflow_directory(Path.cwd())
    except (OSError, WorkflowSecurityError) as error:
        print(f"CI security validation failed: {error}", file=sys.stderr)
        return 1
    print("CI security validation passed: references immutable and permissions read-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
