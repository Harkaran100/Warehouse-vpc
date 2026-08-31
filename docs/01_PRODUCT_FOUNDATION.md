# Product Foundation

**Working product category:** Warehouse Visual Procedure Compiler
**Version:** 0.5
**Date:** 2026-08-06
**Updated:** 2026-08-31
**Status:** Founding baseline + P3-007 approved initial ten-preset catalogue
**Initial industry:** Warehousing

## 1. Purpose

This document defines the company-level product thesis, product layers, operating principles, and boundaries.

## 2. Product definition

The Warehouse Visual Procedure Compiler converts a warehouse operator's selected template, natural-language instruction, or demonstrated procedure into an objective visual procedure. It monitors the procedure through existing fixed cameras, identifies deviations, produces evidence-backed events, learns from verified corrections, and reports operational results.

The camera is an input. The product is the procedure-definition, execution, correction, and reporting system built above the camera feed.

## 3. Problem

Warehouses already use cameras, standard operating procedures, warehouse management systems, and manual supervision. These tools leave a gap:

- Cameras usually provide evidence after an incident instead of continuously verifying operations.
- Written procedures state what should happen but do not confirm that each observable step occurred.
- Warehouse management systems record scans and transactions but do not observe physical conditions between those transactions.
- Supervisors cannot continuously watch every dock, staging zone, aisle, and workstation.
- Operational delays and missed steps are often discovered after they have already affected throughput, labour, service levels, or customer experience.
- Hazardous or non-compliant conditions — blocked emergency exits, person/vehicle co-presence in shared aisles, unauthorized entry into restricted zones — are visible from existing cameras but are not continuously monitored.
- Existing video analytics commonly detect predefined objects or isolated events. They do not provide a general procedure definition, clarification, deployment, feedback, and reporting loop.

Managers today learn about these conditions through manual observation, employee reports, retrospective camera review, transaction timestamps, periodic process studies, or customer complaints. These methods are incomplete, delayed, or expensive, and make it hard to compare the same physical procedure across shifts and facilities. The product closes this gap by translating an operating instruction into visual conditions that can be monitored and verified — converting an existing video asset into structured operational evidence.

## 4. Product thesis

> A large class of warehouse operations can be represented using a finite set of visual procedure primitives, compiled from templates or natural language, calibrated to a location, verified through evidence, and improved through customer corrections.

The reusable primitives are: Entity, Zone, State, Presence/absence, Count, Relationship, Entry/exit, Direction of movement, Duration, Sequence, Deadline, Exception, Completion condition, Violation condition, Evidence requirement, Action, Reporting metric, Confidence requirement.

The product succeeds if different warehouse procedures use the same primitives and execution lifecycle without separate custom implementations.

## 5. Product layers

**Layer 1 — Event monitoring.** A single condition or short temporal relationship. Examples: emergency exit blocked; person and vehicle co-present in a shared aisle; person entered a restricted zone; dock door open too long; pallet in staging too long; aisle blocked; dock occupied beyond target. Provides measurable, evidence-backed events for immediate human review or daily reporting.

**Layer 2 — Procedure verification.** A multi-step operating procedure represented as states and allowed transitions (inbound receiving, unloading, damage inspection, staging/transfer, shift handoff, dock closing, outbound loading, cycle count). Identifies missing, late, repeated, or out-of-order steps, with evidence for each conclusion.

**Layer 3 — Operational intelligence.** Aggregates events and procedures into information: violation frequency, process duration by stage, bottleneck location, comparison by shift/dock/facility/period, missed-step rate, excess dwell, trend before and after a change, and estimated financial impact using customer-configured inputs. Layer 3 must never present an estimate as an observed fact.

## 6. Product entry paths

The product supports two entry paths that compile into the same Visual Procedure Definition (VPD). The initial build focuses on the preset/template path; the custom-request (prompt-to-rule) path is a planned next stage.

### 6.1 Preset path (initial focus)

The user selects a template, supplies configuration, marks zones/objects, reviews the compiled procedure, and starts shadow mode. A template contains a procedure structure, required entities/zones, configuration questions, default timing, common exceptions, evidence requirements, reporting metrics, evaluation tests, and deployment guidance. A template is configuration, not a separate implementation; it compiles into the same VPD as a custom request.

### 6.2 Custom-request path (next stage)

This path is a planned next stage; the initial product focuses on the preset/template path above. When built, the user describes an event or procedure in natural language and the system performs guided compilation: determine observability; determine objectivity; identify missing entities/zones/timing/sequence/completion/exceptions/evidence/action; ask targeted questions; suggest measurable alternatives when subjective; generate the VPD; show the definition and a plain-language preview; require confirmation; start shadow mode. The compiler must not silently change the user's intended outcome.

## 7. Procedure template strategy

The product maintains a catalogue of warehouse procedure templates across safety-observable monitoring, compliance and procedure verification, and efficiency and throughput. P3-007 approved the first ten selectable presets: person in a configured restricted zone; vehicle queue threshold; personnel congestion threshold; person–powered-vehicle proximity exposure; pedestrian/vehicle route-separation breach; powered vehicle in a restricted or pedestrian zone; blocked emergency exit or configured egress zone; required visible PPE missing in a designated zone; pallet/staging-zone dwell beyond target; and powered vehicle stationary in a prohibited zone. Excessive dock vehicle dwell, dock occupancy/turnover, unguarded open dock, and directional pallet/load-unit movement count are alternates. Approval defines the catalogue; it does not mean the new model outputs or rules are implemented. A controlled pilot may begin with a qualified subset, and every promoted preset still requires explicit capability and per-camera validation. A template is packaging and validated procedure knowledge, not a separate execution-code path.

## 8. Shadow mode, activation, and location adaptation

Every new camera-procedure pair must enter shadow mode before real-time alerts are enabled. During shadow mode the system processes the feed, creates candidate events without sending alerts, records rule/evidence/confidence/timestamps, requests review of candidates and sampled normal periods, measures false positives, estimates false negatives, identifies missing exceptions and definition errors, and calibrates the location profile.

**Activation rules by template category:**
- **Efficiency templates** (dock turnaround, unloading delay, pallet staging dwell) MAY enter reporting-only mode immediately upon Procedure Owner confirmation. Dashboard metrics are available from day one. Real-time alerts still require shadow completion.
- **Safety and compliance templates** MUST complete shadow mode and receive Procedure Owner approval before any live alerts are sent.

**Correction hierarchy.** When shadow review reveals false positives or missed events, corrections follow this required sequence before any model change is considered:
1. Configuration correction — adjust zone boundaries, thresholds, or exceptions based on reviewer-labelled cause
2. Confidence threshold calibration — tune the per-camera activation threshold from reviewed precision/recall data
3. Lightweight local adapter — only after configuration is exhausted and sufficient labelled examples exist
4. Shared model update — only with opted-in customer data, after multiple sites exhaust configuration-level fixes

Customer feedback may update: zone boundaries; object references; state definitions; duration/confidence thresholds; exceptions; procedure steps and transitions; local reference examples; a lightweight detector or adapter when sufficient labelled data exists; a shared model after data-rights and quality requirements are satisfied. The product must not create and maintain a separate fully fine-tuned foundation model per location by default. Location configuration and lightweight adaptation are the default mechanisms.

## 9. Reporting standard

Every report statement must be labelled as one of three types:

- **Observed fact** — directly supported by camera evidence. *Example: Dock 4 was occupied from 14:03:12 to 14:41:50.*
- **Calculated metric** — derived deterministically from observed facts and configured rules. *Example: Dock 4 was occupied for 38m38s, exceeding the 20-minute target by 18m38s.*
- **Estimated impact** — derived using a customer-provided financial or operational assumption. *Example: At the configured $4.00 per excess dock minute, the estimated impact was $74.53.*

Reports must identify the source and effective date of each customer-configured assumption. The system must not claim that an estimate equals audited savings.

## 10. Positioning and value proposition

Primary statement: **Turn existing warehouse cameras into real-time visibility for safety-observable conditions, verified operating procedures, and measurable workflow data.** The product turns existing cameras into a procedure-verification and operational-measurement system, surfaces safety-observable conditions (blocked exits, unauthorized zone access, person/vehicle co-presence) for immediate human review, reduces the time to identify delays and missed steps, provides evidence for every event, and produces metrics managers can act on.

Safety-observable alerts surface conditions for human review. The product does not claim certified safety detection and does not replace a safety-rated system. The evidence and the response are the operator's responsibility.

The product must not be positioned as a camera that "understands" anything, an employee productivity monitor, a replacement for a warehouse management system, a certified safety-control system, or a guaranteed source of causation.

The company competes against manual supervision, retrospective camera review, warehouse management systems, telematics/yard systems, fixed video-analytics rules, general vision-language models, and one-off custom computer-vision projects. The competitive claim is not that no alternative exists; it is that the product unifies procedure definition, guided compilation, local validation, monitoring, correction, and operational reporting.

## 11. Defensibility

The defensible system is the combination of: a standardized warehouse visual procedure representation; a template-and-prompt compiler that produces it; clarification and rejection logic; a temporal procedure execution engine; per-location configuration and learning; customer-confirmed event and correction data; templates containing validation and operational knowledge; evidence-linked reporting; cross-location deployment and benchmarking; and integration into operational workflows.

Natural-language prompting, dashboards, clips, and alerts are required features but are not sufficient competitive protection alone.

## 12. Product principles

1. **Compile before monitoring.** Convert every request into explicit procedure logic.
2. **Observe facts.** Do not infer intent, motivation, personality, honesty, or employee productivity.
3. **Clarify instead of guessing.** Ask only questions that affect meaning or reliability.
4. **Show the rule.** The customer must see and confirm what the system will monitor.
5. **Prove locally.** Validate each camera-procedure pair before enabling operational actions.
6. **Attach evidence.** Every event must show why it exists.
7. **Abstain when uncertain.** Use a review state instead of manufacturing certainty.
8. **Separate facts from estimates.** Preserve the source and meaning of every metric.
9. **Reuse primitives.** Templates must not become separate hard-coded products.
10. **Measure customer outcomes.** Product intelligence is valuable only when it changes or validates an operational decision.

## 13. Product boundaries

### 13.1 Included

Existing fixed-camera feeds and recorded video; warehouse event monitoring; safety-observable event alerts surfaced for human review; procedure verification; preset templates; custom-request compilation; clarification, reframing, and rejection; zone and object configuration; shadow mode; evidence-backed event review; customer corrections; per-location configuration; configurable operational and financial reports; notifications and external actions (excluding safety-critical machine control); multi-camera deployment within a warehouse after single-camera reliability is proven.

### 13.2 Excluded from the initial product

Proprietary cameras; facial recognition; emotion, intent, honesty, or productivity inference; automatic employee discipline; certified safety-system claims; automatic safety-critical machine control or shutdown; fully autonomous operation without customer confirmation; unlimited arbitrary visual questions; guaranteed detection outside the validated camera view; a separate full model fine-tune per location; replacement of the warehouse management system; replacement of certified safety systems.

## 14. Long-term vision

The long-term product allows a warehouse operator to select, describe, or demonstrate a physical procedure; deploy it across a camera fleet; verify execution; compare performance across facilities; and improve the procedure using verified evidence. After the warehouse product reaches repeatable reliability and commercial adoption, the same procedure language may be packaged for other industries. Cross-industry expansion is not part of the initial go-to-market plan.

## 15. Founding assumptions

Each assumption remains unverified until evidence is recorded.

| ID | Assumption | Required evidence |
|---|---|---|
| A-001 | Warehouse buyers will pay to measure and improve repetitive physical workflows using existing cameras. | Multiple paid validations and production conversions. |
| A-002 | Existing fixed-camera coverage is sufficient for at least one high-value workflow per facility. | Camera assessment at five qualified facilities. |
| A-003 | Distinct warehouse templates can share one procedure representation and lifecycle. | Every Phase 3-approved initial preset and each later promoted template compiles without template-specific execution code. |
| A-004 | Site personnel will review enough shadow-mode events to validate a procedure. | ≥80% of requested validation items reviewed within two business days across three early deployments. |
| A-005 | Evidence-backed reports will cause or validate an operational change. | Documented operational action from at least two early customers. |
| A-006 | Configuration and lightweight adaptation can reach activation thresholds without full per-site fine-tune. | Activation threshold reached at three facilities using the adaptation hierarchy. |
| A-007 | Multi-site operators will value template reuse and cross-location reporting. | One production customer expands a validated template to a second facility. |

## 16. Open product questions

To be validated by the founding team, not delegated silently to engineering: which approved preset or subset should enter the first controlled pilot; which template produces the fastest measurable operational result; how much shadow-review work site teams will complete; which camera conditions make a facility unqualified; which alerts should remain reporting-only even after validation; which customer systems require the first integrations; and what evidence-retention period customers require.
