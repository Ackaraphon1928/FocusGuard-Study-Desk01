import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserAttribute,
  CognitoUserPool,
  type CognitoUserSession,
} from 'amazon-cognito-identity-js';

/** What the Portal needs from a sign-in provider. Cognito in the app, a memory fake in tests. */
export interface Auth {
  signIn(email: string, password: string): Promise<void>;
  signUp(email: string, password: string): Promise<void>;
  confirm(email: string, code: string): Promise<void>;
  /** Email a new confirmation code (the first one may have expired). */
  resendConfirmationCode(email: string): Promise<void>;
  signOut(): void;
  /** The current ID token, or null when signed out. Renews an expired access token on the way. */
  token(): Promise<string | null>;
  /** Force a new ID token from the refresh token. False when that fails. */
  refresh(): Promise<boolean>;
}

export class AuthError extends Error {
  readonly code: string;

  constructor(message: string, code: string) {
    super(message);
    this.name = 'AuthError';
    this.code = code;
  }
}

const AUTH_MESSAGES: Record<string, string> = {
  NotAuthorizedException: 'The email or password is not right.',
  UserNotFoundException: 'The email or password is not right.',
  UserNotConfirmedException: 'Confirm your email first. Enter the code we sent.',
  UsernameExistsException: 'That email already has an account. Sign in instead.',
  CodeMismatchException: "That code didn't match. Check it and try again.",
  ExpiredCodeException: 'That code expired. Ask for a new one.',
  InvalidPasswordException: 'Use at least 8 characters with upper and lower case letters, a number and a symbol.',
  InvalidParameterException: 'Check the email and password and try again.',
  LimitExceededException: 'Too many tries. Wait a few minutes.',
  TooManyRequestsException: 'Too many tries. Wait a few minutes.',
  TooManyFailedAttemptsException: 'Too many tries. Wait a few minutes.',
};

function toAuthError(error: unknown): AuthError {
  const code = typeof error === 'object' && error !== null && 'code' in error ? String((error as { code: unknown }).code) : 'Unknown';
  return new AuthError(AUTH_MESSAGES[code] ?? "That didn't work. Try again in a moment.", code);
}

export interface CognitoSettings { userPoolId: string; clientId: string }

export function createCognitoAuth({ userPoolId, clientId }: CognitoSettings): Auth {
  const pool = new CognitoUserPool({ UserPoolId: userPoolId, ClientId: clientId });
  const userFor = (email: string) => new CognitoUser({ Username: email, Pool: pool });

  function currentSession(): Promise<CognitoUserSession | null> {
    const user = pool.getCurrentUser();
    if (!user) return Promise.resolve(null);
    return new Promise(resolve => {
      user.getSession((error: Error | null, session: CognitoUserSession | null) => resolve(error ? null : session));
    });
  }

  return {
    signIn: (email, password) => new Promise<void>((resolve, reject) => {
      userFor(email).authenticateUser(new AuthenticationDetails({ Username: email, Password: password }), {
        onSuccess: () => resolve(),
        onFailure: error => reject(toAuthError(error)),
        newPasswordRequired: () => reject(new AuthError('Set a new password before signing in.', 'NewPasswordRequired')),
      });
    }),
    signUp: (email, password) => new Promise<void>((resolve, reject) => {
      pool.signUp(email, password, [new CognitoUserAttribute({ Name: 'email', Value: email })], [], error => {
        if (error) reject(toAuthError(error)); else resolve();
      });
    }),
    confirm: (email, code) => new Promise<void>((resolve, reject) => {
      userFor(email).confirmRegistration(code, true, error => {
        if (error) reject(toAuthError(error)); else resolve();
      });
    }),
    resendConfirmationCode: email => new Promise<void>((resolve, reject) => {
      userFor(email).resendConfirmationCode(error => {
        if (error) reject(toAuthError(error)); else resolve();
      });
    }),
    signOut: () => { pool.getCurrentUser()?.signOut(); },
    token: async () => {
      const session = await currentSession();
      return session?.isValid() ? session.getIdToken().getJwtToken() : null;
    },
    refresh: async () => {
      const user = pool.getCurrentUser();
      const session = await currentSession();
      if (!user || !session) return false;
      return new Promise<boolean>(resolve => {
        user.refreshSession(session.getRefreshToken(), (error: Error | null, fresh: CognitoUserSession | null) => {
          resolve(!error && fresh !== null);
        });
      });
    },
  };
}

export interface MemoryAuthOptions {
  /** Start signed in with this token. */
  token?: string;
  /** What `refresh()` does: renew to this token, or fail with null. Default: fail. */
  refreshTo?: string | null;
  /** Make `signIn` reject with this error. */
  signInError?: AuthError;
  /** Make `resendConfirmationCode` reject with this error. */
  resendError?: AuthError;
}

/** A fake for tests and mocked screenshots: no network, no Cognito. */
export function createMemoryAuth(options: MemoryAuthOptions = {}): Auth & { calls: string[] } {
  let token: string | null = options.token ?? null;
  const calls: string[] = [];
  return {
    calls,
    signIn: async (email) => {
      calls.push(`signIn:${email}`);
      if (options.signInError) throw options.signInError;
      token = 'memory-token';
    },
    signUp: async (email) => { calls.push(`signUp:${email}`); },
    confirm: async (email, code) => { calls.push(`confirm:${email}:${code}`); },
    resendConfirmationCode: async (email) => {
      calls.push(`resend:${email}`);
      if (options.resendError) throw options.resendError;
    },
    signOut: () => { calls.push('signOut'); token = null; },
    token: async () => token,
    refresh: async () => {
      calls.push('refresh');
      if (options.refreshTo == null) return false;
      token = options.refreshTo;
      return true;
    },
  };
}
