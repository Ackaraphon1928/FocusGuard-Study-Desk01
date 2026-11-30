import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HashRouter } from 'react-router-dom';
import { App } from './App';
import { ToastProvider } from './components/console';
import { initTheme } from './lib/theme';
import { configureClient } from './lib/api';
import './index.css';

initTheme(); // set data-theme before the first render so there is no flash
configureClient();

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: true } },
});

const root = document.getElementById('root');
if (!root) throw new Error('ParentSense root element is missing');

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <HashRouter>
        <ToastProvider><App /></ToastProvider>
      </HashRouter>
    </QueryClientProvider>
  </StrictMode>,
);
