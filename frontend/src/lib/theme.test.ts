import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { THEME_STORAGE_KEY, applyTheme, getStoredTheme, initTheme, resolveTheme, setTheme, useTheme } from './theme';

function stubSystemDark(dark: boolean) {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: dark && query.includes('dark'), media: query, addEventListener() {}, removeEventListener() {} }));
}

describe('theme', () => {
  beforeEach(() => { window.localStorage.clear(); document.documentElement.removeAttribute('data-theme'); stubSystemDark(false); setTheme('system'); window.localStorage.clear(); });

  it('defaults to system and resolves it from the OS', () => {
    expect(getStoredTheme()).toBe('system');
    expect(resolveTheme('system')).toBe('light');
    stubSystemDark(true);
    expect(resolveTheme('system')).toBe('dark');
    expect(applyTheme('system')).toBe('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
  });

  it('persists the choice under parentsense-theme and applies it to <html>', () => {
    setTheme('dark');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
    expect(THEME_STORAGE_KEY).toBe('parentsense-theme');
    expect(document.documentElement.dataset.theme).toBe('dark');
    setTheme('light');
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('applies the stored choice at start-up and ignores junk values', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'dark');
    const stop = initTheme();
    expect(document.documentElement.dataset.theme).toBe('dark');
    stop();
    window.localStorage.setItem(THEME_STORAGE_KEY, 'purple');
    expect(getStoredTheme()).toBe('system');
  });

  it('follows the OS while the preference is system', () => {
    let onChange: () => void = () => {};
    let dark = false;
    vi.stubGlobal('matchMedia', (query: string) => ({ get matches() { return dark; }, media: query, addEventListener: (_: string, handler: () => void) => { onChange = handler; }, removeEventListener() {} }));
    const stop = initTheme();
    expect(document.documentElement.dataset.theme).toBe('light');
    dark = true;
    onChange();
    expect(document.documentElement.dataset.theme).toBe('dark');
    stop();
  });

  it('exposes the preference through useTheme', () => {
    const { result } = renderHook(() => useTheme());
    expect(result.current.preference).toBe('system');
    act(() => result.current.setPreference('dark'));
    expect(result.current.preference).toBe('dark');
    expect(result.current.resolved).toBe('dark');
  });
});
