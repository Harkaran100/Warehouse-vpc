"""Strict immutable base model for shared edge/cloud contracts."""

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """Base class that rejects wire typos and mutation after validation."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
