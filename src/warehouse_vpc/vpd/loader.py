"""Load VPD procedure configs and schedules from JSON under config/."""
from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from warehouse_vpc.vpd.model import ProcedureConfig
from warehouse_vpc.vpd.schedule import Schedule


def load_procedure_config(path: str | Path) -> ProcedureConfig:
    """Load and validate a ProcedureConfig from a JSON file."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"Procedure config not found: {path}")
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in procedure config {path}: {e}") from e
    try:
        return ProcedureConfig(**data)
    except (ValidationError, ValueError) as e:
        raise ValueError(f"Procedure config validation failed ({path}): {e}") from e


def load_schedule(path: str | Path) -> Schedule:
    """Load and validate a Schedule from a JSON file."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"Schedule config not found: {path}")
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in schedule {path}: {e}") from e
    try:
        return Schedule(**data)
    except (ValidationError, ValueError) as e:
        raise ValueError(f"Schedule validation failed ({path}): {e}") from e
