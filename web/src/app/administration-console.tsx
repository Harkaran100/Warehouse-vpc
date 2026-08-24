"use client";

/* eslint-disable @next/next/no-img-element -- Exact version-specific evidence grants must not pass through an image proxy. */

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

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
  type ConfigurationOperationsResponse,
  type CreatedPairingChallengeResponse,
  type FacilityResponse,
  type FacilitySetupResponse,
  type PlatformHealthResponse,
} from "../generated/human-api";

type ConsoleState = {
  readonly facilities: FacilityResponse[];
  readonly organizations: AdministrationOrganizationResponse[];
  readonly selectedFacilityId: string;
  readonly selectedOrganizationId: string;
  readonly setup: FacilitySetupResponse | undefined;
  readonly configuration: readonly ConfigurationOperationsResponse[];
  readonly health: readonly PlatformHealthResponse[];
  readonly audit: readonly AuditRecordResponse[];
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

function safeMessage(error: unknown): string {
  if (typeof error === "object" && error !== null && "message" in error) {
    const message = (error as { message?: unknown }).message;
    if (typeof message === "string") {
      return message;
    }
  }
  return "The request could not be completed. Please try again.";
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
  return view.response === undefined || view.response.status === "PENDING";
}

function sourceTestFacts(view: SetupOperationView) {
  const result = view.response?.result;
  return result !== null && result !== undefined && "facts" in result ? result.facts : undefined;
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
  const [oneTimeChallenge, setOneTimeChallenge] = useState<CreatedPairingChallengeResponse>();
  const [setupOperations, setSetupOperations] = useState<readonly SetupOperationView[]>([]);
  const [snapshotPlaybackGrants, setSnapshotPlaybackGrants] = useState<
    readonly SnapshotPlaybackGrant[]
  >([]);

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
    const selectedOrganization = selectedOrganizationId ?? organizations[0]?.organization_id;
    const facilities = selectedOrganization === undefined
      ? []
      : await DefaultService.listAuthorizedFacilities({ organizationId: selectedOrganization });
    const selectedFacility = selectedFacilityId ?? facilities[0]?.facility_id;
    const setup = selectedOrganization === undefined || selectedFacility === undefined
      ? undefined
      : await DefaultService.getFacilitySetup({ organizationId: selectedOrganization, facilityId: selectedFacility });
    const installations = setup?.installations ?? [];
    const [health, audit, configuration] = selectedOrganization === undefined || selectedFacility === undefined
      ? [[], [], []] as const
      : await Promise.all([
        DefaultService.listFacilityPlatformHealth({ organizationId: selectedOrganization, facilityId: selectedFacility }),
        DefaultService.listFacilityAudit({ organizationId: selectedOrganization, facilityId: selectedFacility, limit: 50 }),
        Promise.all(installations.map((installation) => DefaultService.getAgentConfigurationOperations({
          organizationId: selectedOrganization,
          facilityId: selectedFacility,
          agentInstallationId: installation.agent_installation_id,
        }))),
      ]);
    setState({
      facilities,
      organizations,
      selectedOrganizationId: selectedOrganization ?? "",
      selectedFacilityId: selectedFacility ?? "",
      setup,
      configuration,
      health,
      audit,
    });
  }

  async function refreshSetup(): Promise<void> {
    if (state === undefined) {
      return;
    }
    await loadConsole(state.selectedOrganizationId, state.selectedFacilityId);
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
      const message = safeMessage(error);
      replaceSetupOperation({ ...view, error: message });
      setStatus(message);
    }
  }

  const refreshSetupOperation = useCallback(async (view: SetupOperationView): Promise<void> => {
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
      replaceSetupOperation({ ...view, error: safeMessage(error) });
    }
  }, [replaceSetupOperation, state]);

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
      const message = safeMessage(error);
      replaceSetupOperation({ ...view, error: message });
      setStatus(message);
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
    try {
      const grant = await DefaultService.createCameraSetupSnapshotPlaybackGrant({
        organizationId: state.selectedOrganizationId,
        facilityId: state.selectedFacilityId,
        agentInstallationId: view.agentInstallationId,
        cameraId: view.cameraId,
        operationId: view.operationId,
      });
      setSnapshotPlaybackGrants((current) => [
        ...current.filter((item) => item.operationId !== view.operationId),
        { operationId: view.operationId, expiresAt: grant.expires_at, url: grant.url },
      ]);
    } catch {
      setStatus("The verified setup snapshot is unavailable or its playback grant has expired.");
      setSnapshotPlaybackGrants((current) => current.filter((item) => item.operationId !== view.operationId));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (state === undefined) return;
    const pending = setupOperations.filter(isPendingSetupOperation);
    if (pending.length === 0) return;
    const timer = window.setTimeout(() => {
      void Promise.all(pending.map((view) => refreshSetupOperation(view)));
    }, 3_000);
    return () => window.clearTimeout(timer);
  }, [refreshSetupOperation, setupOperations, state]);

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
    }, Math.max(0, nextExpiry - Date.now()) + 100);
    return () => window.clearTimeout(timer);
  }, [snapshotPlaybackGrants]);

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
      await session.signIn(email, password);
      await loadConsole();
    } catch (error) {
      setStatus(safeMessage(error));
      session.signOut();
    } finally {
      setBusy(false);
    }
  }

  async function selectOrganization(organizationId: string): Promise<void> {
    setBusy(true);
    setStatus(undefined);
    setOneTimeChallenge(undefined);
    setSetupOperations([]);
    setSnapshotPlaybackGrants([]);
    try {
      await loadConsole(organizationId);
    } catch (error) {
      setStatus(safeMessage(error));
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
    setSetupOperations([]);
    setSnapshotPlaybackGrants([]);
    try {
      await loadConsole(state.selectedOrganizationId, facilityId);
    } catch (error) {
      setStatus(safeMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function onCreateFacility(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedOrganizationId === "") {
      return;
    }
    const form = new FormData(event.currentTarget);
    const displayName = form.get("display_name");
    const timeZone = form.get("time_zone");
    if (typeof displayName !== "string" || typeof timeZone !== "string") {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      await DefaultService.createFacility({
        organizationId: state.selectedOrganizationId,
        requestBody: { display_name: displayName, time_zone: timeZone },
      });
      event.currentTarget.reset();
      await loadConsole(state.selectedOrganizationId);
    } catch (error) {
      setStatus(safeMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function onCreateSiteAgent(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedFacilityId === "") {
      return;
    }
    const displayName = new FormData(event.currentTarget).get("display_name");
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
      event.currentTarget.reset();
      await refreshSetup();
    } catch (error) {
      setStatus(safeMessage(error));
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
      await refreshSetup();
    } catch (error) {
      setStatus(safeMessage(error));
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
      await refreshSetup();
    } catch (error) {
      setStatus(safeMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function onCreateCamera(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (state === undefined || state.selectedFacilityId === "") {
      return;
    }
    const form = new FormData(event.currentTarget);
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
      event.currentTarget.reset();
      await refreshSetup();
    } catch (error) {
      setStatus(safeMessage(error));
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
    const form = new FormData(event.currentTarget);
    const usernameHint = form.get("username_hint");
    const rtspUri = form.get("rtsp_uri");
    if (typeof usernameHint !== "string" || typeof rtspUri !== "string") {
      return;
    }
    setBusy(true);
    setStatus(undefined);
    try {
      const requestBody = {
        organization_id: state.selectedOrganizationId,
        username_hint: usernameHint,
        rtsp_uri: rtspUri,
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
      event.currentTarget.reset();
      await refreshSetup();
    } catch (error) {
      setStatus(safeMessage(error));
    } finally {
      setBusy(false);
    }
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
      await refreshSetup();
    } catch (error) {
      setStatus(safeMessage(error));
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
      await refreshSetup();
    } catch (error) { setStatus(safeMessage(error)); } finally { setBusy(false); }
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
      await refreshSetup();
    } catch (error) { setStatus(safeMessage(error)); } finally { setBusy(false); }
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
      await refreshSetup();
    } catch (error) { setStatus(safeMessage(error)); } finally { setBusy(false); }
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
    return (
      <main className="shell">
        <p className="eyebrow">Warehouse VPC</p>
        <h1>Administration sign in</h1>
        <p>Use your invited organization account. Tenant access is resolved by the service after sign-in.</p>
        <form className="panel form" onSubmit={onSignIn}>
          <label>Email<input required autoComplete="username" name="email" type="email" /></label>
          <label>Password<input required autoComplete="current-password" name="password" type="password" /></label>
          <button disabled={busy} type="submit">{busy ? "Signing in…" : "Sign in"}</button>
          {status !== undefined ? <p className="notice" role="status">{status}</p> : null}
        </form>
      </main>
    );
  }

  const selectedOrganization = state.organizations.find(
    (organization) => organization.organization_id === state.selectedOrganizationId,
  );
  const setup = state.setup;
  return (
    <main className="shell">
      <header className="header">
        <div><p className="eyebrow">Warehouse VPC</p><h1>Facility setup</h1></div>
        <button className="secondary" onClick={() => { session?.signOut(); setOneTimeChallenge(undefined); setSetupOperations([]); setSnapshotPlaybackGrants([]); setState(undefined); }} type="button">Sign out</button>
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
      {selectedOrganization?.is_organization_administrator ? <section className="panel"><h2>Create facility</h2><form className="form" onSubmit={onCreateFacility}><label>Facility name<input name="display_name" required maxLength={200} /></label><label>IANA time zone<input defaultValue="America/Toronto" name="time_zone" required maxLength={255} /></label><button disabled={busy} type="submit">Create facility</button></form></section> : null}
      {setup === undefined ? <section className="panel"><h2>No accessible facility</h2><p>Create a facility or ask an administrator to assign one.</p></section> : <>
        <section className="panel"><h2>Site agent pairing</h2><p>Create a logical site agent, create one 15-minute enrollment challenge, then explicitly confirm the installation after it submits the challenge.</p><form className="form" onSubmit={onCreateSiteAgent}><label>Site agent name<input name="display_name" required maxLength={200} /></label><button disabled={busy} type="submit">Create site agent</button></form>
          <ul className="setup-list">{setup.site_agents.map((agent) => <li key={agent.site_agent_id}><div><strong>{agent.display_name}</strong><span>{agent.site_agent_id}</span></div><button disabled={busy} onClick={() => void onCreatePairingChallenge(agent.site_agent_id)} type="button">Create enrollment challenge</button></li>)}</ul>
          {setup.site_agents.length === 0 ? <p>No site agents are registered for this facility.</p> : null}
          {oneTimeChallenge !== undefined ? <div className="one-time"><strong>Copy this enrollment challenge now.</strong><code>{oneTimeChallenge.challenge}</code><span>Expires {formatTime(oneTimeChallenge.expires_at)}. It will not be shown again after this page is refreshed.</span><button className="secondary" onClick={() => setOneTimeChallenge(undefined)} type="button">Hide challenge</button></div> : null}
          <h3>Pairing status</h3><ul className="setup-list">{setup.pairing_challenges.map((challenge) => {
            const installationId = challenge.agent_installation_id;
            return <li key={`${challenge.site_agent_id}-${challenge.expires_at}`}><div><strong>{challenge.status}</strong><span>{challenge.site_agent_id} · expires {formatTime(challenge.confirmation_expires_at ?? challenge.expires_at)}</span>{installationId !== null ? <span>{installationId}</span> : null}</div>{challenge.status === "PENDING" && installationId !== null ? <button disabled={busy} onClick={() => void onConfirmPairing(installationId)} type="button">Confirm installation</button> : null}</li>;
          })}</ul>
          <ul className="setup-list">{setup.installations.map((installation) => <li key={installation.agent_installation_id}><div><strong>{installation.pairing_state}</strong><span>{installation.agent_installation_id} · {installation.site_agent_id}</span></div></li>)}</ul>
        </section>
        <section className="panel"><h2>Cameras and credentials</h2><p>Register non-secret camera metadata here. RTSP credentials are write-only: after creation or replacement, only masked metadata is available.</p><form className="form" onSubmit={onCreateCamera}><label>Camera name<input name="display_name" required maxLength={200} /></label><label>IANA time zone<input defaultValue="America/Toronto" name="time_zone" required maxLength={255} /></label><label>Frame width (optional)<input min="1" max="16384" name="frame_width" type="number" /></label><label>Frame height (optional)<input min="1" max="16384" name="frame_height" type="number" /></label><button disabled={busy} type="submit">Register camera</button></form>
          <ul className="camera-list">{setup.cameras.map((camera) => <li key={camera.camera_id}><div><strong>{camera.display_name}</strong><span>{camera.status} · {camera.time_zone} · {camera.frame_width ?? "unknown"}×{camera.frame_height ?? "unknown"}</span><span>{camera.camera_id}</span></div>{camera.credential !== null ? <p>Credential version {camera.credential.credential_version}, user hint {camera.credential.username_hint}, rotated {formatTime(camera.credential.rotated_at)}</p> : <p>No active credential.</p>}<form className="form credential-form" onSubmit={(event) => void onWriteCredential(event, camera)}><label>Username hint<input defaultValue={camera.credential?.username_hint ?? ""} name="username_hint" required maxLength={64} /></label><label>RTSP URI<input autoComplete="new-password" name="rtsp_uri" required type="password" /></label><button disabled={busy} type="submit">{camera.credential === null ? "Save credential" : "Replace credential"}</button></form>{camera.credential !== null ? <button className="danger" disabled={busy} onClick={() => void onRevokeCredential(camera)} type="button">Revoke credential</button> : null}</li>)}</ul>
          {setup.cameras.length === 0 ? <p>No cameras are registered for this facility.</p> : null}
        </section>
        <section className="panel"><h2>Live camera setup</h2><p>Request one bounded source test from a paired installation. A setup snapshot can be requested only after the server records a successful source test; this page never opens a camera connection or displays continuous video.</p><form className="form" onSubmit={onRequestSourceTest}><label>Paired installation<select name="agent_installation_id" required>{setup.installations.filter((item) => item.pairing_state === "PAIRED").map((item) => <option key={item.agent_installation_id} value={item.agent_installation_id}>{item.agent_installation_id}</option>)}</select></label><label>Registered camera<select name="camera_id" required>{setup.cameras.map((camera) => <option key={camera.camera_id} value={camera.camera_id}>{camera.display_name}</option>)}</select></label><button disabled={busy || !setup.installations.some((item) => item.pairing_state === "PAIRED") || setup.cameras.length === 0} type="submit">Request bounded source test</button></form>{setupOperations.length === 0 ? <p>No live camera setup operation has been requested in this browser session.</p> : <ul className="camera-list">{setupOperations.map((view) => {
          const facts = sourceTestFacts(view);
          const grant = snapshotPlaybackGrants.find((item) => item.operationId === view.operationId);
          const result = view.response?.result;
          const sourceSucceeded = view.kind === "source_test" && view.response?.status === "SUCCEEDED";
          const snapshotVerified = view.kind === "setup_snapshot" && view.response?.status === "SUCCEEDED";
          return <li key={view.operationId}><div><strong>{view.kind === "source_test" ? "Source test" : "Setup snapshot"} · {setupOperationLabel(view)}</strong><span>{view.agentInstallationId} · {view.cameraId}</span><span>{view.operationId}</span>{view.response?.completed_at !== null && view.response?.completed_at !== undefined ? <span>Completed {formatTime(view.response.completed_at)}</span> : null}</div>{facts !== undefined && facts !== null ? <p>Safe source facts: {facts.codec} · {facts.frame_space.width}×{facts.frame_space.height} · {facts.sampled_frame_count} sampled frames · {facts.sampled_cadence_milliseconds} ms cadence.</p> : null}{result?.diagnostics?.length ? <p>Safe diagnostic: {result.diagnostics.map((diagnostic) => diagnostic.code).join(", ")}</p> : null}{result?.error !== null && result?.error !== undefined ? <p>Safe result: {result.error.code}</p> : null}{view.error !== undefined ? <p className="notice" role="status">{view.error}</p> : null}{isPendingSetupOperation(view) ? <div className="setup-actions"><button className="secondary" disabled={busy} onClick={() => void refreshSetupOperation(view)} type="button">Refresh operation status</button><button className="secondary" disabled={busy} onClick={() => void requestSetupOperation(view)} type="button">Retry same request</button><button className="danger" disabled={busy} onClick={() => void onCancelSetupOperation(view)} type="button">Cancel pending operation</button></div> : null}{sourceSucceeded ? <button disabled={busy} onClick={() => void onRequestSetupSnapshot(view)} type="button">Request one setup snapshot</button> : null}{snapshotVerified ? <div className="setup-actions"><button disabled={busy} onClick={() => void onRequestSnapshotPlaybackGrant(view)} type="button">View verified setup snapshot</button>{grant !== undefined ? <div className="verified-snapshot"><p>Verified snapshot grant expires {formatTime(grant.expiresAt)}.</p><img alt="Verified setup snapshot" onError={() => { setSnapshotPlaybackGrants((current) => current.filter((item) => item.operationId !== view.operationId)); setStatus("The verified setup snapshot grant expired or is unavailable."); }} src={grant.url} /></div> : null}</div> : null}</li>;
        })}</ul>}</section>
        <section className="panel"><h2>Non-live configuration</h2><p>Publish immutable Phase 1 configuration only. Published state is not edge-active until the exact agent acknowledgement arrives.</p><form className="form" onSubmit={onPublishConfiguration}><label>Paired installation<select name="agent_installation_id" required>{setup.installations.filter((item) => item.pairing_state === "PAIRED").map((item) => <option key={item.agent_installation_id} value={item.agent_installation_id}>{item.agent_installation_id}</option>)}</select></label><fieldset><legend>Cameras</legend>{setup.cameras.map((camera) => <label key={camera.camera_id}><input name="camera_id" type="checkbox" value={camera.camera_id} />{camera.display_name}</label>)}</fieldset><fieldset><legend>Active credential references</legend>{setup.cameras.filter((camera) => camera.credential !== null).map((camera) => <label key={camera.camera_id}><input name="credential_id" type="checkbox" value={camera.credential?.credential_id} />{camera.display_name} · {camera.credential?.credential_id}</label>)}</fieldset><button disabled={busy || !setup.installations.some((item) => item.pairing_state === "PAIRED")} type="submit">Publish non-live bundle</button></form>{state.configuration.map((configuration) => <div className="operations-item" key={configuration.agent_installation_id}><h3>{configuration.agent_installation_id}</h3><p>Desired: {configuration.selected_bundle_id ?? "none"} · {configuration.delivery_status ?? "not published"} · acknowledgement: {configuration.application_status ?? "pending"}</p><p>Stale acknowledgements: {configuration.stale_acknowledgement_count}</p><ul className="setup-list">{configuration.bundles.map((bundle) => <li key={bundle.configuration_bundle_id}><div><strong>v{bundle.configuration_version}{bundle.is_selected ? " · selected" : ""}</strong><span>{bundle.configuration_bundle_id}</span><span>{bundle.content_digest}</span></div>{bundle.is_rollback_eligible ? <button disabled={busy} onClick={() => void onRollbackConfiguration(configuration.agent_installation_id, bundle.configuration_bundle_id)} type="button">Rollback to this applied bundle</button> : null}</li>)}</ul></div>)}</section>
        <section className="panel"><h2>Agent platform health</h2><p>These are current agent/platform facts, not a claim that a camera stream is connected.</p><ul className="setup-list">{state.health.map((item) => <li key={item.agent_installation_id}><div><strong>{item.health_state} · {item.pairing_state}</strong><span>{item.agent_installation_id} · pending outbox {item.outbox.pending_count ?? "unknown"} · quarantine {item.outbox.quarantine_count ?? "unknown"}</span><span>Last observed {item.last_observed_at === null ? "never" : formatTime(item.last_observed_at)}</span></div>{item.pairing_state !== "REVOKED" ? <button className="danger" disabled={busy} onClick={() => void onRevokeAgent(item.agent_installation_id)} type="button">Revoke agent</button> : null}</li>)}</ul>{state.health.length === 0 ? <p>No agent health observations are available.</p> : null}</section>
        <section className="panel"><h2>Facility audit history</h2><ul className="setup-list">{state.audit.map((record) => <li key={record.operation_id}><div><strong>{record.action} · {record.result}</strong><span>{record.resource_type} · {record.resource_id}</span><span>{formatTime(record.occurred_at)}</span></div></li>)}</ul>{state.audit.length === 0 ? <p>No permitted audit records are available.</p> : null}</section>
      </>}
      {status !== undefined ? <p className="notice" role="status">{status}</p> : null}
    </main>
  );
}
