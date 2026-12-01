import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import type { AssignmentView, FamilyRules, FamilyRulesView, GuardianView, LedgerTotals } from '../client';
import { App } from '../App';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { GuardianViewPage } from './GuardianViewPage';

function makeLedgerTotals(seconds: LedgerTotals['seconds'] = {}): LedgerTotals {
  return {
    seconds: {
      on_task: 0,
      screen: 0,
      off_task: 0,
      break: 0,
      unverified: 0,
      paused: 0,
      offline: 0,
      ...seconds,
    },
    unverified_by_reason: {},
  };
}

function makeAssignment(overrides: Partial<AssignmentView> = {}): AssignmentView {
  return {
    assignment_id: 'a-1',
    household_id: 'hh-1',
    student_id: 'stu-1',
    thing_id: 'desk-1',
    created_by: 'parent-1',
    kind: 'homework',
    title: 'Math worksheet 4.2',
    subject: 'Math',
    work_type: 'paper',
    expected_minutes: 45,
    start_after: '2026-11-30T10:00:00Z',
    due_by: '2026-11-30T13:00:00Z',
    allow_late: true,
    handin_methods: ['photo', 'mark_done'],
    handin_default: 'photo',
    state: 'ACTIVE',
    seen_at: '2026-11-30T10:05:00Z',
    redo_count: 0,
    current: {
      category: 'on_task',
      reason: null,
      elapsed_seconds: 840,
      remaining_seconds: 1860,
      since: '2026-11-30T10:14:00Z',
    },
    ledger: makeLedgerTotals({ on_task: 840, off_task: 180, break: 120 }),
    ...overrides,
  };
}

function makeRules(overrides: Partial<FamilyRules> = {}): FamilyRules {
  return {
    age_profile: 'lower_secondary',
    spot_checks: 'normal',
    ai_images: true,
    enforcement_buzzer: true,
    evidence_photos: { off_task: false, posture: false },
    report_persona: 'supportive',
    cousin_name: '',
    ...overrides,
  };
}

function mockGuardianFetch(options: {
  guardianView: GuardianView | 'disabled';
  familyRules: FamilyRulesView | 'disabled';
}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input).split('?')[0]!;
    if (path === '/api/guardian-view') {
      if (options.guardianView === 'disabled') {
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }
      return Response.json(options.guardianView);
    }
    if (path === '/api/family-rules') {
      if (options.familyRules === 'disabled') {
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }
      return Response.json(options.familyRules);
    }
    return Response.json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('What my guardian sees (C-10)', () => {
  it('renders plain-word rules, shares, lock status, active assignment ledger, evidence placeholder, and never shows cousin_name', async () => {
    const rules = makeRules({
      spot_checks: 'frequent',
      evidence_photos: { off_task: true, posture: false },
      ai_images: true,
      enforcement_buzzer: true,
      age_profile: 'lower_secondary',
      report_persona: 'asian_parent',
      cousin_name: 'Cousin Bank',
    });
    const active = makeAssignment();

    mockGuardianFetch({
      guardianView: {
        active,
        rules,
        shares: [
          'Assignment time ledger and current status',
          'Room temperature and noise level',
          'Posture summary and chair occupancy',
        ],
        sharing_paused: false,
      },
      familyRules: {
        paired: true,
        locked: true,
        rules,
      },
    });

    renderWorkspace(<GuardianViewPage />, '/guardian-view');

    expect(await screen.findByRole('heading', { level: 1, name: 'What my guardian sees' })).toBeInTheDocument();
    expect(
      screen.getByText('This is the same view the Portal shows, made by the same filter. No live camera feed is ever sent.'),
    ).toBeInTheDocument();

    // Back link points to active assignment
    expect(screen.getByRole('link', { name: 'Back to the assignment' })).toHaveAttribute('href', '/assignments/a-1');

    // Lock status banner
    expect(screen.getByRole('status')).toHaveTextContent('Assignment running · checks on · settings locked');

    // Active assignment card with StateChip, LedgerBar, and link
    expect(screen.getByText('Math worksheet 4.2')).toBeInTheDocument();
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /14 min on task, 3 min off task, 2 min break/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open assignment' })).toHaveAttribute('href', '/assignments/a-1');

    // Shares list from /api/guardian-view
    expect(screen.getByRole('heading', { level: 2, name: 'Shared right now' })).toBeInTheDocument();
    expect(screen.getByText('Assignment time ledger and current status')).toBeInTheDocument();
    expect(screen.getByText('Room temperature and noise level')).toBeInTheDocument();
    expect(screen.getByText('Posture summary and chair occupancy')).toBeInTheDocument();

    // Plain-word calm Family rules (D28)
    expect(screen.getByRole('heading', { level: 2, name: 'Family rules' })).toBeInTheDocument();
    expect(screen.getByText('Random checks, about every 45 seconds on average')).toBeInTheDocument();
    expect(screen.getByText('Desk-area photo to cloud AI when the desk can’t tell: on')).toBeInTheDocument();
    expect(screen.getByText('A camera photo, your face included. Never stored.')).toBeInTheDocument();
    expect(screen.getByText('Buzzer when off-task is confirmed twice: on')).toBeInTheDocument();
    expect(screen.getByText('Photos of off-task moments: on')).toBeInTheDocument();
    expect(screen.getByText('Photos of posture warnings: off')).toBeInTheDocument();
    expect(screen.getByText('Report style: Asian Parent Mode')).toBeInTheDocument();
    expect(screen.getByText('Only changes guardian reports; this Console stays calm.')).toBeInTheDocument();
    expect(screen.getByText('Set by your guardian. Read-only on this desk.')).toBeInTheDocument();

    // D27: cousin_name must never appear on the Console
    expect(screen.queryByText(/Cousin Bank/i)).not.toBeInTheDocument();

    // Evidence photos placeholder section
    const evidenceRegion = screen.getByRole('region', { name: 'Evidence photos' });
    expect(within(evidenceRegion).getByRole('heading', { level: 2, name: 'Evidence photos' })).toBeInTheDocument();
    expect(
      within(evidenceRegion).getByText(
        'No photos have been saved for this assignment.',
      ),
    ).toBeInTheDocument();

    // Outside assignments card
    expect(screen.getByRole('heading', { level: 2, name: 'Outside assignments' })).toBeInTheDocument();
    expect(screen.getByText('Outside assignments, your guardian only sees that the desk is online.')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Settings' })).not.toBeInTheDocument();
  });

  it('renders normal spot checks, off evidence photos, unlocked status, and empty shares text', async () => {
    const rules = makeRules({
      spot_checks: 'normal',
      evidence_photos: { off_task: false, posture: false },
      ai_images: false,
      enforcement_buzzer: false,
      report_persona: 'supportive',
    });

    mockGuardianFetch({
      guardianView: {
        active: null,
        rules,
        shares: [],
        sharing_paused: false,
      },
      familyRules: {
        paired: true,
        locked: false,
        rules,
      },
    });

    renderWorkspace(<GuardianViewPage />, '/guardian-view');

    expect(await screen.findByText('Random checks, about every 90 seconds on average')).toBeInTheDocument();
    expect(screen.getByText('Desk-area photo to cloud AI when the desk can’t tell: off')).toBeInTheDocument();
    expect(screen.getByText('Buzzer when off-task is confirmed twice: off')).toBeInTheDocument();
    expect(screen.getByText('Photos of off-task moments: off')).toBeInTheDocument();
    expect(screen.getByText('Photos of posture warnings: off')).toBeInTheDocument();
    expect(screen.getByText('Report style: Supportive')).toBeInTheDocument();

    expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/home');
    expect(screen.getByText('Desk settings are unlocked.')).toBeInTheDocument();
    expect(screen.getByText('Unlocked')).toBeInTheDocument();
    expect(screen.getByText('Only desk online status is shared right now.')).toBeInTheDocument();

    const evidenceRegion = screen.getByRole('region', { name: 'Evidence photos' });
    expect(
      within(evidenceRegion).getByText('Evidence photos are turned off. No photos are saved during assignments.'),
    ).toBeInTheDocument();
  });

  it('shows paused sharing notice and paused lock banner when sharing_paused is true', async () => {
    const rules = makeRules({ spot_checks: 'off' });
    const paused = makeAssignment({ state: 'PAUSED' });

    mockGuardianFetch({
      guardianView: {
        active: paused,
        rules,
        shares: ['Sharing is paused'],
        sharing_paused: true,
      },
      familyRules: {
        paired: true,
        locked: true,
        rules,
      },
    });

    renderWorkspace(<GuardianViewPage />, '/guardian-view');

    expect(await screen.findByText('Sharing is paused. Your guardian sees that you paused.')).toBeInTheDocument();
    expect(screen.getByText('Sharing paused · settings locked')).toBeInTheDocument();
    expect(screen.getByText('Random checks: off')).toBeInTheDocument();
  });

  it('uses solo wording when age_profile is solo', async () => {
    const rules = makeRules({ age_profile: 'solo', report_persona: 'asian_parent', cousin_name: 'Cousin Bank' });

    mockGuardianFetch({
      guardianView: {
        active: null,
        rules,
        shares: [],
        sharing_paused: false,
      },
      familyRules: {
        paired: true,
        locked: false,
        rules,
      },
    });

    renderWorkspace(<GuardianViewPage />, '/guardian-view');

    expect(await screen.findByRole('heading', { level: 1, name: 'What’s saved to my account' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'My rules' })).toBeInTheDocument();
    expect(screen.getByText('Managed in your Portal.')).toBeInTheDocument();
    expect(screen.queryByText(/Report style/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Cousin Bank/i)).not.toBeInTheDocument();
  });

  it('renders unpaired notice when desk is not paired with a guardian', async () => {
    mockGuardianFetch({
      guardianView: {
        active: null,
        rules: null,
        shares: [],
        sharing_paused: false,
      },
      familyRules: {
        paired: false,
        locked: false,
        rules: null,
      },
    });

    renderWorkspace(<GuardianViewPage />, '/guardian-view');

    expect(await screen.findByText('Not paired with a guardian. Nothing is shared.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 2, name: 'Family rules' })).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('still shows active assignment and lock status when unpaired in local demo mode', async () => {
    const active = makeAssignment({ state: 'ACTIVE' });
    mockGuardianFetch({
      guardianView: {
        active,
        rules: null,
        shares: [],
        sharing_paused: false,
      },
      familyRules: {
        paired: false,
        locked: true,
        rules: null,
      },
    });

    renderWorkspace(<GuardianViewPage />, '/guardian-view');

    expect(await screen.findByText('Not paired with a guardian. Nothing is shared.')).toBeInTheDocument();
    expect(screen.getByText('Math worksheet 4.2')).toBeInTheDocument();
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /14 min on task/ })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Assignment running · checks on · settings locked');
  });

  it('renders unpaired notice with no error toast when ParentSense endpoints return 404', async () => {
    const fetchMock = mockGuardianFetch({
      guardianView: 'disabled',
      familyRules: 'disabled',
    });

    renderWorkspace(<GuardianViewPage />, '/guardian-view');

    expect(await screen.findByText('Not paired with a guardian. Nothing is shared.')).toBeInTheDocument();
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith('/api/guardian-view', expect.anything());
      expect(fetchMock).toHaveBeenCalledWith('/api/family-rules', expect.anything());
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('routes /guardian-view inside App and sets document.title', async () => {
    const rules = makeRules();
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments') return Response.json([]);
      if (path === '/api/guardian-view') {
        return Response.json({ active: null, rules, shares: [], sharing_paused: false } satisfies GuardianView);
      }
      if (path === '/api/family-rules') {
        return Response.json({ paired: true, locked: false, rules } satisfies FamilyRulesView);
      }
      return Response.json([]);
    }));

    renderWorkspace(<App />, '/guardian-view');

    expect(
      await screen.findByRole('heading', { level: 1, name: 'What my guardian sees' }, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(document.title).toBe('What my guardian sees · ParentSense');
  });
});
