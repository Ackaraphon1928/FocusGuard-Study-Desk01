import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import { Route, Routes } from 'react-router-dom';
import type { DeviceStatus } from '../client';
import { HouseholdGate } from '../components/HouseholdGate';
import { assignment, ME, ME_UNPAIRED, ONLINE_STATUS, STUDENTS } from '../test/fixtures';
import { fixNow } from '../test/clock';
import { mockApi, renderWithProviders, type Routes as ApiRoutes } from '../test/render';
import { HomePage } from './HomePage';

fixNow();

const RUNNING: DeviceStatus = {
  ...ONLINE_STATUS,
  current: {
    assignment_id: 'a1', title: 'Math worksheet 4.2', kind: 'homework', state: 'ACTIVE', attempt: 1,
    started_at: '2026-12-01T10:07:00Z', current_label: 'WRITING', provisional: false,
    totals: { seconds: { on_task: 1380 }, unverified_by_reason: {} },
  },
};

const base: ApiRoutes = {
  'GET /v1/me': ME,
  'GET /v1/households/h1/students': STUDENTS,
  'GET /v1/devices/desk001/status': ONLINE_STATUS,
  'GET /v1/assignments': [],
};

function renderHome() {
  return renderWithProviders(<Routes><Route element={<HouseholdGate />}><Route path="/" element={<HomePage />} /></Route></Routes>);
}

describe('HomePage (P-04)', () => {
  it('shows an offline desk with the time it was last seen in the household zone', async () => {
    mockApi({ ...base, 'GET /v1/devices/desk001/status': { ...ONLINE_STATUS, online: false, last_seen: '2026-12-01T10:42:00Z' } });
    renderHome();
    expect(await screen.findByText('Offline since 17:42')).toBeInTheDocument();
    expect(screen.getByText(/The desk is offline\. It keeps recording on its own/)).toBeInTheDocument();
  });

  it('shows the running assignment, minutes so far, the current activity and a link to the live view', async () => {
    mockApi({ ...base, 'GET /v1/devices/desk001/status': RUNNING, 'GET /v1/assignments': [assignment({ state: 'ACTIVE' })] });
    renderHome();
    expect(await screen.findByText('Math worksheet 4.2')).toBeInTheDocument();
    expect(screen.getByText('23 of 45 min')).toBeInTheDocument();
    expect(screen.getByText('Now: Writing')).toBeInTheDocument();
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Ploy’s desk/ })).toHaveAttribute('href', '/assignments/a1/live');
  });

  it('lists submitted work under "Needs your review" and today’s scheduled work under "Later today"', async () => {
    mockApi({
      ...base,
      'GET /v1/assignments': [
        assignment({ assignment_id: 'a2', title: 'Science notes ch. 3', state: 'SUBMITTED' }),
        assignment({ assignment_id: 'a3', title: 'Thai reading', kind: 'study_block', handin_methods: [], handin_default: null, start_after: '2026-12-01T13:00:00Z', due_by: '2026-12-01T15:00:00Z' }),
        assignment({ assignment_id: 'a4', title: 'Tomorrow only', start_after: '2026-12-02T10:00:00Z', due_by: '2026-12-02T13:00:00Z' }),
      ],
    });
    renderHome();
    const review = (await screen.findByRole('heading', { name: 'Needs your review' })).closest('section')!;
    expect(within(review).getByRole('link', { name: /Science notes ch\. 3/ })).toHaveAttribute('href', '/assignments/a2');
    const later = screen.getByRole('heading', { name: 'Later today' }).closest('section')!;
    expect(within(later).getByText('Thai reading')).toBeInTheDocument();
    expect(within(later).getByText(/Study block · from 20:00/)).toBeInTheDocument();
    expect(within(later).queryByText('Tomorrow only')).not.toBeInTheDocument();
  });

  it('says the desk clock has not synced as a lasting notice', async () => {
    mockApi({ ...base, 'GET /v1/devices/desk001/status': { ...ONLINE_STATUS, health: { event_id: 'e', thing_id: 'desk001', ts: '2026-12-01T10:29:00Z', source: 'pi', clock_synced: false, online: true, versions: {}, pi_temperature_c: null, outbox_depth: 0, locked: false, chair_link: 'offline' } as never } });
    renderHome();
    expect(await screen.findByText(/The desk’s clock hasn’t synced yet/)).toBeInTheDocument();
  });

  it('asks to pair a desk when there is none', async () => {
    mockApi({ ...base, 'GET /v1/me': ME_UNPAIRED });
    renderHome();
    expect(await screen.findByText('Pair Ploy’s desk to begin')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Pair a desk' })).toHaveAttribute('href', '/pair');
  });
});
