import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { HomePage } from './HomePage';

describe('Home', () => {
  it('shows the no-assignments empty state and no invented assignments', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(makeDesk({ session: null }))));
    renderWorkspace(<HomePage />);
    expect(screen.getByRole('heading', { level: 1, name: 'Hi. This time is yours.' })).toBeInTheDocument();
    expect(screen.getByText('No assignments right now. This time is yours.')).toBeInTheDocument();
    expect(screen.getByText('Assignments appear here once your desk is paired with a guardian.')).toBeInTheDocument();
    expect(await screen.findByText('Not studying right now')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /My desk/ })).toHaveAttribute('href', '/desk');
    expect(screen.getByRole('link', { name: /My history/ })).toHaveAttribute('href', '/history');
  });

  it('says what the session is doing and opens My desk instead of offering Start', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(makeDesk())));
    renderWorkspace(<HomePage />);
    expect(await screen.findByText('Studying · 0:00:03')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open My desk' })).toHaveAttribute('href', '/desk');
    expect(screen.queryByRole('button', { name: 'Start' })).not.toBeInTheDocument();
  });
});
