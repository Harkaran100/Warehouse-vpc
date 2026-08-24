# Phase 2 Cross-Component Failure and Compatibility Verification

**Ticket:** P2-023
**Status:** Implemented; local gate execution recorded below

P2-023 is the serial local failure gate before P2-024 security/privacy and
P2-025 synthetic vertical-slice verification. It adds no product authority,
media flow, cloud account action, or camera integration. It composes
feature-owned tests through the existing P2 environment, P1 durable gate, and
Phase 0 regression runner instead of recreating any of them.

## 1. Required isolated execution

Create fresh, independent local environments and pass both identities to the
gate:

```text
make phase2-env
make phase1-env
make test-phase2-failure RUN_ID=<phase2-run-id> PHASE1_RUN_ID=<phase1-run-id>
make phase2-env-clean RUN_ID=<phase2-run-id>
make phase1-env-clean RUN_ID=<phase1-run-id>
```

`RUN_ID` is validated by `phase2-env-verify` before P2 cloud tests run.
`PHASE1_RUN_ID` is validated by `phase1-env-verify` before the existing
P1-040 gate runs. Omitting either value exits with a clear error before a
test can silently skip durable PostgreSQL or AWS-emulator coverage.

The gate runs all P2 contract, cloud, edge, shared, browser, and infrastructure
tests; reuses `test-phase1-failure` for P1 cloud, edge, contracts, shared, web,
and infrastructure regressions; and runs `test-phase0-regression`.
No real camera, RTSP source, or AWS deployment is used: every input is an
existing synthetic fake, local Docker service, AWS emulator, or supported-host
Phase 0 recorded-video regression.

## 2. Failure and compatibility coverage report

The following feature-owned tests are the safe report for the required
boundaries. They are executed by the gate above; P2-023 does not duplicate
their fixtures or implementation logic.

| Required boundary | Named evidence | Required durable outcome |
|---|---|---|
| Supported P1 upgrade, legacy `NON_LIVE`, current/next compatibility | `test_p1_to_p2_upgrade_preserves_existing_outbox_and_creates_live_tables`; `test_legacy_non_live_fixture_keeps_its_canonical_phase1_meaning`; `test_live_capability_negotiation_has_old_current_and_next_version_outcomes` | P1 outbox survives upgrade; legacy meaning is unchanged; only compatible live versions are admitted. |
| Configuration apply, rollback, crash, confirmation/profile/frame mismatch | `test_every_live_transition_fault_rolls_back_its_single_sqlite_transaction`; `test_configuration_replacement_ends_active_observation_before_new_start`; `test_semantic_change_invalidates_prior_confirmation`; `test_location_profile_rejects_invalid_stale_and_concurrent_writes`; `test_resolution_change_blocks_without_scaling_or_inferring_wrong_frame` | Complete prior/new state only, invalidated confirmation/profile rejected, and no frame-space reinterpretation. |
| Source-test/snapshot ambiguity and setup/configuration races | `test_concurrent_replay_cancellation_and_missing_credential_fail_closed`; `test_lost_result_response_retries_durable_receipt_without_reopening_source`; `test_monitoring_camera_returns_busy_without_opening_source_or_snapshot`; `test_configuration_change_during_detection_cannot_emit_a_gap_spanning_candidate`; `test_configuration_change_during_evaluation_cannot_emit_a_gap_spanning_candidate` | One bounded operation/source effect; no second connection or cross-configuration event. |
| Source loss, stale frame, reconnect exhaustion, restart, and resolution change | `test_reconnect_ends_old_session_opens_gap_and_resets_pipeline`; `test_stale_source_reconnect_exhaustion_is_bounded_and_visible`; `test_restart_closes_unfinished_session_opens_recovery_gap_and_requires_new_ids`; `test_resolution_change_blocks_without_scaling_or_inferring_wrong_frame` | Session ends, an explicit gap opens, state resets, and retry is bounded without false coverage. |
| Credential rotation/revocation and safe source failure | `test_source_test_requires_current_paired_credential_and_handles_expiry_without_open`; `test_source_test_rejects_a_superseded_received_credential_before_open`; `test_live_configuration_fails_closed_for_stale_profile_and_revoked_credential`; `test_shadow_bundle_is_durably_acknowledged_before_monitoring_admission` | Source is not opened with stale/revoked authority; monitoring stays blocked until current safe state exists. |
| Disk, SQLite, encoder/evidence failure, cloud/object interruption, and exact-delivery ambiguity | `test_disk_reserve_and_encoder_failure_are_visible_safe_blocks`; `test_database_interruption_recovers_as_block_without_duplicate_outbox`; `test_post_commit_publication_interruption_recovers_one_effect`; `test_existing_dispatcher_delivers_live_event_then_manifest_without_a_live_uploader`; `test_gap_open_close_and_cloud_retry_preserve_exact_operation_id` | Existing committed work remains intact, pending work is durable, and retries converge to one exact effect. |
| Clock offset and wall-clock jump | `test_clock_offset_and_jump_suspend_candidate_emission_until_trust_returns`; `test_wall_clock_jump_cannot_emit_candidate_for_jump_frame` | Untrusted time suppresses occurrence attribution and normal-observation claims while monotonic processing remains ordered. |
| Fixed retention deletion/recovery | `test_retention_deletes_only_the_exact_due_key_retries_failures_and_purges_due_metadata` | Exact object versions are retried then deleted; only due metadata is purged under the established 30-day/12-month policy. |
| Coverage and review/report denominators | `test_coverage_gaps_are_explicit_idempotent_and_cannot_overlap`; `test_report_has_honest_denominator_and_existing_coverage_gaps` | Gaps never become normal coverage; reviewed, unreviewed, and evidence-state denominators remain visible. |
| Browser requested-versus-acknowledged state | `P2 operations UI reads server projections and requests audited desired state`; `P2 review UI uses scoped verified evidence and immutable review/report paths` | The static browser displays server-derived requested/acknowledged state, exact verified evidence only, and immutable review results. |

The reused P1-040 gate also retains its original durable configuration,
retention, object, replay, corruption, disk, and recovery assertions unchanged.
The Phase 0 runner preserves its recorded-video/MPS regression assertions,
including the prohibition on treating RTSP as a Phase 0 source.

## 3. Safe evidence and finding policy

JUnit files under ignored `build/reports` contain only test identifiers,
durations, and pass/fail summaries. This document records only public test names
and required states. It never records an account identifier, endpoint, source
credential, physical-camera fact, raw frame, evidence object, or test payload.

No Critical or High data-integrity or false-coverage finding may pass this gate.
A defect is repaired only inside the approved Phase 2 boundary. A finding that
would change a founder decision, evidence-retention policy, trust boundary, or
deployment authority is escalated instead of being silently redesigned.

## 4. Local execution record

The gate was executed locally on 2026-08-24 with fresh P2 and P1 isolated
Docker environments. All P2 and P1 suites, the Phase 0 regression runner, web,
and infrastructure checks passed. The environments were verified before use and
cleaned afterward. No physical source or AWS account was contacted.
