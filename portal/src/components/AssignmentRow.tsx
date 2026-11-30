import { Link } from 'react-router-dom';
import type { AssignmentListItem } from '../client';
import { assignmentPath, assignmentSubline, stateOf } from '../lib/assignments';
import { StateChip } from './StateChip';
import { Badge } from './ui';

const DAY_MS = 24 * 3600 * 1000;

/** One assignment in a list: title, when, sync state and lifecycle state. */
export function AssignmentRow({ item, timezone, showDay = false, now }: { item: AssignmentListItem; timezone: string; showDay?: boolean; now: number }) {
  const state = stateOf(item);
  const redo = item.redo_count ?? 0;
  const farAhead = state === 'SCHEDULED' && Date.parse(item.start_after) - now > DAY_MS;
  return <Link to={assignmentPath(item.assignment_id, state)} className="flex min-h-14 items-center gap-3 border-b border-line px-4 py-3.5 text-ink no-underline last:border-b-0 hover:bg-sage-light">
    <span className="grid min-w-0 grow gap-1">
      <b className="text-[15px] font-semibold">{item.title}{redo > 0 ? ` · redo ${redo}` : ''}</b>
      <small className="text-[12.5px] leading-[18px] text-muted-strong">{assignmentSubline(item, timezone, showDay)}</small>
      {item.sync === 'waiting_for_desk' && state === 'SCHEDULED' && (farAhead
        ? <span><Badge tone="muted">Syncs to the desk 24 h before</Badge></span>
        : <span><Badge tone="warning" dot>Waiting for the desk</Badge></span>)}
    </span>
    <StateChip state={state} />
  </Link>;
}
