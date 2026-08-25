"""P2-024 safe aggregate output-inventory verification.

The P2 security gate runs focused adversarial tests before this command. This
last step scans generated and collectable local output channels for any Phase
2 synthetic sensitive-data marker, regardless of the run or random suffix that
created it. It prints only aggregate counts and never prints marker values.
"""

from __future__ import annotations

import argparse
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path

# A directly executed repository script has its own directory first on
# ``sys.path``. Keep this verification runner usable before editable-install
# visibility repair has taken effect in a child process.
_SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from warehouse_vpc.phase2.security import PHASE2_CANARY_CLASSES, phase2_canary

OUTPUT_CHANNELS = (
    "build/reports",
    "web/out",
    "web/src/generated/human-api",
    "infra/cdk.out",
)


class Phase2SecurityVerificationError(ValueError):
    """The local P2 security-output inventory is incomplete or unsafe."""


@dataclass(frozen=True, slots=True)
class OutputInventoryReport:
    channel_count: int
    file_count: int


def scan_output_inventory(
    root: Path,
    *,
    run_id: str,
    suffix: str | None = None,
) -> OutputInventoryReport:
    """Require every collectable output channel and reject every P2 marker."""

    # Constructing the complete class set validates the caller-controlled run
    # coordinate, but scanning uses the stable prefix so it can catch markers
    # produced by any earlier focused traversal, process, run, or suffix.
    marker_suffix = suffix or secrets.token_hex(12)
    _ = tuple(
        phase2_canary(run_id, kind, suffix=marker_suffix)
        for kind in sorted(PHASE2_CANARY_CLASSES)
    )
    marker_prefix = b"WVPC_P2_CANARY_"
    file_count = 0
    for relative in OUTPUT_CHANNELS:
        directory = root / relative
        if directory.is_symlink() or not directory.is_dir():
            raise Phase2SecurityVerificationError(
                f"required Phase 2 output channel is unavailable: {relative}"
            )
        files = sorted(path for path in directory.rglob("*") if path.is_file())
        if not files:
            raise Phase2SecurityVerificationError(
                f"required Phase 2 output channel is empty: {relative}"
            )
        for path in files:
            if path.is_symlink():
                raise Phase2SecurityVerificationError(
                    f"Phase 2 output channel contains a symbolic link: {relative}"
                )
            content = path.read_bytes()
            if marker_prefix in content:
                raise Phase2SecurityVerificationError(
                    f"synthetic sensitive-data marker reached output channel: {relative}"
                )
            file_count += 1
    return OutputInventoryReport(channel_count=len(OUTPUT_CHANNELS), file_count=file_count)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--phase2-run-id", required=True)
    arguments = parser.parse_args()
    try:
        report = scan_output_inventory(
            arguments.root.resolve(), run_id=arguments.phase2_run_id
        )
    except (OSError, Phase2SecurityVerificationError, ValueError) as error:
        print(f"P2-024 security output inventory failed: {error}", file=sys.stderr)
        return 1
    print(
        "P2-024 security output inventory passed: "
        f"{report.channel_count} channels, {report.file_count} files"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
