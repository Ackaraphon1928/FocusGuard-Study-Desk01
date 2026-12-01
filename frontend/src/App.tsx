import { Component, Suspense, lazy, useEffect, useRef, type ReactNode } from 'react';
import { Link, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Cpu, History, House, Settings, Sofa, type LucideIcon } from 'lucide-react';
import { useAssignments, useDesk, usePairing } from './lib/queries';
import { dismissToast, notify } from './lib/toast';
import { CheckToastHost, LockBanner } from './components/assignments';
import { EvidenceNotice } from './components/assignments/EvidenceNotice';
import { NudgeOverlay } from './components/assignments/NudgeOverlay';
import { Badge, Button, Card, LoadingState } from './components/console';
import { CalibrationPrompt } from './components/CalibrationPrompt';
import { EnforcementAlert } from './components/EnforcementAlert';
import { ReminderHost } from './components/ReminderHost';

const HomePage = lazy(() => import('./pages/HomePage').then(module => ({ default: module.HomePage })));
const SetupPage = lazy(() => import('./pages/SetupPage').then(module => ({ default: module.SetupPage })));
const AssignmentPage = lazy(() => import('./pages/AssignmentPage').then(module => ({ default: module.AssignmentPage })));
const HandinPage = lazy(() => import('./pages/HandinPage').then(module => ({ default: module.HandinPage })));
const HandinCapturePage = lazy(() => import('./pages/HandinCapturePage').then(module => ({ default: module.HandinCapturePage })));
const GuardianViewPage = lazy(() => import('./pages/GuardianViewPage').then(module => ({ default: module.GuardianViewPage })));
const MyDeskPage = lazy(() => import('./pages/MyDeskPage').then(module => ({ default: module.MyDeskPage })));
const HistoryPage = lazy(() => import('./pages/HistoryPage').then(module => ({ default: module.HistoryPage })));
const SessionSummaryPage = lazy(() => import('./pages/SessionSummaryPage').then(module => ({ default: module.SessionSummaryPage })));
const SensorsPage = lazy(() => import('./pages/SensorsPage').then(module => ({ default: module.SensorsPage })));
const SettingsPage = lazy(() => import('./pages/SettingsPage').then(module => ({ default: module.SettingsPage })));
const AdminPage = lazy(() => import('./pages/AdminPage').then(module => ({ default: module.AdminPage })));
const CalibratePage = lazy(() => import('./pages/CalibratePage').then(module => ({ default: module.CalibratePage })));

const navigation: Array<{ path: string; label: string; icon: LucideIcon }> = [
  { path: '/home', label: 'Home', icon: House },
  { path: '/desk', label: 'My desk', icon: Sofa },
  { path: '/history', label: 'History', icon: History },
  { path: '/sensors', label: 'Desk & sensors', icon: Cpu },
  { path: '/settings', label: 'Settings', icon: Settings },
];

function pageTitle(pathname: string): string {
  if (pathname === '/setup') return 'Setup';
  if (pathname === '/guardian-view') return 'What my guardian sees';
  if (pathname.startsWith('/assignments/')) return 'Assignment';
  if (pathname.startsWith('/history/')) return 'Session';
  if (pathname.startsWith('/calibrate') || pathname === '/settings/calibrate') return 'Calibrate posture';
  if (pathname.startsWith('/settings/admin')) return 'Admin';
  return navigation.find(item => pathname === item.path || pathname.startsWith(`${item.path}/`))?.label ?? 'Home';
}

class PageErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed
      ? <Card className="p-8"><h2 className="text-lg font-semibold">This screen hit a problem.</h2><p className="mt-3 text-sm text-muted-strong">Reload the page to try again.</p><Button className="mt-5" onClick={() => window.location.reload()}>Reload</Button></Card>
      : this.props.children;
  }
}

export function App() {
  const location = useLocation();
  const desk = useDesk();
  const assignments = useAssignments();
  const pairing = usePairing();
  const state = desk.data;
  const title = pageTitle(location.pathname);
  const unreachable = desk.isError;
  const status = unreachable ? 'Reconnecting…' : state ? 'Desk online' : 'Connecting…';
  const shellLocking = assignments.locking
    && location.pathname !== `/assignments/${assignments.locking.assignment_id}`
    && !location.pathname.startsWith(`/assignments/${assignments.locking.assignment_id}/handin`)
    && location.pathname !== '/guardian-view'
    ? assignments.locking
    : null;
  const needsSetup = pairing.data?.pin_set === false
    && !assignments.isLoading
    && !assignments.locked
    && location.pathname !== '/setup';

  useEffect(() => {
    document.title = `${title} · ParentSense`;
  }, [title]);
  useEffect(() => { window.scrollTo({ top: 0, behavior: 'instant' }); }, [location.pathname]);

  const refetchDeskRef = useRef(desk.refetch);
  useEffect(() => {
    refetchDeskRef.current = desk.refetch;
  }, [desk.refetch]);

  const unreachableMessage = state
    ? 'Can’t reach the desk service. Showing the last readings.'
    : 'Can’t reach the desk service. It reconnects by itself once it’s running.';
  const UNREACHABLE_TOAST_ID = 'desk-unreachable';
  const lastUnreachableRef = useRef<string | null>(null);
  useEffect(() => {
    const showUnreachableToast = (message: string) => {
      notify({
        id: UNREACHABLE_TOAST_ID,
        message,
        tone: 'warning',
        actionLabel: 'Retry',
        onAction: () => {
          void refetchDeskRef.current().then(result => {
            if (result.isError && lastUnreachableRef.current === message) {
              showUnreachableToast(message);
            }
          });
        },
      });
    };

    if (unreachable) {
      if (lastUnreachableRef.current !== unreachableMessage) {
        lastUnreachableRef.current = unreachableMessage;
        showUnreachableToast(unreachableMessage);
      }
      return;
    }
    if (lastUnreachableRef.current !== null) {
      lastUnreachableRef.current = null;
      dismissToast(UNREACHABLE_TOAST_ID);
    }
  }, [unreachable, unreachableMessage]);

  return <>
    <a href="#main-content" onClick={event => { event.preventDefault(); document.getElementById('main-content')?.focus(); }} className="fixed top-2 left-2 z-100 -translate-y-24 rounded-lg bg-surface p-3 text-pine focus:translate-y-0">Skip to content</a>
    <header className="sticky top-0 z-40 flex h-14 items-center gap-4 border-b border-line bg-surface px-4 sm:h-16 sm:gap-6 sm:px-6">
      <Link to="/home" aria-label="ParentSense home" className="font-display text-xl font-bold tracking-tight text-ink no-underline">Parent<span className="text-pine">Sense</span></Link>
      <nav aria-label="Main navigation" className="fixed inset-x-0 bottom-0 z-40 flex h-(--tabbar-h) border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] sm:static sm:h-auto sm:flex-1 sm:gap-1 sm:border-t-0 sm:bg-transparent sm:pb-0">
        {navigation.map(({ path, label, icon: Icon }) => <NavLink key={path} to={path} className={({ isActive }) => `flex min-h-12 flex-1 flex-col items-center justify-start gap-1 px-1 pt-2 text-center text-[11px] leading-[1.1] font-medium no-underline transition-colors sm:min-h-10 sm:flex-none sm:flex-row sm:justify-center sm:gap-2 sm:rounded-lg sm:px-3 sm:pt-0 sm:text-sm ${isActive ? 'font-semibold text-pine sm:bg-sage-light' : 'text-muted-strong hover:text-ink sm:hover:bg-sage-light'}`}><Icon aria-hidden className="size-5 sm:size-4" />{label}</NavLink>)}
      </nav>
      <div className="ml-auto flex items-center gap-3 text-xs text-muted-strong sm:ml-0">
        {state?.mode === 'demo' && <Badge tone="muted">Simulated data</Badge>}
        <span className="inline-flex items-center gap-2"><span aria-hidden className={`size-2 rounded-full ${unreachable ? 'bg-warning-ink' : state ? 'bg-pine' : 'bg-muted'}`} />{status}</span>
      </div>
    </header>
    <main id="main-content" tabIndex={-1} className="mx-auto max-w-4xl px-4 pt-6 pb-28 outline-none sm:px-6 sm:pt-8 sm:pb-12">
      {shellLocking && (
        <LockBanner
          className="mb-6"
          paused={shellLocking.state === 'PAUSED'}
          detail={shellLocking.state === 'HANDIN_PENDING' ? 'hand-in in progress · settings locked' : undefined}
          action={
            <Link
              to={`/assignments/${shellLocking.assignment_id}`}
              className="text-sm font-semibold text-pine no-underline hover:underline"
            >
              Open assignment
            </Link>
          }
        />
      )}
      <PageErrorBoundary key={location.pathname}>
        <Suspense fallback={<LoadingState />}>
          {needsSetup ? (
            <Navigate to="/setup" replace />
          ) : (
            <Routes>
              <Route path="/setup" element={<SetupPage />} />
              <Route path="/home" element={<HomePage />} />
              <Route path="/assignments/:id" element={<AssignmentPage />} />
              <Route path="/assignments/:id/handin" element={<HandinPage />} />
              <Route path="/assignments/:id/handin/capture" element={<HandinCapturePage />} />
              <Route path="/guardian-view" element={<GuardianViewPage />} />
              <Route path="/desk" element={<MyDeskPage />} />
              <Route path="/history" element={<HistoryPage />} />
              <Route path="/history/:id" element={<SessionSummaryPage />} />
              <Route path="/sensors" element={<SensorsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/settings/admin" element={<AdminPage />} />
              <Route path="/calibrate" element={<CalibratePage />} />
              <Route path="/settings/calibrate" element={<Navigate to="/calibrate" replace />} />
              <Route path="/overview" element={<Navigate to="/desk" replace />} />
              <Route path="/sessions" element={<Navigate to="/history" replace />} />
              <Route path="/analytics" element={<Navigate to="/history" replace />} />
              <Route path="/devices" element={<Navigate to="/sensors" replace />} />
              <Route path="*" element={<Navigate to="/home" replace />} />
            </Routes>
          )}
        </Suspense>
      </PageErrorBoundary>
    </main>
    <ReminderHost />
    <EnforcementAlert />
    <NudgeOverlay />
    <CalibrationPrompt />
    <EvidenceNotice enabled={assignments.active?.state === 'ACTIVE'} />
    <CheckToastHost enabled={assignments.active?.state === 'ACTIVE'} />
  </>;
}
