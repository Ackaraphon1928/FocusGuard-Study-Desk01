import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter } from 'react-router-dom';
import { App } from './App';
import { AuthProvider } from './components/AuthProvider';
import { ToastProvider } from './components/ui';
import { ApiError } from './lib/api';
import { createCognitoAuth } from './lib/auth';
import { readConfig } from './lib/config';
import { connectSession } from './lib/session';
import { initTheme } from './lib/theme';
import './index.css';

initTheme(); // set data-theme before the first render so there is no flash

const config = readConfig();
const configured = Boolean(config.apiUrl && config.userPoolId && config.clientId);
const auth = configured ? createCognitoAuth({ userPoolId: config.userPoolId, clientId: config.clientId }) : null;
if (auth) connectSession(auth);

const queryClient = new QueryClient({
  defaultOptions: {
    // A 4xx answer won't change by asking again; only retry network and server errors, once.
    queries: { retry: (failures, error) => !(error instanceof ApiError && error.status < 500) && failures < 1, refetchOnWindowFocus: true },
  },
});

const root = document.getElementById('root');
if (!root) throw new Error('ParentSense root element is missing');

createRoot(root).render(
  <StrictMode>
    {auth
      ? <QueryClientProvider client={queryClient}>
          <AuthProvider auth={auth}>
            <BrowserRouter>
              <ToastProvider><App /></ToastProvider>
            </BrowserRouter>
          </AuthProvider>
        </QueryClientProvider>
      : <main className="mx-auto grid max-w-md gap-3 p-6">
          <h1 className="type-display-m m-0">This Portal isn’t set up yet</h1>
          <p className="m-0 text-sm leading-6 text-muted-strong">The build has no API address or sign-in settings. See portal/.env.example.</p>
        </main>}
  </StrictMode>,
);
