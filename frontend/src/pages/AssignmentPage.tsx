import { useEffect, useRef } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Camera, CheckCircle2, FileUp, Play, type LucideIcon } from 'lucide-react';
import type { AssignmentView, FamilyRules, HandinMethod, WorkType } from '../client';
import { StateChip } from '../components/assignments';
import { Badge, Button, buttonClasses, Card, EmptyState, ErrorNotice, LoadingState } from '../components/console';
import { kindLabel } from '../lib/assignments';
import { formatTime } from '../lib/format';
import { useAssignmentAction, useAssignments, useFamilyRules } from '../lib/queries';

const WORK_TYPE_LABELS: Record<WorkType, string> = {
  paper: 'on paper',
  screen: 'on a screen',
  mixed: 'paper and screen',
};

const HANDIN_METHOD_DETAILS: Record<HandinMethod, { title: string; evidence: string; icon: LucideIcon }> = {
  photo: {
    title: 'Photo at the desk',
    evidence: 'AI-checked photo, taken live at the desk',
    icon: Camera,
  },
  file: {
    title: 'Upload a file',
    evidence: 'AI-checked file',
    icon: FileUp,
  },
  mark_done: {
    title: 'Mark as done',
    evidence: 'Self-reported, no AI check',
    icon: CheckCircle2,
  },
};

function formatSubtitle(assignment: AssignmentView): string {
  const parts: string[] = [kindLabel(assignment.kind)];
  const subject = assignment.subject.trim();
  if (subject) parts.push(subject);
  if (assignment.work_type) parts.push(WORK_TYPE_LABELS[assignment.work_type]);
  return parts.join(' · ');
}

function spotChecksLabel(spotChecks: FamilyRules['spot_checks']): string {
  if (spotChecks === 'frequent') return 'Frequent (about every 45 s)';
  if (spotChecks === 'normal') return 'On (about every 90 s)';
  return 'Off';
}

function BackToHomeLink() {
  return (
    <div>
      <Link
        to="/home"
        className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-pine no-underline hover:underline"
      >
        <ArrowLeft aria-hidden className="size-4" />
        Home
      </Link>
    </div>
  );
}

function HandinMethodsCard({ assignment }: { assignment: AssignmentView }) {
  return (
    <Card className="grid gap-3 p-6">
      <h2 className="text-base font-semibold">How you can hand in</h2>
      <ul className="grid gap-2">
        {assignment.handin_methods.map((method) => {
          const info = HANDIN_METHOD_DETAILS[method];
          const Icon = info.icon;
          const isDefault = assignment.handin_default === method;
          return (
            <li
              key={method}
              className="flex flex-wrap items-start gap-3 rounded-xl border border-line bg-canvas px-4 py-3"
            >
              <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-pine" />
              <div className="grid min-w-0 flex-1 gap-0.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-ink">{info.title}</span>
                  {isDefault && <Badge tone="good">Default</Badge>}
                </div>
                <p className="m-0 text-xs leading-5 text-muted-strong">{info.evidence}</p>
              </div>
            </li>
          );
        })}
      </ul>
      <p className="m-0 text-xs leading-5 text-muted-strong">
        {assignment.allow_late
          ? 'Late hand-in is allowed up to 24 hours after due time.'
          : 'Must be handed in before the due time.'}
      </p>
    </Card>
  );
}

function WhileItRunsCard({ rules }: { rules: FamilyRules | null }) {
  const rows: Array<[string, string]> | null = rules
    ? [
        ['Random checks', spotChecksLabel(rules.spot_checks)],
        ['Desk-area photo to cloud AI when the desk can’t tell (below the shoulders, never stored)', rules.ai_images ? 'On' : 'Off'],
        ['Buzzer when off-task is confirmed twice', rules.enforcement_buzzer ? 'On' : 'Off'],
        ['Photos of off-task moments', rules.evidence_photos?.off_task ? 'On' : 'Off'],
        ['Photos of posture warnings', rules.evidence_photos?.posture ? 'On' : 'Off'],
        ['Settings on this desk', 'Locked'],
      ]
    : null;

  return (
    <Card className="grid gap-3 p-6">
      <h2 className="text-base font-semibold">While it runs</h2>
      {rows ? (
        <dl className="grid gap-1">
          {rows.map(([label, value]) => (
            <div
              key={label}
              className="flex min-h-11 items-baseline justify-between gap-4 border-b border-line py-2 last:border-b-0"
            >
              <dt className="text-sm text-muted-strong">{label}</dt>
              <dd className="shrink-0 text-right text-sm font-semibold tabular-nums text-ink">{value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="m-0 text-sm leading-6 text-muted-strong">
          No guardian rules are set on this desk yet. Desk settings stay locked while an assignment runs.
        </p>
      )}
      <div>
        <Link
          to="/guardian-view"
          className="inline-flex min-h-11 items-center text-sm font-semibold text-pine no-underline hover:underline"
        >
          See what your guardian sees
        </Link>
      </div>
    </Card>
  );
}

function DetailActionBar({
  assignment,
  startPending,
  onStart,
}: {
  assignment: AssignmentView;
  startPending: boolean;
  onStart: () => void;
}) {
  const state = assignment.state ?? 'SCHEDULED';

  if (state === 'SCHEDULED') {
    const hint = assignment.kind === 'homework'
      ? 'Starting turns checks on until you hand in.'
      : 'Starting turns checks on until you finish.';
    return (
      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        <p className="m-0 text-sm text-muted-strong">{hint}</p>
        <Button touch disabled={startPending} onClick={onStart}>
          <Play aria-hidden />
          Start
        </Button>
      </Card>
    );
  }

  if (state === 'OVERDUE' && assignment.allow_late && assignment.kind === 'homework') {
    return (
      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        <p className="m-0 text-sm text-muted-strong">Hand-in arrives in a later update</p>
        <Button touch disabled>
          Hand in
        </Button>
      </Card>
    );
  }

  return null;
}

function AssignmentDetailView({
  assignment,
  rules,
  startPending,
  onStart,
}: {
  assignment: AssignmentView;
  rules: FamilyRules | null;
  startPending: boolean;
  onStart: () => void;
}) {
  const state = assignment.state ?? 'SCHEDULED';

  return (
    <div className="grid gap-5">
      <BackToHomeLink />

      {state === 'OVERDUE' && (
        <ErrorNotice tone="warning">
          {assignment.allow_late
            ? 'Overdue · hand in late is allowed.'
            : `This was due at ${formatTime(assignment.due_by)}. Ask your guardian for a new time.`}
        </ErrorNotice>
      )}

      <Card className="grid gap-5 p-6">
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1 className="type-display-l">{assignment.title}</h1>
            <StateChip state={assignment.state} />
          </div>
          <p className="m-0 text-sm text-muted-strong">{formatSubtitle(assignment)}</p>
        </div>

        <dl className="grid gap-4 sm:grid-cols-3">
          <div className="grid gap-1">
            <dt className="text-xs font-medium text-muted-strong">Can start from</dt>
            <dd className="text-lg font-semibold tabular-nums text-ink">{formatTime(assignment.start_after)}</dd>
          </div>
          <div className="grid gap-1">
            <dt className="text-xs font-medium text-muted-strong">Due by</dt>
            <dd className="text-lg font-semibold tabular-nums text-ink">{formatTime(assignment.due_by)}</dd>
          </div>
          <div className="grid gap-1">
            <dt className="text-xs font-medium text-muted-strong">Goal</dt>
            <dd className="text-lg font-semibold tabular-nums text-ink">{assignment.expected_minutes} min</dd>
          </div>
        </dl>
      </Card>

      {assignment.kind === 'homework' && <HandinMethodsCard assignment={assignment} />}

      <WhileItRunsCard rules={rules} />

      <DetailActionBar assignment={assignment} startPending={startPending} onStart={onStart} />
    </div>
  );
}

export function AssignmentPage() {
  const { id } = useParams<{ id: string }>();
  const assignments = useAssignments();
  const familyRules = useFamilyRules();
  const markSeen = useAssignmentAction('seen');
  const startAction = useAssignmentAction('start');
  const seenIdsRef = useRef(new Set<string>());

  const assignment = assignments.items.find(item => item.assignment_id === id) ?? null;
  const assignmentId = assignment?.assignment_id;
  const seenAt = assignment?.seen_at;
  const { mutate: triggerSeen } = markSeen;

  useEffect(() => {
    if (!assignmentId || seenAt || seenIdsRef.current.has(assignmentId)) return;
    seenIdsRef.current.add(assignmentId);
    triggerSeen(assignmentId);
  }, [assignmentId, seenAt, triggerSeen]);

  if (assignments.isLoading && !assignment) {
    return <LoadingState message="Loading assignment…" />;
  }

  if (!assignment) {
    return (
      <Card>
        <EmptyState
          title="This assignment isn’t on this desk."
          description="It may have been removed or hasn’t synced yet."
          action={
            <Link to="/home" className={buttonClasses({ variant: 'secondary' })}>
              Back to Home
            </Link>
          }
        />
      </Card>
    );
  }

  const state = assignment.state ?? 'SCHEDULED';
  const rules = familyRules.data?.rules ?? null;

  switch (state) {
    case 'SCHEDULED':
    case 'OVERDUE':
    default:
      return (
        <AssignmentDetailView
          assignment={assignment}
          rules={rules}
          startPending={startAction.isPending}
          onStart={() => startAction.mutate(assignment.assignment_id)}
        />
      );
  }
}
