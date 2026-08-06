# Product Roadmap

**Product:** Warehouse Visual Procedure Compiler
**Date:** 2026-08-01
**Status:** Working draft

This document captures the high-level milestone sequence beyond the v1 prototype. It does not define architecture, vendor choices, or implementation plans — those are decided per milestone. Items here are not authorized for implementation until a milestone build plan exists.

For v1 scope and definition of done, see [`build/00_V1_BUILD_PLAN.md`](build/00_V1_BUILD_PLAN.md).

---

## Milestone 1 — v1 Prototype (current)

Prove one template end-to-end on a single local camera. Shadow mode only. No UI, no cloud, no auth.

**Exit criteria:** See `build/00_V1_BUILD_PLAN.md §8`.

---

## Milestone 2 — Deployable Single-Site Product

Make the system runnable on a customer's machine or a managed host. The minimum a real operator can use.

- Containerization (Docker) and a defined deployment procedure
- SQLite → PostgreSQL migration
- Basic authentication and role-based access (Procedure Owner, reviewer, admin)
- Live RTSP camera support hardened against reconnection and stream degradation
- Multi-camera support per site (Layer 9 agent managing concurrent feeds)
- Explicit accelerator-degradation policy: if the configured GPU backend is unavailable,
  the site agent MAY fall back to CPU only in a visible `DEGRADED` state. The fallback
  MUST NOT be silent and MUST be enabled only after measured CPU throughput and event
  latency satisfy the procedure's monitoring requirements.
- Minimal operator UI: event review queue, labelling, zone drawing, procedure status

**Gate:** A single external site can run the system and review shadow events without engineering involvement.

---

## Milestone 3 — Template Expansion (14 Launch Templates)

Expand from the one v1 template to the full launch set defined in `02_PRODUCT_SPEC.md`.

- 13 remaining launch templates across safety, compliance, and efficiency categories
- Shadow mode graduation workflow with precision/recall gate and Procedure Owner approval
- Per-template evidence requirements and reporting metrics
- Confidence threshold calibration tooling

**Gate:** All 14 launch templates pass shadow validation on at least one real site.

---

## Milestone 4 — Reporting & Operational Intelligence

Expose Layer 3 product capabilities: aggregated metrics, trend analysis, shift/dock/facility comparison.

- Event log dashboard with filtering by template, shift, zone, date range
- Process duration metrics and bottleneck identification
- Estimated financial impact with customer-supplied cost inputs (clearly labelled as estimates)
- Export (CSV / PDF) for operations review

**Gate:** A site manager can produce a weekly operations report without engineering involvement.

---

## Milestone 5 — Model Improvement Pipeline

Enable the reference library (seeded in v1 Layer 7) to feed model improvement.

- Lightweight per-location adapters trained from labelled examples
- Shared model update process with opted-in customer data and data-rights requirements
- PPE detection model integration
- Fire / smoke model integration

**Gate:** A location adapter demonstrably reduces false positives on at least one real site.

---

## Milestone 6 — Custom Request Path (Prompt-to-Rule)

The second product entry path: natural-language procedure description compiles into a VPD.

- Guided compilation: observability check, entity/zone/timing/sequence clarification
- Rejects or clarifies requests that cannot be expressed as objective visual conditions
- Compiles into the same VPD as the preset path
- Procedure Owner confirmation before monitoring begins

**Gate:** A user can define a novel procedure without selecting a preset template, and the compiled VPD passes shadow validation.

---

## Milestone 7 — Security, Compliance & Multi-Tenancy

Required before any regulated or multi-customer deployment.

- Encryption at rest and in transit
- Audit logging
- Data retention and deletion policies
- Multi-tenant isolation
- Full security review against OWASP and applicable compliance frameworks

**Gate:** External security review passes with no critical findings.

---

## Deferred (no milestone assigned)

Items that are out of scope until a specific decision milestone requires them:

- Cloud provider and region selection
- API specification for third-party integrations
- Custom hardware (proprietary cameras)
- Facial recognition (prohibited — see `01_PRODUCT_FOUNDATION.md §non-negotiable rules`)
- Five-year financial forecast
- Mobile client
