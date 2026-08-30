"""P2-018 Docker-backed scoped review and report behavior."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from tests.phase1.cloud import test_event_ingest as phase1
from tests.phase2.cloud import test_live_evidence_delivery as delivery
from tests.phase2.cloud.test_location_profiles import (
    CAMERA,
    FAC,
    NOW,
    ORG,
    TEST_TOKEN,
    _Authenticator,
    _scope,
    _session,
)
from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.evidence import EvidencePlaybackService
from warehouse_vpc.cloud.live_review import LiveReviewService, LiveReviewSubmission
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    RepositoryConflictError,
)
from warehouse_vpc.cloud.schema import (
    audit_records,
    camera_coverage_gaps,
    event_lifecycle_events,
    facility_role_assignments,
    live_event_reviews,
    organization_memberships,
    users,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.synchronization import EventLifecycle, LiveEvidenceFailureCode
from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel

pytest_plugins = ("tests.phase2.cloud.test_live_evidence_delivery",)

PROCEDURE_ID = "w-saf-004-shadow"


def _seed_live_candidate(
    store: CloudRepositoryStore, *, verified: bool = True
) -> tuple[str, object, object]:
    with store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.insert(organization_memberships).values(organization_id=ORG, user_id=phase1.ADMIN)
        )
        transaction._execute(
            sa.insert(facility_role_assignments).values(
                organization_id=ORG, facility_id=FAC, user_id=phase1.ADMIN, role="SITE_ADMINISTRATOR"
            )
        )
    event = delivery._live_event()
    phase1._service(store).ingest(certificate_principal=phase1.PRINCIPAL, request=event)
    client = phase1._EvidenceObjectClient()
    evidence = phase1._delivery_service(store, client)
    evidence.authorize_manifest(
        certificate_principal=phase1.PRINCIPAL, request=delivery._live_manifest()
    )
    if verified:
        client.head_response = phase1._head_response()
        evidence.complete_upload(
            certificate_principal=phase1.PRINCIPAL, request=phase1._completion_request()
        )
    return event.payload.event_id, evidence, client


def _service(store: CloudRepositoryStore) -> LiveReviewService:
    return LiveReviewService(store, now=lambda: NOW)


def _submission(operation: str = f"op_{'d' * 32}") -> LiveReviewSubmission:
    return LiveReviewSubmission(
        review_operation_id=operation,
        primary_label=PrimaryLabel.INCORRECT,
        incorrect_cause=IncorrectCause.NOT_OBSERVABLE,
        note="Forklift blocks the zone boundary.",
    )


def test_review_queue_requires_verified_live_evidence_and_complete_provenance(
    cloud_store: CloudRepositoryStore,
) -> None:
    event, evidence, client = _seed_live_candidate(cloud_store, verified=False)
    service = _service(cloud_store)
    assert service.list_candidates(
        session=_session(), scope=_scope(), camera_id=CAMERA, procedure_id=PROCEDURE_ID
    ) == ()
    pending_report = service.report(
        session=_session(), scope=_scope(), camera_id=CAMERA, procedure_id=PROCEDURE_ID
    )
    assert (pending_report.candidate_count, pending_report.awaiting_evidence_count) == (1, 1)
    client.head_response = phase1._head_response()  # type: ignore[attr-defined]
    evidence.complete_upload(  # type: ignore[attr-defined]
        certificate_principal=phase1.PRINCIPAL, request=phase1._completion_request()
    )
    queued = service.list_candidates(
        session=_session(), scope=_scope(), camera_id=CAMERA, procedure_id=PROCEDURE_ID
    )
    assert [candidate.event_id for candidate in queued] == [event]
    assert queued[0].evidence_id == f"evd_{'a' * 32}"
    assert queued[0].stream_session_id == f"stream_{'a' * 32}"
    assert queued[0].configuration_bundle_id == f"cfg_{'a' * 32}"
    assert service.list_reviews(
        session=_session(), scope=_scope(), camera_id=CAMERA, procedure_id=PROCEDURE_ID
    ) == ()


def test_review_is_two_step_idempotent_concurrent_and_append_only(
    cloud_store: CloudRepositoryStore,
) -> None:
    event, _, _ = _seed_live_candidate(cloud_store)
    service = _service(cloud_store)
    with ThreadPoolExecutor(max_workers=2) as workers:
        reviews = list(workers.map(lambda _: service.submit(session=_session(), scope=_scope(), camera_id=CAMERA, event_id=event, submission=_submission()), range(2)))
    assert {review.review_operation_id for review in reviews} == {f"op_{'d' * 32}"}
    assert any(review.duplicate for review in reviews)
    with pytest.raises(ValueError, match="requires exactly one cause"):
        LiveReviewSubmission(review_operation_id=f"op_{'e' * 32}", primary_label=PrimaryLabel.INCORRECT)
    with pytest.raises(ValueError, match="plain text"):
        LiveReviewSubmission(review_operation_id=f"op_{'e' * 32}", primary_label=PrimaryLabel.CORRECT, note="<script>x</script>")
    with cloud_store.transaction(_scope()) as transaction:
        assert transaction._execute(sa.select(sa.func.count()).select_from(live_event_reviews)).scalar_one() == 1
        original = transaction._execute(sa.select(event_lifecycle_events.c.evidence_status)).scalar_one()
    assert original == "VERIFIED"
    history = service.list_reviews(
        session=_session(), scope=_scope(), camera_id=CAMERA, procedure_id=PROCEDURE_ID
    )
    assert [(review.event_id, review.note, review.duplicate) for review in history] == [
        (event, "Forklift blocks the zone boundary.", False)
    ]
    with pytest.raises(RepositoryConflictError), cloud_store.transaction(_scope()) as transaction:
        transaction._execute(sa.update(live_event_reviews).values(note="rewritten"))


def test_report_has_honest_denominator_and_existing_coverage_gaps(
    cloud_store: CloudRepositoryStore,
) -> None:
    event, _, _ = _seed_live_candidate(cloud_store)
    service = _service(cloud_store)
    service.submit(session=_session(), scope=_scope(), camera_id=CAMERA, event_id=event, submission=_submission())
    with cloud_store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.insert(camera_coverage_gaps).values(
                gap_operation_id=f"op_{'f' * 32}", organization_id=ORG, facility_id=FAC,
                site_agent_id=phase1.AGENT, agent_installation_id=phase1.INSTALLATION, camera_id=CAMERA,
                prior_stream_session_id=f"stream_{'a' * 32}", started_at=NOW, ended_at=None,
                reason="SOURCE_UNAVAILABLE", created_at=NOW, updated_at=NOW,
            )
        )
    report = service.report(
        session=_session(), scope=_scope(), camera_id=CAMERA, procedure_id=PROCEDURE_ID
    )
    assert (report.candidate_count, report.reviewed_count, report.unreviewed_count) == (1, 1, 0)
    assert report.verified_evidence_count == 1
    assert report.coverage_gaps[0].reason == "SOURCE_UNAVAILABLE"
    assert "does not measure model accuracy" in report.interpretation


def test_edge_blocked_candidate_is_counted_with_its_bounded_safe_reason(
    cloud_store: CloudRepositoryStore,
) -> None:
    with cloud_store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.insert(organization_memberships).values(
                organization_id=ORG, user_id=phase1.ADMIN
            )
        )
        transaction._execute(
            sa.insert(facility_role_assignments).values(
                organization_id=ORG,
                facility_id=FAC,
                user_id=phase1.ADMIN,
                role="SITE_ADMINISTRATOR",
            )
        )
    base = delivery._live_event()
    failed_payload = base.payload.model_copy(
        update={
            "evidence_status": "FAILED",
            "evidence_failure_code": LiveEvidenceFailureCode.ENCODER_FAILED,
        }
    )
    request = ContractEnvelope[EventLifecycle].create(
        contract_name=base.contract_name,
        schema_version=base.schema_version,
        operation=base.operation,
        scope=base.scope,
        payload=failed_payload,
        produced_at=base.produced_at,
    )

    acknowledgement = phase1._service(cloud_store).ingest(
        certificate_principal=phase1.PRINCIPAL,
        request=request,
    )
    report = _service(cloud_store).report(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        procedure_id=PROCEDURE_ID,
    )

    assert acknowledgement.payload.evidence_status == "FAILED"
    assert acknowledgement.payload.evidence_failure_code is LiveEvidenceFailureCode.ENCODER_FAILED
    assert (report.candidate_count, report.failed_evidence_count) == (1, 1)
    assert report.verified_evidence_count == 0
    assert report.awaiting_evidence_count == 0
    assert report.failed_evidence_reasons[0].failure_code is LiveEvidenceFailureCode.ENCODER_FAILED
    assert report.failed_evidence_reasons[0].count == 1


def test_api_denies_disabled_scope_substitution_and_exposes_only_exact_playback(
    cloud_store: CloudRepositoryStore,
) -> None:
    event, _, _ = _seed_live_candidate(cloud_store)
    delivery_service = phase1._delivery_service(cloud_store, phase1._EvidenceObjectClient())
    review = LiveReviewService(
        cloud_store,
        playback_service=EvidencePlaybackService(cloud_store, delivery_service._objects, now=lambda: NOW),
        now=lambda: NOW,
    )
    client = TestClient(create_human_api(_Authenticator(), live_review_service=review))
    base = f"/api/v1/organizations/{ORG}/facilities/{FAC}/cameras/{CAMERA}"
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
    queue = client.get(
        f"{base}/live-review-candidates?procedure_id={PROCEDURE_ID}", headers=headers
    )
    assert queue.status_code == 200 and queue.json()[0]["event_id"] == event
    unsafe = client.post(
        f"{base}/live-review-candidates/{event}/reviews",
        headers=headers,
        json={
            "review_operation_id": f"op_{'b' * 32}",
            "primary_label": "CORRECT",
            "note": "http://127.0.0.1:8080/playback",
        },
    )
    assert unsafe.status_code == 422
    review_response = client.post(
        f"{base}/live-review-candidates/{event}/reviews",
        headers=headers,
        json={
            "review_operation_id": f"op_{'c' * 32}",
            "primary_label": "INCORRECT",
            "incorrect_cause": "MODEL_ERROR",
            "note": "Model marked an empty zone.",
        },
    )
    assert review_response.status_code == 200
    assert review_response.json()["event_id"] == event
    history = client.get(
        f"{base}/live-reviews?procedure_id={PROCEDURE_ID}", headers=headers
    )
    assert history.status_code == 200 and history.json()[0]["event_id"] == event
    wrong_camera = f"cam_{'b' * 32}"
    assert client.post(f"/api/v1/organizations/{ORG}/facilities/{FAC}/cameras/{wrong_camera}/live-review-candidates/{event}/playback-grant", headers=headers).status_code == 404
    grant = client.post(f"{base}/live-review-candidates/{event}/playback-grant", headers=headers)
    assert grant.status_code == 200
    assert "object_key" not in grant.json() and grant.json()["operation"] == "GET"
    with cloud_store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        transaction._execute(sa.update(users).values(status="DISABLED"))
    assert client.get(f"{base}/live-review-candidates?procedure_id=W-SAF-004", headers=headers).status_code == 403
    assert client.get(f"{base}/live-reviews?procedure_id=W-SAF-004", headers=headers).status_code == 403
    with cloud_store.transaction(_scope()) as transaction:
        actions = transaction._execute(sa.select(audit_records.c.action)).scalars().all()
    assert {"live-event-review.read", "live-event-review.submit", "evidence.read"} <= set(actions)
