import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { StudySession } from '../lib/types';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { SessionSummaryPage } from './SessionSummaryPage';

const start = new Date(2026, 10, 30, 16, 5).getTime();

function stored(overrides: Partial<StudySession> = {}): StudySession {
  return {
    ...makeDesk().session!, id: 'abc', state: 'ENDED', mode: 'demo', started_epoch: start / 1000, started_at: new Date(start).toISOString(),
    ended_at: new Date(start + 72 * 60_000).toISOString(), elapsed_seconds: 72 * 60, sitting_seconds: 66 * 60, longest_sitting_seconds: 48 * 60,
    breaks: 2, good_posture_percent: 74, average_score: 78, average_temperature: 28.6, noise_warning_seconds: 90, summary: null, ...overrides,
  };
}

function mountPage(respond: (path: string, options?: RequestInit) => Response) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => respond(String(input), options));
  vi.stubGlobal('fetch', fetchMock);
  renderWorkspace(<Routes><Route path="/history/:id" element={<SessionSummaryPage />} /><Route path="/history" element={<p>List</p>} /></Routes>, '/history/abc');
  return fetchMock;
}

describe('Session summary', () => {
  it('explains when an older session cannot be displayed', async () => {
    mountPage(() => Response.json({ id: 'abc', mode: 'demo' }));
    expect(await screen.findByText('This older session can’t be displayed')).toBeInTheDocument();
    expect(screen.getByText(/still stored on the desk and can be exported/)).toBeInTheDocument();
  });

  it('shows a legacy session with a partial structured summary', async () => {
    const legacy: Record<string, unknown> = { ...stored(), structured_summary: { posture: {}, environment: {} } };
    for (const key of ['vision_input', 'camera_fallback_seconds', 'confirmed_break_seconds', 'disagreement_seconds', 'reportable', 'last_present_at', 'last_present_epoch']) delete legacy[key];
    mountPage(() => Response.json(legacy));
    expect(await screen.findByRole('heading', { level: 1, name: /Mon 30 Nov/ })).toBeInTheDocument();
    expect(screen.getByText('Posture split').nextElementSibling).toHaveTextContent('No reading');
  });

  it('shows the key numbers, a back link and "No reading" for nulls', async () => {
    mountPage(() => Response.json(stored({ average_score: null, average_temperature: null, good_posture_percent: null, longest_sitting_seconds: undefined })));
    expect(await screen.findByRole('heading', { level: 1, name: /Mon 30 Nov, 16:05–17:17/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'My history' })).toHaveAttribute('href', '/history');
    const value = (label: string) => screen.getByText(label).nextElementSibling;
    expect(value('Time at the desk')).toHaveTextContent('1 h 12 min');
    expect(value('Sitting')).toHaveTextContent('1 h 6 min');
    expect(value('Breaks taken')).toHaveTextContent('2');
    expect(value('Noise-warning time')).toHaveTextContent('1 min');
    for (const label of ['Good posture', 'Average conditions score', 'Average temperature', 'Longest sitting']) expect(value(label)).toHaveTextContent('No reading');
  });

  it('shows the numbers when they exist', async () => {
    mountPage(() => Response.json(stored()));
    await screen.findByRole('heading', { level: 1 });
    const value = (label: string) => screen.getByText(label).nextElementSibling;
    expect(value('Good posture')).toHaveTextContent('74 %');
    expect(value('Average conditions score')).toHaveTextContent('78 / 100');
    expect(value('Average temperature')).toHaveTextContent('28.6 °C');
    expect(value('Longest sitting')).toHaveTextContent('48 min');
  });

  it('labels where a summary was written', async () => {
    mountPage(() => Response.json(stored({ summary: 'Your posture slipped after 40 minutes.', summary_source: 'local' })));
    expect(await screen.findByText('Your posture slipped after 40 minutes.')).toBeInTheDocument();
    expect(screen.getByText('Summary written on this desk')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Write a summary' })).not.toBeInTheDocument();
  });

  it.each(['gemini', 'previous_cloud_provider'])('says cloud AI wrote it when the source is %s', async (source) => {
    mountPage(() => Response.json(stored({ summary: 'Written elsewhere.', summary_source: source })));
    expect(await screen.findByText('Summary written with cloud AI from session totals')).toBeInTheDocument();
  });

  it('writes a summary on request and then shows it', async () => {
    const user = userEvent.setup();
    let written = false;
    const fetchMock = mountPage((path, options) => {
      if (path === '/api/sessions/abc/summary' && options?.method === 'POST') { written = true; return Response.json({ session_id: 'abc', summary: 'Fresh summary.', summary_source: 'local' }); }
      return Response.json(written ? stored({ summary: 'Fresh summary.', summary_source: 'local' }) : stored());
    });
    await user.click(await screen.findByRole('button', { name: 'Write a summary' }));
    expect(await screen.findByText('Fresh summary.')).toBeInTheDocument();
    expect(screen.getByText('Summary written on this desk')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/sessions/abc/summary', expect.objectContaining({ method: 'POST' }));
  });

  it('shows a toast with a retry when writing fails', async () => {
    const user = userEvent.setup();
    mountPage((path, options) => options?.method === 'POST' ? Response.json({ detail: 'Summary service is busy' }, { status: 500 }) : Response.json(stored()));
    await user.click(await screen.findByRole('button', { name: 'Write a summary' }));
    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Summary service is busy');
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Write a summary' })).toBeEnabled());
  });

  it('shows a calm empty state when the session is not on this desk', async () => {
    mountPage(() => Response.json({ detail: 'Session not found' }, { status: 404 }));
    expect(await screen.findByText('This session isn’t on this desk.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to My history' })).toHaveAttribute('href', '/history');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
