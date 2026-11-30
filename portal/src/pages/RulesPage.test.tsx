import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import type { SettingsView } from '../client';
import { HouseholdGate } from '../components/HouseholdGate';
import { assignment, ME, ONLINE_STATUS, SETTINGS, STUDENTS } from '../test/fixtures';
import { mockApi, renderWithProviders, type Routes as ApiRoutes } from '../test/render';
import { RulesPage } from './RulesPage';

const ASIAN: SettingsView = {
  custom: false, sync: 'waiting_for_desk',
  rules: {
    ...SETTINGS.rules, report_persona: 'asian_parent', spot_checks: 'frequent', enforcement_buzzer: true,
    evidence_photos: { off_task: true, posture: true }, cousin_name: 'your cousin',
  },
};

const base: ApiRoutes = {
  'GET /v1/me': ME,
  'GET /v1/households/h1/students': STUDENTS,
  'GET /v1/devices/desk001/settings': SETTINGS,
  'GET /v1/devices/desk001/status': ONLINE_STATUS,
};

function renderRules() {
  return renderWithProviders(
    <Routes><Route element={<HouseholdGate />}><Route path="/rules" element={<RulesPage />} /></Route></Routes>,
    { route: '/rules' },
  );
}

describe('RulesPage (P-03)', () => {
  it('applies a persona with one request that carries only the persona, then shows the server preset', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'PATCH /v1/devices/desk001/settings': ASIAN });
    renderRules();
    const persona = await screen.findByRole('radiogroup', { name: 'Parenting style' });
    expect(within(persona).getByRole('radio', { name: /Supportive/ })).toBeChecked();
    expect(screen.queryByLabelText(/cousin’s name/)).not.toBeInTheDocument();

    await user.click(within(persona).getByRole('radio', { name: /Asian Parent Mode/ }));

    expect(await screen.findByLabelText('Photos of off-task moments')).toBeChecked();
    expect(calls.filter(call => call.method === 'PATCH').map(call => call.body)).toEqual([{ report_persona: 'asian_parent' }]);
    expect(screen.getByLabelText('Photos of posture warnings')).toBeChecked();
    expect(screen.getByRole('radio', { name: 'Frequent' })).toBeChecked();
    expect(screen.getByLabelText('Your cousin’s name (fictional)')).toHaveValue('your cousin');
  });

  it('sends only the changed fields on Save and shows the Custom chip the server returns', async () => {
    const user = userEvent.setup();
    const custom: SettingsView = { ...ASIAN, custom: true, rules: { ...ASIAN.rules, spot_checks: 'off' } };
    const { calls } = mockApi({ ...base, 'GET /v1/devices/desk001/settings': ASIAN, 'PATCH /v1/devices/desk001/settings': custom });
    renderRules();
    await user.click(await screen.findByRole('radio', { name: 'Off' }));
    expect(screen.queryByText('Custom')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save rules' }));
    expect(await screen.findByText('Custom')).toBeInTheDocument();
    expect(calls.filter(call => call.method === 'PATCH').map(call => call.body)).toEqual([{ spot_checks: 'off' }]);
    expect(screen.getByRole('button', { name: 'Save rules' })).toBeDisabled();
  });

  it('nests an evidence-photo change under evidence_photos', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'PATCH /v1/devices/desk001/settings': SETTINGS });
    renderRules();
    await user.click(await screen.findByLabelText('Photos of posture warnings'));
    await user.click(screen.getByRole('button', { name: 'Save rules' }));
    await screen.findByText('Applied on the desk');
    expect(calls.find(call => call.method === 'PATCH')!.body).toEqual({ evidence_photos: { posture: true } });
  });

  it('shows the sync state of the rules', async () => {
    mockApi({ ...base, 'GET /v1/devices/desk001/settings': { ...SETTINGS, sync: 'waiting_for_desk' } });
    renderRules();
    expect(await screen.findByText('Waiting for the desk')).toBeInTheDocument();
  });

  it('says rules change from the next assignment while one is running', async () => {
    mockApi({
      ...base,
      'GET /v1/devices/desk001/status': { ...ONLINE_STATUS, current: { assignment_id: 'a1', title: 'Math', kind: 'homework', state: 'ACTIVE', attempt: 1, started_at: null, totals: null, current_label: null, provisional: false } },
      'GET /v1/assignments': [assignment({ state: 'ACTIVE' })],
    });
    renderRules();
    expect(await screen.findByText('Rules change from the next assignment.')).toBeInTheDocument();
  });

  it('shows a failed save as a toast with Try again and keeps the edits', async () => {
    const user = userEvent.setup();
    mockApi({ ...base, 'PATCH /v1/devices/desk001/settings': new Response(JSON.stringify({ detail: 'Check the family rules.' }), { status: 422 }) });
    renderRules();
    await user.click(await screen.findByRole('radio', { name: 'Frequent' }));
    await user.click(screen.getByRole('button', { name: 'Save rules' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Check the family rules.');
    expect(screen.getByRole('radio', { name: 'Frequent' })).toBeChecked();
  });

  it('sends unsaved edits along with a persona instead of dropping them', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'PATCH /v1/devices/desk001/settings': ASIAN });
    renderRules();
    await user.click(await screen.findByLabelText('Buzzer for confirmed phone use'));
    await user.click(screen.getByRole('radio', { name: /Asian Parent Mode/ }));
    await screen.findByLabelText('Your cousin’s name (fictional)');
    expect(calls.filter(call => call.method === 'PATCH').map(call => call.body)).toEqual([{ report_persona: 'asian_parent', enforcement_buzzer: false }]);
  });

  it('never sends a blank cousin name: Save is disabled with a hint', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'GET /v1/devices/desk001/settings': ASIAN });
    renderRules();
    const field = await screen.findByLabelText('Your cousin’s name (fictional)');
    await user.clear(field);
    await user.type(field, '   ');
    expect(screen.getByText('Enter a name, or pick Supportive.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save rules' })).toBeDisabled();
    expect(calls.some(call => call.method === 'PATCH')).toBe(false);
  });

  it('trims the cousin name before it is sent', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'GET /v1/devices/desk001/settings': ASIAN, 'PATCH /v1/devices/desk001/settings': ASIAN });
    renderRules();
    const field = await screen.findByLabelText('Your cousin’s name (fictional)');
    await user.clear(field);
    await user.type(field, '  Cousin Bank ');
    await user.click(screen.getByRole('button', { name: 'Save rules' }));
    await screen.findByText('Waiting for the desk');
    expect(calls.find(call => call.method === 'PATCH')!.body).toEqual({ cousin_name: 'Cousin Bank' });
  });
});
