/** Build-time settings from Vite env vars (see `.env.example`). Real values are never committed. */
export interface PortalConfig {
  apiUrl: string;
  userPoolId: string;
  clientId: string;
  region: string;
}

export function readConfig(): PortalConfig {
  const env = import.meta.env;
  return {
    apiUrl: String(env.VITE_PORTAL_API_URL ?? '').replace(/\/+$/, ''),
    userPoolId: String(env.VITE_COGNITO_USER_POOL_ID ?? ''),
    clientId: String(env.VITE_COGNITO_CLIENT_ID ?? ''),
    region: String(env.VITE_AWS_REGION ?? ''),
  };
}
