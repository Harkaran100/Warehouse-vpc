"""Load a LocationProfile from JSON under config/cameras/."""
from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from warehouse_vpc.zones.model import LocationProfile


def load_location_profile(path: str | Path) -> LocationProfile:
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return LocationProfile(**data)
    except FileNotFoundError:
        raise RuntimeError(f"Zone config not found: {p}") from None
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Zone config is not valid JSON: {p}: {e}") from e
    except ValidationError as e:
        raise RuntimeError(f"Zone config has invalid values: {p}: {e}") from e
    except Exception as e:
        raise RuntimeError(f"Unexpected error loading zone config {p}: {e}") from e
