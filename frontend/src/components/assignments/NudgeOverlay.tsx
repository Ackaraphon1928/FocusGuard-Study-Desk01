import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getLatestNudgeOptions } from '../../client/@tanstack/react-query.gen';

/** Show a fresh guardian message for ten seconds, including while another page is open. */
export function NudgeOverlay() {
  const nudge = useQuery({ ...getLatestNudgeOptions(), refetchInterval: 1000, retry: false });
  const [visibleAt, setVisibleAt] = useState<string | null>(null);
  const at = nudge.data?.at;
  useEffect(() => {
    if (!at) return;
    const remaining = 10_000 - (Date.now() - Date.parse(at));
    if (!Number.isFinite(remaining) || remaining <= 0 || remaining > 15_000) return;
    const showTimer = window.setTimeout(() => setVisibleAt(at), 0);
    const hideTimer = window.setTimeout(() => setVisibleAt(null), remaining);
    return () => { window.clearTimeout(showTimer); window.clearTimeout(hideTimer); };
  }, [at]);
  if (!at || visibleAt !== at || !nudge.data) return null;
  return <div role="status" aria-live="polite" className="fixed right-4 bottom-20 z-60 rounded-xl border border-line bg-surface p-5 shadow-dialog">
    <p className="m-0 text-sm font-semibold">From your guardian</p>
    <p className="mt-2 mb-0">{nudge.data.message}</p>
  </div>;
}
