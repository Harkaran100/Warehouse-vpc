import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, CameraScope, EnrollmentScope


def _agent_values() -> dict[str, str]:
    return {
        "organization_id": new_identity(IdentityKind.ORGANIZATION),
        "facility_id": new_identity(IdentityKind.FACILITY),
        "site_agent_id": new_identity(IdentityKind.SITE_AGENT),
        "agent_installation_id": new_identity(IdentityKind.AGENT_INSTALLATION),
    }


def test_camera_scope_requires_complete_tenant_and_installation_chain() -> None:
    values = _agent_values()
    scope = CameraScope.model_validate({**values, "camera_id": new_identity(IdentityKind.CAMERA)})

    assert scope.scope_kind == "camera"
    assert scope.organization_id == values["organization_id"]


def test_scope_rejects_partial_wrong_kind_and_unknown_fields() -> None:
    values = _agent_values()
    values.pop("facility_id")
    with pytest.raises(ValidationError, match="facility_id"):
        AgentInstallationScope.model_validate(values)

    wrong_kind = _agent_values()
    wrong_kind["facility_id"] = new_identity(IdentityKind.CAMERA)
    with pytest.raises(ValidationError, match="facility_id"):
        AgentInstallationScope.model_validate(wrong_kind)

    with pytest.raises(ValidationError, match="extra_forbidden"):
        AgentInstallationScope.model_validate({**_agent_values(), "display_name": "Warehouse One"})


def test_enrollment_scope_has_no_tenant_authority() -> None:
    scope = EnrollmentScope(
        agent_installation_id=new_identity(IdentityKind.AGENT_INSTALLATION)
    )

    assert scope.scope_kind == "enrollment"
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EnrollmentScope.model_validate(
            {
                **scope.model_dump(),
                "organization_id": new_identity(IdentityKind.ORGANIZATION),
            }
        )
