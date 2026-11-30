import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { onSessionLost } from '../lib/session';

/** Sends the guardian to sign in when the session can't be renewed. Mount once inside the router. */
export function SessionWatcher() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const location = useLocation();
  const here = `${location.pathname}${location.search}`;
  useEffect(() => onSessionLost(() => {
    queryClient.clear();
    const next = here.startsWith('/sign-in') ? '/' : here;
    void navigate(`/sign-in?next=${encodeURIComponent(next)}&expired=1`, { replace: true });
  }), [navigate, queryClient, here]);
  return null;
}
