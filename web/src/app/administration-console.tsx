"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

import {
  CognitoBrowserSession,
  type CognitoBrowserConfig,
  parseCognitoBrowserConfig,
} from "../lib/auth";
import {
  DefaultService,
  OpenAPI,
  type AdministrationOrganizationResponse,
  type FacilityResponse,
} from "../generated/human-api";

type ConsoleState = {
  readonly facilities: FacilityResponse[];
  readonly organizations: AdministrationOrganizationResponse[];
  readonly selectedOrganizationId: string;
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

  async function loadConsole(selectedOrganizationId?: string): Promise<void> {
    if (session === undefined) {
      return;
    }
    OpenAPI.BASE = window.location.origin;
    OpenAPI.TOKEN = () => session.accessToken();
    const context = await DefaultService.getAdministrationContext();
    const organizations = context.organizations;
    const selected = selectedOrganizationId ?? organizations[0]?.organization_id;
    const facilities = selected === undefined
      ? []
      : await DefaultService.listAuthorizedFacilities({ organizationId: selected });
    setState({
      facilities,
      organizations,
      selectedOrganizationId: selected ?? "",
    });
  }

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
    try {
      await loadConsole(organizationId);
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
  return (
    <main className="shell">
      <header className="header">
        <div><p className="eyebrow">Warehouse VPC</p><h1>Facilities</h1></div>
        <button className="secondary" onClick={() => { session?.signOut(); setState(undefined); }} type="button">Sign out</button>
      </header>
      <label className="selector">Organization
        <select aria-label="Organization" disabled={busy} onChange={(event) => void selectOrganization(event.target.value)} value={state.selectedOrganizationId}>
          {state.organizations.map((organization) => <option key={organization.organization_id} value={organization.organization_id}>{organization.display_name}</option>)}
        </select>
      </label>
      <section className="panel"><h2>Authorized facilities</h2>
        {state.facilities.length === 0 ? <p>No facilities are currently available for this organization.</p> : <ul className="facility-list">{state.facilities.map((facility) => <li key={facility.facility_id}><strong>{facility.display_name}</strong><span>{facility.time_zone}</span></li>)}</ul>}
      </section>
      {selectedOrganization?.is_organization_administrator ? <section className="panel"><h2>Create facility</h2><form className="form" onSubmit={onCreateFacility}><label>Facility name<input name="display_name" required maxLength={200} /></label><label>IANA time zone<input defaultValue="America/Toronto" name="time_zone" required maxLength={255} /></label><button disabled={busy} type="submit">Create facility</button></form></section> : null}
      {status !== undefined ? <p className="notice" role="status">{status}</p> : null}
    </main>
  );
}
