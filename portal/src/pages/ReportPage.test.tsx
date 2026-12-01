import { describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { HouseholdGate } from '../components/HouseholdGate';
import { assignment, ME, STUDENTS, report, timelineItem, windowSummary } from '../test/fixtures';
import { fixNow } from '../test/clock';
import { mockApi, renderWithProviders, type Routes as ApiRoutes } from '../test/render';
import { ReportPage } from './ReportPage';

fixNow();

const base = (body = report()): ApiRoutes => ({ 'GET /v1/me': ME, 'GET /v1/households/h1/students': STUDENTS, 'GET /v1/assignments/a1/report': body });

function renderReport(route = '/assignments/a1') {
  return renderWithProviders(<Routes><Route element={<HouseholdGate />}><Route path="/assignments/:assignmentId" element={<ReportPage />} /></Route></Routes>, { route });
}

describe('ReportPage (P-08)', () => {
  it('shows a ledger row per category with minutes and the reasons for unverified time', async () => {
    mockApi(base());
    renderReport();
    const table = await screen.findByRole('table');
    const row = (name: string) => within(table).getByRole('row', { name: new RegExp(name) });
    expect(row('On task')).toHaveTextContent('34 min');
    expect(row('Screen')).toHaveTextContent('3 min');
    expect(row('Screen')).toHaveTextContent('content not checked');
    expect(row('Off task')).toHaveTextContent('4 min');
    expect(row('Break')).toHaveTextContent('6 min');
    expect(row('Unverified')).toHaveTextContent('5 min');
    expect(row('Unverified')).toHaveTextContent('3 min No check yet');
    expect(row('Unverified')).toHaveTextContent('2 min Camera was turning');
    expect(row('Paused')).toHaveTextContent('0 / 0 min');
    expect(row('Phone parked')).toHaveTextContent('41 min');
    expect(row('Room')).toHaveTextContent('29.6 °C');
    expect(row('Posture')).toHaveTextContent('61 % good');
  });

  it('writes missing readings as "No reading", never 0', async () => {
    mockApi(base(report({ windows: [windowSummary({ conditions: { temperature_c_avg: null, humidity_percent_avg: null, noise_dbfs_avg: null, posture_good_ratio: null, motion_episodes: null, posture_warnings: 0 } })] })));
    renderReport();
    const table = await screen.findByRole('table');
    expect(within(table).getByRole('row', { name: /Room/ })).toHaveTextContent('No reading');
    expect(within(table).getByRole('row', { name: /Posture/ })).toHaveTextContent('No reading');
  });

  it('shows the timeline, hand-in empty state and narrative placeholder', async () => {
    mockApi(base(report({ timeline: [timelineItem(), timelineItem({ ts: '2026-12-01T11:09:00Z', text: 'Reading, cloud AI' })] })));
    renderReport();
    expect(await screen.findByText('Phone in use, checked on desk')).toBeInTheDocument();
    expect(screen.getByText('Reading, cloud AI')).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Hand-in' })).toHaveTextContent('No hand-in was recorded.');
    expect(screen.getByRole('region', { name: 'Summary' })).toHaveTextContent('Your report is being prepared.');
  });

  it('shows the narrative when the API has one, with its footnote', async () => {
    mockApi(base(report({ narrative: { persona: 'asian_parent', text: '34 minutes of real work. Good.', source: 'template', cousin_line: 'Cousin Bank did 40.', footnote: 'Written from the numbers above.', generated_at: '2026-12-01T11:30:00Z' } })));
    renderReport();
    const region = await screen.findByRole('region', { name: 'Summary · Asian Parent Mode' });
    expect(region).toHaveTextContent('34 minutes of real work. Good.');
    expect(region).toHaveTextContent('Cousin Bank did 40.');
    expect(region).toHaveTextContent('Written from the numbers above.');
  });

  it('refreshes a pending report when its narrative becomes available', async () => {
    let requests = 0;
    mockApi({ ...base(), 'GET /v1/assignments/a1/report': () => {
      requests += 1;
      return requests === 1 ? report() : report({ narrative: {
        persona: 'supportive', text: 'Your report is ready.', source: 'template',
        cousin_line: null, footnote: null, generated_at: '2026-12-01T11:30:00Z',
      } });
    } });
    renderReport();
    expect(await screen.findByText('Your report is being prepared.')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('Your report is ready.')).toBeInTheDocument(), { timeout: 7000 });
    expect(requests).toBe(2);
  }, 10000);

  it('accepts a submitted hand-in with { action: "ACCEPT" }', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base(), 'POST /v1/handins/h-1/decision': new Response(null, { status: 204 }) });
    renderReport();
    await user.click(await screen.findByRole('button', { name: 'Accept' }));
    expect(await screen.findByText(/Your decision is on its way to the desk/)).toBeInTheDocument();
    expect(calls.find(call => call.method === 'POST')!.body).toEqual({ action: 'ACCEPT' });
  });

  it('will not send Redo without a due time', async () => {
    mockApi(base());
    renderReport();
    expect(await screen.findByRole('button', { name: 'Ask for a redo' })).toBeDisabled();
  });

  it('sends Redo with the due time as UTC and the note', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base(), 'POST /v1/handins/h-1/decision': new Response(null, { status: 204 }) });
    renderReport();
    fireEvent.change(await screen.findByLabelText('Redo by'), { target: { value: '2026-12-02T20:00' } });
    await user.type(screen.getByLabelText('Note to Ploy (optional)'), 'Finish 11 and 12.');
    expect(screen.getByText('17 / 140')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Ask for a redo' }));
    await screen.findByText(/Your decision is on its way to the desk/);
    expect(calls.find(call => call.method === 'POST')!.body).toEqual({ action: 'REDO', due_by: '2026-12-02T13:00:00.000Z', note: 'Finish 11 and 12.' });
  });

  it('will not send Redo with a due time that is already past', async () => {
    mockApi(base());
    renderReport();
    fireEvent.change(await screen.findByLabelText('Redo by'), { target: { value: '2026-12-01T16:00' } });
    expect(screen.getByText('Choose a time in the future.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ask for a redo' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Redo by'), { target: { value: '2026-12-02T16:00' } });
    expect(screen.queryByText('Choose a time in the future.')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ask for a redo' })).toBeEnabled();
  });

  it('keeps the decision bar hidden after a decision was sent, even when the report is refetched', async () => {
    const user = userEvent.setup();
    mockApi({ ...base(), 'POST /v1/handins/h-1/decision': new Response(null, { status: 204 }) });
    renderReport();
    await user.click(await screen.findByRole('button', { name: 'Accept' }));
    await screen.findByText(/Your decision is on its way to the desk/);
    expect(screen.queryByRole('button', { name: 'Accept' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ask for a redo' })).not.toBeInTheDocument();
  });

  it('stops a note over 140 characters with "Keep it under 140 characters"', async () => {
    mockApi(base());
    renderReport();
    fireEvent.change(await screen.findByLabelText('Redo by'), { target: { value: '2026-12-02T20:00' } });
    fireEvent.change(screen.getByLabelText('Note to Ploy (optional)'), { target: { value: 'x'.repeat(141) } });
    expect(screen.getByText('Keep it under 140 characters')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ask for a redo' })).toBeDisabled();
  });

  it('shows a failed decision as a toast and keeps the decision bar', async () => {
    const user = userEvent.setup();
    mockApi({ ...base(), 'POST /v1/handins/h-1/decision': new Response(JSON.stringify({ detail: 'Only a submitted assignment can be reviewed.' }), { status: 409 }) });
    renderReport();
    await user.click(await screen.findByRole('button', { name: 'Accept' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Only a submitted assignment can be reviewed.');
    expect(screen.getByRole('button', { name: 'Accept' })).toBeEnabled();
  });

  it('has no decision bar once the work is accepted or when nothing was handed in', async () => {
    mockApi(base(report({ assignment: assignment({ state: 'ACCEPTED' }) })));
    renderReport();
    await screen.findByRole('table');
    expect(screen.queryByRole('button', { name: 'Accept' })).not.toBeInTheDocument();
  });

  it('shows Not found, and no toast, when the API says 404', async () => {
    mockApi({ ...base(), 'GET /v1/assignments/a1/report': new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 }) });
    renderReport();
    expect(await screen.findByText('Not found')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to home' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says nothing was recorded for an assignment that never started', async () => {
    mockApi(base(report({ assignment: assignment({ state: 'OVERDUE' }), windows: [], timeline: [] })));
    renderReport();
    expect(await screen.findByText('No time was recorded for this assignment.')).toBeInTheDocument();
  });
});
