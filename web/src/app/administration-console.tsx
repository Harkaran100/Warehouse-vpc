"use client";

/* eslint-disable @next/next/no-img-element -- Exact version-specific evidence grants must not pass through an image proxy. */

import {
  FormEvent,
  MouseEvent,
  PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import {
  CognitoBrowserSession,
  type CognitoBrowserConfig,
  parseCognitoBrowserConfig,
} from "../lib/auth";
import {
  DefaultService,
  OpenAPI,
  type AdministrationOrganizationResponse,
  type AuditRecordResponse,
  type CameraSetupOperationResponse,
  type CameraSetupResponse,
  type CameraCoverageGapResponse,
  type CameraOperationResponse,
  type ConfigurationOperationsResponse,
  type CreatedPairingChallengeResponse,
  type FacilityResponse,
  type FacilitySetupResponse,
  type LiveEventReviewResponse,
  type LiveReviewCandidateResponse,
  type LiveReviewReportResponse,
  type LiveShadowConfigurationResponse,
  type LiveShadowConfirmationResponse,
  type LiveShadowPreviewResponse,
  type LiveShadowSemanticConfiguration,
  type LocationProfileResponse,
  type LocationProfileZone,
  type PlatformHealthResponse,
  type PixelPoint,
  type IncorrectCause,
  type PrimaryLabel,
} from "../generated/human-api";
import { admitBrowserPlaybackGrant } from "./browser-playback-grant";
import { composeRtspCredential } from "./rtsp-credential";
import { type ZoneGeometryIssue, zoneGeometryIssue } from "./zone-geometry";

type ConsoleState = {
  readonly facilities: FacilityResponse[];
  readonly organizations: AdministrationOrganizationResponse[];
  readonly selectedFacilityId: string;
  readonly selectedOrganizationId: string;
  readonly setup: FacilitySetupResponse | undefined;
  readonly configuration: readonly ConfigurationOperationsResponse[];
  readonly health: readonly PlatformHealthResponse[];
  readonly liveShadowConfigurations: Readonly<Record<string, readonly LiveShadowConfigurationResponse[]>>;
  readonly liveOperations: readonly LiveOperationView[];
  readonly liveReviews: readonly LiveReviewView[];
  readonly locationProfiles: Readonly<Record<string, readonly LocationProfileResponse[]>>;
  readonly audit: readonly AuditRecordResponse[];
  readonly warnings: readonly string[];
};

type SetupOperationView = {
  readonly agentInstallationId: string;
  readonly cameraId: string;
  readonly kind: "source_test" | "setup_snapshot";
  readonly operationId: string;
  readonly sourceTestOperationId?: string;
  readonly response?: CameraSetupOperationResponse;
  readonly error?: string;
};

type SnapshotPlaybackGrant = {
  readonly expiresAt: string;
  readonly operationId: string;
  readonly url: string;
};

type CredentialDraft = {
  readonly endpoint: string;
  readonly password: string;
  readonly showPassword: boolean;
  readonly username: string;
};

type ZoneDraft = {
  readonly isClosed: boolean;
  readonly name: string;
  readonly polygon: readonly PixelPoint[];
  readonly purpose: LocationProfileZone["purpose"];
  readonly zoneId: string;
};

type ProfileDraft = {
  readonly cameraId: string;
  readonly frameHeight: number;
  readonly frameWidth: number;
  readonly locationProfileId: string;
  readonly profileIdentityLocked: boolean;
  readonly setupSnapshotOperationId: string;
  readonly sourceTestOperationId: string;
  readonly zones: readonly ZoneDraft[];
};

type ProfilePointDrag = {
  readonly pointIndex: number;
  readonly pointerId: number;
  readonly zoneId: string;
};

type LiveShadowFlow = {
  readonly agentInstallationId: string;
  readonly confirmation?: LiveShadowConfirmationResponse;
  readonly error?: string;
  readonly publishOperationId?: string;
  readonly published?: LiveShadowConfigurationResponse;
  readonly profile: LocationProfileResponse;
  readonly preview?: LiveShadowPreviewResponse;
  readonly semantic: LiveShadowSemanticConfiguration;
};

type LiveOperationView = {
  readonly agentInstallationId: string;
  readonly cameraId: string;
  readonly gaps: readonly CameraCoverageGapResponse[];
  readonly gapsError?: string;
  readonly operation?: CameraOperationResponse;
  readonly operationError?: string;
  readonly operationMissing?: boolean;
};

type LiveShadowControlView = {
  readonly agentInstallationId: string;
  readonly cameraId: string;
  readonly desiredState: "PAUSED" | "SHADOW";
  readonly error?: string;
  readonly operationId: string;
  readonly response?: LiveShadowConfigurationResponse;
};

type LiveReviewView = {
  readonly cameraId: string;
  readonly procedureId: string;
  readonly candidates: readonly LiveReviewCandidateResponse[];
  readonly candidatesError?: string;
  readonly history: readonly LiveEventReviewResponse[];
  readonly historyError?: string;
  readonly report?: LiveReviewReportResponse;
  readonly reportError?: string;
};

type ReviewDraft = {
  readonly cameraId: string;
  readonly eventId: string;
  readonly incorrectCause?: IncorrectCause;
  readonly note: string;
  readonly operationId?: string;
  readonly primaryLabel: PrimaryLabel;
  readonly response?: LiveEventReviewResponse;
  readonly error?: string;
};

type ReviewPlaybackGrant = {
  readonly eventId: string;
  readonly expiresAt: string;
  readonly url: string;
};

const liveShadowProcedure = {
  evidence_policy: {
    content_hash: "2222222222222222222222222222222222222222222222222222222222222222",
    policy_id: "phase2-triggered-evidence",
    version: 1,
  },
  model_pipeline: {
    model_id: "yolo-base",
    model_version: "11.0.0",
    pipeline_id: "warehouse-shadow",
    pipeline_version: "1.0.0",
  },
  procedure: {
    content_hash: "1111111111111111111111111111111111111111111111111111111111111111",
    procedure_id: "w-saf-004-shadow",
    version: 1,
  },
  threshold_policy: {
    content_hash: "a36c1d991ec842211a45b74dd374acc05d60e66fff0459c7158193c03ed7f15e",
    policy_id: "person-presence-threshold",
    version: 1,
  },
} as const;

function safeMessage(error: unknown): string {
  if (typeof error === "object" && error !== null && "message" in error) {
    const message = (error as { message?: unknown }).message;
    if (typeof message === "string") {
      return message;
    }
  }
  return "The request could not be completed. Please try again.";
}

function requiresNewSignIn(error: unknown): boolean {
  if (
    typeof error === "object"
    && error !== null
    && "status" in error
    && (error as { status?: unknown }).status === 401
  ) return true;
  return safeMessage(error) === "Your session has expired. Please sign in again."
    || safeMessage(error) === "Sign-in is required.";
}

function rejectedSessionError(
  results: readonly PromiseSettledResult<unknown>[],
): unknown | undefined {
  const rejected = results.find((result): result is PromiseRejectedResult => (
    result.status === "rejected" && requiresNewSignIn(result.reason)
  ));
  return rejected?.reason;
}

function zoneGeometryMessage(issue: ZoneGeometryIssue): string {
  if (issue === "SELF_INTERSECTION") {
    return "That change would make zone lines cross. Trace the boundary in order around its outside edge.";
  }
  if (issue === "DUPLICATE_POINT") {
    return "Each zone point must be in a different location.";
  }
  return "The zone must enclose an area rather than form a flat line.";
}

function isNotFound(error: unknown): boolean {
  return typeof error === "object" && error !== null && "status" in error
    && (error as { status?: unknown }).status === 404;
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString();
}

function configureHumanApi(session: CognitoBrowserSession): void {
  OpenAPI.BASE = window.location.origin;
  OpenAPI.TOKEN = () => session.accessToken();
}

function newOperationId(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return `op_${Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("")}`;
}

function newBoundedId(prefix: string): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return `${prefix}-${Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("")}`;
}

function setupOperationLabel(view: SetupOperationView): string {
  const status = view.response?.status;
  if (view.error !== undefined && status === undefined) return "Request rejected or unavailable";
  if (status === undefined) return "Pending submission";
  if (status === "PENDING") return "Pending edge result";
  if (status === "EXPIRED") return "Expired";
  if (status === "CAMERA_BUSY") return "Blocked — camera busy";
  if (status === "CANCELLED") return "Rejected or cancelled";
  if (status === "FAILED") return "Failed";
  if (status === "SUCCEEDED" && view.kind === "setup_snapshot") return "Verified setup snapshot";
  if (status === "SUCCEEDED") return "Source test succeeded";
  return status;
}

function isPendingSetupOperation(view: SetupOperationView): boolean {
  return (view.response === undefined && view.error === undefined)
    || view.response?.status === "PENDING";
}

async function settled<T>(request: PromiseLike<T>): Promise<PromiseSettledResult<T>> {
  try {
    return { status: "fulfilled", value: await request };
  } catch (reason) {
    return { status: "rejected", reason };
  }
}

type VisiblePollingOptions = {
  readonly active: boolean;
  readonly fastIntervalMilliseconds?: number;
  readonly initialDelayMilliseconds?: number;
  readonly onError: (error: unknown) => void;
  readonly poll: () => Promise<void>;
  readonly pollingKey: string;
  readonly steadyIntervalMilliseconds?: number;
};

function useVisiblePolling({
  active,
  fastIntervalMilliseconds = 2_000,
  initialDelayMilliseconds = 1_500,
  onError,
  poll,
  pollingKey,
  steadyIntervalMilliseconds = 5_000,
}: VisiblePollingOptions): void {
  const pollRef = useRef(poll);
  const onErrorRef = useRef(onError);
  useEffect(() => { pollRef.current = poll; }, [poll]);
  useEffect(() => { onErrorRef.current = onError; }, [onError]);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    let completedPolls = 0;
    let consecutiveFailures = 0;
    let timer: number | undefined;

    const schedule = (delayMilliseconds: number): void => {
      if (cancelled || document.visibilityState !== "visible") return;
      timer = window.setTimeout(() => { void run(); }, delayMilliseconds);
    };
    const run = async (): Promise<void> => {
      if (cancelled || document.visibilityState !== "visible") return;
      try {
        await pollRef.current();
        consecutiveFailures = 0;
        completedPolls += 1;
      } catch (error) {
        consecutiveFailures += 1;
        onErrorRef.current(error);
      }
      const normalDelay = completedPolls < 3
        ? fastIntervalMilliseconds
        : steadyIntervalMilliseconds;
      const retryDelay = Math.min(
        15_000,
        normalDelay * (2 ** Math.min(consecutiveFailures, 3)),
      );
      schedule(consecutiveFailures === 0 ? normalDelay : retryDelay);
    };
    const onVisibilityChange = (): void => {
      if (timer !== undefined) window.clearTimeout(timer);
      timer = undefined;
      if (document.visibilityState === "visible") schedule(0);
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    schedule(initialDelayMilliseconds);
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [
    active,
    fastIntervalMilliseconds,
    initialDelayMilliseconds,
    pollingKey,
    steadyIntervalMilliseconds,
  ]);
}

function pairingProjectionNeedsRefresh(
  setup: FacilitySetupResponse | undefined,
  nowMilliseconds: number,
): boolean {
  if (setup === undefined) return false;
  return setup.pairing_challenges.some((challenge) => {
    if (challenge.status !== "ACTIVE" && challenge.status !== "PENDING" && challenge.status !== "CONFIRMED") {
      return false;
    }
    if (challenge.status === "CONFIRMED" && challenge.agent_installation_id !== null) {
      const installation = setup.installations.find(
        (item) => item.agent_installation_id === challenge.agent_installation_id,
      );
      if (
        installation !== undefined
        && ["PAIRED", "REVOKED", "ROTATION_REQUIRED", "EXPIRED"].includes(installation.pairing_state)
      ) return false;
    }
    const expiresAt = Date.parse(challenge.confirmation_expires_at ?? challenge.expires_at);
    return !Number.isFinite(expiresAt) || expiresAt + 60_000 > nowMilliseconds;
  });
}

function pairingChallengeHasExpired(
  challenge: FacilitySetupResponse["pairing_challenges"][number],
  nowMilliseconds: number,
): boolean {
  if (challenge.status !== "PENDING" || challenge.confirmation_expires_at === null) return false;
  const confirmationExpiresAt = Date.parse(challenge.confirmation_expires_at);
  return Number.isFinite(confirmationExpiresAt) && confirmationExpiresAt <= nowMilliseconds;
}

function configurationProjectionNeedsRefresh(
  setup: FacilitySetupResponse | undefined,
  configurations: readonly ConfigurationOperationsResponse[],
): boolean {
  if (setup === undefined) return false;
  const pairedInstallationIds = setup.installations
    .filter((installation) => installation.pairing_state === "PAIRED")
    .map((installation) => installation.agent_installation_id);
  return pairedInstallationIds.some((installationId) => {
    const configuration = configurations.find(
      (item) => item.agent_installation_id === installationId,
    );
    if (configuration === undefined) return true;
    return configuration.selected_bundle_id !== null
      && configuration.application_status !== "APPLIED"
      && configuration.application_status !== "REJECTED";
  });
}

function liveConfigurationIsAcknowledged(
  configuration: LiveShadowConfigurationResponse,
  operation: LiveOperationView | undefined,
): boolean {
  const observation = operation?.operation?.observation;
  if (
    operation?.operation?.freshness !== "CURRENT"
    || observation?.configuration_bundle_id !== configuration.bundle.configuration_bundle_id
    || observation.requested_state !== configuration.bundle.desired_state
    || observation.acknowledged_state !== configuration.bundle.desired_state
  ) return false;
  return configuration.bundle.desired_state === "SHADOW"
    ? observation.observed_state === "MONITORING"
    : observation.observed_state === "PAUSED";
}

function liveControlNeedsRefresh(
  control: LiveShadowControlView,
  configurations: Readonly<Record<string, readonly LiveShadowConfigurationResponse[]>>,
  operations: readonly LiveOperationView[],
): boolean {
  if (control.response === undefined) return false;
  const configuration = (configurations[control.agentInstallationId] ?? []).find((item) => (
    item.bundle.configuration_bundle_id === control.response?.bundle.configuration_bundle_id
  ));
  const operation = operations.find((item) => (
    item.agentInstallationId === control.agentInstallationId && item.cameraId === control.cameraId
  ));
  return configuration === undefined || !liveConfigurationIsAcknowledged(configuration, operation);
}

function recoveredSetupOperation(response: CameraSetupOperationResponse): SetupOperationView {
  const request = response.request;
  if ("successful_source_test_operation_id" in request) {
    return {
      agentInstallationId: request.scope.agent_installation_id,
      cameraId: request.scope.camera_id,
      kind: "setup_snapshot",
      operationId: request.operation_id,
      response,
      sourceTestOperationId: request.successful_source_test_operation_id,
    };
  }
  return {
    agentInstallationId: request.scope.agent_installation_id,
    cameraId: request.scope.camera_id,
    kind: "source_test",
    operationId: request.operation_id,
    response,
  };
}

function sourceTestFacts(view: SetupOperationView) {
  const result = view.response?.result;
  return result !== null && result !== undefined && "facts" in result ? result.facts : undefined;
}

function sourceTestIsFresh(view: SetupOperationView, nowMilliseconds: number): boolean {
  const result = view.response?.result;
  if (
    view.kind !== "source_test"
    || view.response?.status !== "SUCCEEDED"
    || result === null
    || result === undefined
    || !("facts" in result)
  ) return false;
  const freshUntil = Date.parse(result.fresh_until);
  return Number.isFinite(freshUntil) && freshUntil > nowMilliseconds;
}

async function readLiveOperation(
  organizationId: string,
  facilityId: string,
  agentInstallationId: string,
  cameraId: string,
): Promise<LiveOperationView> {
  const [operation, gaps] = await Promise.allSettled([
    DefaultService.getCameraOperation({ organizationId, facilityId, agentInstallationId, cameraId }),
    DefaultService.listCameraCoverageGaps({ organizationId, facilityId, agentInstallationId, cameraId }),
  ]);
  const sessionError = rejectedSessionError([operation, gaps]);
  if (sessionError !== undefined) throw sessionError;
  return {
    agentInstallationId,
    cameraId,
    gaps: gaps.status === "fulfilled" ? gaps.value : [],
    gapsError: gaps.status === "rejected" ? safeMessage(gaps.reason) : undefined,
    operation: operation.status === "fulfilled" ? operation.value : undefined,
    operationError: operation.status === "rejected" ? safeMessage(operation.reason) : undefined,
    operationMissing: operation.status === "rejected" && isNotFound(operation.reason),
  };
}

function operationSummary(operation: CameraOperationResponse | undefined, operationMissing: boolean): string {
  if (operation === undefined && operationMissing) return "No edge observation has been received. Coverage is unknown, not normal coverage.";
  if (operation === undefined) return "The current operation state is unavailable. Coverage is unknown, not normal coverage.";
  if (operation.open_gap !== null) return "An explicit coverage gap is open. This interval is not normal coverage.";
  if (operation.freshness !== "CURRENT") return `The edge observation is ${operation.freshness}; it is not a current monitoring claim.`;
  if (
    operation.observation.requested_state === "SHADOW"
    && operation.observation.acknowledged_state === "SHADOW"
    && operation.observation.observed_state === "MONITORING"
  ) return "Monitoring is acknowledged by the edge.";
  return "The requested state is not yet an acknowledged monitoring state.";
}

function observedStateExplanation(observedState: CameraOperationResponse["observation"]["observed_state"]): string | undefined {
  const explanations: Partial<Record<CameraOperationResponse["observation"]["observed_state"], string>> = {
    AGENT_OFFLINE: "The agent is offline; camera coverage is unavailable.",
    BLOCKED_CONFIGURATION: "The selected configuration is blocked; the agent will not monitor.",
    SOURCE_AUTHENTICATION_FAILED: "Camera-source authentication or credential access failed.",
    SOURCE_DECODE_FAILED: "The camera source could not be decoded.",
    SOURCE_UNAVAILABLE: "The camera source is unavailable.",
    INFERENCE_UNAVAILABLE: "The detection engine stopped, so monitoring is unavailable. It will remain stopped until a new SHADOW start is requested.",
    EVIDENCE_UNAVAILABLE: "The agent could not safely create review evidence, so monitoring is unavailable. It will remain stopped until a new SHADOW start is requested.",
    RUNTIME_UNAVAILABLE: "The camera-monitoring process stopped unexpectedly. Monitoring will remain stopped until a new SHADOW start is requested.",
  };
  return explanations[observedState];
}

async function readLiveReview(
  organizationId: string,
  facilityId: string,
  cameraId: string,
  procedureId: string,
): Promise<LiveReviewView> {
  const [candidates, history, report] = await Promise.allSettled([
    DefaultService.listLiveReviewCandidates({ organizationId, facilityId, cameraId, procedureId }),
    DefaultService.listLiveEventReviews({ organizationId, facilityId, cameraId, procedureId }),
    DefaultService.getLiveReviewReport({ organizationId, facilityId, cameraId, procedureId }),
  ]);
  const sessionError = rejectedSessionError([candidates, history, report]);
  if (sessionError !== undefined) throw sessionError;
  return {
    cameraId,
    procedureId,
    candidates: candidates.status === "fulfilled" ? candidates.value : [],
    candidatesError: candidates.status === "rejected" ? safeMessage(candidates.reason) : undefined,
    history: history.status === "fulfilled" ? history.value : [],
    historyError: history.status === "rejected" ? safeMessage(history.reason) : undefined,
    report: report.status === "fulfilled" ? report.value : undefined,
    reportError: report.status === "rejected" ? safeMessage(report.reason) : undefined,
  };
}

export default function AdministrationConsole() {
  const [config, setConfig] = useState<CognitoBrowserConfig | null>();
  useEffect(() => {
    let active = true;
    void fetch("/runtime-config.json", { cache: "no-store" })
      .then(async (response) => (response.ok ? response.json() : undefined))
      .then((value: unknown) => {
        if (active) {
          setConfig(parseCognitoBrowserConfig(value) ?? null);
        }
      })
      .catch(() => {
        if (active) {
          setConfig(null);
        }
      });
    return () => { active = false; };
  }, []);
  const session = useMemo(
    () => (config === undefined || config === null ? undefined : new CognitoBrowserSession(config)),
    [config],
  );
  const [state, setState] = useState<ConsoleState>();
  const [status, setStatus] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [passwordUpdateRequired, setPasswordUpdateRequired] = useState(false);
  const [newPassword, setNewPassword] = useState("");
  const [newPasswordConfirmation, setNewPasswordConfirmation] = useState("");
  const [showNewPasswords, setShowNewPasswords] = useState(false);
  const [oneTimeChallenge, setOneTimeChallenge] = useState<CreatedPairingChallengeResponse>();
  const [credentialDrafts, setCredentialDrafts] = useState<Readonly<Record<string, CredentialDraft>>>({});
  const [setupOperations, setSetupOperations] = useState<readonly SetupOperationView[]>([]);
  const [snapshotPlaybackGrants, setSnapshotPlaybackGrants] = useState<
    readonly SnapshotPlaybackGrant[]
  >([]);
  const [loadedSnapshotOperationIds, setLoadedSnapshotOperationIds] = useState<readonly string[]>([]);
  const [profileDraft, setProfileDraft] = useState<ProfileDraft>();
  const [activeDraftZoneId, setActiveDraftZoneId] = useState<string>();
  const [profileDrawingMessage, setProfileDrawingMessage] = useState<string>();
  const [profilePointerPoint, setProfilePointerPoint] = useState<PixelPoint>();
  const profilePointDrag = useRef<ProfilePointDrag | undefined>(undefined);
  const [liveShadowFlows, setLiveShadowFlows] = useState<readonly LiveShadowFlow[]>([]);
  const [liveShadowControls, setLiveShadowControls] = useState<readonly LiveShadowControlView[]>([]);
  const [reviewDrafts, setReviewDrafts] = useState<readonly ReviewDraft[]>([]);
  const [reviewPlaybackGrants, setReviewPlaybackGrants] = useState<readonly ReviewPlaybackGrant[]>([]);
  const [setupNowMilliseconds, setSetupNowMilliseconds] = useState(Date.now);
  useEffect(() => {
    const interval = window.setInterval(() => setSetupNowMilliseconds(Date.now()), 5_000);
    return () => window.clearInterval(interval);
  }, []);

  const clearTransientState = useCallback((): void => {
    setPasswordUpdateRequired(false);
    setNewPassword("");
    setNewPasswordConfirmation("");
    setShowNewPasswords(false);
    setOneTimeChallenge(undefined);
    setCredentialDrafts({});
    setSetupOperations([]);
    setSnapshotPlaybackGrants([]);
    setLoadedSnapshotOperationIds([]);
    setProfileDraft(undefined);
    setActiveDraftZoneId(undefined);
    setProfileDrawingMessage(undefined);
    setProfilePointerPoint(undefined);
    profilePointDrag.current = undefined;
    setLiveShadowFlows([]);
    setLiveShadowControls([]);
    setReviewDrafts([]);
    setReviewPlaybackGrants([]);
    setState(undefined);
    setBusy(false);
  }, []);

  const returnToSignIn = useCallback((error: unknown): boolean => {
    if (!requiresNewSignIn(error)) return false;
    session?.signOut();
    OpenAPI.TOKEN = undefined;
    clearTransientState();
    setStatus("Your session has expired. Sign in again to continue.");
    return true;
  }, [clearTransientState, session]);

  const handleRequestError = useCallback((
    error: unknown,
    onFailure: (message: string) => void = setStatus,
  ): void => {
    if (!returnToSignIn(error)) onFailure(safeMessage(error));
  }, [returnToSignIn]);

  function signOut(): void {
    session?.signOut();
    OpenAPI.TOKEN = undefined;
    clearTransientState();
    setStatus(undefined);
  }

  async function loadConsole(
    selectedOrganizationId?: string,
    selectedFacilityId?: string,
  ): Promise<void> {
    if (session === undefined) {
      return;
    }
    configureHumanApi(session);
    const context = await DefaultService.getAdministrationContext();
    const organizations = context.organizations;
    const selectedOrganization = organizations.some(
      (organization) => organization.organization_id === selectedOrganizationId,
    ) ? selectedOrganizationId : organizations[0]?.organization_id;
    const facilities = selectedOrganization === undefined
      ? []
      : await DefaultService.listAuthorizedFacilities({ organizationId: selectedOrganization });
    const selectedFacility = facilities.some(
      (facility) => facility.facility_id === selectedFacilityId,
    ) ? selectedFacilityId : facilities[0]?.facility_id;
    const setup = selectedOrganization === undefined || selectedFacility === undefined
      ? undefined
      : await DefaultService.getFacilitySetup({ organizationId: selectedOrganization, facilityId: selectedFacility });
    const installations = setup?.installations ?? [];
    const operationalInstallations = installations.filter(
      (installation) => installation.pairing_state === "PAIRED",
    );
    const cameras = setup?.cameras ?? [];
    const warnings: string[] = [];
    let health: readonly PlatformHealthResponse[] = [];
    let audit: readonly AuditRecordResponse[] = [];
    let configuration: readonly ConfigurationOperationsResponse[] = [];
    let locationProfileEntries: readonly (readonly [string, readonly LocationProfileResponse[]])[] = [];
    let liveShadowEntries: readonly (readonly [string, readonly LiveShadowConfigurationResponse[]])[] = [];
    let recoveredOperations: readonly SetupOperationView[] = [];
    if (selectedOrganization !== undefined && selectedFacility !== undefined) {
      const [healthResult, auditResult, configurationResults, profileResults, shadowResults, operationResults] = await Promise.all([
        settled(DefaultService.listFacilityPlatformHealth({
          organizationId: selectedOrganization,
          facilityId: selectedFacility,
        })),
        settled(DefaultService.listFacilityAudit({
          organizationId: selectedOrganization,
          facilityId: selectedFacility,
          limit: 50,
        })),
        Promise.all(operationalInstallations.map((installation) => settled(
          DefaultService.getAgentConfigurationOperations({
            organizationId: selectedOrganization,
            facilityId: selectedFacility,
            agentInstallationId: installation.agent_installation_id,
          }),
        ))),
        Promise.all(cameras.map(async (camera) => [camera.camera_id, await settled(
          DefaultService.listCameraLocationProfiles({
            organizationId: selectedOrganization,
            facilityId: selectedFacility,
            cameraId: camera.camera_id,
          }),
        )] as const)),
        Promise.all(operationalInstallations.map(async (installation) => [
          installation.agent_installation_id,
          await settled(DefaultService.listLiveShadowConfigurations({
            organizationId: selectedOrganization,
            facilityId: selectedFacility,
            agentInstallationId: installation.agent_installation_id,
          })),
        ] as const)),
        Promise.all(operationalInstallations.flatMap((installation) => cameras.map((camera) => settled(
          DefaultService.listCameraSetupOperations({
            organizationId: selectedOrganization,
            facilityId: selectedFacility,
            agentInstallationId: installation.agent_installation_id,
            cameraId: camera.camera_id,
          }),
        )))),
      ]);
      const sessionError = rejectedSessionError([
        healthResult,
        auditResult,
        ...configurationResults,
        ...profileResults.map(([, result]) => result),
        ...shadowResults.map(([, result]) => result),
        ...operationResults,
      ]);
      if (sessionError !== undefined) throw sessionError;
      if (healthResult.status === "fulfilled") health = healthResult.value;
      else warnings.push("Platform health is temporarily unavailable.");
      if (auditResult.status === "fulfilled") audit = auditResult.value;
      else warnings.push("Recent audit history is temporarily unavailable.");
      configuration = configurationResults.flatMap((result) => result.status === "fulfilled" ? [result.value] : []);
      if (configurationResults.some((result) => result.status === "rejected")) {
        warnings.push("Some agent configuration history is temporarily unavailable.");
      }
      locationProfileEntries = profileResults.flatMap(([cameraId, result]) => (
        result.status === "fulfilled" ? [[cameraId, result.value] as const] : []
      ));
      if (profileResults.some(([, result]) => result.status === "rejected")) {
        warnings.push("Some location profiles are temporarily unavailable.");
      }
      liveShadowEntries = shadowResults.flatMap(([installationId, result]) => (
        result.status === "fulfilled" ? [[installationId, result.value] as const] : []
      ));
      if (shadowResults.some(([, result]) => result.status === "rejected")) {
        warnings.push("Some live shadow configuration history is temporarily unavailable.");
      }
      recoveredOperations = operationResults.flatMap((result) => (
        result.status === "fulfilled" ? result.value.map(recoveredSetupOperation) : []
      )).sort((left, right) => {
        const leftRequestedAt = left.response?.request.requested_at ?? "";
        const rightRequestedAt = right.response?.request.requested_at ?? "";
        return rightRequestedAt.localeCompare(leftRequestedAt);
      });
      if (operationResults.some((result) => result.status === "rejected")) {
        warnings.push("Some camera setup-operation history is temporarily unavailable.");
      }
    }
    const liveOperations = await Promise.all(
      liveShadowEntries.flatMap(([agentInstallationId, configurations]) => {
        const selected = configurations[0];
        return selected === undefined ? [] : [readLiveOperation(
          selectedOrganization ?? "",
          selectedFacility ?? "",
          agentInstallationId,
          selected.bundle.semantic_configuration.scope.camera_id,
        )];
      }),
    );
    const reviewTargets = new Map<string, { cameraId: string; procedureId: string }>();
    for (const [, configurations] of liveShadowEntries) {
      for (const configuration of configurations) {
        const semantic = configuration.bundle.semantic_configuration;
        const cameraId = semantic.scope.camera_id;
        const procedureId = semantic.procedure.procedure_id;
        reviewTargets.set(`${cameraId}-${procedureId}`, { cameraId, procedureId });
      }
    }
    const liveReviews = await Promise.all(
      [...reviewTargets.values()].map((target) => readLiveReview(
        selectedOrganization ?? "",
        selectedFacility ?? "",
        target.cameraId,
        target.procedureId,
      )),
    );
    setState({
      facilities,
      organizations,
      selectedOrganizationId: selectedOrganization ?? "",
      selectedFacilityId: selectedFacility ?? "",
      setup,
      configuration,
      health,
      locationProfiles: Object.fromEntries(locationProfileEntries),
      liveShadowConfigurations: Object.fromEntries(liveShadowEntries),
      liveOperations,
      liveReviews,
      audit,
      warnings,
    });
    setSetupOperations(recoveredOperations);
  }

  async function refreshSetup(): Promise<void> {
    if (state === undefined) {
      return;
    }
    await loadConsole(state.selectedOrganizationId, state.selectedFacilityId);
  }

  async function refreshSetupSafely(): Promise<void> {
    setBusy(true);
    setStatus(undefined);
    try {
      await refreshSetup();
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function refreshAfterAccepted(
    refresh: () => Promise<void>,
    acceptedMessage: string,
  ): Promise<void> {
    try {
      await refresh();
    } catch (error) {
      if (!returnToSignIn(error)) {
        setStatus(`${acceptedMessage} The latest page data could not be refreshed: ${safeMessage(error)}`);
      }
    }
  }

  const replaceSetupOperation = useCallback((next: SetupOperationView): void => {
    setSetupOperations((current) => [
      ...current.filter((item) => item.operationId !== next.operationId),
      next,
    ]);
  }, []);

  async function requestSetupOperation(view: SetupOperationView): Promise<void> {
    if (state === undefined) return;
    if (view.kind === "setup_snapshot" && view.sourceTestOperationId === undefined) {
      const error = "A successful source test is required before requesting a setup snapshot.";
      replaceSetupOperation({ ...view, error });
      setStatus(error);
      return;
    }
    replaceSetupOperation(view);
    setSnapshotPlaybackGrants((current) => current.filter((item) => item.operationId !== view.operationId));
    setStatus(undefined);
    try {
      let response: CameraSetupOperationResponse;
      if (view.kind === "source_test") {
        response = await DefaultService.requestCameraSourceTest({
          organizationId: state.selectedOrganizationId,
          facilityId: state.selectedFacilityId,
          agentInstallationId: view.agentInstallationId,
          cameraId: view.cameraId,
          requestBody: { operation_id: view.operationId },
        });
      } else {
        const sourceTestOperationId = view.sourceTestOperationId;
        if (sourceTestOperationId === undefined) return;
        response = await DefaultService.requestCameraSetupSnapshot({
          organizationId: state.selectedOrganizationId,
          facilityId: state.selectedFacilityId,
          agentInstallationId: view.agentInstallationId,
          cameraId: view.cameraId,
          requestBody: {
            operation_id: view.operationId,
            successful_source_test_operation_id: sourceTestOperationId,
          },
        });
      }
      replaceSetupOperation({ ...view, response });
    } catch (error) {
      handleRequestError(error, (message) => {
        replaceSetupOperation({ ...view, error: message });
        setStatus(message);
      });
    }
  }

  const refreshSetupOperation = useCallback(async (
    view: SetupOperationView,
    propagateError = false,
  ): Promise<void> => {
    if (state === undefined) return;
    try {
      const response = await DefaultService.getCameraSetupOperation({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId: view.agentInstallationId,
        cameraId: view.cameraId,
        operationId: view.operationId,
      });
      replaceSetupOperation({ ...view, response, error: undefined });
    } catch (error) {
      handleRequestError(error, (message) => replaceSetupOperation({ ...view, error: message }));
      if (propagateError) throw error;
    }
  }, [handleRequestError, replaceSetupOperation, state]);

  const refreshFacilitySetupProjection = useCallback(async (): Promise<void> => {
    if (state === undefined) return;
    const organizationId = state.selectedOrganizationId;
    const facilityId = state.selectedFacilityId;
    const setup = await DefaultService.getFacilitySetup({ organizationId, facilityId });
    setState((current) => (
      current?.selectedOrganizationId === organizationId
      && current.selectedFacilityId === facilityId
        ? { ...current, setup }
        : current
    ));
  }, [state]);

  const refreshConfigurationProjection = useCallback(async (): Promise<void> => {
    if (state?.setup === undefined) return;
    const organizationId = state.selectedOrganizationId;
    const facilityId = state.selectedFacilityId;
    const pairedInstallations = state.setup.installations.filter(
      (installation) => installation.pairing_state === "PAIRED",
    );
    const requestedInstallationIds = pairedInstallations
      .map((installation) => installation.agent_installation_id)
      .sort();
    const configuration = await Promise.all(pairedInstallations.map((installation) => (
      DefaultService.getAgentConfigurationOperations({
        organizationId,
        facilityId,
        agentInstallationId: installation.agent_installation_id,
      })
    )));
    setState((current) => {
      if (
        current?.selectedOrganizationId !== organizationId
        || current.selectedFacilityId !== facilityId
      ) return current;
      const currentInstallationIds = (current.setup?.installations ?? [])
        .filter((installation) => installation.pairing_state === "PAIRED")
        .map((installation) => installation.agent_installation_id)
        .sort();
      return currentInstallationIds.join("/") === requestedInstallationIds.join("/")
        ? { ...current, configuration }
        : current;
    });
  }, [state]);

  const refreshLiveProjection = useCallback(async (): Promise<void> => {
    if (state?.setup === undefined) return;
    const organizationId = state.selectedOrganizationId;
    const facilityId = state.selectedFacilityId;
    const pairedInstallations = state.setup.installations.filter(
      (installation) => installation.pairing_state === "PAIRED",
    );
    const requestedInstallationIds = pairedInstallations
      .map((installation) => installation.agent_installation_id)
      .sort();
    const [liveShadowEntries, health] = await Promise.all([
      Promise.all(pairedInstallations.map(async (installation) => [
        installation.agent_installation_id,
        await DefaultService.listLiveShadowConfigurations({
          organizationId,
          facilityId,
          agentInstallationId: installation.agent_installation_id,
          limit: 1,
        }),
      ] as const)),
      DefaultService.listFacilityPlatformHealth({ organizationId, facilityId }),
    ]);
    const liveOperations = await Promise.all(liveShadowEntries.flatMap(([
      agentInstallationId,
      configurations,
    ]) => {
      const selected = configurations[0];
      return selected === undefined ? [] : [readLiveOperation(
        organizationId,
        facilityId,
        agentInstallationId,
        selected.bundle.semantic_configuration.scope.camera_id,
      )];
    }));
    const reviewTargets = new Map<string, { cameraId: string; procedureId: string }>();
    for (const [, configurations] of liveShadowEntries) {
      for (const configuration of configurations) {
        const semantic = configuration.bundle.semantic_configuration;
        const cameraId = semantic.scope.camera_id;
        const procedureId = semantic.procedure.procedure_id;
        reviewTargets.set(`${cameraId}-${procedureId}`, { cameraId, procedureId });
      }
    }
    const liveReviews = await Promise.all([...reviewTargets.values()].map((target) => (
      readLiveReview(organizationId, facilityId, target.cameraId, target.procedureId)
    )));
    setState((current) => {
      if (
        current?.selectedOrganizationId !== organizationId
        || current.selectedFacilityId !== facilityId
      ) return current;
      const currentInstallationIds = (current.setup?.installations ?? [])
        .filter((installation) => installation.pairing_state === "PAIRED")
        .map((installation) => installation.agent_installation_id)
        .sort();
      return currentInstallationIds.join("/") === requestedInstallationIds.join("/")
        ? {
          ...current,
          health,
          liveOperations,
          liveReviews: [
            ...liveReviews,
            ...current.liveReviews.filter((existing) => !liveReviews.some((latest) => (
              latest.cameraId === existing.cameraId && latest.procedureId === existing.procedureId
            ))),
          ],
          liveShadowConfigurations: Object.fromEntries(liveShadowEntries.map(([
            installationId,
            latest,
          ]) => {
            const previous = current.liveShadowConfigurations[installationId] ?? [];
            return [installationId, [
              ...latest,
              ...previous.filter((existing) => !latest.some((item) => (
                item.bundle.configuration_bundle_id === existing.bundle.configuration_bundle_id
              ))),
            ]] as const;
          })),
        }
        : current;
    });
  }, [state]);

  const handleBackgroundPollingError = useCallback((error: unknown): void => {
    void returnToSignIn(error);
  }, [returnToSignIn]);

  async function onRequestSourceTest(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const agentInstallationId = form.get("agent_installation_id");
    const cameraId = form.get("camera_id");
    if (typeof agentInstallationId !== "string" || typeof cameraId !== "string") return;
    setBusy(true);
    try {
      await requestSetupOperation({
        kind: "source_test",
        operationId: newOperationId(),
        agentInstallationId,
        cameraId,
      });
    } finally {
      setBusy(false);
    }
  }

  async function onRequestSetupSnapshot(source: SetupOperationView): Promise<void> {
    if (!sourceTestIsFresh(source, Date.now())) {
      setStatus("That source-test window expired. Request a new bounded source test before requesting a snapshot.");
      return;
    }
    setBusy(true);
    try {
      await requestSetupOperation({
        kind: "setup_snapshot",
        operationId: newOperationId(),
        agentInstallationId: source.agentInstallationId,
        cameraId: source.cameraId,
        sourceTestOperationId: source.operationId,
      });
    } finally {
      setBusy(false);
    }
  }

  async function onCancelSetupOperation(view: SetupOperationView): Promise<void> {
    if (state === undefined) return;
    setBusy(true);
    setStatus(undefined);
    try {
      const response = await DefaultService.cancelCameraSetupOperation({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId: view.agentInstallationId,
        cameraId: view.cameraId,
        operationId: view.operationId,
      });
      replaceSetupOperation({ ...view, response, error: undefined });
    } catch (error) {
      handleRequestError(error, (message) => {
        replaceSetupOperation({ ...view, error: message });
        setStatus(message);
      });
    } finally {
      setBusy(false);
    }
  }

  async function onRequestSnapshotPlaybackGrant(view: SetupOperationView): Promise<void> {
    if (
      state === undefined
      || view.kind !== "setup_snapshot"
      || view.response?.status !== "SUCCEEDED"
    ) return;
    setBusy(true);
    setStatus(undefined);
    setLoadedSnapshotOperationIds((current) => current.filter((item) => item !== view.operationId));
    try {
      const grant = await DefaultService.createCameraSetupSnapshotPlaybackGrant({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId: view.agentInstallationId,
        cameraId: view.cameraId,
        operationId: view.operationId,
      });
      const admitted = admitBrowserPlaybackGrant(grant);
      if (!admitted.accepted) {
        setStatus(admitted.reason === "HEADERS_REQUIRED"
          ? "The verified setup snapshot grant requires headers this browser cannot safely apply."
          : "The verified setup snapshot grant has already expired.");
        return;
      }
      setSnapshotPlaybackGrants((current) => [
        ...current.filter((item) => item.operationId !== view.operationId),
        { operationId: view.operationId, expiresAt: admitted.expiresAt, url: admitted.url },
      ]);
    } catch (error) {
      if (!returnToSignIn(error)) {
        setStatus("The verified setup snapshot is unavailable or its playback grant has expired.");
        setSnapshotPlaybackGrants((current) => current.filter((item) => item.operationId !== view.operationId));
      }
    } finally {
      setBusy(false);
    }
  }

  const replaceLiveShadowFlow = useCallback((next: LiveShadowFlow): void => {
    setLiveShadowFlows((current) => [
      ...current.filter((item) => (
        item.agentInstallationId !== next.agentInstallationId
        || item.profile.location_profile_id !== next.profile.location_profile_id
        || item.profile.version !== next.profile.version
      )),
      next,
    ]);
  }, []);

  const replaceLiveShadowControl = useCallback((next: LiveShadowControlView): void => {
    setLiveShadowControls((current) => [
      ...current.filter((item) => (
        item.agentInstallationId !== next.agentInstallationId
        || item.cameraId !== next.cameraId
        || item.desiredState !== next.desiredState
      )),
      next,
    ]);
  }, []);

  const replaceReviewDraft = useCallback((next: ReviewDraft): void => {
    setReviewDrafts((current) => [
      ...current.filter((item) => item.eventId !== next.eventId),
      next,
    ]);
  }, []);

  function reviewDraftFor(cameraId: string, eventId: string): ReviewDraft {
    return reviewDrafts.find((item) => item.eventId === eventId) ?? {
      cameraId,
      eventId,
      note: "",
      primaryLabel: "CORRECT",
    };
  }

  function updateReviewDraft(
    cameraId: string,
    eventId: string,
    update: Partial<Pick<ReviewDraft, "incorrectCause" | "note" | "primaryLabel">>,
  ): void {
    const current = reviewDraftFor(cameraId, eventId);
    replaceReviewDraft({
      ...current,
      ...update,
      error: undefined,
      operationId: undefined,
      response: undefined,
    });
  }

  function sourceTestForSnapshot(snapshot: SetupOperationView): SetupOperationView | undefined {
    return setupOperations.find((item) => (
      item.kind === "source_test"
      && item.operationId === snapshot.sourceTestOperationId
      && item.response?.status === "SUCCEEDED"
    ));
  }

  function startProfileDraft(snapshot: SetupOperationView): void {
    const source = sourceTestForSnapshot(snapshot);
    const facts = source === undefined ? undefined : sourceTestFacts(source);
    if (
      snapshot.kind !== "setup_snapshot"
      || snapshot.response?.status !== "SUCCEEDED"
      || source === undefined
      || facts === undefined
      || facts === null
    ) {
      setStatus("A verified setup snapshot with its successful source-test facts is required.");
      return;
    }
    setStatus(undefined);
    const initialZoneId = newBoundedId("zone");
    const establishedProfile = state?.locationProfiles[snapshot.cameraId]?.[0];
    setProfileDraft({
      cameraId: snapshot.cameraId,
      frameHeight: facts.frame_space.height,
      frameWidth: facts.frame_space.width,
      locationProfileId: establishedProfile?.location_profile_id ?? newBoundedId("profile"),
      profileIdentityLocked: establishedProfile !== undefined,
      setupSnapshotOperationId: snapshot.operationId,
      sourceTestOperationId: source.operationId,
      zones: [{ isClosed: false, name: "", polygon: [], purpose: "dock", zoneId: initialZoneId }],
    });
    setActiveDraftZoneId(initialZoneId);
    setProfileDrawingMessage(undefined);
    setProfilePointerPoint(undefined);
    profilePointDrag.current = undefined;
  }

  function updateProfileDraftZone(zoneId: string, update: Partial<ZoneDraft>): void {
    setProfileDraft((current) => current === undefined ? current : {
      ...current,
      zones: current.zones.map((zone) => zone.zoneId === zoneId ? { ...zone, ...update } : zone),
    });
  }

  function addProfileZone(): void {
    const zoneId = newBoundedId("zone");
    setProfileDraft((current) => current === undefined ? current : {
      ...current,
      zones: [...current.zones, { isClosed: false, name: "", polygon: [], purpose: "other", zoneId }],
    });
    setActiveDraftZoneId(zoneId);
    setProfileDrawingMessage(undefined);
    setProfilePointerPoint(undefined);
  }

  function removeProfileZone(zoneId: string): void {
    setProfileDraft((current) => {
      if (current === undefined || current.zones.length === 1) return current;
      if (activeDraftZoneId === zoneId) setActiveDraftZoneId(current.zones.find((zone) => zone.zoneId !== zoneId)?.zoneId);
      return { ...current, zones: current.zones.filter((zone) => zone.zoneId !== zoneId) };
    });
    setProfileDrawingMessage(undefined);
    setProfilePointerPoint(undefined);
  }

  function appendProfilePoint(zoneId: string, point: PixelPoint): boolean {
    const zone = profileDraft?.zones.find((item) => item.zoneId === zoneId);
    if (
      profileDraft === undefined
      || zone === undefined
      || !Number.isFinite(point.x)
      || !Number.isFinite(point.y)
      || point.x < 0
      || point.y < 0
      || point.x > profileDraft.frameWidth
      || point.y > profileDraft.frameHeight
    ) {
      setProfileDrawingMessage("Zone points must be finite pixel coordinates inside the verified frame.");
      return false;
    }
    if (zone.isClosed) {
      setProfileDrawingMessage("Reopen this finished zone before adding another point.");
      return false;
    }
    if (zone.polygon.length >= 64) {
      setProfileDrawingMessage("A zone can contain no more than 64 points.");
      return false;
    }
    const polygon = [...zone.polygon, point];
    const issue = zoneGeometryIssue(polygon, false);
    if (issue !== undefined) {
      setProfileDrawingMessage(zoneGeometryMessage(issue));
      return false;
    }
    setProfileDrawingMessage(undefined);
    setProfileDraft((current) => current === undefined ? current : {
      ...current,
      zones: current.zones.map((zone) => zone.zoneId === zoneId
        ? { ...zone, polygon }
        : zone),
    });
    return true;
  }

  function onAddProfilePoint(event: FormEvent<HTMLFormElement>, zoneId: string): void {
    event.preventDefault();
    const submittedForm = event.currentTarget;
    const form = new FormData(submittedForm);
    const x = Number(form.get("x"));
    const y = Number(form.get("y"));
    if (appendProfilePoint(zoneId, { x, y })) submittedForm.reset();
  }

  function profileFramePoint(
    surface: SVGSVGElement,
    clientX: number,
    clientY: number,
    clampToFrame = false,
  ): PixelPoint | undefined {
    if (profileDraft === undefined) return undefined;
    const matrix = surface.getScreenCTM();
    if (matrix === null) return;
    const screenPoint = surface.createSVGPoint();
    screenPoint.x = clientX;
    screenPoint.y = clientY;
    let framePoint: DOMPoint;
    try {
      framePoint = screenPoint.matrixTransform(matrix.inverse());
    } catch {
      setProfileDrawingMessage("The verified snapshot drawing surface is unavailable.");
      return undefined;
    }
    const x = Math.round(framePoint.x);
    const y = Math.round(framePoint.y);
    return clampToFrame
      ? {
        x: Math.max(0, Math.min(profileDraft.frameWidth, x)),
        y: Math.max(0, Math.min(profileDraft.frameHeight, y)),
      }
      : { x, y };
  }

  function onProfileDrawingClick(event: MouseEvent<SVGSVGElement>, zoneId: string): void {
    if (
      profileDraft === undefined
      || !loadedSnapshotOperationIds.includes(profileDraft.setupSnapshotOperationId)
    ) return;
    const point = profileFramePoint(event.currentTarget, event.clientX, event.clientY);
    if (point !== undefined) appendProfilePoint(zoneId, point);
  }

  function removeProfilePoint(zoneId: string, index: number): void {
    setProfileDraft((current) => current === undefined ? current : {
      ...current,
      zones: current.zones.map((zone) => zone.zoneId === zoneId
        ? {
          ...zone,
          isClosed: false,
          polygon: zone.polygon.filter((_, pointIndex) => pointIndex !== index),
        }
        : zone),
    });
    setProfileDrawingMessage(undefined);
  }

  function undoProfilePoint(zoneId: string): void {
    setProfileDraft((current) => current === undefined ? current : {
      ...current,
      zones: current.zones.map((zone) => zone.zoneId === zoneId
        ? { ...zone, isClosed: false, polygon: zone.polygon.slice(0, -1) }
        : zone),
    });
    setProfileDrawingMessage(undefined);
  }

  function clearProfileZone(zoneId: string): void {
    setProfileDraft((current) => current === undefined ? current : {
      ...current,
      zones: current.zones.map((zone) => zone.zoneId === zoneId
        ? { ...zone, isClosed: false, polygon: [] }
        : zone),
    });
    setProfileDrawingMessage(undefined);
    setProfilePointerPoint(undefined);
  }

  function finishProfileZone(zoneId: string): void {
    const zone = profileDraft?.zones.find((item) => item.zoneId === zoneId);
    if (zone === undefined) return;
    if (zone.polygon.length < 3) {
      setProfileDrawingMessage("Add at least three points before finishing this zone.");
      return;
    }
    const issue = zoneGeometryIssue(zone.polygon, true);
    if (issue !== undefined) {
      setProfileDrawingMessage(zoneGeometryMessage(issue));
      return;
    }
    updateProfileDraftZone(zoneId, { isClosed: true });
    setProfileDrawingMessage("Zone finished. Drag a numbered point to adjust it, or reopen the zone to add points.");
    setProfilePointerPoint(undefined);
  }

  function reopenProfileZone(zoneId: string): void {
    updateProfileDraftZone(zoneId, { isClosed: false });
    setProfileDrawingMessage("Zone reopened. Continue tracing from its last numbered point.");
  }

  function replaceProfilePoint(zoneId: string, pointIndex: number, point: PixelPoint): void {
    const zone = profileDraft?.zones.find((item) => item.zoneId === zoneId);
    if (zone === undefined || zone.polygon[pointIndex] === undefined) return;
    const polygon = zone.polygon.map((current, index) => index === pointIndex ? point : current);
    const issue = zoneGeometryIssue(polygon, zone.isClosed);
    if (issue !== undefined) {
      setProfileDrawingMessage(zoneGeometryMessage(issue));
      return;
    }
    updateProfileDraftZone(zoneId, { polygon });
    setProfileDrawingMessage(undefined);
  }

  function onProfileDrawingPointerMove(event: ReactPointerEvent<SVGSVGElement>): void {
    if (profileDraft === undefined || !draftSnapshotLoaded) return;
    const point = profileFramePoint(
      event.currentTarget,
      event.clientX,
      event.clientY,
      profilePointDrag.current !== undefined,
    );
    if (point === undefined) return;
    if (profilePointDrag.current !== undefined && profilePointDrag.current.pointerId === event.pointerId) {
      replaceProfilePoint(profilePointDrag.current.zoneId, profilePointDrag.current.pointIndex, point);
      return;
    }
    setProfilePointerPoint(point);
  }

  function onProfilePointPointerDown(
    event: ReactPointerEvent<SVGCircleElement>,
    zoneId: string,
    pointIndex: number,
  ): void {
    if (event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    setActiveDraftZoneId(zoneId);
    setProfilePointerPoint(undefined);
    profilePointDrag.current = { pointIndex, pointerId: event.pointerId, zoneId };
  }

  function endProfilePointDrag(event: ReactPointerEvent<SVGSVGElement>): void {
    if (profilePointDrag.current?.pointerId === event.pointerId) profilePointDrag.current = undefined;
  }

  async function onSaveLocationProfile(): Promise<void> {
    if (state === undefined || profileDraft === undefined) return;
    if (profileDraft.zones.some((zone) => zone.name.trim() === "" || zone.polygon.length < 3 || !zone.isClosed)) {
      setStatus("Each named zone needs a name, at least three points, and a finished boundary before it can be saved.");
      return;
    }
    if (profileDraft.zones.some((zone) => zoneGeometryIssue(zone.polygon, true) !== undefined)) {
      setStatus("Correct the invalid zone geometry before saving the profile.");
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      await DefaultService.createCameraLocationProfile({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        cameraId: profileDraft.cameraId,
        requestBody: {
          source_test_operation_id: profileDraft.sourceTestOperationId,
          setup_snapshot_operation_id: profileDraft.setupSnapshotOperationId,
          content: {
            location_profile_id: profileDraft.locationProfileId,
            procedure_template_id: "W-SAF-004",
            zones: profileDraft.zones.map((zone) => ({
              name: zone.name.trim(),
              polygon: [...zone.polygon],
              purpose: zone.purpose,
              zone_id: zone.zoneId,
            })),
          },
        },
      });
      setProfileDraft(undefined);
      setActiveDraftZoneId(undefined);
      await refreshAfterAccepted(refreshSetup, "The location profile was saved.");
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  function semanticConfiguration(
    installationId: string,
    profile: LocationProfileResponse,
  ): LiveShadowSemanticConfiguration | undefined {
    if (state === undefined || state.setup === undefined) return undefined;
    const installation = state.setup.installations.find(
      (item) => item.agent_installation_id === installationId && item.pairing_state === "PAIRED",
    );
    const camera = state.setup.cameras.find((item) => item.camera_id === profile.camera_id);
    if (installation === undefined || camera?.credential === null || camera === undefined) return undefined;
    return {
      ...liveShadowProcedure,
      credential: {
        credential_id: camera.credential.credential_id,
        credential_version: camera.credential.credential_version,
      },
      frame_space: { width: profile.frame_width, height: profile.frame_height },
      location_profile: {
        camera_id: profile.camera_id,
        content_hash: profile.content_digest,
        frame_space: { width: profile.frame_width, height: profile.frame_height },
        location_profile_id: profile.location_profile_id,
        version: profile.version,
      },
      scope: {
        agent_installation_id: installation.agent_installation_id,
        camera_id: profile.camera_id,
        facility_id: state.selectedFacilityId,
        organization_id: state.selectedOrganizationId,
        site_agent_id: installation.site_agent_id,
      },
    };
  }

  function profileHasChangedFrame(profile: LocationProfileResponse): boolean {
    const latestSource = setupOperations
      .filter((item) => (
        item.kind === "source_test"
        && item.cameraId === profile.camera_id
        && item.response?.status === "SUCCEEDED"
      ))
      .sort((left, right) => (
        (right.response?.request.requested_at ?? "")
          .localeCompare(left.response?.request.requested_at ?? "")
      ))[0];
    const facts = latestSource === undefined ? undefined : sourceTestFacts(latestSource);
    return facts !== undefined && facts !== null && (
      facts.frame_space.width !== profile.frame_width || facts.frame_space.height !== profile.frame_height
    );
  }

  async function onPreviewLiveShadow(installationId: string, profile: LocationProfileResponse): Promise<void> {
    if (state === undefined) return;
    if (profileHasChangedFrame(profile)) {
      setStatus("This immutable profile uses a different frame size than the latest source test. Create a new profile from a new verified snapshot.");
      return;
    }
    const semantic = semanticConfiguration(installationId, profile);
    if (semantic === undefined) {
      setStatus("A paired installation and an active credential are required for this profile.");
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      const preview = await DefaultService.previewLiveShadowConfiguration({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        requestBody: { semantic_configuration: semantic },
      });
      replaceLiveShadowFlow({ agentInstallationId: installationId, profile, preview, semantic });
    } catch (error) {
      handleRequestError(error, (message) => {
        replaceLiveShadowFlow({ agentInstallationId: installationId, error: message, profile, semantic });
      });
    } finally {
      setBusy(false);
    }
  }

  async function onConfirmLiveShadow(flow: LiveShadowFlow): Promise<void> {
    if (state === undefined || flow.preview === undefined) return;
    setBusy(true);
    setStatus(undefined);
    try {
      const confirmation = await DefaultService.confirmLiveShadowConfiguration({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        requestBody: { semantic_configuration: flow.semantic },
      });
      replaceLiveShadowFlow({ ...flow, confirmation, error: undefined });
    } catch (error) {
      handleRequestError(error, (message) => replaceLiveShadowFlow({ ...flow, error: message }));
    } finally {
      setBusy(false);
    }
  }

  async function onPublishLiveShadow(flow: LiveShadowFlow): Promise<void> {
    if (state === undefined || flow.confirmation === undefined || flow.published !== undefined) return;
    const publishOperationId = flow.publishOperationId ?? newOperationId();
    setBusy(true);
    setStatus(undefined);
    replaceLiveShadowFlow({ ...flow, publishOperationId });
    try {
      const published = await DefaultService.publishLiveShadowConfiguration({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId: flow.agentInstallationId,
        requestBody: {
          confirmation_operation_id: flow.confirmation.confirmation_operation_id,
          operation_id: publishOperationId,
        },
      });
      replaceLiveShadowFlow({ ...flow, error: undefined, publishOperationId, published });
      await refreshAfterAccepted(refreshSetup, "The live shadow configuration was published.");
    } catch (error) {
      handleRequestError(error, (message) => {
        replaceLiveShadowFlow({ ...flow, error: message, publishOperationId });
      });
    } finally {
      setBusy(false);
    }
  }

  async function onRequestLiveShadowControl(
    agentInstallationId: string,
    cameraId: string,
    desiredState: LiveShadowControlView["desiredState"],
    existing?: LiveShadowControlView,
  ): Promise<void> {
    if (state === undefined) return;
    const request: LiveShadowControlView = existing ?? {
      agentInstallationId,
      cameraId,
      desiredState,
      operationId: newOperationId(),
    };
    setBusy(true);
    setStatus(undefined);
    replaceLiveShadowControl(request);
    try {
      const response = await DefaultService.requestLiveShadowControl({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId,
        requestBody: { desired_state: desiredState, operation_id: request.operationId },
      });
      replaceLiveShadowControl({ ...request, error: undefined, response });
      try {
        await refreshSetup();
      } catch (error) {
        if (!returnToSignIn(error)) {
          setStatus(`The request was accepted, but the refreshed operation state is unavailable: ${safeMessage(error)}`);
        }
      }
    } catch (error) {
      handleRequestError(error, (message) => {
        replaceLiveShadowControl({ ...request, error: message });
      });
    } finally {
      setBusy(false);
    }
  }

  async function onSubmitLiveReview(
    event: FormEvent<HTMLFormElement>,
    cameraId: string,
    eventId: string,
  ): Promise<void> {
    event.preventDefault();
    if (state === undefined) return;
    const draft = reviewDraftFor(cameraId, eventId);
    const note = draft.note.trim();
    if (draft.primaryLabel === "INCORRECT" && draft.incorrectCause === undefined) {
      replaceReviewDraft({ ...draft, error: "Select one incorrect cause before submitting the review." });
      return;
    }
    if (note.length > 2000 || /[<>]/.test(note) || /(?:https?|ftp):\/\/\S+/i.test(note)) {
      replaceReviewDraft({ ...draft, error: "Review notes must be bounded plain text without links or markup." });
      return;
    }
    const reviewOperationId = draft.operationId ?? newOperationId();
    const request: ReviewDraft = {
      ...draft,
      incorrectCause: draft.primaryLabel === "INCORRECT" ? draft.incorrectCause : undefined,
      note,
      operationId: reviewOperationId,
    };
    setBusy(true);
    setStatus(undefined);
    replaceReviewDraft(request);
    try {
      const response = await DefaultService.submitLiveEventReview({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        cameraId,
        eventId,
        requestBody: {
          review_operation_id: reviewOperationId,
          primary_label: request.primaryLabel,
          incorrect_cause: request.incorrectCause ?? null,
          note: request.note === "" ? null : request.note,
        },
      });
      replaceReviewDraft({ ...request, error: undefined, response });
      try {
        await refreshSetup();
      } catch (error) {
        if (!returnToSignIn(error)) {
          setStatus(`The review was recorded, but refreshed review state is unavailable: ${safeMessage(error)}`);
        }
      }
    } catch (error) {
      handleRequestError(error, (message) => replaceReviewDraft({ ...request, error: message }));
    } finally {
      setBusy(false);
    }
  }

  async function onRequestLiveReviewPlayback(
    candidate: LiveReviewCandidateResponse,
  ): Promise<void> {
    if (state === undefined || candidate.evidence_state !== "VERIFIED") return;
    setBusy(true);
    setStatus(undefined);
    try {
      const grant = await DefaultService.createLiveReviewPlaybackGrant({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        cameraId: candidate.camera_id,
        eventId: candidate.event_id,
      });
      const admitted = admitBrowserPlaybackGrant(grant);
      if (!admitted.accepted) {
        setStatus(admitted.reason === "HEADERS_REQUIRED"
          ? "The verified evidence playback grant requires headers this browser cannot safely apply."
          : "The verified evidence playback grant has already expired.");
        return;
      }
      setReviewPlaybackGrants((current) => [
        ...current.filter((item) => item.eventId !== candidate.event_id),
        { eventId: candidate.event_id, expiresAt: admitted.expiresAt, url: admitted.url },
      ]);
    } catch (error) {
      if (!returnToSignIn(error)) {
        setStatus("The verified evidence is unavailable or its playback grant has expired or been revoked.");
        setReviewPlaybackGrants((current) => current.filter((item) => item.eventId !== candidate.event_id));
      }
    } finally {
      setBusy(false);
    }
  }

  const pollingKey = state === undefined
    ? "signed-out"
    : `${state.selectedOrganizationId}/${state.selectedFacilityId}`;
  const pairingPollingActive = pairingProjectionNeedsRefresh(
    state?.setup,
    setupNowMilliseconds,
  );
  const configurationPollingActive = configurationProjectionNeedsRefresh(
    state?.setup,
    state?.configuration ?? [],
  );
  const pendingSetupOperations = setupOperations.filter(isPendingSetupOperation);
  const pollPendingSetupOperations = useCallback(async (): Promise<void> => {
    await Promise.all(
      setupOperations.filter(isPendingSetupOperation).map((view) => refreshSetupOperation(view, true)),
    );
  }, [refreshSetupOperation, setupOperations]);
  const latestLiveConfigurations = Object.entries(state?.liveShadowConfigurations ?? {})
    .flatMap(([, configurations]) => configurations[0] === undefined ? [] : [configurations[0]]);
  const liveProjectionPollingActive = latestLiveConfigurations.some((configuration) => {
    if (configuration.bundle.desired_state === "SHADOW") return true;
    const operation = state?.liveOperations.find((item) => (
      item.agentInstallationId === configuration.bundle.semantic_configuration.scope.agent_installation_id
      && item.cameraId === configuration.bundle.semantic_configuration.scope.camera_id
    ));
    return !liveConfigurationIsAcknowledged(configuration, operation);
  }) || liveShadowControls.some((control) => liveControlNeedsRefresh(
    control,
    state?.liveShadowConfigurations ?? {},
    state?.liveOperations ?? [],
  ))
    || liveShadowFlows.some((flow) => {
      if (flow.published === undefined) return false;
      const configuration = latestLiveConfigurations.find((item) => (
        item.bundle.configuration_bundle_id === flow.published?.bundle.configuration_bundle_id
      ));
      if (configuration === undefined) return true;
      const operation = state?.liveOperations.find((item) => (
        item.agentInstallationId === flow.agentInstallationId
        && item.cameraId === flow.profile.camera_id
      ));
      return !liveConfigurationIsAcknowledged(configuration, operation);
    });

  useVisiblePolling({
    active: pairingPollingActive,
    onError: handleBackgroundPollingError,
    poll: refreshFacilitySetupProjection,
    pollingKey: `${pollingKey}/pairing`,
  });
  useVisiblePolling({
    active: pendingSetupOperations.length > 0,
    fastIntervalMilliseconds: 2_000,
    onError: handleBackgroundPollingError,
    poll: pollPendingSetupOperations,
    pollingKey: `${pollingKey}/setup-operations`,
    steadyIntervalMilliseconds: 3_000,
  });
  useVisiblePolling({
    active: configurationPollingActive,
    onError: handleBackgroundPollingError,
    poll: refreshConfigurationProjection,
    pollingKey: `${pollingKey}/configuration`,
  });
  useVisiblePolling({
    active: liveProjectionPollingActive,
    onError: handleBackgroundPollingError,
    poll: refreshLiveProjection,
    pollingKey: `${pollingKey}/live`,
  });

  useEffect(() => {
    if (snapshotPlaybackGrants.length === 0) return;
    const nextExpiry = Math.min(
      ...snapshotPlaybackGrants.map((grant) => new Date(grant.expiresAt).getTime()),
    );
    const timer = window.setTimeout(() => {
      const now = Date.now();
      setSnapshotPlaybackGrants((current) => current.filter(
        (grant) => new Date(grant.expiresAt).getTime() > now,
      ));
      setLoadedSnapshotOperationIds((current) => current.filter((operationId) => {
        const grant = snapshotPlaybackGrants.find((item) => item.operationId === operationId);
        return grant !== undefined && new Date(grant.expiresAt).getTime() > now;
      }));
    }, Math.max(0, nextExpiry - Date.now()) + 100);
    return () => window.clearTimeout(timer);
  }, [snapshotPlaybackGrants]);

  useEffect(() => {
    if (reviewPlaybackGrants.length === 0) return;
    const nextExpiry = Math.min(
      ...reviewPlaybackGrants.map((grant) => new Date(grant.expiresAt).getTime()),
    );
    const timer = window.setTimeout(() => {
      const now = Date.now();
      setReviewPlaybackGrants((current) => current.filter(
        (grant) => new Date(grant.expiresAt).getTime() > now,
      ));
    }, Math.max(0, nextExpiry - Date.now()) + 100);
    return () => window.clearTimeout(timer);
  }, [reviewPlaybackGrants]);

  async function onSignIn(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (session === undefined) {
      return;
    }
    const form = new FormData(event.currentTarget);
    const email = form.get("email");
    const password = form.get("password");
    if (typeof email !== "string" || typeof password !== "string") {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      const outcome = await session.signIn(email, password);
      if (outcome === "NEW_PASSWORD_REQUIRED") {
        setNewPassword("");
        setNewPasswordConfirmation("");
        setShowNewPasswords(false);
        setPasswordUpdateRequired(true);
        setStatus("Choose a new password to finish accepting your invitation.");
        return;
      }
      await loadConsole();
    } catch (error) {
      handleRequestError(error);
      session.signOut();
    } finally {
      setBusy(false);
    }
  }

  async function onCompleteNewPassword(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (session === undefined) {
      return;
    }
    if (newPassword !== newPasswordConfirmation) {
      setStatus("The new passwords do not match.");
      return;
    }
    setBusy(true);
    setStatus(undefined);
    let passwordUpdated = false;
    try {
      await session.completeNewPassword(newPassword);
      passwordUpdated = true;
      await loadConsole();
      setNewPassword("");
      setNewPasswordConfirmation("");
      setShowNewPasswords(false);
      setPasswordUpdateRequired(false);
    } catch (error) {
      if (passwordUpdated) {
        session.signOut();
        setNewPassword("");
        setNewPasswordConfirmation("");
        setShowNewPasswords(false);
        setPasswordUpdateRequired(false);
        setStatus("Your password was updated. Sign in again to continue.");
      } else {
        handleRequestError(error);
      }
    } finally {
      setBusy(false);
    }
  }

  async function selectOrganization(organizationId: string): Promise<void> {
    setBusy(true);
    setStatus(undefined);
    setOneTimeChallenge(undefined);
    setCredentialDrafts({});
    setSetupOperations([]);
    setSnapshotPlaybackGrants([]);
    setLoadedSnapshotOperationIds([]);
    setProfileDraft(undefined);
    setActiveDraftZoneId(undefined);
    setLiveShadowFlows([]);
    setLiveShadowControls([]);
    setReviewDrafts([]);
    setReviewPlaybackGrants([]);
    try {
      await loadConsole(organizationId);
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function selectFacility(facilityId: string): Promise<void> {
    if (state === undefined) {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    setOneTimeChallenge(undefined);
    setCredentialDrafts({});
    setSetupOperations([]);
    setSnapshotPlaybackGrants([]);
    setLoadedSnapshotOperationIds([]);
    setProfileDraft(undefined);
    setActiveDraftZoneId(undefined);
    setLiveShadowFlows([]);
    setLiveShadowControls([]);
    setReviewDrafts([]);
    setReviewPlaybackGrants([]);
    try {
      await loadConsole(state.selectedOrganizationId, facilityId);
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onCreateFacility(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedOrganizationId === "") {
      return;
    }
    const submittedForm = event.currentTarget;
    const form = new FormData(submittedForm);
    const displayName = form.get("display_name");
    const timeZone = form.get("time_zone");
    if (typeof displayName !== "string" || typeof timeZone !== "string") {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      const created = await DefaultService.createFacility({
        organizationId: state.selectedOrganizationId,
        requestBody: { display_name: displayName, time_zone: timeZone },
      });
      submittedForm.reset();
      await refreshAfterAccepted(
        () => loadConsole(state.selectedOrganizationId, created.facility_id),
        "The facility was created.",
      );
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onCreateSiteAgent(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedFacilityId === "") {
      return;
    }
    const submittedForm = event.currentTarget;
    const displayName = new FormData(submittedForm).get("display_name");
    if (typeof displayName !== "string") {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      await DefaultService.createSiteAgent({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        requestBody: { display_name: displayName },
      });
      submittedForm.reset();
      await refreshAfterAccepted(refreshSetup, "The site agent was created.");
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onCreatePairingChallenge(siteAgentId: string): Promise<void> {
    if (state === undefined || state.selectedFacilityId === "") {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    setOneTimeChallenge(undefined);
    try {
      const challenge = await DefaultService.createPairingChallenge({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        siteAgentId,
      });
      setOneTimeChallenge(challenge);
      await refreshAfterAccepted(refreshSetup, "The enrollment challenge was created.");
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onConfirmPairing(agentInstallationId: string): Promise<void> {
    if (state === undefined || state.selectedFacilityId === "") {
      return;
    }
    if (!window.confirm("Confirm this pending installation for the selected facility?")) {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      await DefaultService.confirmAgentPairing({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId,
      });
      await refreshAfterAccepted(refreshSetup, "The installation was confirmed.");
    } catch (error) {
      if (!returnToSignIn(error)) {
        setStatus(safeMessage(error));
        await refreshAfterAccepted(
          refreshFacilitySetupProjection,
          "The confirmation was not completed.",
        );
      }
    } finally {
      setBusy(false);
    }
  }

  async function onCreateCamera(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedFacilityId === "") {
      return;
    }
    const submittedForm = event.currentTarget;
    const form = new FormData(submittedForm);
    const displayName = form.get("display_name");
    const timeZone = form.get("time_zone");
    const width = form.get("frame_width");
    const height = form.get("frame_height");
    if (typeof displayName !== "string" || typeof timeZone !== "string") {
      return;
    }
    const frameWidth = typeof width === "string" && width !== "" ? Number(width) : undefined;
    const frameHeight = typeof height === "string" && height !== "" ? Number(height) : undefined;
    setBusy(true);
    setStatus(undefined);
    try {
      await DefaultService.createCamera({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        requestBody: {
          display_name: displayName,
          time_zone: timeZone,
          frame_width: frameWidth,
          frame_height: frameHeight,
        },
      });
      submittedForm.reset();
      await refreshAfterAccepted(refreshSetup, "The camera was registered.");
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onWriteCredential(
    event: FormEvent<HTMLFormElement>,
    camera: CameraSetupResponse,
  ): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedFacilityId === "") {
      return;
    }
    const submittedForm = event.currentTarget;
    const draft = credentialDrafts[camera.camera_id];
    if (draft === undefined) {
      return;
    }
    let credential: ReturnType<typeof composeRtspCredential>;
    try {
      credential = composeRtspCredential(draft.endpoint, draft.username, draft.password);
    } catch (error) {
      handleRequestError(error);
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      const requestBody = {
        organization_id: state.selectedOrganizationId,
        username_hint: credential.usernameHint,
        rtsp_uri: credential.rtspUri,
      };
      if (camera.credential === null) {
        await DefaultService.createCameraCredential({
          facilityId: state.selectedFacilityId,
          cameraId: camera.camera_id,
          requestBody,
        });
      } else {
        await DefaultService.replaceCameraCredential({
          facilityId: state.selectedFacilityId,
          cameraId: camera.camera_id,
          requestBody,
        });
      }
      submittedForm.reset();
      setCredentialDrafts((current) => {
        const next = { ...current };
        delete next[camera.camera_id];
        return next;
      });
      await refreshAfterAccepted(refreshSetup, "The camera credential was saved.");
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  function credentialDraft(cameraId: string): CredentialDraft {
    return credentialDrafts[cameraId] ?? {
      endpoint: "",
      password: "",
      showPassword: false,
      username: "",
    };
  }

  function updateCredentialDraft(cameraId: string, update: Partial<CredentialDraft>): void {
    setCredentialDrafts((current) => {
      const existing = current[cameraId] ?? {
        endpoint: "",
        password: "",
        showPassword: false,
        username: "",
      };
      return { ...current, [cameraId]: { ...existing, ...update } };
    });
  }

  async function onRevokeCredential(camera: CameraSetupResponse): Promise<void> {
    if (state === undefined || state.selectedFacilityId === "" || camera.credential === null) {
      return;
    }
    if (!window.confirm("Revoke this camera credential? The paired agent will lose access.")) {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      await DefaultService.revokeCameraCredential({
        facilityId: state.selectedFacilityId,
        cameraId: camera.camera_id,
        organizationId: state.selectedOrganizationId,
      });
      await refreshAfterAccepted(refreshSetup, "The camera credential was revoked.");
    } catch (error) {
      handleRequestError(error);
    } finally {
      setBusy(false);
    }
  }

  async function onPublishConfiguration(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedFacilityId === "") return;
    const form = new FormData(event.currentTarget);
    const installationId = form.get("agent_installation_id");
    if (typeof installationId !== "string" || installationId === "") return;
    const cameraIds = form.getAll("camera_id").filter((value): value is string => typeof value === "string");
    const credentialIds = form.getAll("credential_id").filter((value): value is string => typeof value === "string");
    setBusy(true); setStatus(undefined);
    try {
      await DefaultService.publishAgentConfiguration({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId: installationId,
        requestBody: { camera_ids: [...cameraIds].sort(), credential_ids: [...credentialIds].sort() },
      });
      await refreshAfterAccepted(refreshSetup, "The agent configuration was published.");
    } catch (error) { handleRequestError(error); } finally { setBusy(false); }
  }

  async function onRollbackConfiguration(installationId: string, bundleId: string): Promise<void> {
    if (state === undefined || state.selectedFacilityId === "") return;
    if (!window.confirm("Select this older applied configuration as the desired bundle? The agent must validate it again.")) return;
    setBusy(true); setStatus(undefined);
    try {
      await DefaultService.rollbackAgentConfiguration({
        organizationId: state.selectedOrganizationId, facilityId: state.selectedFacilityId,
        agentInstallationId: installationId, configurationBundleId: bundleId,
      });
      await refreshAfterAccepted(refreshSetup, "The agent configuration rollback was accepted.");
    } catch (error) { handleRequestError(error); } finally { setBusy(false); }
  }

  async function onRevokeAgent(installationId: string): Promise<void> {
    if (state === undefined || state.selectedFacilityId === "") return;
    if (!window.confirm("Revoke this agent installation? Cloud configuration, credential, upload, and heartbeat access will stop immediately.")) return;
    setBusy(true); setStatus(undefined);
    try {
      const result = await DefaultService.revokeAgentInstallation({
        organizationId: state.selectedOrganizationId, facilityId: state.selectedFacilityId,
        agentInstallationId: installationId,
      });
      setStatus(result.complete ? "Agent authority was revoked." : "Agent authority was revoked; provider certificate cleanup is pending reconciliation.");
      await refreshAfterAccepted(refreshSetup, "The agent revocation was accepted.");
    } catch (error) { handleRequestError(error); } finally { setBusy(false); }
  }

  if (config === undefined) {
    return <main className="shell"><p className="eyebrow">Warehouse VPC</p><p>Loading administration deployment…</p></main>;
  }

  if (config === null) {
    return (
      <main className="shell">
        <p className="eyebrow">Warehouse VPC</p>
        <h1>Administration deployment is not configured.</h1>
        <p>The browser requires its public Cognito deployment identifiers before sign-in is enabled.</p>
      </main>
    );
  }

  if (state === undefined) {
    if (passwordUpdateRequired) {
      return (
        <main className="shell">
          <p className="eyebrow">Warehouse VPC</p>
          <h1>Choose a new password</h1>
          <p>Your temporary password was accepted. Create your permanent password to finish sign-in.</p>
          <form autoComplete="off" className="panel form" onSubmit={onCompleteNewPassword}>
            <label>New password<input required autoCapitalize="none" autoComplete="new-password" minLength={12} name="new_password" onChange={(event) => setNewPassword(event.currentTarget.value)} spellCheck={false} type={showNewPasswords ? "text" : "password"} value={newPassword} /></label>
            <label>Confirm new password<input required autoCapitalize="none" autoComplete="new-password" minLength={12} name="confirm_password" onChange={(event) => setNewPasswordConfirmation(event.currentTarget.value)} spellCheck={false} type={showNewPasswords ? "text" : "password"} value={newPasswordConfirmation} /></label>
            <label><input checked={showNewPasswords} onChange={(event) => setShowNewPasswords(event.currentTarget.checked)} type="checkbox" />Show passwords</label>
            <p>Use at least 12 characters with an uppercase letter, lowercase letter, number, and symbol.</p>
            <button aria-busy={busy} disabled={busy} type="submit">{busy ? "Updating password…" : "Set new password"}</button>
            <button className="secondary" disabled={busy} onClick={() => { session?.signOut(); setNewPassword(""); setNewPasswordConfirmation(""); setShowNewPasswords(false); setPasswordUpdateRequired(false); setStatus(undefined); }} type="button">Cancel</button>
            {status !== undefined ? <p className="notice" role="status">{status}</p> : null}
          </form>
        </main>
      );
    }
    return (
      <main className="shell">
        <p className="eyebrow">Warehouse VPC</p>
        <h1>Administration sign in</h1>
        <p>Use your invited organization account. Tenant access is resolved by the service after sign-in.</p>
        <form className="panel form" onSubmit={onSignIn}>
          <label>Email<input required autoComplete="username" name="email" type="email" /></label>
          <label>Password<input required autoComplete="current-password" name="password" type="password" /></label>
          <button aria-busy={busy} disabled={busy} type="submit">{busy ? "Signing in…" : "Sign in"}</button>
          {status !== undefined ? <p className="notice" role="status">{status}</p> : null}
        </form>
      </main>
    );
  }

  const selectedOrganization = state.organizations.find(
    (organization) => organization.organization_id === state.selectedOrganizationId,
  );
  const setup = state.setup;
  const draftSnapshotGrant = profileDraft === undefined
    ? undefined
    : snapshotPlaybackGrants.find((grant) => grant.operationId === profileDraft.setupSnapshotOperationId);
  const draftSnapshotLoaded = profileDraft !== undefined
    && loadedSnapshotOperationIds.includes(profileDraft.setupSnapshotOperationId);
  const activeDraftZone = profileDraft?.zones.find((zone) => zone.zoneId === activeDraftZoneId);
  const profilePreviewIssue = activeDraftZone !== undefined
    && !activeDraftZone.isClosed
    && profilePointerPoint !== undefined
    ? zoneGeometryIssue([...activeDraftZone.polygon, profilePointerPoint], false)
    : undefined;
  const profilePointRadius = profileDraft === undefined
    ? 10
    : Math.max(10, Math.min(profileDraft.frameWidth, profileDraft.frameHeight) * 0.018);
  const profileCanSave = profileDraft !== undefined && profileDraft.zones.every((zone) => (
    zone.name.trim() !== ""
    && zone.isClosed
    && zone.polygon.length >= 3
    && zoneGeometryIssue(zone.polygon, true) === undefined
  ));
  return (
    <main className="shell">
      <header className="header">
        <div><p className="eyebrow">Warehouse VPC</p><h1>Facility setup</h1></div>
        <button className="secondary" onClick={signOut} type="button">Sign out</button>
      </header>
      <div className="selectors">
        <label className="selector">Organization
          <select aria-label="Organization" disabled={busy} onChange={(event) => void selectOrganization(event.target.value)} value={state.selectedOrganizationId}>
            {state.organizations.map((organization) => <option key={organization.organization_id} value={organization.organization_id}>{organization.display_name}</option>)}
          </select>
        </label>
        <label className="selector">Facility
          <select aria-label="Facility" disabled={busy || state.facilities.length === 0} onChange={(event) => void selectFacility(event.target.value)} value={state.selectedFacilityId}>
            {state.facilities.map((facility) => <option key={facility.facility_id} value={facility.facility_id}>{facility.display_name} — {facility.time_zone}</option>)}
          </select>
        </label>
      </div>
      {state.warnings.map((warning) => <p className="notice" key={warning} role="status">{warning}</p>)}
      {selectedOrganization?.is_organization_administrator ? <section className="panel"><h2>Create facility</h2><form className="form" onSubmit={onCreateFacility}><label>Facility name<input name="display_name" required maxLength={200} /></label><label>IANA time zone<input defaultValue="America/Toronto" name="time_zone" required maxLength={255} /></label><button disabled={busy} type="submit">Create facility</button></form></section> : null}
      {setup === undefined ? <section className="panel"><h2>No accessible facility</h2><p>Create a facility or ask an administrator to assign one.</p></section> : <>
        <section className="panel"><h2>Site agent pairing</h2><p>Create a logical site agent, create one 15-minute enrollment challenge, then explicitly confirm the installation after it submits the challenge.</p><form className="form" onSubmit={onCreateSiteAgent}><label>Site agent name<input name="display_name" required maxLength={200} /></label><button disabled={busy} type="submit">Create site agent</button></form>
          <ul className="setup-list">{setup.site_agents.map((agent) => <li key={agent.site_agent_id}><div><strong>{agent.display_name}</strong><span>{agent.site_agent_id}</span></div><button disabled={busy} onClick={() => void onCreatePairingChallenge(agent.site_agent_id)} type="button">Create enrollment challenge</button></li>)}</ul>
          {setup.site_agents.length === 0 ? <p>No site agents are registered for this facility.</p> : null}
          {oneTimeChallenge !== undefined ? <div className="one-time"><strong>Copy this enrollment challenge now.</strong><code>{oneTimeChallenge.challenge}</code><span>Expires {formatTime(oneTimeChallenge.expires_at)}. It will not be shown again after this page is refreshed.</span><button className="secondary" onClick={() => setOneTimeChallenge(undefined)} type="button">Hide challenge</button></div> : null}
          <h3>Pairing status</h3><ul className="setup-list">{setup.pairing_challenges.map((challenge) => {
            const installationId = challenge.agent_installation_id;
            const expired = pairingChallengeHasExpired(challenge, setupNowMilliseconds);
            const displayedStatus = expired ? "EXPIRED" : challenge.status;
            return <li key={`${challenge.site_agent_id}-${challenge.expires_at}`}><div><strong>{displayedStatus}</strong><span>{challenge.site_agent_id} · {expired ? "expired" : "expires"} {formatTime(challenge.confirmation_expires_at ?? challenge.expires_at)}</span>{installationId !== null ? <span>{installationId}</span> : null}</div>{displayedStatus === "PENDING" && installationId !== null ? <button disabled={busy} onClick={() => void onConfirmPairing(installationId)} type="button">Confirm installation</button> : null}</li>;
          })}</ul>
          <ul className="setup-list">{setup.installations.map((installation) => <li key={installation.agent_installation_id}><div><strong>{installation.pairing_state}</strong><span>{installation.agent_installation_id} · {installation.site_agent_id}</span></div>{installation.pairing_state === "PAIRED" || installation.pairing_state === "ROTATION_REQUIRED" ? <button className="danger" disabled={busy} onClick={() => void onRevokeAgent(installation.agent_installation_id)} type="button">Revoke installation</button> : null}</li>)}</ul>
        </section>
        <section className="panel"><h2>Cameras and credentials</h2><p>Register non-secret camera metadata here. RTSP credentials are write-only: after creation or replacement, only masked metadata is available.</p><form className="form" onSubmit={onCreateCamera}><label>Camera name<input name="display_name" required maxLength={200} /></label><label>IANA time zone<input defaultValue="America/Toronto" name="time_zone" required maxLength={255} /></label><label>Frame width (optional)<input min="1" max="16384" name="frame_width" type="number" /></label><label>Frame height (optional)<input min="1" max="16384" name="frame_height" type="number" /></label><button disabled={busy} type="submit">Register camera</button></form>
          <ul className="camera-list">{setup.cameras.map((camera) => {
            const draft = credentialDraft(camera.camera_id);
            return <li key={camera.camera_id}>
              <div><strong>{camera.display_name}</strong><span>{camera.status} · {camera.time_zone} · {camera.frame_width ?? "unknown"}×{camera.frame_height ?? "unknown"}</span><span>{camera.camera_id}</span></div>
              {camera.credential !== null ? <p>Credential version {camera.credential.credential_version}, user hint {camera.credential.username_hint}, rotated {formatTime(camera.credential.rotated_at)}</p> : <p>No active credential.</p>}
              <form autoComplete="off" className="form credential-form" onSubmit={(event) => void onWriteCredential(event, camera)}>
                <p>Enter the address without credentials. The username and password are combined only for the write-only protected submission.</p>
                <label>RTSP address<input autoCapitalize="none" autoComplete="off" maxLength={4096} name="camera_endpoint" onChange={(event) => updateCredentialDraft(camera.camera_id, { endpoint: event.currentTarget.value })} placeholder="rtsp://camera-address:8554/live" required spellCheck={false} type="text" value={draft.endpoint} /></label>
                <label>RTSP username<input autoCapitalize="none" autoComplete="off" maxLength={64} name="camera_user" onChange={(event) => updateCredentialDraft(camera.camera_id, { username: event.currentTarget.value })} required spellCheck={false} type="text" value={draft.username} /></label>
                <label>RTSP password<input autoCapitalize="none" autoComplete="off" maxLength={1024} name="camera_secret" onChange={(event) => updateCredentialDraft(camera.camera_id, { password: event.currentTarget.value })} required spellCheck={false} type={draft.showPassword ? "text" : "password"} value={draft.password} /></label>
                <label><input checked={draft.showPassword} onChange={(event) => updateCredentialDraft(camera.camera_id, { showPassword: event.currentTarget.checked })} type="checkbox" />Show RTSP password</label>
                <button disabled={busy} type="submit">{camera.credential === null ? "Save credential" : "Replace credential"}</button>
              </form>
              {camera.credential !== null ? <button className="danger" disabled={busy} onClick={() => void onRevokeCredential(camera)} type="button">Revoke credential</button> : null}
            </li>;
          })}</ul>
          {setup.cameras.length === 0 ? <p>No cameras are registered for this facility.</p> : null}
        </section>
        <section className="panel"><h2>Live camera setup</h2><p>Request one bounded source test from a paired installation. A setup snapshot can be requested only after the server records a successful source test; this page never opens a camera connection or displays continuous video.</p><form className="form" onSubmit={onRequestSourceTest}><label>Paired installation<select name="agent_installation_id" required>{setup.installations.filter((item) => item.pairing_state === "PAIRED").map((item) => <option key={item.agent_installation_id} value={item.agent_installation_id}>{item.agent_installation_id}</option>)}</select></label><label>Registered camera<select name="camera_id" required>{setup.cameras.map((camera) => <option key={camera.camera_id} value={camera.camera_id}>{camera.display_name}</option>)}</select></label><button disabled={busy || !setup.installations.some((item) => item.pairing_state === "PAIRED") || setup.cameras.length === 0} type="submit">Request bounded source test</button></form>{setupOperations.length === 0 ? <p>No live camera setup operation is recorded for this facility.</p> : <ul className="camera-list">{setupOperations.map((view) => {
          const facts = sourceTestFacts(view);
          const grant = snapshotPlaybackGrants.find((item) => item.operationId === view.operationId);
          const result = view.response?.result;
          const sourceSucceeded = sourceTestIsFresh(view, setupNowMilliseconds);
          const sourceExpired = view.kind === "source_test"
            && view.response?.status === "SUCCEEDED"
            && !sourceSucceeded;
          const snapshotVerified = view.kind === "setup_snapshot" && view.response?.status === "SUCCEEDED";
          const pending = isPendingSetupOperation(view);
          const retryableSubmission = view.response === undefined && view.error !== undefined;
          return <li key={view.operationId}><div><strong>{view.kind === "source_test" ? "Source test" : "Setup snapshot"} · {setupOperationLabel(view)}</strong><span>{view.agentInstallationId} · {view.cameraId}</span><span>{view.operationId}</span>{view.response?.completed_at !== null && view.response?.completed_at !== undefined ? <span>Completed {formatTime(view.response.completed_at)}</span> : null}</div>{facts !== undefined && facts !== null ? <p>Safe source facts: {facts.codec} · {facts.frame_space.width}×{facts.frame_space.height} · {facts.sampled_frame_count} sampled frames · {facts.sampled_cadence_milliseconds} ms cadence.</p> : null}{sourceExpired ? <p className="notice">The snapshot window expired. Request a new bounded source test.</p> : null}{result?.diagnostics?.length ? <p>Safe diagnostic: {result.diagnostics.map((diagnostic) => diagnostic.code).join(", ")}</p> : null}{result?.error !== null && result?.error !== undefined ? <p>Safe result: {result.error.code}</p> : null}{view.error !== undefined ? <p className="notice" role="status">{view.error}</p> : null}{pending ? <div className="setup-actions"><button className="secondary" disabled={busy} onClick={() => void refreshSetupOperation(view)} type="button">Refresh operation status</button><button className="secondary" disabled={busy} onClick={() => void requestSetupOperation(view)} type="button">Retry same request</button><button className="danger" disabled={busy} onClick={() => void onCancelSetupOperation(view)} type="button">Cancel pending operation</button></div> : null}{retryableSubmission ? <button className="secondary" disabled={busy} onClick={() => void requestSetupOperation(view)} type="button">Retry same request</button> : null}{sourceSucceeded ? <button disabled={busy} onClick={() => void onRequestSetupSnapshot(view)} type="button">Request one setup snapshot</button> : null}{snapshotVerified ? <div className="setup-actions"><button disabled={busy} onClick={() => void onRequestSnapshotPlaybackGrant(view)} type="button">View verified setup snapshot</button>{grant !== undefined ? <div className="verified-snapshot"><p>Verified snapshot grant expires {formatTime(grant.expiresAt)}.</p><img alt="Verified setup snapshot" onError={() => { setLoadedSnapshotOperationIds((current) => current.filter((item) => item !== view.operationId)); setSnapshotPlaybackGrants((current) => current.filter((item) => item.operationId !== view.operationId)); setStatus("The verified setup snapshot grant expired or is unavailable."); }} src={grant.url} /></div> : null}</div> : null}</li>;
        })}</ul>}</section>
        <section className="panel">
          <h2>Zone profiles and W-SAF-004 confirmation</h2>
          <p>Create a named-zone profile only from a verified setup snapshot. Geometry uses that snapshot’s exact frame coordinates and is validated by the server. A profile, procedure confirmation, and PAUSED live-shadow publication are separate auditable actions.</p>
          <div className="profile-workflow">
            {setupOperations.filter((view) => view.kind === "setup_snapshot" && view.response?.status === "SUCCEEDED").map((snapshot) => {
              const source = sourceTestForSnapshot(snapshot);
              const facts = source === undefined ? undefined : sourceTestFacts(source);
              return <div className="profile-card" key={snapshot.operationId}>
                <h3>Verified snapshot {snapshot.operationId}</h3>
                <p>{facts === undefined || facts === null ? "Source-test frame facts are unavailable in this browser session." : `Frame space: ${facts.frame_space.width}×${facts.frame_space.height}.`}</p>
                <div className="setup-actions">
                  <button className="secondary" disabled={busy} onClick={() => void onRequestSnapshotPlaybackGrant(snapshot)} type="button">View verified setup snapshot</button>
                  <button disabled={busy || facts === undefined || facts === null} onClick={() => startProfileDraft(snapshot)} type="button">Create named-zone profile</button>
                </div>
              </div>;
            })}
            {setupOperations.every((view) => view.kind !== "setup_snapshot" || view.response?.status !== "SUCCEEDED") ? <p>No verified setup snapshot is available in this browser session.</p> : null}
          </div>
          {profileDraft !== undefined ? <div className="profile-editor">
            <h3>Draw profile for {profileDraft.frameWidth}×{profileDraft.frameHeight} frame</h3>
            <p>Trace each boundary in order around its outside edge, either clockwise or counter-clockwise. Click the image to add points, finish the boundary when it looks right, and drag any numbered point to adjust it. Labelled coordinate fields remain available for keyboard access.</p>
            <label>Immutable profile identifier<input maxLength={128} onChange={(event) => setProfileDraft((current) => current === undefined ? current : { ...current, locationProfileId: event.target.value })} readOnly={profileDraft.profileIdentityLocked} value={profileDraft.locationProfileId} /></label>
            {profileDraft.profileIdentityLocked ? <p>This camera’s established profile identity is reused automatically for the new immutable revision.</p> : null}
            {draftSnapshotGrant !== undefined ? <>
              <svg
                aria-busy={!draftSnapshotLoaded}
                aria-label="Verified setup snapshot zone drawing"
                className="zone-drawing"
                data-drawing-disabled={!draftSnapshotLoaded}
                onClick={(event) => {
                  if (draftSnapshotLoaded && activeDraftZoneId !== undefined && profilePointDrag.current === undefined) {
                    onProfileDrawingClick(event, activeDraftZoneId);
                  }
                }}
                onPointerCancel={endProfilePointDrag}
                onPointerLeave={() => { if (profilePointDrag.current === undefined) setProfilePointerPoint(undefined); }}
                onPointerMove={onProfileDrawingPointerMove}
                onPointerUp={endProfilePointDrag}
                role="img"
                viewBox={`0 0 ${profileDraft.frameWidth} ${profileDraft.frameHeight}`}
              >
                <image aria-hidden="true" height={profileDraft.frameHeight} href={draftSnapshotGrant.url} onError={() => { setLoadedSnapshotOperationIds((current) => current.filter((item) => item !== profileDraft.setupSnapshotOperationId)); setSnapshotPlaybackGrants((current) => current.filter((item) => item.operationId !== profileDraft.setupSnapshotOperationId)); setStatus("The verified setup snapshot grant expired or is unavailable."); }} onLoad={() => setLoadedSnapshotOperationIds((current) => current.includes(profileDraft.setupSnapshotOperationId) ? current : [...current, profileDraft.setupSnapshotOperationId])} width={profileDraft.frameWidth} />
                {profileDraft.zones.map((zone, zoneIndex) => {
                  const points = zone.polygon.map((point) => `${point.x},${point.y}`).join(" ");
                  const active = zone.zoneId === activeDraftZoneId;
                  const lastPoint = zone.polygon.at(-1);
                  return <g className={`zone-shape${active ? " active-zone" : ""}`} key={zone.zoneId}>
                    {zone.isClosed
                      ? <polygon points={points} />
                      : <polyline points={points} />}
                    {active && !zone.isClosed && lastPoint !== undefined && profilePointerPoint !== undefined
                      ? <line
                        className={`zone-preview-line${profilePreviewIssue === undefined ? "" : " invalid"}`}
                        x1={lastPoint.x}
                        x2={profilePointerPoint.x}
                        y1={lastPoint.y}
                        y2={profilePointerPoint.y}
                      />
                      : null}
                    {zone.polygon.map((point, pointIndex) => <g className="zone-point" key={`${zone.zoneId}-${pointIndex}`}>
                      <circle
                        aria-label={`Zone ${zoneIndex + 1}, point ${pointIndex + 1}`}
                        cx={point.x}
                        cy={point.y}
                        onClick={(event) => event.stopPropagation()}
                        onPointerDown={(event) => onProfilePointPointerDown(event, zone.zoneId, pointIndex)}
                        r={profilePointRadius}
                        role="img"
                      />
                      <text
                        aria-hidden="true"
                        fontSize={profilePointRadius * 0.95}
                        textAnchor="middle"
                        x={point.x}
                        y={point.y + profilePointRadius * 0.34}
                      >{pointIndex + 1}</text>
                    </g>)}
                  </g>;
                })}
              </svg>
              {!draftSnapshotLoaded ? <p className="notice" role="status">Wait for the verified snapshot to finish loading before drawing.</p> : null}
            </> : <p className="notice" role="status">Request a fresh verified snapshot playback grant to see the drawing surface. Existing draft coordinates remain in this browser only.</p>}
            {profilePreviewIssue !== undefined
              ? <p className="zone-drawing-message invalid" role="status">{zoneGeometryMessage(profilePreviewIssue)}</p>
              : profileDrawingMessage !== undefined
                ? <p className="zone-drawing-message" role="status">{profileDrawingMessage}</p>
                : null}
            <div className="zone-list">{profileDraft.zones.map((zone, zoneIndex) => <fieldset className="zone-editor" key={zone.zoneId}>
              <legend>Zone {zoneIndex + 1}</legend>
              <p><strong>Boundary: {zone.isClosed ? "Finished" : `Open · ${zone.polygon.length} point${zone.polygon.length === 1 ? "" : "s"}`}</strong></p>
              <label>Zone name<input maxLength={128} onChange={(event) => updateProfileDraftZone(zone.zoneId, { name: event.target.value })} value={zone.name} /></label>
              <label>Purpose<select onChange={(event) => updateProfileDraftZone(zone.zoneId, { purpose: event.target.value as ZoneDraft["purpose"] })} value={zone.purpose}><option value="arrival">Arrival</option><option value="dock">Dock</option><option value="staging">Staging</option><option value="restricted">Restricted</option><option value="aisle">Aisle</option><option value="exit">Exit</option><option value="other">Other</option></select></label>
              <div className="setup-actions">
                <button className="secondary" onClick={() => { setActiveDraftZoneId(zone.zoneId); setProfilePointerPoint(undefined); setProfileDrawingMessage(undefined); }} type="button">{zone.zoneId === activeDraftZoneId ? "Selected drawing zone" : "Select drawing zone"}</button>
                {zone.isClosed
                  ? <button className="secondary" disabled={busy} onClick={() => reopenProfileZone(zone.zoneId)} type="button">Reopen zone</button>
                  : <button disabled={busy || zone.polygon.length < 3} onClick={() => finishProfileZone(zone.zoneId)} type="button">Finish zone</button>}
                <button className="secondary" disabled={busy || zone.polygon.length === 0} onClick={() => undoProfilePoint(zone.zoneId)} type="button">Undo last point</button>
                <button className="secondary" disabled={busy || zone.polygon.length === 0} onClick={() => clearProfileZone(zone.zoneId)} type="button">Clear zone</button>
                {profileDraft.zones.length > 1 ? <button className="danger" onClick={() => removeProfileZone(zone.zoneId)} type="button">Remove zone</button> : null}
              </div>
              <p>Drag a numbered point on the image to adjust it. A change that crosses another line is blocked.</p>
              <form className="point-form" onSubmit={(event) => onAddProfilePoint(event, zone.zoneId)}>
                <label>X pixel<input disabled={zone.isClosed} inputMode="decimal" max={profileDraft.frameWidth} min="0" name="x" required step="any" type="number" /></label>
                <label>Y pixel<input disabled={zone.isClosed} inputMode="decimal" max={profileDraft.frameHeight} min="0" name="y" required step="any" type="number" /></label>
                <button className="secondary" disabled={zone.isClosed || zone.polygon.length >= 64} type="submit">Add point coordinates</button>
              </form>
              <ol className="zone-point-list">{zone.polygon.map((point, pointIndex) => <li key={`${zone.zoneId}-${pointIndex}`}><span>Point {pointIndex + 1}: {point.x}, {point.y}</span><button className="secondary" onClick={() => removeProfilePoint(zone.zoneId, pointIndex)} type="button">Remove point</button></li>)}</ol>
            </fieldset>)}</div>
            <div className="setup-actions"><button className="secondary" disabled={busy || profileDraft.zones.length >= 32} onClick={addProfileZone} type="button">Add named zone</button><button disabled={busy || !profileCanSave} onClick={() => void onSaveLocationProfile()} type="button">Save immutable zone profile</button><button className="secondary" disabled={busy} onClick={() => { setProfileDraft(undefined); setActiveDraftZoneId(undefined); setProfileDrawingMessage(undefined); setProfilePointerPoint(undefined); profilePointDrag.current = undefined; }} type="button">Discard draft</button></div>
          </div> : null}
          <div className="profile-history">
            <h3>Immutable profile history</h3>
            {setup.cameras.map((camera) => (
              <div className="profile-card" key={camera.camera_id}>
                <h4>{camera.display_name}</h4>
                {(state.locationProfiles[camera.camera_id] ?? []).map((profile) => {
                  const changedFrame = profileHasChangedFrame(profile);
                  return (
                    <div className="profile-version" key={`${profile.location_profile_id}-${profile.version}`}>
                      <strong>{profile.location_profile_id} v{profile.version}</strong>
                      <span>{profile.frame_width}×{profile.frame_height} · {profile.content.zones.length} named zone(s)</span>
                      <span>Snapshot operation {profile.setup_snapshot_operation_id}</span>
                      {changedFrame ? <p className="notice" role="status">A newer source test has a different frame size. This profile cannot be reused; create a new profile.</p> : null}
                      <div className="live-shadow-actions">
                        {setup.installations.filter((installation) => installation.pairing_state === "PAIRED").map((installation) => {
                          const flow = liveShadowFlows.find((item) => item.agentInstallationId === installation.agent_installation_id && item.profile.location_profile_id === profile.location_profile_id && item.profile.version === profile.version);
                          return (
                            <div className="configuration-flow" key={installation.agent_installation_id}>
                              <p>Installation {installation.agent_installation_id}</p>
                              {flow?.preview === undefined
                                ? <button disabled={busy || changedFrame || camera.credential === null} onClick={() => void onPreviewLiveShadow(installation.agent_installation_id, profile)} type="button">Preview W-SAF-004 configuration</button>
                                : <>
                                  <p className="preview-text">{flow.preview.text}</p>
                                  <p>Semantic digest {flow.preview.semantic_digest}</p>
                                  {flow.confirmation === undefined
                                    ? <button disabled={busy} onClick={() => void onConfirmLiveShadow(flow)} type="button">Confirm exact W-SAF-004 configuration</button>
                                    : flow.published === undefined
                                      ? <>
                                        <p>Confirmed {formatTime(flow.confirmation.confirmed_at)}. Publication remains a separate action.</p>
                                        <button disabled={busy} onClick={() => void onPublishLiveShadow(flow)} type="button">Publish confirmed PAUSED configuration</button>
                                      </>
                                      : <p>Published PAUSED configuration v{flow.published.bundle.configuration_version}. Start remains a separate later action.</p>}
                                </>}
                              {flow?.error !== undefined ? <p className="notice" role="status">{flow.error}</p> : null}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            ))}
            {setup.cameras.every((camera) => (state.locationProfiles[camera.camera_id] ?? []).length === 0) ? <p>No immutable location profile has been created for this facility.</p> : null}
          </div>
          <div className="profile-history"><h3>Live-shadow publication history</h3>{setup.installations.map((installation) => <div className="profile-card" key={installation.agent_installation_id}><h4>{installation.agent_installation_id}</h4><ul className="setup-list">{(state.liveShadowConfigurations[installation.agent_installation_id] ?? []).map((configuration) => <li key={configuration.bundle.configuration_bundle_id}><div><strong>v{configuration.bundle.configuration_version} · requested {configuration.bundle.desired_state}</strong><span>{configuration.bundle.semantic_configuration.location_profile.location_profile_id} v{configuration.bundle.semantic_configuration.location_profile.version}</span><span>Confirmed {formatTime(configuration.bundle.confirmation.confirmed_at)} · published {formatTime(configuration.published_at)}</span></div></li>)}</ul>{(state.liveShadowConfigurations[installation.agent_installation_id] ?? []).length === 0 ? <p>No live-shadow configuration is published for this installation.</p> : null}</div>)}</div>
        </section>
        <section className="panel">
          <h2>Live camera operations and coverage</h2>
          <p>These are server-derived, scoped edge observations. A browser request changes only desired state; it is never monitoring until the edge acknowledges SHADOW and reports MONITORING. This page neither connects to a camera nor displays live video.</p>
          {state.liveOperations.length === 0 ? <p>Publish a confirmed PAUSED live-shadow configuration before an operation state can be read.</p> : <div className="profile-history">{state.liveOperations.map((view) => {
            const configuration = state.liveShadowConfigurations[view.agentInstallationId]?.[0];
            const operation = view.operation;
            const startControl = liveShadowControls.find((item) => item.agentInstallationId === view.agentInstallationId && item.cameraId === view.cameraId && item.desiredState === "SHADOW");
            const pauseControl = liveShadowControls.find((item) => item.agentInstallationId === view.agentInstallationId && item.cameraId === view.cameraId && item.desiredState === "PAUSED");
            const startControlPending = startControl !== undefined && liveControlNeedsRefresh(
              startControl,
              state.liveShadowConfigurations,
              state.liveOperations,
            );
            const pauseControlPending = pauseControl !== undefined && liveControlNeedsRefresh(
              pauseControl,
              state.liveShadowConfigurations,
              state.liveOperations,
            );
            const observedExplanation = operation === undefined ? undefined : observedStateExplanation(operation.observation.observed_state);
            return <div className="profile-card" key={`${view.agentInstallationId}-${view.cameraId}`}>
              <h3>Camera {view.cameraId}</h3>
              <p>Installation {view.agentInstallationId}</p>
              {configuration !== undefined ? <p>Selected configuration: v{configuration.bundle.configuration_version} · profile {configuration.bundle.semantic_configuration.location_profile.location_profile_id} v{configuration.bundle.semantic_configuration.location_profile.version} · desired {configuration.bundle.desired_state}.</p> : null}
              <p><strong>{operationSummary(operation, view.operationMissing ?? false)}</strong></p>
              {operation === undefined ? null : <>
                <p>Requested state: {operation.observation.requested_state} · edge acknowledgement: {operation.observation.acknowledged_state ?? "not yet acknowledged"} · observed camera state: {operation.observation.observed_state}.</p>
                <p>Observation {formatTime(operation.observation.observed_at)} · received {formatTime(operation.received_at)} · freshness {operation.freshness} · stream session {operation.observation.stream_session_id ?? "none"}.</p>
                <p>Configuration provenance: {operation.observation.configuration_bundle_id ?? "unavailable"} · {operation.location_profile.location_profile_id} v{operation.location_profile.version}.</p>
                {operation.clock_safety === "UNTRUSTED" ? <p className="notice" role="status">Clock safety is UNTRUSTED. The edge must not treat event time as trusted until it recovers.</p> : <p>Clock safety: TRUSTED.</p>}
                {observedExplanation !== undefined ? <p className="notice" role="status">{observedExplanation}</p> : null}
                {operation.error_code !== null ? <p className="notice" role="status">Safe operation error: {operation.error_code}.</p> : null}
                {operation.observation.error !== null && operation.observation.error !== undefined ? <p className="notice" role="status">Safe edge error: {operation.observation.error.code}.</p> : null}
                {operation.open_gap !== null ? <p className="notice" role="status">Open coverage gap since {formatTime(operation.open_gap.gap.started_at)}: {operation.open_gap.gap.reason}. No normal coverage is displayed for this interval.</p> : null}
              </>}
              {view.operationError !== undefined ? <p className="notice" role="status">Operation read unavailable: {view.operationError}</p> : null}
              <div className="setup-actions">
                <button className="secondary" disabled={busy} onClick={() => void refreshSetupSafely()} type="button">Refresh operation and coverage</button>
                <button disabled={busy || configuration?.bundle.desired_state === "SHADOW"} onClick={() => void onRequestLiveShadowControl(view.agentInstallationId, view.cameraId, "SHADOW")} type="button">Request SHADOW start</button>
                <button className="danger" disabled={busy || configuration?.bundle.desired_state === "PAUSED"} onClick={() => void onRequestLiveShadowControl(view.agentInstallationId, view.cameraId, "PAUSED")} type="button">Request PAUSED state</button>
              </div>
              <p>PAUSED is deliberate and never auto-resumes. A separate audited SHADOW start request is required after recovery.</p>
              {startControl?.response !== undefined && startControlPending ? <p>SHADOW request {startControl.operationId} was accepted as configuration v{startControl.response.bundle.configuration_version}; waiting for edge acknowledgement.</p> : null}
              {pauseControl?.response !== undefined && pauseControlPending ? <p>PAUSED request {pauseControl.operationId} was accepted as configuration v{pauseControl.response.bundle.configuration_version}; waiting for edge acknowledgement.</p> : null}
              {[startControl, pauseControl].filter((item): item is LiveShadowControlView => item !== undefined && item.error !== undefined).map((control) => <div className="setup-actions" key={control.operationId}><p className="notice" role="status">{control.desiredState} request unavailable: {control.error}</p><button className="secondary" disabled={busy} onClick={() => void onRequestLiveShadowControl(control.agentInstallationId, control.cameraId, control.desiredState, control)} type="button">Retry same {control.desiredState} request</button></div>)}
              <h4>Explicit coverage gaps</h4>
              {view.gaps.length === 0 ? <p>No recorded coverage gaps are available. This does not imply normal coverage without a current acknowledged MONITORING observation.</p> : <ul className="setup-list">{view.gaps.map((gap) => <li key={gap.gap_operation_id}><div><strong>{gap.gap.ended_at === null || gap.gap.ended_at === undefined ? "Open gap" : "Closed gap"} · {gap.gap.reason}</strong><span>Started {formatTime(gap.gap.started_at)} · ended {gap.gap.ended_at === null || gap.gap.ended_at === undefined ? "not yet ended" : formatTime(gap.gap.ended_at)}</span><span>Prior stream session {gap.gap.prior_stream_session_id ?? "none"}</span></div></li>)}</ul>}
              {view.gapsError !== undefined ? <p className="notice" role="status">Coverage-gap history unavailable: {view.gapsError}</p> : null}
            </div>;
          })}</div>}
        </section>
        <section className="panel">
          <h2>Verified event review and one-camera report</h2>
          <p>Review only verified, retained event evidence through a short-lived exact-version grant. This is not a live-camera view: original events and configurations remain immutable, and the report does not make a model-performance, capacity, compliance, or activation claim.</p>
          {state.liveReviews.length === 0 ? <p>Publish a confirmed live-shadow configuration before a scoped review queue and report can be read.</p> : <div className="profile-history">{state.liveReviews.map((view) => {
            const verifiedCandidates = view.candidates.filter((candidate) => candidate.evidence_state === "VERIFIED");
            return <div className="profile-card" key={`${view.cameraId}-${view.procedureId}`}>
              <h3>Camera {view.cameraId} · {view.procedureId}</h3>
              {view.report === undefined ? null : <>
                <p>{view.report.interpretation}</p>
                <p>Review denominator: {view.report.candidate_count} candidate(s) · {view.report.reviewed_count} reviewed · {view.report.unreviewed_count} unreviewed.</p>
                <p>Evidence state: {view.report.verified_evidence_count} verified · {view.report.awaiting_evidence_count} awaiting evidence · {view.report.failed_evidence_count} failed evidence.</p>
                {view.report.failed_evidence_reasons.length === 0 ? null : <>
                  <p>Bounded failed-evidence reasons:</p>
                  <ul className="setup-list">{view.report.failed_evidence_reasons.map((reason) => <li key={reason.failure_code ?? "UNSPECIFIED"}><div><strong>{reason.failure_code ?? "UNSPECIFIED"} · {reason.count} {reason.count === 1 ? "candidate" : "candidates"}</strong></div></li>)}</ul>
                </>}
              </>}
              {view.reportError !== undefined ? <p className="notice" role="status">Review report unavailable: {view.reportError}</p> : null}
              <h4>Verified evidence eligible for review</h4>
              {verifiedCandidates.length === 0 ? <p>No verified retained event evidence is currently eligible for review.</p> : <div className="profile-workflow">{verifiedCandidates.map((candidate) => {
                const draft = reviewDraftFor(candidate.camera_id, candidate.event_id);
                const playbackGrant = reviewPlaybackGrants.find((item) => item.eventId === candidate.event_id);
                const priorReview = view.history.find((item) => item.event_id === candidate.event_id);
                return <div className="profile-card" key={candidate.event_id}>
                  <h5>Event {candidate.event_id}</h5>
                  <p>Verified evidence {candidate.evidence_id} · occurred {formatTime(candidate.occurred_at)} · severity {candidate.severity}.</p>
                  <p>Immutable provenance: session {candidate.stream_session_id} · configuration {candidate.configuration_bundle_id} · confirmation {candidate.confirmation_operation_id} · profile {candidate.location_profile_id} v{candidate.location_profile_version} · zone {candidate.zone_id}.</p>
                  <p>Procedure v{candidate.procedure_version} · template {candidate.template_id} · entity {candidate.entity_category} · rule {candidate.rule_text}.</p>
                  <button className="secondary" disabled={busy} onClick={() => void onRequestLiveReviewPlayback(candidate)} type="button">View verified event evidence</button>
                  {playbackGrant !== undefined ? <div className="verified-event-evidence"><p>Exact evidence grant expires {formatTime(playbackGrant.expiresAt)}.</p><video aria-label="Verified event evidence" controls preload="metadata" onError={() => { setReviewPlaybackGrants((current) => current.filter((item) => item.eventId !== candidate.event_id)); setStatus("The verified event evidence grant expired, was revoked, or is unavailable."); }} src={playbackGrant.url} /></div> : null}
                  {candidate.reviewed ? <p>Already reviewed. The immutable result is shown in the append-only review history below{priorReview === undefined ? "." : ` as ${priorReview.primary_label}.`}</p> : <form className="form" onSubmit={(event) => void onSubmitLiveReview(event, candidate.camera_id, candidate.event_id)}>
                    <label>Review result<select aria-label={`Review result for ${candidate.event_id}`} disabled={busy} onChange={(event) => updateReviewDraft(candidate.camera_id, candidate.event_id, { primaryLabel: event.target.value as PrimaryLabel, incorrectCause: event.target.value === "INCORRECT" ? draft.incorrectCause : undefined })} value={draft.primaryLabel}><option value="CORRECT">Correct</option><option value="INCORRECT">Incorrect</option></select></label>
                    {draft.primaryLabel === "INCORRECT" ? <label>Incorrect cause<select aria-label={`Incorrect cause for ${candidate.event_id}`} disabled={busy} onChange={(event) => updateReviewDraft(candidate.camera_id, candidate.event_id, { incorrectCause: event.target.value === "" ? undefined : event.target.value as IncorrectCause })} required value={draft.incorrectCause ?? ""}><option value="">Select one cause</option><option value="WRONG_BOUNDARY">Wrong boundary</option><option value="VALID_EXCEPTION">Valid exception</option><option value="NOT_OBSERVABLE">Not observable</option><option value="MODEL_ERROR">Model error</option></select></label> : null}
                    <label>Optional plain-text note<textarea aria-label={`Review note for ${candidate.event_id}`} disabled={busy} maxLength={2000} onChange={(event) => updateReviewDraft(candidate.camera_id, candidate.event_id, { note: event.target.value })} value={draft.note} /></label>
                    <button disabled={busy} type="submit">Submit immutable review</button>
                    {draft.response !== undefined ? <p role="status">Review {draft.response.review_operation_id} recorded {formatTime(draft.response.reviewed_at)}.</p> : null}
                    {draft.error !== undefined ? <p className="notice" role="status">{draft.error}{draft.operationId !== undefined ? " Retry the unchanged review to preserve its operation identity." : ""}</p> : null}
                    {draft.error !== undefined && draft.operationId !== undefined ? <button className="secondary" disabled={busy} type="submit">Retry same immutable review</button> : null}
                  </form>}
                </div>;
              })}</div>}
              {view.candidatesError !== undefined ? <p className="notice" role="status">Review queue unavailable: {view.candidatesError}</p> : null}
              <h4>Append-only review history</h4>
              {view.history.length === 0 ? <p>No immutable review result is recorded for this scoped procedure.</p> : <ul className="setup-list">{view.history.map((review) => <li key={review.review_operation_id}><div><strong>{review.primary_label}{review.incorrect_cause === null ? "" : ` · ${review.incorrect_cause}`}</strong><span>Event {review.event_id} · evidence {review.evidence_id}</span><span>Reviewed {formatTime(review.reviewed_at)} · {review.review_operation_id}</span>{review.note === null ? null : <span>Note: {review.note}</span>}</div></li>)}</ul>}
              {view.historyError !== undefined ? <p className="notice" role="status">Review history unavailable: {view.historyError}</p> : null}
              <h4>Explicit coverage gaps included in this report</h4>
              {view.report === undefined || view.report.coverage_gaps.length === 0 ? <p>No reportable coverage gaps are available. This does not remove the report’s unreviewed or evidence-state denominators.</p> : <ul className="setup-list">{view.report.coverage_gaps.map((gap) => <li key={gap.gap_operation_id}><div><strong>{gap.ended_at === null ? "Open gap" : "Closed gap"} · {gap.reason}</strong><span>Started {formatTime(gap.started_at)} · ended {gap.ended_at === null ? "not yet ended" : formatTime(gap.ended_at)}</span></div></li>)}</ul>}
              <button className="secondary" disabled={busy} onClick={() => void refreshSetupSafely()} type="button">Refresh review queue and report</button>
            </div>;
          })}</div>}
        </section>
        <section className="panel"><h2>Non-live configuration</h2><p>Publish immutable Phase 1 configuration only. Published state is not edge-active until the exact agent acknowledgement arrives.</p><form className="form" onSubmit={onPublishConfiguration}><label>Paired installation<select name="agent_installation_id" required>{setup.installations.filter((item) => item.pairing_state === "PAIRED").map((item) => <option key={item.agent_installation_id} value={item.agent_installation_id}>{item.agent_installation_id}</option>)}</select></label><fieldset><legend>Cameras</legend>{setup.cameras.map((camera) => <label key={camera.camera_id}><input name="camera_id" type="checkbox" value={camera.camera_id} />{camera.display_name}</label>)}</fieldset><fieldset><legend>Active credential references</legend>{setup.cameras.filter((camera) => camera.credential !== null).map((camera) => <label key={camera.camera_id}><input name="credential_id" type="checkbox" value={camera.credential?.credential_id} />{camera.display_name} · {camera.credential?.credential_id}</label>)}</fieldset><button disabled={busy || !setup.installations.some((item) => item.pairing_state === "PAIRED")} type="submit">Publish non-live bundle</button></form>{state.configuration.map((configuration) => <div className="operations-item" key={configuration.agent_installation_id}><h3>{configuration.agent_installation_id}</h3><p>Desired: {configuration.selected_bundle_id ?? "none"} · {configuration.delivery_status ?? "not published"} · acknowledgement: {configuration.application_status ?? "pending"}</p><p>Stale acknowledgements: {configuration.stale_acknowledgement_count}</p><ul className="setup-list">{configuration.bundles.map((bundle) => <li key={bundle.configuration_bundle_id}><div><strong>v{bundle.configuration_version}{bundle.is_selected ? " · selected" : ""}</strong><span>{bundle.configuration_bundle_id}</span><span>{bundle.content_digest}</span></div>{bundle.is_rollback_eligible ? <button disabled={busy} onClick={() => void onRollbackConfiguration(configuration.agent_installation_id, bundle.configuration_bundle_id)} type="button">Rollback to this applied bundle</button> : null}</li>)}</ul></div>)}</section>
        <section className="panel"><h2>Agent platform health</h2><p>These are current agent/platform facts, not a claim that a camera stream is connected.</p><ul className="setup-list">{state.health.map((item) => <li key={item.agent_installation_id}><div><strong>{item.health_state} · {item.pairing_state}</strong><span>{item.agent_installation_id} · pending outbox {item.outbox.pending_count ?? "unknown"} · quarantine {item.outbox.quarantine_count ?? "unknown"}</span><span>Last observed {item.last_observed_at === null ? "never" : formatTime(item.last_observed_at)}</span></div></li>)}</ul>{state.health.length === 0 ? <p>No agent health observations are available.</p> : null}</section>
        <section className="panel"><h2>Facility audit history</h2><ul className="setup-list">{state.audit.map((record) => <li key={record.operation_id}><div><strong>{record.action} · {record.result}</strong><span>{record.resource_type} · {record.resource_id}</span><span>{formatTime(record.occurred_at)}</span></div></li>)}</ul>{state.audit.length === 0 ? <p>No permitted audit records are available.</p> : null}</section>
      </>}
      {status !== undefined ? <p className="notice" role="status">{status}</p> : null}
    </main>
  );
}
