import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  BookOpen,
  Camera,
  Check,
  CheckCircle2,
  CircleHelp,
  Coffee,
  FileUp,
  Monitor,
  Pause,
  Pencil,
  Play,
  WifiOff,
  type LucideIcon,
} from 'lucide-react';
import type {
  AssignmentView,
  FamilyRules,
  HandinMethod,
  LedgerCategory,
  LedgerTotals,
  UnverifiedReason,
  WorkType,
} from '../client';
import { CheckIndicator, LedgerBar, LockBanner, StateChip } from '../components/assignments';
import { Badge, Button, buttonClasses, Card, EmptyState, ErrorNotice, LoadingState, Modal } from '../components/console';
import {
  elapsedSecondsFromTotals,
  formatLedgerMinutes,
  formatTimer,
  kindLabel,
  LEDGER_CLASSES,
  LEDGER_ORDER,
  normalizeLedgerSeconds,
  reasonText,
  remainingText,
} from '../lib/assignments';
import { useDeskControl } from '../lib/desk';
import { formatTime } from '../lib/format';
import { useAssignmentAction, useAssignments, useCurrentCheck, useDesk, useFamilyRules, useLedger } from '../lib/queries';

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

const CURRENT_CATEGORY_LABELS: Record<LedgerCategory, string> = {
  on_task: 'On task',
  screen: 'On a screen',
  off_task: 'Off task',
  break: 'On a break',
  unverified: 'Unverified',
  paused: 'Paused',
  offline: 'Offline',
};

const ELEMENTARY_CATEGORY_ICONS: Record<LedgerCategory, LucideIcon> = {
  on_task: Check,
  screen: Monitor,
  off_task: CircleHelp,
  break: Coffee,
  unverified: CircleHelp,
  paused: Pause,
  offline: WifiOff,
};

const LEDGER_TABLE_LABELS: Record<LedgerCategory, string> = {
  on_task: 'On task',
  screen: 'Screen (content not verified)',
  off_task: 'Off task',
  break: 'Break',
  unverified: 'Unverified',
  paused: 'Paused',
  offline: 'Offline',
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

function formatTableMinutes(seconds: number): string {
  return seconds === 0 ? '0 min' : formatLedgerMinutes(seconds);
}

function formatUnverifiedDetail(totals: LedgerTotals | null | undefined): string {
  const reasons = totals?.unverified_by_reason;
  if (!reasons) return '';
  const parts: string[] = [];
  for (const [reason, sec] of Object.entries(reasons) as Array<[UnverifiedReason, number | undefined]>) {
    if (typeof sec === 'number' && Number.isFinite(sec) && sec > 0) {
      const label = reasonText(reason);
      if (label) parts.push(`${formatLedgerMinutes(sec)} ${label}`);
    }
  }
  return parts.join(', ');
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

function HandinLink({ assignmentId, secondary = false, className }: {
  assignmentId: string; secondary?: boolean; className?: string;
}) {
  return <Link to={`/assignments/${assignmentId}/handin?new=1`}
    className={buttonClasses({ variant: secondary ? 'secondary' : 'primary', touch: true, className })}>Hand in</Link>;
}

function FinishEarlyModal({
  open,
  elapsed,
  expectedMinutes,
  finishPending,
  onClose,
  onConfirm,
}: {
  open: boolean;
  elapsed: number;
  expectedMinutes: number;
  finishPending: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Finish early?"
      description={`${Math.floor(elapsed / 60)} of ${expectedMinutes} minutes so far. Your guardian sees that you finished early.`}
    >
      <div className="flex flex-wrap justify-end gap-3">
        <Button variant="secondary" touch onClick={onClose}>
          Keep going
        </Button>
        <Button variant="primary" touch disabled={finishPending} onClick={onConfirm}>
          Finish early
        </Button>
      </div>
    </Modal>
  );
}

function LedgerSummaryTable({ totals }: { totals: LedgerTotals | null | undefined }) {
  const seconds = normalizeLedgerSeconds(totals);
  const unverifiedDetail = formatUnverifiedDetail(totals);

  return (
    <Card className="overflow-hidden">
      <table className="w-full border-collapse text-sm">
        <tbody>
          {LEDGER_ORDER.map((category) => {
            const baseValue = formatTableMinutes(seconds[category]);
            const value = category === 'unverified' && unverifiedDetail
              ? `${baseValue} · ${unverifiedDetail}`
              : baseValue;
            return (
              <tr key={category} className="border-b border-line last:border-b-0">
                <th scope="row" className="px-5 py-3 text-left font-medium text-ink">
                  {LEDGER_TABLE_LABELS[category]}
                </th>
                <td className="px-5 py-3 text-right font-semibold tabular-nums text-ink">
                  {value}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Card>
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
        <div className="flex flex-wrap gap-2">
          {assignment.kind === 'homework' && (assignment.redo_count ?? 0) > 0 &&
            <Link to={`/assignments/${assignment.assignment_id}/handin`}
              className={buttonClasses({ variant: 'secondary', touch: true })}>View last hand-in</Link>}
          <Button touch disabled={startPending} onClick={onStart}>
            <Play aria-hidden />
            Start
          </Button>
        </div>
      </Card>
    );
  }

  if (state === 'OVERDUE' && assignment.allow_late && assignment.kind === 'homework') {
    return (
      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        <p className="m-0 text-sm text-muted-strong">You can hand in up to 24 hours after the due time.</p>
        <HandinLink assignmentId={assignment.assignment_id} />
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

function RunningAssignmentView({
  assignment,
  totals,
  rules,
  pausePending,
  finishPending,
  onPause,
  onFinish,
}: {
  assignment: AssignmentView;
  totals: LedgerTotals | null;
  rules: FamilyRules | null;
  pausePending: boolean;
  finishPending: boolean;
  onPause: () => void;
  onFinish: () => void;
}) {
  const desk = useDesk();
  const deskControl = useDeskControl();
  const check = useCurrentCheck(true);
  const [confirmEarlyOpen, setConfirmEarlyOpen] = useState(false);

  const onBreak = desk.data?.session?.state === 'BREAK';
  const elapsed = assignment.current?.elapsed_seconds ?? elapsedSecondsFromTotals(totals);
  const goalSeconds = assignment.expected_minutes * 60;
  const category = assignment.current?.category ?? 'unverified';
  const categoryLabel = CURRENT_CATEGORY_LABELS[category];
  const unverifiedReason = category === 'unverified'
    ? reasonText(assignment.current?.reason ?? (assignment.current ? null : 'no_check'))
    : '';
  const rawGateReason = assignment.current?.gate_reason?.trim() ?? '';
  const gateReason = rawGateReason && rawGateReason !== unverifiedReason ? rawGateReason : '';
  const remainingLine = assignment.kind === 'study_block' && elapsed >= goalSeconds
    ? `Goal reached · ${Math.floor(elapsed / 60)} of ${assignment.expected_minutes} min`
    : remainingText(assignment.current);

  const handleBreakClick = () => {
    void deskControl.run(onBreak ? 'finish_break' : 'break');
  };

  const handleFinishClick = () => {
    if (elapsed >= goalSeconds) {
      onFinish();
    } else {
      setConfirmEarlyOpen(true);
    }
  };

  const handleConfirmEarly = () => {
    setConfirmEarlyOpen(false);
    onFinish();
  };

  if (rules?.age_profile === 'elementary') {
    const KindIcon = assignment.kind === 'study_block' ? BookOpen : Pencil;
    const StatusIcon = ELEMENTARY_CATEGORY_ICONS[category];

    return (
      <div className="grid gap-5">
        <LockBanner detail="Your guardian can see how it’s going" />
        <CheckIndicator status={check.data} />

        <Card className="grid justify-items-center gap-5 p-6 text-center sm:p-8">
          <KindIcon aria-hidden className="size-12 text-pine" />
          <h1 className="type-display-l">{assignment.title}</h1>
          <div className="grid gap-1.5">
            <div className="flex flex-wrap items-baseline justify-center gap-3">
              <span className="font-display text-6xl font-bold leading-none tracking-tight tabular-nums sm:text-7xl">
                {formatTimer(elapsed)}
              </span>
              <span className="text-lg tabular-nums text-muted-strong">of {formatTimer(goalSeconds)}</span>
            </div>
            {remainingLine && <p className="m-0 text-sm tabular-nums text-muted-strong">{remainingLine}</p>}
          </div>
          <LedgerBar totals={totals} size="lg" className="w-full text-left" />
        </Card>

        <Card className="flex flex-wrap items-center justify-between gap-4 p-6">
          <div className="flex items-center gap-4">
            <span className="grid size-14 shrink-0 place-items-center rounded-full bg-sage-light text-pine">
              <StatusIcon aria-hidden className="size-6" />
            </span>
            <div className="grid gap-0.5">
              <span className="font-display text-xl font-bold text-ink">{categoryLabel}</span>
              {unverifiedReason && <p className="m-0 text-sm text-muted-strong">{unverifiedReason}</p>}
              {gateReason && <p className="m-0 text-sm text-muted-strong">{gateReason}</p>}
              {assignment.current?.since && (
                <p className="m-0 text-xs tabular-nums text-muted-strong">Since {formatTime(assignment.current.since)}</p>
              )}
            </div>
          </div>
          <Link
            to="/guardian-view"
            className="inline-flex min-h-11 items-center text-sm font-semibold text-pine no-underline hover:underline"
          >
            What my guardian sees
          </Link>
        </Card>

        <p className="m-0 text-center text-sm leading-6 text-muted-strong">Getting up counts as a break.</p>

        <Card className="grid gap-3 p-5">
          <div className="grid gap-3 sm:grid-cols-3">
            <Button variant="secondary" touch className="w-full" disabled={pausePending} onClick={onPause}>
              <Pause aria-hidden />
              Stop for now
            </Button>
            <Button variant="secondary" touch className="w-full" disabled={deskControl.pending} onClick={handleBreakClick}>
              {onBreak ? <Play aria-hidden /> : <Coffee aria-hidden />}
              {onBreak ? 'Back to desk' : 'Take a break'}
            </Button>
            {assignment.kind === 'study_block' ? (
              <Button variant="primary" touch className="w-full" disabled={finishPending} onClick={handleFinishClick}>
                <Check aria-hidden />
                I’m done
              </Button>
            ) : (
              <HandinLink assignmentId={assignment.assignment_id} className="w-full" />
            )}
          </div>
        </Card>

        {assignment.kind === 'study_block' && (
          <FinishEarlyModal
            open={confirmEarlyOpen}
            elapsed={elapsed}
            expectedMinutes={assignment.expected_minutes}
            finishPending={finishPending}
            onClose={() => setConfirmEarlyOpen(false)}
            onConfirm={handleConfirmEarly}
          />
        )}
      </div>
    );
  }

  return (
    <div className="grid gap-5">
      <LockBanner />
      <CheckIndicator status={check.data} />

      <Card className="grid gap-5 p-6">
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1 className="type-display-l">{assignment.title}</h1>
            <StateChip state="ACTIVE" />
          </div>
          <p className="m-0 text-sm tabular-nums text-muted-strong">
            {[
              formatSubtitle(assignment),
              `due ${formatTime(assignment.due_by)}`,
              `goal ${assignment.expected_minutes} min`,
            ].join(' · ')}
          </p>
        </div>

        <div className="grid gap-1.5">
          <div className="flex flex-wrap items-baseline gap-3">
            <span className="type-timer tabular-nums">{formatTimer(elapsed)}</span>
            <span className="text-base tabular-nums text-muted-strong">of {formatTimer(goalSeconds)}</span>
          </div>
          {remainingLine && <p className="m-0 text-sm tabular-nums text-muted-strong">{remainingLine}</p>}
        </div>

        <LedgerBar totals={totals} size="lg" />
      </Card>

      <Card className="flex flex-wrap items-center justify-between gap-4 p-6">
        <div className="grid gap-1">
          <div className="flex items-center gap-2.5">
            <span aria-hidden className={`size-2.5 shrink-0 rounded-full ${LEDGER_CLASSES[category]}`} />
            <span className="text-base font-semibold text-ink">{categoryLabel}</span>
          </div>
          {unverifiedReason && <p className="m-0 text-sm text-muted-strong">{unverifiedReason}</p>}
          {gateReason && <p className="m-0 text-sm text-muted-strong">{gateReason}</p>}
          {assignment.current?.since && (
            <p className="m-0 text-xs tabular-nums text-muted-strong">Since {formatTime(assignment.current.since)}</p>
          )}
        </div>
        <Link
          to="/guardian-view"
          className="inline-flex min-h-11 items-center text-sm font-semibold text-pine no-underline hover:underline"
        >
          What my guardian sees
        </Link>
      </Card>

      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" touch disabled={pausePending} onClick={onPause}>
            <Pause aria-hidden />
            Pause sharing
          </Button>
          <Button variant="secondary" touch disabled={deskControl.pending} onClick={handleBreakClick}>
            {onBreak ? <Play aria-hidden /> : <Coffee aria-hidden />}
            {onBreak ? 'Back to desk' : 'Take a break'}
          </Button>
        </div>
        {assignment.kind === 'study_block' ? (
          <Button variant="primary" touch disabled={finishPending} onClick={handleFinishClick}>
            <Check aria-hidden />
            Finish
          </Button>
        ) : (
          <HandinLink assignmentId={assignment.assignment_id} />
        )}
      </Card>

      {assignment.kind === 'study_block' && (
        <FinishEarlyModal
          open={confirmEarlyOpen}
          elapsed={elapsed}
          expectedMinutes={assignment.expected_minutes}
          finishPending={finishPending}
          onClose={() => setConfirmEarlyOpen(false)}
          onConfirm={handleConfirmEarly}
        />
      )}
    </div>
  );
}

function PausedAssignmentView({
  assignment,
  totals,
  resumePending,
  finishPending,
  onResume,
  onFinish,
}: {
  assignment: AssignmentView;
  totals: LedgerTotals | null;
  resumePending: boolean;
  finishPending: boolean;
  onResume: () => void;
  onFinish: () => void;
}) {
  const [confirmEarlyOpen, setConfirmEarlyOpen] = useState(false);

  const pausedSince = assignment.current?.since ?? null;
  const elapsed = assignment.current?.elapsed_seconds ?? elapsedSecondsFromTotals(totals);
  const goalSeconds = assignment.expected_minutes * 60;
  const pausedSeconds = normalizeLedgerSeconds(totals).paused;
  const bannerDetail = pausedSince
    ? `since ${formatTime(pausedSince)} · your guardian sees the pause`
    : 'your guardian sees the pause';
  const statusLine = pausedSince
    ? `Sharing paused at ${formatTime(pausedSince)}. Your guardian sees that you paused.`
    : 'Sharing paused. Your guardian sees that you paused.';

  const handleFinishClick = () => {
    if (elapsed >= goalSeconds) {
      onFinish();
    } else {
      setConfirmEarlyOpen(true);
    }
  };

  const handleConfirmEarly = () => {
    setConfirmEarlyOpen(false);
    onFinish();
  };

  return (
    <div className="grid gap-5">
      <LockBanner paused detail={bannerDetail} />

      <Card className="grid gap-5 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="type-display-l">{assignment.title}</h1>
          <StateChip state="PAUSED" />
        </div>
        <p className="m-0 text-sm font-medium text-ink">{statusLine}</p>
        <div className="flex flex-wrap items-baseline gap-3">
          <span className="type-timer tabular-nums text-ledger-paused">{formatTimer(pausedSeconds)}</span>
          <span className="text-base tabular-nums text-muted-strong">
            paused · {formatTimer(elapsed)} of {formatTimer(goalSeconds)} so far
          </span>
        </div>
        <LedgerBar totals={totals} size="lg" />
      </Card>

      <Card className="grid gap-3 p-6">
        <h2 className="text-base font-semibold">While sharing is paused</h2>
        <ul className="m-0 grid list-disc gap-1.5 pl-5 text-sm leading-6 text-muted-strong">
          <li>No checks run, and nothing about you is sent.</li>
          <li>Your own posture and break reminders keep going.</li>
          <li>Your guardian sees when you paused and the paused minutes in the report.</li>
          <li>{assignment.kind === 'homework' ? 'You can still hand in from here.' : 'You can still finish from here.'}</li>
        </ul>
      </Card>

      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        {assignment.kind === 'homework' ? (
          <HandinLink assignmentId={assignment.assignment_id} secondary />
        ) : (
          <Button variant="secondary" touch disabled={finishPending} onClick={handleFinishClick}>
            Finish
          </Button>
        )}
        <Button variant="primary" touch disabled={resumePending} onClick={onResume}>
          <Play aria-hidden />
          Resume
        </Button>
      </Card>

      {assignment.kind === 'study_block' && (
        <FinishEarlyModal
          open={confirmEarlyOpen}
          elapsed={elapsed}
          expectedMinutes={assignment.expected_minutes}
          finishPending={finishPending}
          onClose={() => setConfirmEarlyOpen(false)}
          onConfirm={handleConfirmEarly}
        />
      )}
    </div>
  );
}

function FinishedAssignmentView({
  assignment,
  totals,
}: {
  assignment: AssignmentView;
  totals: LedgerTotals | null;
}) {
  const elapsed = elapsedSecondsFromTotals(totals);
  const elapsedMin = Math.floor(elapsed / 60);
  const finishedLine = elapsed < assignment.expected_minutes * 60
    ? `Finished early, ${elapsedMin} of ${assignment.expected_minutes} minutes`
    : `Finished, ${elapsedMin} of ${assignment.expected_minutes} minutes`;

  return (
    <div className="grid gap-5">
      <Card className="grid gap-5 p-6">
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1 className="type-display-l">{assignment.title}</h1>
            <StateChip state="FINISHED" />
          </div>
          <p className="m-0 text-sm tabular-nums text-muted-strong">{finishedLine}</p>
        </div>
        <LedgerBar totals={totals} size="lg" />
      </Card>

      <LedgerSummaryTable totals={totals} />

      <p className="m-0 text-sm text-muted-strong">Your guardian sees this same summary.</p>

      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        <p className="m-0 text-sm text-muted-strong">Checks are off. The desk is yours again.</p>
        <Link to="/home" className={buttonClasses({ touch: true })}>
          Back to Home
        </Link>
      </Card>
    </div>
  );
}

function HandinPendingView({
  assignment,
  totals,
}: {
  assignment: AssignmentView;
  totals: LedgerTotals | null;
}) {
  return (
    <div className="grid gap-5">
      <LockBanner detail="hand-in in progress · settings locked" />

      <Card className="grid gap-5 p-6">
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1 className="type-display-l">{assignment.title}</h1>
            <StateChip state="HANDIN_PENDING" />
          </div>
          <p className="m-0 text-sm text-muted-strong">{formatSubtitle(assignment)}</p>
        </div>
        {totals && <LedgerBar totals={totals} size="lg" />}
        <Link to={`/assignments/${assignment.assignment_id}/handin`}
          className={buttonClasses({ touch: true })}>View hand-in</Link>
      </Card>

      <Card className="flex flex-wrap items-center justify-end gap-4 p-5">
        <Link to="/home" className={buttonClasses({ variant: 'secondary', touch: true })}>
          Back to Home
        </Link>
      </Card>
    </div>
  );
}

function ClosedAssignmentView({
  assignment,
  state,
  totals,
}: {
  assignment: AssignmentView;
  state: 'SUBMITTED' | 'ACCEPTED' | 'CANCELLED';
  totals: LedgerTotals | null;
}) {
  const statusLine = state === 'CANCELLED'
    ? `Your guardian cancelled ${assignment.title}.`
    : state === 'ACCEPTED'
      ? 'Accepted by your guardian.'
      : 'Submitted. Waiting for your guardian.';

  return (
    <div className="grid gap-5">
      <Card className="grid gap-5 p-6">
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1 className="type-display-l">{assignment.title}</h1>
            <StateChip state={state} />
          </div>
          <p className="m-0 text-sm text-muted-strong">{statusLine}</p>
        </div>
        {totals && <LedgerBar totals={totals} size="lg" />}
        {state !== 'CANCELLED' && assignment.kind === 'homework' &&
          <Link to={`/assignments/${assignment.assignment_id}/handin`}
            className={buttonClasses({ variant: 'secondary', touch: true })}>View hand-in</Link>}
      </Card>

      {totals && <LedgerSummaryTable totals={totals} />}

      <Card className="flex flex-wrap items-center justify-end gap-4 p-5">
        <Link to="/home" className={buttonClasses({ touch: true })}>
          Back to Home
        </Link>
      </Card>
    </div>
  );
}

export function AssignmentPage() {
  const { id } = useParams<{ id: string }>();
  const assignments = useAssignments();
  const familyRules = useFamilyRules();
  const markSeen = useAssignmentAction('seen');
  const startAction = useAssignmentAction('start');
  const pauseAction = useAssignmentAction('pause');
  const resumeAction = useAssignmentAction('resume');
  const finishAction = useAssignmentAction('finish');
  const seenIdsRef = useRef(new Set<string>());

  const assignment = assignments.items.find(item => item.assignment_id === id) ?? null;
  const assignmentId = assignment?.assignment_id;
  const seenAt = assignment?.seen_at;
  const { mutate: triggerSeen } = markSeen;

  const state = assignment?.state ?? 'SCHEDULED';
  const shouldFetchLedger = Boolean(assignment) && state !== 'SCHEDULED' && state !== 'OVERDUE';
  const ledgerQuery = useLedger(assignmentId, {
    active: state === 'ACTIVE' || state === 'PAUSED',
    enabled: shouldFetchLedger,
  });

  useEffect(() => {
    if (!assignmentId || seenAt || seenIdsRef.current.has(assignmentId)) return;
    seenIdsRef.current.add(assignmentId);
    triggerSeen(assignmentId);
  }, [assignmentId, seenAt, triggerSeen]);

  if (assignments.isLoading && !assignment) {
    return <LoadingState variant="assignment" message="Loading assignment…" />;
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

  const rules = familyRules.data?.rules ?? null;
  const totals = ledgerQuery.data?.totals ?? assignment.ledger;

  switch (state) {
    case 'ACTIVE':
      return (
        <RunningAssignmentView
          assignment={assignment}
          totals={totals}
          rules={rules}
          pausePending={pauseAction.isPending}
          finishPending={finishAction.isPending}
          onPause={() => pauseAction.mutate(assignment.assignment_id)}
          onFinish={() => finishAction.mutate(assignment.assignment_id)}
        />
      );
    case 'PAUSED':
      return (
        <PausedAssignmentView
          assignment={assignment}
          totals={totals}
          resumePending={resumeAction.isPending}
          finishPending={finishAction.isPending}
          onResume={() => resumeAction.mutate(assignment.assignment_id)}
          onFinish={() => finishAction.mutate(assignment.assignment_id)}
        />
      );
    case 'FINISHED':
      return <FinishedAssignmentView assignment={assignment} totals={totals} />;
    case 'HANDIN_PENDING':
      return <HandinPendingView assignment={assignment} totals={totals} />;
    case 'SUBMITTED':
    case 'ACCEPTED':
    case 'CANCELLED':
      return <ClosedAssignmentView assignment={assignment} state={state} totals={totals} />;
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
