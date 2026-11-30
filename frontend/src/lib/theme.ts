import { useSyncExternalStore } from 'react';

export type ThemePreference = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_STORAGE_KEY = 'parentsense-theme';
const DARK_QUERY = '(prefers-color-scheme: dark)';

function isPreference(value: unknown): value is ThemePreference {
  return value === 'system' || value === 'light' || value === 'dark';
}

export function getStoredTheme(): ThemePreference {
  try {
    const value = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isPreference(value) ? value : 'system';
  } catch { return 'system'; }
}

export function systemTheme(): ResolvedTheme {
  return typeof window.matchMedia === 'function' && window.matchMedia(DARK_QUERY).matches ? 'dark' : 'light';
}

export function resolveTheme(preference: ThemePreference): ResolvedTheme {
  return preference === 'system' ? systemTheme() : preference;
}

/** Writes the resolved theme to `<html data-theme>`; index.css reads it. */
export function applyTheme(preference: ThemePreference = getStoredTheme()): ResolvedTheme {
  const resolved = resolveTheme(preference);
  document.documentElement.setAttribute('data-theme', resolved);
  return resolved;
}

const listeners = new Set<() => void>();
let snapshot: { preference: ThemePreference; resolved: ResolvedTheme } | null = null;

function notifyAll() {
  snapshot = null;
  listeners.forEach(listener => listener());
}

/** Saves the choice, applies it and tells every `useTheme` consumer. Storage failures do not block the change. */
export function setTheme(preference: ThemePreference): void {
  try { window.localStorage.setItem(THEME_STORAGE_KEY, preference); } catch { /* private mode: the choice lasts until reload */ }
  applyTheme(preference);
  notifyAll();
}

/** Call once before the first render. While the preference is 'system' it follows OS changes. Returns a cleanup. */
export function initTheme(): () => void {
  applyTheme();
  if (typeof window.matchMedia !== 'function') return () => {};
  const media = window.matchMedia(DARK_QUERY);
  const onChange = () => { if (getStoredTheme() === 'system') { applyTheme('system'); notifyAll(); } };
  media.addEventListener?.('change', onChange);
  return () => media.removeEventListener?.('change', onChange);
}

function currentSnapshot() {
  if (!snapshot) {
    const preference = getStoredTheme();
    snapshot = { preference, resolved: resolveTheme(preference) };
  }
  return snapshot;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** `{ preference, resolved, setPreference }` for the Theme control in Settings. */
export function useTheme() {
  const { preference, resolved } = useSyncExternalStore(subscribe, currentSnapshot, currentSnapshot);
  return { preference, resolved, setPreference: setTheme };
}
