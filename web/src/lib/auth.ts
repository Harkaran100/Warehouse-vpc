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

export type CognitoSignInOutcome = "NEW_PASSWORD_REQUIRED" | "SIGNED_IN";

type PendingNewPasswordChallenge = {
  readonly requiredAttributeData: Readonly<Record<string, string>>;
  readonly user: CognitoUser;
};

function isNotAuthorizedException(error: unknown): boolean {
  return typeof error === "object"
    && error !== null
    && "code" in error
    && (error as { code?: unknown }).code === "NotAuthorizedException";
}

function requiredChallengeAttributeData(
  userAttributes: unknown,
  requiredAttributes: unknown,
): Readonly<Record<string, string>> {
  if (!Array.isArray(requiredAttributes)) {
    throw new Error("The password update challenge is invalid.");
  }
  const available = typeof userAttributes === "object" && userAttributes !== null
    ? userAttributes as Record<string, unknown>
    : {};
  const required: Record<string, string> = {};
  for (const name of requiredAttributes) {
    if (typeof name !== "string" || name === "email_verified") {
      throw new Error("The password update challenge is invalid.");
    }
    const value = available[name];
    if (typeof value !== "string") {
      throw new Error("The invitation requires unsupported profile details.");
    }
    required[name] = value;
  }
  return required;
}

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
  private pendingNewPasswordChallenge: PendingNewPasswordChallenge | undefined;
  private user: CognitoUser | undefined;
  private session: CognitoUserSession | undefined;

  public constructor(config: CognitoBrowserConfig) {
    this.pool = new CognitoUserPool({
      ClientId: config.clientId,
      UserPoolId: config.userPoolId,
      Storage: this.storage,
    });
  }

  public async signIn(email: string, password: string): Promise<CognitoSignInOutcome> {
    this.pendingNewPasswordChallenge = undefined;
    const user = new CognitoUser({
      Username: email.trim(),
      Pool: this.pool,
      Storage: this.storage,
    });
    const outcome = await new Promise<
      | { readonly kind: "challenge"; readonly value: PendingNewPasswordChallenge }
      | { readonly kind: "session"; readonly value: CognitoUserSession }
    >((resolve, reject) => {
      user.authenticateUser(
        new AuthenticationDetails({ Username: email.trim(), Password: password }),
        {
          onFailure: () => reject(new Error("Sign-in was not accepted.")),
          onSuccess: (result) => resolve({ kind: "session", value: result }),
          newPasswordRequired: (userAttributes: unknown, requiredAttributes: unknown) => {
            try {
              resolve({
                kind: "challenge",
                value: {
                  requiredAttributeData: requiredChallengeAttributeData(
                    userAttributes,
                    requiredAttributes,
                  ),
                  user,
                },
              });
            } catch (error) {
              reject(error);
            }
          },
        },
      );
    });
    if (outcome.kind === "challenge") {
      this.pendingNewPasswordChallenge = outcome.value;
      return "NEW_PASSWORD_REQUIRED";
    }
    this.user = user;
    this.session = outcome.value;
    return "SIGNED_IN";
  }

  public async completeNewPassword(newPassword: string): Promise<void> {
    const pending = this.pendingNewPasswordChallenge;
    if (pending === undefined) {
      throw new Error("Start sign-in again before updating your password.");
    }
    const session = await new Promise<CognitoUserSession>((resolve, reject) => {
      pending.user.completeNewPasswordChallenge(
        newPassword,
        pending.requiredAttributeData,
        {
          onFailure: (error: unknown) => reject(new Error(
            isNotAuthorizedException(error)
              ? "Your session has expired. Please sign in again."
              : "The new password was not accepted.",
          )),
          onSuccess: (result) => resolve(result),
          newPasswordRequired: () => reject(new Error("The password update was not completed.")),
        },
      );
    });
    this.pendingNewPasswordChallenge = undefined;
    this.user = pending.user;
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
    this.pendingNewPasswordChallenge?.user.signOut();
    this.pendingNewPasswordChallenge = undefined;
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
