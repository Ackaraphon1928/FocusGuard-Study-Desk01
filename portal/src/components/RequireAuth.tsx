import { useEffect, useState, type ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from './AuthProvider';
import { LoadingState } from './ui';

/** Renders its children for a signed-in guardian; otherwise redirects to `/sign-in?next=…`. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const location = useLocation();
  const [state, setState] = useState<'checking' | 'in' | 'out'>('checking');
  useEffect(() => {
    let current = true;
    void auth.token().then(token => { if (current) setState(token ? 'in' : 'out'); });
    return () => { current = false; };
  }, [auth]);
  if (state === 'checking') return <LoadingState variant="shell" message="Checking your sign-in…" />;
  if (state === 'out') {
    return <Navigate replace to={`/sign-in?next=${encodeURIComponent(`${location.pathname}${location.search}`)}`} />;
  }
  return <>{children}</>;
}
