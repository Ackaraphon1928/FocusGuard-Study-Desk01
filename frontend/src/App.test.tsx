import { describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from './App';
import { makeDesk, historyFixture, metricsFixture } from './test/fixtures';
import { renderWorkspace } from './test/render';

vi.mock('./components/charts/HistoryChart', () => ({
  HistoryChart: () => <div aria-label="History chart" />,
}));

function mockMonitoring(state = makeDesk(), history = historyFixture, metrics = metricsFixture) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const path = url.split('?')[0];
    if (path === '/api/state') return Response.json(state);
    if (path === '/api/history') return Response.json(history);
    if (path === '/api/metrics') return Response.json(metrics);
    return Response.json([]);
  }));
}

describe('React workspace routes and privacy', () => {
  it('navigates all five real pages while retaining a usable monitoring shell', async () => {
    mockMonitoring();
    renderWorkspace(<App />);
    const user = userEvent.setup();
    // The first route is a lazy chunk; allow cold imports to finish under load.
    expect(await screen.findByRole('heading', { name: 'Your desk, at a glance' }, { timeout: 5000 })).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    await user.click(within(nav).getByRole('link', { name: 'Session history' }));
    expect(await screen.findByRole('heading', { name: 'Your session journal' })).toBeInTheDocument();
    await user.click(within(nav).getByRole('link', { name: 'Analytics' }));
    expect(await screen.findByRole('heading', { name: 'Your environment over time' })).toBeInTheDocument();
    await user.click(within(nav).getByRole('link', { name: 'Devices & network' }));
    expect(await screen.findByRole('heading', { name: 'Data source' })).toBeInTheDocument();
    await user.click(within(nav).getByRole('link', { name: 'Rules & settings' }));
    expect(await screen.findByRole('heading', { name: 'Your ergonomic boundaries' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Export data' })).toHaveAttribute('href', expect.stringContaining('mode=demo'));
  });

  it('opens native privacy and demo dialogs from the shell', async () => {
    mockMonitoring();
    renderWorkspace(<App />);
    const user = userEvent.setup();
    await screen.findByRole('heading', { name: 'Your desk, at a glance' }, { timeout: 5000 });
    await user.click(screen.getByRole('button', { name: 'How it works' }));
    expect(screen.getByRole('dialog', { name: 'Your camera stays at your desk.' })).toBeInTheDocument();
    for (const video of document.querySelectorAll('video')) expect(video.srcObject).toBeFalsy();
    await user.click(screen.getByRole('button', { name: 'Close Your camera stays at your desk.' }));
    await user.click(screen.getByRole('button', { name: 'Try a scenario' }));
    const demo = screen.getByRole('dialog', { name: 'The demo lab' });
    expect(within(demo).getByRole('button', { name: /Camera disconnected/ })).toBeInTheDocument();
    expect(within(demo).getByText(/Physical devices are never controlled in demo mode/)).toBeInTheDocument();
  });

  it('identifies actual PC camera throughput and mixed historical vision sources in the demo workspace', async () => {
    const state = makeDesk({ vision_source: 'pc_camera' });
    state.sensors.fps = 14.3;
    const history = historyFixture.map((point, index) => index === 0 ? { ...point, vision_source: 'pc_camera' as const } : point);
    mockMonitoring(state, history, { ...metricsFixture, vision_source: 'pc_camera', observed_fps: 14.3 });
    renderWorkspace(<App />, '/analytics');
    expect(await screen.findByText('PC camera + simulated environment')).toBeInTheDocument();
    expect(await screen.findByText('14.3 FPS')).toBeInTheDocument();
    expect(screen.getByText('Measured camera processing rate on the Python backend machine.')).toBeInTheDocument();
    expect(screen.queryByText(/Simulated value; run/)).not.toBeInTheDocument();
    // Current FPS and historical readings arrive through separate queries.
    expect(await screen.findByText('Mixed vision sources')).toBeInTheDocument();
    expect(screen.getAllByTitle(/· PC camera/).length).toBeGreaterThan(0);
    expect(screen.getAllByTitle(/· Simulated/).length).toBeGreaterThan(0);
    expect(screen.getByRole('heading', { name: 'Gyroscope rotation rate' })).toBeInTheDocument();
    expect(screen.getAllByText('Awaiting trials')).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'How it works' }));
    expect(screen.getByText(/Camera capture and posture processing run in Python/)).toBeInTheDocument();
  });

  it('uses current PC camera FPS when metrics still describe the previous simulated source', async () => {
    const state = makeDesk({ vision_source: 'pc_camera' });
    state.sensors.fps = 11.2;
    mockMonitoring(state, historyFixture, { ...metricsFixture, vision_source: 'simulated', observed_fps: 99 });
    renderWorkspace(<App />, '/analytics');
    expect(await screen.findByText('11.2 FPS')).toBeInTheDocument();
    await screen.findByRole('img', { name: 'Posture timeline from stored sensor observations' });
    expect(screen.queryByText('99.0 FPS')).not.toBeInTheDocument();
    expect(screen.queryByText('Mixed vision sources')).not.toBeInTheDocument();
  });

  it('excludes unknown-occupancy and empty samples from the score while retaining distinct occupancy and camera tracks', async () => {
    const history = [
      { ...historyFixture[0]!, occupancy_input: null, occupied: false, score: 100 },
      { ...historyFixture[1]!, occupancy_input: 0 as const, posture: 'NO_PERSON' as const, score: 100 },
      { ...historyFixture[2]!, score: 72, score_coverage_percent: 65 },
      { ...historyFixture[3]!, timestamp: '1970-01-01T00:16:50Z', posture: 'UNKNOWN' as const, score: null },
    ];
    mockMonitoring(makeDesk(), history);
    renderWorkspace(<App />, '/analytics');
    expect(await screen.findByText('72.0 / 100')).toBeInTheDocument();
    expect(screen.getByText('1 scored reading · 65% average coverage')).toBeInTheDocument();
    expect(screen.getByText('2 of 3 known occupancy readings')).toBeInTheDocument();
    expect(screen.getByTitle(/· No person in frame · Simulated/)).toBeInTheDocument();
    expect(screen.getAllByTitle(/· No telemetry$/)).toHaveLength(2);
  });

  it('includes camera-fallback readings in average score and occupied share', async () => {
    const history = [
      { ...historyFixture[0]!, occupancy_input: null, occupied: true, score: 88, score_coverage_percent: 80 },
      { ...historyFixture[1]!, occupancy_input: 0 as const, occupied: false, posture: 'NO_PERSON' as const, score: 100 },
    ];
    mockMonitoring(makeDesk(), history);
    renderWorkspace(<App />, '/analytics');
    expect(await screen.findByText('88.0 / 100')).toBeInTheDocument();
    expect(screen.getByText('1 scored reading · 80% average coverage')).toBeInTheDocument();
    expect(screen.getByText('1 of 2 known occupancy readings')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Dynamic acceleration' })).toBeInTheDocument();
    expect(screen.getByText('Gravity-mitigated dynamic chair acceleration (g)')).toBeInTheDocument();
  });
});
