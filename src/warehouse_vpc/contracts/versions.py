"""Non-interchangeable integer version primitives for Phase 1 contracts."""

from typing import Annotated

from pydantic import Field, Strict

_MAX_VERSION = (2**31) - 1

type SchemaVersion = Annotated[int, Strict(), Field(ge=1, le=_MAX_VERSION)]
type ConfigurationVersion = Annotated[int, Strict(), Field(ge=1, le=_MAX_VERSION)]
type LifecycleVersion = Annotated[int, Strict(), Field(ge=1, le=_MAX_VERSION)]
type ArtifactVersion = Annotated[int, Strict(), Field(ge=1, le=_MAX_VERSION)]
