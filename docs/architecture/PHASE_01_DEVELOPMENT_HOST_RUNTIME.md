# Phase 1 Development-Host Runtime

**Ticket:** P1-018 — Establish the portable development-host runtime  
**Status:** Implemented — focused verification pending Phase 1 final gates  
**References:** NFR-040–NFR-043, NFR-048; Phase 1 P1-11; [HD-008](PHASE_01_DECISION_REGISTER.md#hd-008--one-camera-development-host-before-production-hardware)

## Purpose

P1-018 packages the already implemented Phase 1 edge boundaries into one
manual, reproducible development-host runtime. It owns host admission,
installation layout, operator lifecycle commands, local runtime logs, and
explicit diagnostics. It does not change domain, VPD, evidence, or wire
contracts.

The supported Phase 1 host is the existing Apple Silicon macOS/MPS machine.
The packaged runtime starts an **unpaired idle `EdgeSupervisor`**. This proves
the protected persistent-service lifecycle without opening a camera, running
RTSP, sending a network request, accessing a credential, or claiming live
inference. The existing Phase 0 recorded-video command remains a separate,
unchanged verification path.

## Manual lifecycle

From a clean checkout, run:

```sh
make bootstrap
make edge-runtime-capabilities
make edge-runtime-install
make edge-runtime-start
make edge-runtime-status
make edge-runtime-diagnostics
make edge-runtime-stop
make edge-runtime-restart
make edge-runtime-stop
make edge-runtime-uninstall
```

The Make targets repair the current macOS checkout's hidden editable-install
`.pth` path before every Python command. This is the documented `chflags
nohidden` workaround; it is not a source edit or a runtime fallback. The
runtime defaults to `data/phase1-edge-runtime/` and the tracked
`config/detector.json`. An operator may set `EDGE_RUNTIME_ROOT` or
`EDGE_RUNTIME_DETECTOR_CONFIG` to private, validated paths when invoking a
target.

`install` is intentionally separate from `start`. It creates one unpaired
installation; `start`, `stop`, and `restart` require that installed runtime.
`uninstall` requires explicit confirmation, refuses an active runtime, and
removes only an unpaired installation. A future paired installation must first
follow P1-022 revocation/re-enrollment; local deletion can never stand in for
that remote trust-lifecycle action.

The `warehouse-vpc-edge` console entry point exposes the same commands for
manual automation. It requires `--root` and accepts `--detector-config`; the
Make targets are the supported checkout workflow because they include the
macOS visibility repair.

## Host and device admission

`capabilities` emits JSON facts: operating system and architecture, package,
Python, and PyTorch versions, MPS build/availability status, actual MPS tensor
execution status, configured detector device, support result, and stable
failure reasons. It may report an unsupported host so an operator can diagnose
it; it does not substitute another device.

`start` and its child runtime must both pass admission. The gate requires:

1. macOS on `arm64`;
2. a PyTorch build with an available MPS backend;
3. successful allocation and synchronization of an MPS tensor; and
4. valid detector configuration whose `device` is exactly `mps`.

Any failure returns an explicit error. CPU and CUDA are never selected as a
fallback on this path.

## Local safety and observability boundaries

The runtime root is private (`0700`), marker-owned, and has this exact
top-level layout:

| Path | Owner |
|---|---|
| `runtime.json` | P1-018 marker and schema identity |
| `state/` | P1-014 installation and P1-012 operational store |
| `run/edge-runtime.pid` | P1-018 verified process/token record |
| `logs/` | P1-017 JSON logs |
| `diagnostics/` | P1-017 explicit-request JSON-only ZIPs |

Symlinks, shared paths, parent traversal, malformed PID records, unexpected
top-level content, and unowned non-empty roots are refused. `status`, `start`,
and `uninstall` never create a missing root. The stop command signals only a
process whose PID command line contains both the runtime module and its
unpredictable per-start token, preventing accidental signalling after PID
reuse.

P1-014 supplies the exclusive installation lease; P1-016 decides whether local
recovery permits execution; P1-017 bounds local logs to 14 days/100 MiB and
builds only explicit, 5 MiB, sanitized diagnostic archives. This ticket adds no
log upload, network client, RTSP connection, cloud credential, production
daemon, OTA updater, rollback mechanism, or backup system.

## Deferred Linux/CUDA qualification checklist

Linux/CUDA is deliberately not implemented or claimed here. Before it becomes
a supported production path, Roadmap Phases 6–9 must at least:

1. select hardware from measured one-camera live decode, inference, encoding,
   latency, memory, thermal, and storage results;
2. pin and verify the Linux, NVIDIA driver, CUDA, PyTorch, and model-runtime
   compatibility set;
3. add a deployment adapter and explicit CUDA capability/tensor-execution gate
   without changing VPD, evidence, domain, or synchronization contracts;
4. move the approved detector configuration from `mps` to an explicitly
   reviewed CUDA configuration—never a silent fallback;
5. qualify real one-camera RTSP recovery, storage reserve, observability,
   secret storage, and fault behavior on that host; and
6. separately approve production service packaging, update/rollback, backup,
   capacity, and fleet operations.

Those checks remain future work rather than evidence that the current macOS/MPS
development runtime is portable to production.
