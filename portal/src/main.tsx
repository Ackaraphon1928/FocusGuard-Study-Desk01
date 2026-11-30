import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { initTheme } from './lib/theme';
import { configurePortalClient } from './lib/api';
import './index.css';

initTheme(); // set data-theme before the first render so there is no flash
configurePortalClient(async () => null);

const root = document.getElementById('root');
if (!root) throw new Error('ParentSense root element is missing');

createRoot(root).render(<StrictMode><App /></StrictMode>);
