# v1 Phase 0 Closeout Report

**Report version:** 1.0
**Date:** 2026-08-09
**Status:** Formally approved
**Candidate base commit:** `a358874cfcf83e8033eefa4c15a323c5ba716526`
**Audited implementation commit:** `f6d9e4c59c40b6c020608cb6ea2c8e223080678e`
**Verification workspace:** Isolated ephemeral directories under `/private/tmp`

Temporary verification outputs were intentionally kept outside the repository
and are not part of the audited baseline. Fixture, model, configuration, and
dependency hashes below provide the durable reproduction inputs.

## 1. Decision summary

The recorded-video v1 is a trustworthy Phase 0 baseline. All nine layers have
been audited, the required success and failure paths are verified, and no open
Blocker or High finding is known to threaten event/evidence integrity or the
Phase 1 migration boundary.

This is not a pilot-ready product. It is a local, one-camera-configuration,
recorded-upload, MPS-required, `SHADOW`-only vertical slice. Production RTSP,
cloud synchronization, UI, active procedures, SMS, multiple cameras, additional
templates, and warehouse-specific model adaptation retain their roadmap owners.

**Recommendation:** Approve audited implementation commit `f6d9e4c` after
reviewing this report. Commit this closeout record separately so Git history
identifies both the implementation baseline and its assessment. Do not create a
v1 tag without separate authorization.

## 2. Scope and governing decisions

The audited path is:

```text
recorded MP4 -> ingestion -> YOLO/ByteTrack -> immutable location profile
-> VPD evaluation -> evidence lifecycle -> SQLite review -> scoped report
```

Phase 0 deliberately enforces:

- recorded uploads only; experimental RTSP code is rejected by `SiteAgent`;
- one approved W-SAF-004 restricted-zone procedure in `SHADOW` mode;
- MPS on the current Apple Silicon v1 path, with no silent CPU fallback;
- post-ingestion profile coordinates and exact runtime dimension matching;
- immediate lifecycle persistence and explicit observation loss;
- no alert, SMS, cloud, UI, or multi-camera behavior; and
- independent reprocessing attempts rather than guessed semantic deduplication.

## 3. Candidate inventory

### 3.1 Environment

| Component | Verified value |
|---|---|
| macOS | 26.5.1, build 25F80 |
| Architecture | arm64 |
| Python | 3.12.13 |
| PyTorch | 2.13.0 |
| MPS | Available and exercised outside the managed sandbox |
| Ultralytics | 8.4.114 |
| OpenCV | 5.0.0 |
| NumPy | 2.5.1 |
| Pydantic | 2.13.4 |
| Shapely | 2.1.2 |
| Dependency lock | `uv.lock` present |

The macOS editable-install flag repair was run before every Python verification:

```sh
chflags nohidden .venv/lib/python3.12/site-packages/_editable_impl_warehouse_vpc.pth
```

The managed sandbox reports MPS unavailable because it cannot expose the device.
The smoke and Layers 3–9 model paths were therefore run outside that sandbox.
The unsandboxed inventory reported `mps_available=True`.

### 3.2 Reproducibility hashes

| Artifact | SHA-256 |
|---|---|
| `uv.lock` | `2529f76199519046f65e5b6488b2ff8c821feb0bec08b9aea318e581fdec2157` |
| `pyproject.toml` | `28b3a65d5f738235544a650e15aabcd43f7f48a538873d97cb2091f4b4fb9a49` |
| `data/models/yolo11s.pt` | `85a76fe86dd8afe384648546b56a7a78580c7cb7b404fc595f97969322d502d5` |
| `data/clips/sample.mp4` | `4d144141262d3ae4665df624669982941d1714ea1663a6fde54b38ac34d5830b` |
| `data/clips/sample1.mp4` | `44b1fdafa8a24972ef30ccee9eb28219ac379b189180b8df7c047944799455f3` |
| `config/cameras/sample.json` | `e445c3c582f030c909782a1515b1ef0d369455b68cb6ab9c9e7abe9995c1ba3c` |
| `config/cameras/sample_profile.json` | `e69fe4268b2a1eb494f6094b184f0885f430cc4243c0e08b6463f2c4af552cec` |
| `config/detector.json` | `e5ca9241812468f55fcdc1295a5726f9f767b990cb701332934e19a7355f9b41` |
| `config/templates/w_saf_004.json` | `799d473012e5529b69cc8167502642e0c2834f599d5d7ca90581da490e0a9913` |

Canonical runtime identities for the final event were:

- source asset: `asset_4d144141262d3ae4665df624669982941d1714ea1663a6fde54b38ac34d5830b`;
- procedure hash: `4dfef5079d16287a9fe1726e0385387dc2917ef5fdf98eebc8c53b0662d96048`;
- location-profile hash: `f2b45a2719e525a4fc3ccf2caa85c51cc3687cabf3368c34e6cebf324aa8a754`.

The fixture clips and model weights are local/gitignored inputs. Another
checkout must obtain bytes matching these hashes before claiming equivalent
real-model verification.

### 3.3 Fixture measurements

| Fixture | Native properties | Post-ingestion expectation |
|---|---|---|
| `sample.mp4` | 3840×2160, 25 FPS, 451 frames, 18.04 s | 1280×720, 5 effective FPS, 91 emitted frames |
| `sample1.mp4` | 768×432, 30000/1001 FPS, 786 frames, 26.2262 s | Remains 768×432 and therefore does not match the sample 1280×720 profile |
| generated `no-event.mp4` | 1280×720, 5 FPS, 30 frames, 6 s | 30 emitted frames, zero events |

The no-event fixture was generated only under the isolated verification root;
its SHA-256 was
`211699d0c60a181d14393b5c31a3e6f3263d73c7e112ea09cdb453eb13a62c4f`.

## 4. Layer audit status

| Layer | Status | Closeout evidence |
|---|---|---|
| 1 — Environment | Verified | Locked environment imports; unsandboxed MPS smoke processed 100 frames with 101 person detections |
| 2 — Ingestion | Verified | 91 frames, correct 18.00 s timestamp coverage, normal EOF; effective-FPS and premature-decode tests |
| 3 — Inference | Verified | MPS script processed 91 frames, 235 filtered detections, minimum confidence 0.358 |
| 4 — Location profile | Verified | Immutable version/hash, strict geometry/frame bounds, real overlay and membership result |
| 5 — VPD execution | Verified | One deterministic W-SAF-004 candidate at 9.80 s with entry-gated schedule behavior |
| 6 — Evidence | Verified | One traceable package; atomic recovery, bounded clip, rapid re-entry, media validation, and failure tests |
| 7 — Review | Verified | Transactional schema v5, traceability registries, one attributable final CLI review |
| 8 — Reporting | Verified | Snapshot-consistent scoped report with explicit denominators and observation-loss disclosure |
| 9 — Site agent | Verified | Startup recovery, camera-bound uploads, tracker/session boundaries, signals, source/fatal separation, full workflow |

## 5. Resolved defect register

All entries below are closed in Phase 0.

| Area | Severity | Resolution and evidence |
|---|---|---|
| Required v1 device could silently diverge | High | MPS is explicit; unavailable MPS fails; future measured degraded CPU mode is documented for Phase 1 |
| Corrupt/truncated decode looked like EOF | Blocker | Material frame-count shortfall is `FAILED`; real 248/451 late truncation returned exit 1 |
| Invalid/non-finite configuration values | High | Strict Pydantic validation, forbidden unknown fields, detector class compatibility tests |
| Zone/profile geometry could exceed frame | Blocker | Immutable profile validation rejects out-of-frame/non-finite/invalid geometry; runtime dimensions checked before inference |
| Schedule/temporal ambiguity | High | Actual-day local schedule semantics, entry-gated admission, immutable VPD, timestamp-based duration |
| Evidence existed only after occurrence end | Blocker | `OPEN / CAPTURING` activation persists immediately and advances under one event ID |
| Long/open occurrences could lose evidence context | High | One bounded clip ends at resolution+2 s or activation+10 s; later resolution updates metadata only |
| EOF/source loss could invent a resolution | Blocker | Available evidence is retained as truncated and event becomes `OBSERVATION_LOST` |
| Evidence publication was not crash-atomic | Blocker | Atomic package reservation/publication, transition journals, exact DB acknowledgement, startup recovery, run leases |
| Tracker reuse/rapid re-entry could merge occurrences | High | Distinct occurrence/event identities; tracker ID remains diagnostic and session-local |
| Unsafe paths or media could become reviewable | Blocker | Opaque contained paths; validated input frames and complete encoded-video reopen/decode before publication |
| Review event/transition writes could diverge | Blocker | One SQLite transaction, idempotent exact event retry, conflict rejection, forward transition validation |
| Review labels/config traceability were weak | High | Procedure/profile registries and hashes, one attributable typed label per event, evidence eligibility checks |
| Reporting mixed incompatible or unjudgeable rows | High | Exact configuration scopes, explicit evidence states, `NOT_OBSERVABLE` exclusion, read-only snapshot transaction |
| Layer 9 could lose failure-flushed work | Blocker | Immediate persistence, failure flush before return, successful-ID counting, last timestamp retention |
| Uploaded sources lacked trusted time/camera binding | High | Typed `RecordedUploadJob`, timezone-aware occurrence time, camera/profile match before inference |
| Tracker/evaluator state crossed upload boundaries | Blocker | Model weights reused; tracker and temporal state reset for every independent upload |
| Recovery depended on receiving another upload | High | Independent evidence recovery runs once during startup before accepting work |
| Startup and operational failures were misclassified | High | Concise fatal startup exit 2; bad source exit 1; inference/evidence/DB failures stop unhealthy batch |
| Requested FPS was assumed exact | High | File source exposes effective integer-stride FPS; evidence buffer/encoder use it without changing sampling |
| Duplicate agent timezone authority | Medium | Unused `wall_tz` removed; occurrence instant and profile schedule timezone are authoritative |

## 6. Cross-layer failure and invariant matrix

| # | Scenario and evidence | Result | Persisted/recoverable state | Retry/duplicate behavior |
|---|---|---|---|---|
| 1 | Valid sample with event; final public agent | Exit 0, 91 frames, one event | One event, two lifecycle transitions, complete package; EOF correctly disclosed as observation loss/truncated evidence | New independent run creates a new event by design |
| 2 | Valid generated black clip with no event | Exit 0, 30 frames, zero events | Empty current-schema DB; no false evidence | Safe to run again; remains a new zero-result processing attempt |
| 3 | Missing/no-decodable source; agent and ingestion tests | Recoverable failed clip with descriptive message | No invented event; source released | Corrected source can be retried as a new attempt |
| 4 | Fast-start sample truncated to 248/451 decodable native frames | Exit 1 after 50 emitted frames | One `OBSERVATION_LOST / SOURCE_FAILURE`, truncated clip, no pending/partial files | Fixed upload is a new asset if bytes change; same damaged bytes are a new attempt |
| 5 | Invalid camera/detector/VPD/schedule/profile JSON; config/evaluator tests | Startup rejection/fatal; no processing | No event/evidence created under invalid semantics | Correct configuration version can start normally |
| 6 | Zone outside 1280×720 profile; geometry/loader tests | Rejected before agent start | No event/evidence | Corrected profile requires new immutable version/hash |
| 7 | Actual 768×432 frame against 1280×720 profile; agent test and mixed real directory | Clip exit 1 before inference | No event for bad clip; prior valid clip remains persisted | Select/redraw correct profile, then run a new attempt |
| 8 | Inference exception after activation; exact regression test | Agent-fatal | Activated event and failure flush persist as one event with two transitions and `OBSERVATION_LOST / SOURCE_FAILURE` | Startup recovery/exact DB retry converges; batch does not continue unhealthy |
| 9 | Evidence encode/publication/filesystem failure; Layer 6 fault injection | Fatal, never false-success | Final clip is not published; journals/staging permit recovery or quarantine | Exact pending snapshot remains recoverable; invalid artifact is not reviewable |
| 10 | Database failure after finalized evidence; agent persistence injection | Agent-fatal | Already committed records remain counted; unacknowledged package retains pending marker | Startup recovery retries exact pending snapshot; collision mismatch is rejected |
| 11 | Real SIGINT and SIGTERM during open occurrence | Exit 0 after cooperative stop | Active event becomes `OBSERVATION_LOST / SHUTDOWN`; prior resolved events preserved; no pending/partial files | Restart recovery is safe; a later session is independent |
| 12 | Same upload twice under v2, then once under changed v3 | All exit 0 with one event each | One source asset, three run/event IDs, three directories; v3 has distinct procedure hash and later violation time | Nothing overwritten; delivery retry is separate from independent reprocessing |

## 7. Final verification matrix

### 7.1 Automated checks

| Command category | Result |
|---|---|
| `ruff check src tests scripts` | Passed |
| `pytest tests -m 'not integration'` | 266 passed, 3 deselected |
| `pytest tests/test_agent.py -m integration` | 3 passed on real model/MPS |
| `git diff --check` | Passed |
| Final SQLite `PRAGMA integrity_check` | `ok` |

An optional `ruff format --check src tests scripts` diagnostic reported 35
legacy files that the current formatter would mechanically rewrite. Formatting
is not a documented Phase 0 correctness gate, `ruff check` passes, and no bulk
format-only rewrite was added to this already large audit change. This is a Low
repository-hygiene item, not a product-integrity failure.

### 7.2 Layer/public scripts

| Path | Result |
|---|---|
| Layer 1 smoke | MPS, 100 frames, person=101; exit 0 |
| Layer 2 ingestion | 91 frames, 18.00 s coverage, `ENDED`; exit 0 |
| Layer 3 inference | 91 frames, 235 detections at 15.6 processing FPS; exit 0 |
| Layer 4 zone | Three detections on frame 40, one inside; overlay written; exit 0 |
| Layer 5 VPD | One candidate, entry 6.80 s, violation 9.80 s; exit 0 |
| Layer 6 evidence | One traceable observation-lost event/package; exit 0 |
| Layer 9 agent | 91 frames, one event; exit 0 |
| Layer 7 review | One `CORRECT` label by `phase0-final`; exit 0 |
| Layer 8 report | One judged event; explicit truncation/observation-loss warnings; exit 0 |

The final evidence clip independently reopened as 1280×720, 5 FPS, and 82
decodable frames. The final database contained one event, two transitions, and
one review label. The displayed 100% precision is only the arithmetic result of
one deliberately reviewed verification event; it is not a model-performance or
pilot-readiness claim.

The Layer 6 command deliberately used `--no-db`; its isolated package therefore
retains `.store.pending.json`, correctly advertising that no SQLite
acknowledgement occurred. The final Layer 9 workflow used SQLite and contains no
pending or partial artifacts. The Layer 4 overlay was moved from its ignored
script location to the ephemeral verification workspace after verification;
its SHA-256 is
`794365b655c1f61c57be46c9db59222b79de9b76501f3aa86930b247f691eae4`.

### 7.3 Signal and damaged-source runs

The final Layer 9 audit also recorded in an isolated ephemeral workspace:

- real SIGINT: exit 0 after 81 frames, one shutdown-finalized event;
- real SIGTERM: exit 0 after 417 frames, four resolved events plus one
  shutdown-finalized active event; and
- late damaged upload: exit 1 after 248/451 native frames and 50 emitted
  frames, with one source-failure-finalized event.

## 8. Identity and retry decision

The binding Phase 1 design input is
[`../architecture/IDENTITY_AND_DELIVERY_RETRY.md`](../architecture/IDENTITY_AND_DELIVERY_RETRY.md).
It distinguishes source, processing run, stream session, occurrence, event,
evidence, and outbox operation identity. Exact delivery retries converge by
tenant-scoped outbox ID and canonical digest; independent inference runs remain
separate auditable results.

## 9. Known limitations and owners

| Limitation | Phase 0 impact/workaround | Owner and acceptance condition |
|---|---|---|
| Recorded uploads only | Trustworthy deterministic baseline; no live-camera claim | Phase 2: one RTSP camera passes reconnect, stale-frame, resolution-change, coverage-gap, and session-reset tests |
| One hardcoded CLI camera/procedure bundle | Developer-operated fixture only | Phase 1/2: immutable bundle delivery selects camera/profile/procedure without editing code |
| `SHADOW` only; no SMS/actions | Prevents unsafe premature alerts | Phase 7 implements the approved lifecycle and correctly timed/delayed SMS; Phase 10 validates any activation in the controlled pilot |
| MPS required; no degraded CPU mode | Clear startup failure is safer than silent missed monitoring | Phase 6 proves portability, Phase 8 qualifies temporary candidate hardware, and Phase 9 accepts the permanent pilot server; fallback remains evidence-gated |
| Sequential uploads; no multi-camera scheduler | Adequate for recorded v1 | Phase 8: up to six representative concurrent cameras meet the measured candidate-capacity and isolation gate |
| Synchronous evidence encoding | Acceptable for offline upload; would block a live loop | Phase 2: bounded asynchronous live evidence path cannot block frame acquisition/inference |
| Frame-count ring sized from effective upload FPS | Correct for constant-rate files | Phase 2: live buffer is timestamp/time bounded under fluctuating RTSP cadence |
| Independent reruns create distinct customer-visible events | Auditable and non-destructive; no replay UI | Phase 1 preserves separation; any later replay dedupe requires explicit product semantics/tests |
| No cloud outbox/evidence ID | All work remains local and durable | Phase 1: at-least-once retry tests converge with digest-verified event/evidence effects |
| SQLite/local files only | Suitable for one local baseline, not tenant cloud storage | Phase 1: adapters preserve v1 semantics across edge DB, PostgreSQL, and object storage |
| One base-model restricted-zone rule | No broader warehouse capability claim | Phases 3–5: approved warehouse capabilities, model, and ten-rule product pass their offline gates; Phase 10 retains real-site shadow validation |
| Sample is parking-lot footage, not warehouse qualification data | Functional pipeline proof only | Phase 2/3: qualified warehouse camera and labelled shadow-validation data |
| No auth, tenant, UI, retention service, or operational supervision | Developer-only use | Phase 1/3 gates cover secure platform and pilot operations |
| Formatter would rewrite 35 legacy files | No runtime impact; required lint passes | Maintenance before/alongside Phase 1: intentional format-only commit makes `ruff format --check` pass |

## 10. Edge/cloud migration constraints

Phase 1 and Phase 2 must preserve:

1. The detector and VPD evaluator remain network-independent deterministic
   components behind adapters.
2. Frames and continuous video remain on-site; only triggered evidence and
   explicitly approved setup snapshots may enter cloud storage.
3. Local event/evidence persistence commits before cloud delivery and survives
   cloud outages.
4. Immutable procedure/profile/model/pipeline identities accompany every event.
5. Cloud retry never mutates or merges independent local processing results.
6. RTSP disconnect/reconnect creates a new stream session and cannot carry old
   tracker/evaluator occurrence state across an unobservable gap.
7. Observation loss remains distinct from observed resolution.
8. Evidence is reviewable only after its bytes and manifest are complete and
   verified.
9. Configuration bundle selection must replace the current hardcoded developer
   CLI without weakening camera/profile/procedure binding.
10. Schema migration from the current SQLite event schema version 5 must be
    explicit, transactional, and tested with retained evidence paths/snapshots.

## 11. Gate assessment

| Phase 0 gate condition | Assessment |
|---|---|
| Layers 1–9 have evidence-backed audit status | Pass |
| No open Blocker/High finding | Pass |
| Unit and applicable integration tests pass | Pass |
| Layer/public paths exercised | Pass |
| Sample completes unattended pipeline | Pass |
| Evidence is openable, traceable, reviewable, reportable | Pass |
| Invalid dimensions and damaged source fail descriptively | Pass |
| Failure/shutdown preserve activated work without false resolution | Pass |
| No v1 path sends an operational alert | Pass |
| Delivery-retry identity contract has Phase 1 owner | Pass |
| Remaining limitations have owners/acceptance conditions | Pass |
| Report references immutable audited implementation | Pass (`f6d9e4c`) |

## 12. Approval record

- Technical recommendation: **Approve candidate baseline**.
- Founder review: **Approved 2026-08-09**.
- Audited implementation commit: **`f6d9e4c59c40b6c020608cb6ea2c8e223080678e`**.
- Annotated v1 tag: **Not authorized / not created**.

Phase 0 is formally approved and closed. Any annotated v1 tag requires separate
authorization.
