"""Phase 1 site-agent boundaries.

The existing ``warehouse_vpc.agent`` package remains the Phase 0 recorded-video
implementation. The edge operational store is separate from the Phase 0 review
database; the supervisor invokes that implementation through an adapter.
"""

from warehouse_vpc.edge.recorded_adapter import (
    RecordedExecutionSummary,
    RecordedJobOutcome,
    RecordedJobStatus,
    RecordedVideoExecutionAdapter,
)
from warehouse_vpc.edge.store import (
    CURRENT_SCHEMA_VERSION,
    DEFAULT_BUSY_TIMEOUT_MS,
    EdgeMigrationError,
    EdgeOperationalStore,
    EdgeQueryResult,
    EdgeTransaction,
    InvalidEdgeSchemaError,
    NewerEdgeSchemaError,
    Phase0ImportRequiredError,
    Phase0ReviewSnapshot,
    Phase0ReviewStoreSource,
)
from warehouse_vpc.edge.supervisor import (
    AdapterResult,
    AdapterStatus,
    EdgeSupervisor,
    ExecutionAdapter,
    ServiceState,
    ShutdownCause,
    ShutdownRequest,
    SupervisorControl,
    SupervisorResult,
)

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "DEFAULT_BUSY_TIMEOUT_MS",
    "AdapterResult",
    "AdapterStatus",
    "EdgeMigrationError",
    "EdgeOperationalStore",
    "EdgeQueryResult",
    "EdgeSupervisor",
    "EdgeTransaction",
    "ExecutionAdapter",
    "InvalidEdgeSchemaError",
    "NewerEdgeSchemaError",
    "Phase0ImportRequiredError",
    "Phase0ReviewSnapshot",
    "Phase0ReviewStoreSource",
    "RecordedExecutionSummary",
    "RecordedJobOutcome",
    "RecordedJobStatus",
    "RecordedVideoExecutionAdapter",
    "ServiceState",
    "ShutdownCause",
    "ShutdownRequest",
    "SupervisorControl",
    "SupervisorResult",
]
