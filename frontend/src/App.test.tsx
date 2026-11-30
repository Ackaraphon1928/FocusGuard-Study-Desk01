import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from './App';
import { deskKeys } from './lib/queries';
import { makeDesk } from './test/fixtures';
import { renderWorkspace } from './test/render';

function mockDesk(state = makeDesk()) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const path = url.split('?')[0]!;
    if (path === '/api/state') return Response.json(state);
    if (path.startsWith('/api/sessions/')) return Response.json({ detail: 'Session not found' }, { status: 404 });
    return Response.json([]);
  }));
}

describe('Student Console shell', () => {
  it('offers the five destinations and opens each page', async () => {
    mockDesk();
    renderWorkspace(<App />, '/');
    const user = userEvent.setup();
    expect(await screen.findByRole('heading', { name: 'Hi. This time is yours.' }, { timeout: 5000 })).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(within(nav).getAllByRole('link').map(link => link.textContent)).toEqual(['Home', 'My desk', 'History', 'Desk & sensors', 'Settings']);
    for (const [link, heading] of [['My desk', 'My desk'], ['History', 'My history'], ['Desk & sensors', 'Desk & sensors'], ['Settings', 'Settings'], ['Home', 'Hi. This time is yours.']] as const) {
      await user.click(within(nav).getByRole('link', { name: link }));
      // The History page is lazy-loaded together with generated schema validators.
      expect(await screen.findByRole('heading', { level: 1, name: heading }, { timeout: 5000 })).toBeInTheDocument();
      expect(within(nav).getByRole('link', { name: link })).toHaveAttribute('aria-current', 'page');
    }
    expect(screen.getByRole('link', { name: 'ParentSense home' })).toHaveTextContent('ParentSense');
  }, 15000);

  it.each([
    ['/overview', 'My desk'],
    ['/sessions', 'My history'],
    ['/analytics', 'My history'],
    ['/devices', 'Desk & sensors'],
    ['/nowhere', 'Hi. This time is yours.'],
  ])('redirects %s', async (route, heading) => {
    mockDesk();
    renderWorkspace(<App />, route);
    expect(await screen.findByRole('heading', { level: 1, name: heading }, { timeout: 5000 })).toBeInTheDocument();
  });

  it('routes the session summary and admin pages and titles the document', async () => {
    mockDesk();
    const { unmount } = renderWorkspace(<App />, '/history/abc');
    expect(await screen.findByText('This session isn’t on this desk.', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(document.title).toBe('Session · ParentSense');
    unmount();
    renderWorkspace(<App />, '/settings/admin');
    expect(await screen.findByRole('heading', { level: 1, name: 'Admin' }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.title).toBe('Admin · ParentSense');
  });

  it('labels simulated data in demo mode only, and has no marketing chrome', async () => {
    mockDesk();
    const { unmount } = renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Simulated data', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(await screen.findByText('Desk online')).toBeInTheDocument();
    for (const gone of [/Try a scenario/, /Export data/, /My study space/, /Designed for your privacy/, /demo workspace/i]) expect(screen.queryByText(gone)).not.toBeInTheDocument();
    unmount();
    mockDesk(makeDesk({ mode: 'hardware' }));
    renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Desk online', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByText('Simulated data')).not.toBeInTheDocument();
  });

  it('says the desk service cannot be reached when no data has arrived', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
    renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Can’t reach the desk service. It reconnects by itself once it’s running.', undefined, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.getByText('Reconnecting…')).toBeInTheDocument();
  });

  it('keeps showing the last readings when the service drops', async () => {
    let fail = false;
    vi.stubGlobal('fetch', vi.fn(async () => { if (fail) throw new TypeError('Failed to fetch'); return Response.json(makeDesk()); }));
    const { queryClient } = renderWorkspace(<App />, '/home');
    await screen.findByText('Desk online', undefined, { timeout: 5000 });
    fail = true;
    await queryClient.invalidateQueries({ queryKey: deskKeys.state });
    expect(await screen.findByText('Can’t reach the desk service. Showing the last readings.', undefined, { timeout: 6000 })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('Reconnecting…')).toBeInTheDocument());
  }, 12000);
});
