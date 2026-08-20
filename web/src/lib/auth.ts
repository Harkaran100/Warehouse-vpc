"use client";

import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserPool,
  CognitoUserSession,
  type ICognitoStorage,
} from "amazon-cognito-identity-js";

export type CognitoBrowserConfig = {
  readonly clientId: string;
  readonly region: string;
  readonly userPoolId: string;
};

/**
 * Ephemeral storage deliberately prevents Cognito's default localStorage use.
 * A page reload therefore signs the person out; refresh works only while this
 * browser process remains open, using the in-memory refresh token.
 */
class EphemeralCognitoStorage implements ICognitoStorage {
  private readonly values = new Map<string, string>();

  public clear(): void {
    this.values.clear();
  }

  public getItem(key: string): string | null {
    return this.values.get(key) ?? null;
  }

  public removeItem(key: string): void {
    this.values.delete(key);
  }

  public setItem(key: string, value: string): void {
    this.values.set(key, value);
  }
}

export class CognitoBrowserSession {
  private readonly pool: CognitoUserPool;
  private readonly storage = new EphemeralCognitoStorage();
  private user: CognitoUser | undefined;
  private session: CognitoUserSession | undefined;

  public constructor(config: CognitoBrowserConfig) {
    this.pool = new CognitoUserPool({
      ClientId: config.clientId,
      UserPoolId: config.userPoolId,
      Storage: this.storage,
    });
  }

  public async signIn(email: string, password: string): Promise<void> {
    const user = new CognitoUser({
      Username: email.trim(),
      Pool: this.pool,
      Storage: this.storage,
    });
    const session = await new Promise<CognitoUserSession>((resolve, reject) => {
      user.authenticateUser(
        new AuthenticationDetails({ Username: email.trim(), Password: password }),
        {
          onFailure: () => reject(new Error("Sign-in was not accepted.")),
          onSuccess: (result) => resolve(result),
          newPasswordRequired: () => reject(new Error("A password update is required.")),
        },
      );
    });
    this.user = user;
    this.session = session;
  }

  public async accessToken(): Promise<string> {
    const user = this.user;
    const current = this.session;
    if (user === undefined || current === undefined) {
      throw new Error("Sign-in is required.");
    }
    if (current.isValid()) {
      return current.getAccessToken().getJwtToken();
    }
    const refreshed = await new Promise<CognitoUserSession>((resolve, reject) => {
      user.refreshSession(current.getRefreshToken(), (error, result) => {
        if (error !== undefined || result === undefined) {
          reject(new Error("Your session has expired. Please sign in again."));
          return;
        }
        resolve(result as CognitoUserSession);
      });
    });
    this.session = refreshed;
    return refreshed.getAccessToken().getJwtToken();
  }

  public signOut(): void {
    this.user?.signOut();
    this.user = undefined;
    this.session = undefined;
    this.storage.clear();
  }
}

export function parseCognitoBrowserConfig(value: unknown): CognitoBrowserConfig | undefined {
  if (typeof value !== "object" || value === null) {
    return undefined;
  }
  const candidate = value as Record<string, unknown>;
  if (
    typeof candidate.region !== "string"
    || typeof candidate.userPoolId !== "string"
    || typeof candidate.clientId !== "string"
    || candidate.region === ""
    || candidate.userPoolId === ""
    || candidate.clientId === ""
  ) {
    return undefined;
  }
  return {
    clientId: candidate.clientId,
    region: candidate.region,
    userPoolId: candidate.userPoolId,
  };
}
