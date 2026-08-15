"""Phase 1 cloud-control-plane boundary."""

from warehouse_vpc.cloud.api import HumanSessionResponse, create_human_api, create_lambda_handler
from warehouse_vpc.cloud.auth import (
    AuthenticatedHumanSession,
    AuthenticationServiceUnavailable,
    CognitoAccessTokenVerifier,
    CognitoAuthConfig,
    CognitoHumanSessionAuthenticator,
    InternalUserDirectory,
    SessionAuthenticationError,
    create_cognito_status_client,
)
from warehouse_vpc.cloud.database import (
    CloudDatabaseConfig,
    CloudDatabaseConfigurationError,
    CloudDatabaseUnavailable,
    cloud_connection,
    create_cloud_engine,
)
from warehouse_vpc.cloud.migrations import CloudMigrationError, upgrade_database
from warehouse_vpc.cloud.repositories import (
    CameraStatus,
    CloudRepositoryStore,
    RepositoryConflictError,
    RepositoryError,
    RepositoryNotFoundError,
    RepositoryPersistenceError,
    RepositoryScopeError,
)

__all__ = [
    "AuthenticatedHumanSession",
    "AuthenticationServiceUnavailable",
    "CameraStatus",
    "CloudDatabaseConfig",
    "CloudDatabaseConfigurationError",
    "CloudDatabaseUnavailable",
    "CloudMigrationError",
    "CloudRepositoryStore",
    "CognitoAccessTokenVerifier",
    "CognitoAuthConfig",
    "CognitoHumanSessionAuthenticator",
    "HumanSessionResponse",
    "InternalUserDirectory",
    "RepositoryConflictError",
    "RepositoryError",
    "RepositoryNotFoundError",
    "RepositoryPersistenceError",
    "RepositoryScopeError",
    "SessionAuthenticationError",
    "cloud_connection",
    "create_cloud_engine",
    "create_cognito_status_client",
    "create_human_api",
    "create_lambda_handler",
    "upgrade_database",
]
