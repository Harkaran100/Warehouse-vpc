from __future__ import annotations

from pathlib import Path

import pytest

from scripts.check_ci_security import WorkflowSecurityError, validate_workflow

PIN = "a" * 40


def _workflow(body: str, *, permissions: str = "permissions: {contents: read}") -> str:
    return f"""{permissions}
jobs:
{body}
"""


def test_external_ci_actions_are_pinned_and_permissions_remain_read_only() -> None:
    workflow = Path(".github/workflows/ci.yml").read_text()
    validate_workflow(".github/workflows/ci.yml", workflow)


@pytest.mark.parametrize(
    "permissions",
    [
        "permissions: write-all",
        "permissions: 'write-all'",
        "permissions: {contents: read, id-token: write}",
        "permissions: {contents: none}",
    ],
)
def test_ci_validator_rejects_top_level_permission_variants(permissions: str) -> None:
    workflow = _workflow(
        f"  test:\n    runs-on: ubuntu-latest\n    steps: [{{uses: actions/checkout@{PIN}}}]",
        permissions=permissions,
    )
    with pytest.raises(WorkflowSecurityError, match="permission"):
        validate_workflow("synthetic.yml", workflow)


def test_ci_validator_rejects_job_permissions_in_flow_or_block_style() -> None:
    for job_permissions in ("permissions: {id-token: write}", "permissions:\n      checks: write"):
        workflow = _workflow(
            "  test:\n"
            "    runs-on: ubuntu-latest\n"
            f"    {job_permissions}\n"
            f"    steps: [{{uses: actions/checkout@{PIN}}}]"
        )
        with pytest.raises(WorkflowSecurityError, match="permission"):
            validate_workflow("synthetic.yml", workflow)


def test_ci_validator_checks_job_and_step_uses_in_flow_and_quoted_forms() -> None:
    with pytest.raises(WorkflowSecurityError, match="reusable workflow"):
        validate_workflow(
            "synthetic.yml",
            _workflow("  delegated:\n    uses: owner/repo/.github/workflows/ci.yml@v1"),
        )
    with pytest.raises(WorkflowSecurityError, match="action or reusable"):
        validate_workflow(
            "synthetic.yml",
            _workflow("  test: {runs-on: ubuntu-latest, steps: [{uses: 'actions/checkout@main'}]}"),
        )
    validate_workflow(
        "synthetic.yml",
        _workflow(f"  delegated:\n    uses: 'owner/repo/.github/workflows/ci.yml@{'b' * 40}'"),
    )


def test_comments_cannot_create_false_uses_or_permission_matches() -> None:
    workflow = _workflow(
        "  test:\n"
        "    runs-on: ubuntu-latest\n"
        "    # permissions: {id-token: write}\n"
        "    steps:\n"
        "      # - uses: actions/checkout@main\n"
        f"      - uses: actions/checkout@{PIN} # immutable"
    )
    validate_workflow("synthetic.yml", workflow)


def test_duplicate_keys_and_unsafe_yaml_tags_fail_closed() -> None:
    duplicate = (
        "permissions: {contents: read}\n"
        "permissions: {contents: read}\n"
        f"jobs: {{test: {{runs-on: ubuntu-latest, steps: [{{uses: actions/checkout@{PIN}}}]}}}}"
    )
    with pytest.raises(WorkflowSecurityError, match="duplicate"):
        validate_workflow("synthetic.yml", duplicate)

    unsafe = _workflow(
        f"  test:\n    runs-on: !!python/object:builtins.object {{}}\n"
        f"    steps: [{{uses: actions/checkout@{PIN}}}]"
    )
    with pytest.raises(WorkflowSecurityError, match="invalid"):
        validate_workflow("synthetic.yml", unsafe)


def test_dynamic_or_mutable_docker_uses_fail_closed() -> None:
    for reference in ("${{ matrix.action }}", "docker://alpine:latest"):
        workflow = _workflow(
            f"  test:\n    runs-on: ubuntu-latest\n    steps: [{{uses: '{reference}'}}]"
        )
        with pytest.raises(WorkflowSecurityError, match="pinned|reference"):
            validate_workflow("synthetic.yml", workflow)


def test_service_containers_must_be_pinned_by_digest() -> None:
    workflow = _workflow(
        "  test:\n"
        "    runs-on: ubuntu-latest\n"
        "    services: {postgres: {image: 'postgres:17-alpine'}}\n"
        f"    steps: [{{uses: actions/checkout@{PIN}}}]"
    )
    with pytest.raises(WorkflowSecurityError, match="service.*pinned"):
        validate_workflow("synthetic.yml", workflow)

    pinned = "a" * 64
    validate_workflow(
        "synthetic.yml",
        _workflow(
            "  test:\n"
            "    runs-on: ubuntu-latest\n"
            f"    services: {{postgres: {{image: 'postgres:17-alpine@sha256:{pinned}'}}}}\n"
            f"    steps: [{{uses: actions/checkout@{PIN}}}]"
        ),
    )
