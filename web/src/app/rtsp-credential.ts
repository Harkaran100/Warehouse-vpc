export type ComposedRtspCredential = {
  readonly rtspUri: string;
  readonly usernameHint: string;
};

function isAdmissibleCameraHost(hostname: string): boolean {
  const normalized = hostname.toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
  if (normalized === "localhost") return false;
  const ipv4 = normalized.split(".");
  if (ipv4.length === 4 && ipv4.every((part) => /^\d+$/.test(part))) {
    const octets = ipv4.map(Number);
    return octets.every((octet) => octet >= 0 && octet <= 255) && (
      octets[0] === 10
      || (octets[0] === 172 && octets[1] >= 16 && octets[1] <= 31)
      || (octets[0] === 192 && octets[1] === 168)
    );
  }
  if (normalized.includes(":")) {
    return normalized.startsWith("fc") || normalized.startsWith("fd");
  }
  return true;
}

export function composeRtspCredential(
  endpointValue: string,
  usernameValue: string,
  password: string,
): ComposedRtspCredential {
  const endpoint = endpointValue.trim();
  const username = usernameValue.trim();
  if (endpoint === "" || username === "" || password === "") {
    throw new Error("Enter the RTSP address, username, and password.");
  }
  if (username.length > 64 || password.length > 1024) {
    throw new Error("The camera credential is outside the supported length.");
  }

  let parsed: URL;
  try {
    parsed = new URL(endpoint);
  } catch {
    throw new Error("Enter a valid RTSP address.");
  }
  const port = parsed.port === "" ? 554 : Number(parsed.port);
  if (
    parsed.protocol !== "rtsp:"
    || parsed.hostname === ""
    || !isAdmissibleCameraHost(parsed.hostname)
    || parsed.username !== ""
    || parsed.password !== ""
    || !parsed.pathname.startsWith("/")
    || parsed.search !== ""
    || parsed.hash !== ""
    || ![554, 8554].includes(port)
  ) {
    throw new Error(
      "Use a credential-free rtsp:// address on port 554 or 8554 with no query or fragment.",
    );
  }

  parsed.username = username;
  parsed.password = password;
  return { rtspUri: parsed.toString(), usernameHint: username };
}
