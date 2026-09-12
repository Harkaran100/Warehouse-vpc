# Phase 4 Local Model-Input Admission

**Parent plan:**
[`../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md`](../build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md)

**Execution ticket:** `P4-004`

**Manifest contract:**
[`PHASE_04_MODEL_MANIFESTS.md`](PHASE_04_MODEL_MANIFESTS.md)

**Version:** 1.4

**Date:** 2026-09-08

**Status:** Implemented reference. See [`../STATUS.md`](../STATUS.md) for live
Phase 4 progress.

**Current-source note:** P4-009A used this unchanged admission boundary to
replace SH17 with exact Construction-PPE. Historical SH17 examples below remain
implementation evidence, not a current-source designation.

## 1. Purpose

P4-004 supplies one narrow, local receiving boundary for future Phase 4 model
and dataset inputs. It ensures that external bytes cannot become training or
evaluation authority merely because a file has a plausible name or was placed
under `data/`.

The executable boundary is
[`../../src/warehouse_vpc/modeling/intake.py`](../../src/warehouse_vpc/modeling/intake.py).
It has no URL, network, model-loading, training or inference path. P4-004 used
only temporary synthetic archives and opaque synthetic model bytes. No real
dataset or model artifact was downloaded, admitted, extracted or loaded.

## 2. Protected workspace

The default workspace remains `data/modeling/` under the current Git worktree.
P4-009 may instead select one separately mounted external volume, where the
fixed workspace root is named `warehouse-vpc-modeling`. Both locations use the
same layout:

```text
<workspace-root>/
├── incoming/
├── quarantine/
├── admitted/
├── derived/
├── splits/
├── runs/
└── releases/
```

For the default workspace, the root `.gitignore` excludes the complete tree.
Initialization fails unless Git confirms that the root and every fixed child
remain ignored and that the tree contains neither tracked nor actual unignored
files. This rejects both broad subtree exceptions and exact-file exceptions
before private content can enter a repository scan.

An external volume must be an absolute, canonical, non-symlinked, writable
local block-device mount outside the repository and on a different storage
device. On macOS it must report the `local` mount option and must not report
`noowners`; Finder's **Ignore ownership on this volume** setting therefore has
to remain off. Read-only, network, ownership-disabled, world-writable,
unmounted, repository-contained and repository-containing volume paths fail
closed.

In both layouts, the workspace root and each first-level directory must be a
real directory owned by the current user with mode `0700`; a link, substituted
path or permissive mode fails closed. Admitted files and local records use
`0600`. The external volume root itself does not need to be user-writable once
the protected workspace root exists.

The repository and generated-artifact secret scans verify the ignored internal
boundary without copying or inspecting private workspace contents. External
workspace content is outside the Git worktree entirely. These rules protect
raw media from scanner output while failing if the selected boundary is
weakened.

## 3. Exact declaration

Every input declaration embeds a valid P4-003 source-asset manifest. That
manifest supplies the exact source/version, declared purpose, approval
reference, media type, SHA-256 digest and byte count. Dataset containers use
the source role `ARCHIVE`; a standalone JSON annotation source uses
`ANNOTATIONS`; opaque `.pt` and `.onnx` inputs use the role and sole purpose
`BASE_MODEL`.

The declaration separately selects one supported media profile and, for an
archive, the exact permitted member extensions. Executable, nested-archive and
model-artifact extensions cannot be declared as dataset members. A declaration
may explicitly normalize executable permission metadata only on a
signature-validated image type; the extracted image is always written
owner-only and non-executable. Text, extensionless and every other member
retain fail-closed executable-bit rejection. Unsafe Pydantic copies are fully
revalidated at the admission boundary.

Two other source-specific normalizations are also explicit and default off. A
JPEG-signature image carrying a `.png` name may be stored under its same stem
with `.jpg` only when both extensions were declared and the destination does
not collide. Duplicate archive paths may be collapsed only when every repeated
entry has identical bytes and the same safe path/type identity. The effective
choices are retained in
`record.json`, so later verification cannot silently weaken or reinterpret the
admission.

The standalone JSON annotation profile is retained as opaque, non-executable
source content. Admission streams a UTF-8 and null-byte check and requires a
JSON-object envelope without loading the full document or treating its fields
as trusted. Its source-specific adapter remains responsible for bounded syntax,
schema and semantic validation before any annotation can enter a canonical
dataset.

## 4. Admission sequence

Admission performs these steps in order:

1. reverify the selected Git-or-mounted-volume boundary and its permissions;
2. require an owned, regular, non-link source directly under `incoming/`;
3. preserve a bounded free-space reserve, then stream-copy and hash it to a
   private staging directory;
4. compare file identity, size, timestamps and path identity before and after
   hashing to reject mutation or replacement races;
5. compare the observed byte count and SHA-256 digest with the source manifest;
6. verify the lowercase outer extension, the selected archive signature, and
   that opaque model bytes are not a native/script executable;
7. preflight archive paths, types, permissions, advertised and parsed member
   counts, expanded size, compression ratio and extraction capacity before
   extraction;
8. stream each accepted regular member into a newly created private file,
   checking its declared size, text encoding, executable signature and bounded
   type signature;
9. digest the sorted path/content/size inventory; and
10. atomically publish the result under `admitted/<source-sha256>/`.

ZIP extraction accepts only stored or deflated, unencrypted members. The
implementation writes member streams itself and never calls a general archive
`extract` operation. TAR, gzip-compressed TAR and nested containers such as
`.npz` are deliberately unsupported: adding a parser before an exact approved
source requires it would expand the untrusted-input surface without helping
this ticket.

Paths containing traversal, absolute/drive forms, backslashes, controls,
null-truncated identities, non-normalized Unicode, platform-reserved names or
file/directory collisions are rejected. Case-folded duplicate paths are
rejected so the same archive cannot extract differently on case-sensitive and
case-insensitive filesystems.

## 5. Bounded extraction and content types

Default absolute limits cover input bytes, archive members, individual member
bytes, total expanded bytes, compression ratio, path bytes and path depth.
Callers may use stricter immutable limits for a particular source. They cannot
disable the boundary. Admission also leaves a filesystem reserve of one percent
bounded between 512 MiB and 8 GiB, both before copying a source and before ZIP
extraction.

Declared text members must be valid UTF-8 and contain no null byte. Common
image, array, document and video extensions receive bounded signature checks.
All members are rejected when their suffix was not declared, is executable or
nested/model content, or begins with a known script/native/WebAssembly
executable signature. Executable permission metadata is rejected except for
the explicit signature-validated image normalization described above.

These checks establish safe file intake. They do not claim that annotations
are semantically correct or that media is useful; P4-005 and later tickets own
conversion, label and data-quality evaluation.

## 6. Deterministic admission and quarantine

An admitted directory retains:

- the exact input bytes as `source.blob`;
- extracted archive content under `payload/`, when applicable; and
- a small canonical `record.json` binding the exact source-asset manifest,
  byte identity, media profile, archive-member policy, effective admission
  limits, member/expanded-byte counts and inventory digest.

Re-admitting the same bytes and declaration converges on the same directory
and record. The same bytes cannot be relabeled with a conflicting source,
version, purpose, approval record, member policy or admission limits. Reuse
calls perform a bounded walk and re-hash both the retained source and extracted
inventory; mutation, extra files or directories, links, type-policy changes,
member/expanded/compression-limit violations or permission changes invalidate
the admission before reuse.

A failure after a complete stable source copy is retained idempotently under
`quarantine/<actual-sha256>/<media-profile>/<reason-code>/`. Including the
profile prevents identical rejected bytes with different declared formats from
colliding. The quarantine record contains no original filename, path, media,
annotation, credential or exception text. A failure that cannot safely obtain
a complete stable identity—such as a link, oversized input or local I/O
failure—is rejected without copying it into quarantine. The original incoming
file is never silently deleted.

Logs expose only a fixed event name, source digest and bounded reason code.
They never include the original filename, member names, input contents,
source-manifest fields or raw exception message.

## 7. Explicit non-goals and later gates

P4-004 does not:

- download an input or permit an implicit framework download;
- parse or execute scripts/notebooks from an archive;
- load or prove the safety of a serialized model;
- normalize annotations or create dataset splits;
- scan private media content into repository reports;
- prove the absence of every possible malicious format behavior;
- authorize Addverb, LOCO, SH17 or any model artifact; or
- train, evaluate, deploy or make a model-performance claim.

P4-005 owns canonical annotation conversion. P4-006 owns grouping, duplicate
and split isolation. P4-008 provides the training/smoke orchestration boundary.
P4-009 was separately authorized and admitted the exact inputs recorded in the
decision register. P4-010–P4-012 separately own source-wide objective facts,
dependency grouping and semantic fitness; admission and a one-sample parse do
not answer those questions.

## 8. Verification and review

The focused synthetic suite covers the fixed Git/permission boundary,
deterministic ZIP admission, opaque model storage, exact manifest and policy
revalidation, digest/size mismatch, source substitution, mutation during
hashing, path traversal, ancestor and leaf cross-platform path collisions,
null-truncated and reserved device names, link/special-file and executable
rejection, malformed metadata/UTF-8/deflate handling, forged archive counts,
extension/content mismatch, extraction and disk-capacity limits,
profile-separated idempotent quarantine, protected logging, and bounded
post-admission tamper detection including extra empty directories and a
weakened recorded compression bound.

The focused P4-004 suite passes 51 synthetic and adversarial tests; all 85
Phase 4 tests pass. The complete Python suite passes 1,163 tests, with 172
intentional environment-dependent skips. Ruff,
strict Linux and macOS Mypy over 231 source files, JavaScript/TypeScript lint
and type checking, OpenAPI drift, CI security, the workspace build and local
CDK synthesis all pass. The existing 56 web, browser and infrastructure tests
also pass.

The final candidate Gitleaks scan passes three scopes, 1,899 files and
21,014,113 bytes; its controlled two-detection self-test passes. The most
recent generated-output scan also passes four scopes, 935 files and 100,717,998
bytes. The scanner's existing focused suite passes all 25 tests.

A separate semantic, security and scope pass challenged stable file identity,
archive metadata allocation, extraction traversal, links and special files,
cross-platform name collisions, executable content, caller-widened limits,
disk exhaustion, quarantine reuse across media profiles, retained-input
tampering, unbounded reverification, log privacy and the ignored Git boundary.
The review corrected each issue before the final suite, including ancestor
case aliases, empty-directory tampering, unsafe workspace children and a
broken-workspace-symlink case in the secret scanner. A final adversarial pass
also closed Git-ignore exception escapes, forged ZIP member counts, raw
malformed-input exception leakage, missing recorded compression-ratio
validation and ambiguous ZIP path identities. No known implementation finding
remains.

At P4-004 closeout, no real modeling workspace, external input, model load,
network call, dependency change, cloud resource, camera action, training run or
evaluation had been introduced. P4-004 through P4-008 are now committed.

P4-009 later exercised this boundary against five exact input records on the
protected external APFS workspace: YOLO26s, LOCO images, LOCO annotations,
SH17 and Addverb Warehouse. Reverification after unplug/replug rehashed all
retained source bytes and extracted inventories successfully. The P4-009
focused intake, adapter and smoke suite passes 105 tests. Exact input
identities and the bounded Mac/MPS smoke result are recorded in the Phase 4
decision register; no raw input or generated report enters Git.

## External modeling volume runtime behavior

Normal operation reopens existing state and never recreates a missing external
workspace. An unplugged volume, a reused mount path without the workspace, a
changed device identity during a process, unsafe permissions or an internal
path fails closed. The original ignored `data/modeling/` behavior remains the
default, and no external dataset path or media enters Git.

The recorded device number is a mount-instance check, not a permanent physical
drive identity. A deliberate unplug and remount may therefore require the
caller to reopen the workspace. A fresh open explicitly validates the new
mount and protected tree; exact source manifests and content digests, rather
than the device number, remain the authority for admitted input identity.
