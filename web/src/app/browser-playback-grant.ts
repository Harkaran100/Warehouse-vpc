export type BrowserPlaybackGrantInput = {
  readonly expires_at: string;
  readonly required_headers: Readonly<Record<string, string>>;
  readonly url: string;
};

export type BrowserPlaybackGrantAdmission =
  | { readonly accepted: false; readonly reason: "EXPIRED" | "HEADERS_REQUIRED" }
  | { readonly accepted: true; readonly expiresAt: string; readonly url: string };

export function admitBrowserPlaybackGrant(
  grant: BrowserPlaybackGrantInput,
  nowMilliseconds: number = Date.now(),
): BrowserPlaybackGrantAdmission {
  if (Object.keys(grant.required_headers).length > 0) {
    return { accepted: false, reason: "HEADERS_REQUIRED" };
  }
  const expiresAt = Date.parse(grant.expires_at);
  if (!Number.isFinite(expiresAt) || expiresAt <= nowMilliseconds) {
    return { accepted: false, reason: "EXPIRED" };
  }
  return { accepted: true, expiresAt: grant.expires_at, url: grant.url };
}
