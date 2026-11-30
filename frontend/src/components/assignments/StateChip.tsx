import type { AssignmentState } from '../../client';
import { Badge, type BadgeTone } from '../console';

const STATE_STYLE: Record<AssignmentState, { tone: BadgeTone; label: string; dot?: boolean }> = {
  SCHEDULED: { tone: 'info', label: 'Scheduled' },
  ACTIVE: { tone: 'good', label: 'Running', dot: true },
  PAUSED: { tone: 'warning', label: 'Paused' },
  HANDIN_PENDING: { tone: 'info', label: 'Handing in' },
  SUBMITTED: { tone: 'info', label: 'Submitted' },
  ACCEPTED: { tone: 'good', label: 'Accepted' },
  FINISHED: { tone: 'good', label: 'Finished' },
  OVERDUE: { tone: 'danger', label: 'Overdue' },
  CANCELLED: { tone: 'muted', label: 'Cancelled' },
};

export interface StateChipProps {
  state: AssignmentState | undefined;
  label?: string;
  className?: string;
}

/** Status chip for an assignment's lifecycle state. */
export function StateChip({ state, label, className }: StateChipProps) {
  const style = STATE_STYLE[state ?? 'SCHEDULED'];
  return (
    <Badge tone={style.tone} dot={style.dot} className={className}>
      {label ?? style.label}
    </Badge>
  );
}
