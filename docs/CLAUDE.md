# Claude Repository Context

## Required reading order

Before proposing architecture, writing code, creating tickets, or changing product scope, read these documents in order:

1. `01_PRODUCT_FOUNDATION.md`
2. `02_PRODUCT_SPEC.md`
3. `ROADMAP.md`
4. The applicable approved phase plan under `build/`

These documents are the product baseline. If implementation and these documents conflict, stop and identify the conflict before changing either one.

## Product in one sentence

The product is a warehouse Visual Procedure Compiler that converts a warehouse operator's selected template, natural-language instruction, or demonstrated procedure into an objective visual procedure; monitors that procedure through existing fixed cameras; produces evidence-backed events; learns from verified corrections; and reports operational results.

## Current market and product scope

- The initial industry is warehousing.
- The platform foundation must remain reusable across warehouse workflows.
- The initial build focuses on preset procedure templates; prompt-to-rule compilation is a planned next stage.
- The approved pilot catalogue currently contains four templates; expansion is capability-led rather than tied to an arbitrary count.
- The product has three layers:
  1. Event monitoring
  2. Procedure verification
  3. Operational intelligence
- Customers may begin from a preset template or a custom natural-language request.
- Both entry paths must compile into the same Visual Procedure Definition.
- A preset is configuration and validated procedure knowledge, not separate product code.

## Non-negotiable product rules

1. The system must monitor observable facts, not infer intent, character, emotion, honesty, effort, or employee productivity.
2. The system must clarify an incomplete request and reject a request that cannot be converted into objective visual conditions.
3. The system must show the compiled procedure to the user and receive confirmation before monitoring begins.
4. Every operational event must include evidence and identify the exact rule that produced it.
5. A new camera-procedure pair must pass through shadow mode before real-time actions are enabled.
6. Customer corrections must first improve configuration, thresholds, exceptions, reference examples, and procedure logic. Full model fine-tuning per location is not the default.
7. Reports must distinguish observed facts, calculated metrics, and estimates based on customer-supplied financial assumptions.
8. The initial product must use existing fixed cameras. Proprietary camera hardware is outside the current scope.
9. The initial product must not perform facial recognition, employee scoring, automatic disciplinary decisions, or safety-critical machine control.
10. Do not treat roadmap templates or capabilities as launch requirements.

## Requirements language

The founding documents use the following meanings:

- **MUST**: mandatory for the identified release or process.
- **MUST NOT**: prohibited.
- **SHOULD**: expected unless a documented reason justifies an exception.
- **MAY**: permitted but not required.
- **Hypothesis**: a specific claim that must be tested before it becomes a company commitment.

Do not replace these words with vague phrases such as "ideally," "as needed," "smart," "seamless," or "high accuracy." State a measurable target or identify the item as unresolved.

## Instructions for future work

- Cite requirement identifiers such as `FR-014` or `NFR-006` in implementation plans and pull requests.
- Follow the approved edge-execution/cloud-control boundary in `ROADMAP.md`. Do not select a cloud provider, model vendor, queue, embedded edge database, framework, or training strategy until the relevant phase plan requires that decision.
- Do not silently resolve an open business or product question. Present the alternatives and request a decision.
- Do not claim that a model can detect an event until the event is represented using the procedure primitives in `02_PRODUCT_SPEC.md`.
- Keep implementation focused on the currently approved template catalogue in `02_PRODUCT_SPEC.md`; roadmap templates require explicit promotion and acceptance criteria.
