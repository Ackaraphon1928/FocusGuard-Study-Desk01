import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  authenticateUser: vi.fn(),
  getSession: vi.fn(),
  refreshSession: vi.fn(),
  signUp: vi.fn(),
  confirmRegistration: vi.fn(),
  resendConfirmationCode: vi.fn(),
  signOut: vi.fn(),
  getCurrentUser: vi.fn(),
}));

vi.mock('amazon-cognito-identity-js', () => {
  class CognitoUserPool {
    getCurrentUser = mocks.getCurrentUser;
    signUp = mocks.signUp;
  }
  class CognitoUser {
    authenticateUser = mocks.authenticateUser;
    getSession = mocks.getSession;
    refreshSession = mocks.refreshSession;
    confirmRegistration = mocks.confirmRegistration;
    resendConfirmationCode = mocks.resendConfirmationCode;
    signOut = mocks.signOut;
  }
  class AuthenticationDetails { constructor(readonly data: { Username: string; Password: string }) {} }
  class CognitoUserAttribute { constructor(readonly data: { Name: string; Value: string }) {} }
  return { CognitoUserPool, CognitoUser, AuthenticationDetails, CognitoUserAttribute };
});

import { AuthError, createCognitoAuth, createMemoryAuth } from './auth';

const session = (jwt: string, valid = true) => ({
  isValid: () => valid,
  getIdToken: () => ({ getJwtToken: () => jwt }),
  getRefreshToken: () => ({ getToken: () => 'refresh-token' }),
});

describe('createCognitoAuth', () => {
  const auth = createCognitoAuth({ userPoolId: 'region_pool', clientId: 'client' });
  beforeEach(() => { vi.clearAllMocks(); });

  it('signs in with SRP using the email and password', async () => {
    mocks.authenticateUser.mockImplementation((_details, callbacks: { onSuccess: () => void }) => { callbacks.onSuccess(); });
    await auth.signIn('parent@example.com', 'Secret-123');
    const details = mocks.authenticateUser.mock.calls[0]![0] as { data: { Username: string; Password: string } };
    expect(details.data).toEqual({ Username: 'parent@example.com', Password: 'Secret-123' });
  });

  it('maps a wrong password to a plain sentence', async () => {
    mocks.authenticateUser.mockImplementation((_details, callbacks: { onFailure: (e: unknown) => void }) => {
      callbacks.onFailure({ code: 'NotAuthorizedException' });
    });
    await expect(auth.signIn('parent@example.com', 'nope')).rejects.toMatchObject({
      name: 'AuthError', message: 'The email or password is not right.',
    });
  });

  it('flags an unconfirmed account so the page can ask for the code', async () => {
    mocks.authenticateUser.mockImplementation((_details, callbacks: { onFailure: (e: unknown) => void }) => {
      callbacks.onFailure({ code: 'UserNotConfirmedException' });
    });
    const error = await auth.signIn('parent@example.com', 'Secret-123').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(AuthError);
    expect((error as AuthError).code).toBe('UserNotConfirmedException');
  });

  it('returns the ID token of a valid session and null when there is none', async () => {
    mocks.getCurrentUser.mockReturnValueOnce(null);
    expect(await auth.token()).toBeNull();
    mocks.getCurrentUser.mockReturnValue({ getSession: mocks.getSession });
    mocks.getSession.mockImplementation((cb: (e: unknown, s: unknown) => void) => { cb(null, session('id-jwt')); });
    expect(await auth.token()).toBe('id-jwt');
    mocks.getSession.mockImplementation((cb: (e: unknown, s: unknown) => void) => { cb(null, session('id-jwt', false)); });
    expect(await auth.token()).toBeNull();
  });

  it('refreshes the session with the refresh token', async () => {
    mocks.getCurrentUser.mockReturnValue({ getSession: mocks.getSession, refreshSession: mocks.refreshSession });
    mocks.getSession.mockImplementation((cb: (e: unknown, s: unknown) => void) => { cb(null, session('id-jwt')); });
    mocks.refreshSession.mockImplementation((_token: unknown, cb: (e: unknown, s: unknown) => void) => { cb(null, session('fresh')); });
    expect(await auth.refresh()).toBe(true);
    mocks.refreshSession.mockImplementation((_token: unknown, cb: (e: unknown, s: unknown) => void) => { cb(new Error('expired'), null); });
    expect(await auth.refresh()).toBe(false);
  });

  it('signs up with the email attribute and confirms with the code', async () => {
    mocks.signUp.mockImplementation((_u, _p, _attrs, _v, cb: (e: unknown) => void) => { cb(null); });
    await auth.signUp('parent@example.com', 'Secret-123');
    expect(mocks.signUp.mock.calls[0]![0]).toBe('parent@example.com');
    mocks.confirmRegistration.mockImplementation((_code: string, _force: boolean, cb: (e: unknown) => void) => { cb(null); });
    await auth.confirm('parent@example.com', '123456');
    expect(mocks.confirmRegistration.mock.calls[0]![0]).toBe('123456');
  });
});

describe('resendConfirmationCode', () => {
  const auth = createCognitoAuth({ userPoolId: 'region_pool', clientId: 'client' });
  it('asks Cognito for a new code and maps a limit error to a plain sentence', async () => {
    mocks.resendConfirmationCode.mockImplementation((cb: (e: unknown) => void) => { cb(null); });
    await auth.resendConfirmationCode('parent@example.com');
    expect(mocks.resendConfirmationCode).toHaveBeenCalledTimes(1);
    mocks.resendConfirmationCode.mockImplementation((cb: (e: unknown) => void) => { cb({ code: 'LimitExceededException' }); });
    await expect(auth.resendConfirmationCode('parent@example.com')).rejects.toMatchObject({ message: 'Too many tries. Wait a few minutes.' });
  });
});

describe('createMemoryAuth', () => {
  it('signs in and out in memory', async () => {
    const auth = createMemoryAuth();
    expect(await auth.token()).toBeNull();
    await auth.signIn('parent@example.com', 'x');
    expect(await auth.token()).not.toBeNull();
    auth.signOut();
    expect(await auth.token()).toBeNull();
  });
});
