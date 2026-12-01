import { House, ListChecks, LogOut, Moon, SlidersHorizontal, Sun, type LucideIcon } from 'lucide-react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useHousehold } from '../lib/household';
import { useTheme } from '../lib/theme';
import { Wordmark } from '../pages/SignInPage';
import { useAuth } from './AuthProvider';
import { cx } from './ui';

const TABS: Array<{ to: string; label: string; icon: LucideIcon; end?: boolean }> = [
  { to: '/', label: 'Home', icon: House, end: true },
  { to: '/assignments', label: 'Assignments', icon: ListChecks },
  { to: '/rules', label: 'Rules', icon: SlidersHorizontal },
];

const iconButton = 'inline-grid size-11 shrink-0 place-items-center rounded-lg text-muted-strong hover:bg-sage-light [&_svg]:size-5';

/** Header, tab navigation (bottom bar on phones, inline on wide screens) and the page frame. */
export function AppShell() {
  const { household } = useHousehold();
  const auth = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { resolved, setPreference } = useTheme();

  return <div className="min-h-dvh" style={{ paddingBottom: 'calc(var(--tabbar-h) + env(safe-area-inset-bottom, 0px))' }}>
    <a href="#main-content" onClick={event => { event.preventDefault(); document.getElementById('main-content')?.focus(); }} className="fixed top-2 left-2 z-50 -translate-y-24 rounded-lg bg-surface p-3 text-pine focus:translate-y-0">Skip to content</a>
    <header className="sticky top-0 z-30 flex items-center gap-2 border-b border-line bg-surface px-4 py-2 md:px-6">
      <Wordmark className="mr-2 text-xl" />
      <nav aria-label="Main" className="hidden items-center gap-1 md:flex">
        {TABS.map(({ to, label, end }) => <NavLink key={to} to={to} end={end}
          className={({ isActive }) => cx('inline-grid min-h-11 place-items-center rounded-lg px-3 text-sm font-semibold no-underline', isActive ? 'bg-sage-light text-pine' : 'text-muted-strong hover:bg-sage-light')}>{label}</NavLink>)}
      </nav>
      <span className="grow" />
      <span className="hidden text-[13px] text-muted-strong sm:inline">{household.name}</span>
      <button type="button" className={iconButton} aria-label={resolved === 'dark' ? 'Switch to the light theme' : 'Switch to the dark theme'} onClick={() => setPreference(resolved === 'dark' ? 'light' : 'dark')}>
        {resolved === 'dark' ? <Sun aria-hidden /> : <Moon aria-hidden />}
      </button>
      <button type="button" className={iconButton} aria-label="Sign out" onClick={() => { auth.signOut(); queryClient.clear(); void navigate('/sign-in', { replace: true }); }}>
        <LogOut aria-hidden />
      </button>
    </header>
    <main id="main-content" tabIndex={-1} className="mx-auto w-full max-w-3xl px-4 py-5 outline-none md:px-6 md:py-8"><Outlet /></main>
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-30 grid min-h-[calc(var(--tabbar-h)+env(safe-area-inset-bottom,0px))] grid-cols-3 border-t border-line bg-surface px-2 pt-1.5 md:hidden" style={{ paddingBottom: 'env(safe-area-inset-bottom, 0px)' }}>
      {TABS.map(({ to, label, icon: Icon, end }) => <NavLink key={to} to={to} end={end}
        className={({ isActive }) => cx('flex min-h-12 flex-col items-center justify-center gap-1 rounded-lg px-3 py-1 text-[11px] font-semibold no-underline', isActive ? 'bg-sage-light text-pine' : 'text-muted-strong')}>
        <Icon aria-hidden className="size-5" />{label}
      </NavLink>)}
    </nav>
  </div>;
}
