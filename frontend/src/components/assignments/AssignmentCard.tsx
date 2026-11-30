import { Link } from 'react-router-dom';
import type { AssignmentView, HandinMethod } from '../../client';
import { handinMethodLabel, kindLabel } from '../../lib/assignments';
import { formatTime } from '../../lib/format';
import { Badge, Card, cx } from '../console';
import { StateChip } from './StateChip';

export interface AssignmentCardProps {
  assignment: AssignmentView;
  className?: string;
}

function formatHandinMethods(methods: readonly HandinMethod[]): string {
  const labels = methods.map(handinMethodLabel);
  if (labels.length === 0) return '';
  if (labels.length === 1) return labels[0]!;
  if (labels.length === 2) return `${labels[0]} or ${labels[1]}`;
  return `${labels.slice(0, -1).join(', ')} or ${labels.at(-1)}`;
}

/** Clickable summary card linking to a single assignment. */
export function AssignmentCard({ assignment, className }: AssignmentCardProps) {
  const isNew = (assignment.state ?? 'SCHEDULED') === 'SCHEDULED' && !assignment.seen_at;
  const isRedo = (assignment.redo_count ?? 0) > 0;
  const metadata: string[] = [kindLabel(assignment.kind)];
  if (assignment.subject) metadata.push(assignment.subject);
  metadata.push(`Due ${formatTime(assignment.due_by)}`);
  metadata.push(`${assignment.expected_minutes} min`);
  if (assignment.kind === 'homework') {
    const methodsText = formatHandinMethods(assignment.handin_methods);
    if (methodsText) metadata.push(methodsText);
  }

  return (
    <Card className={className}>
      <Link
        to={`/assignments/${assignment.assignment_id}`}
        className={cx(
          'flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-2xl p-4 no-underline transition-colors',
          'hover:bg-sage-light focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pine sm:px-5',
        )}
      >
        <div className="grid min-w-0 gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-base font-semibold text-ink">{assignment.title}</span>
            {isNew && <Badge tone="good">New</Badge>}
            {isRedo && <Badge tone="warning">Redo</Badge>}
          </div>
          <p className="m-0 text-sm tabular-nums text-muted-strong">{metadata.join(' · ')}</p>
        </div>
        <StateChip state={assignment.state} className="shrink-0" />
      </Link>
    </Card>
  );
}
