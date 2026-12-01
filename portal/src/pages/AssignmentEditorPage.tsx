import { useMemo, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import type { Assignment, AssignmentKind, CreateAssignmentRequest, HandinMethod, UpdateAssignmentRequest, WorkType } from '../client';
import {
  cancelAssignmentMutation, createAssignmentMutation, getReportOptions, updateAssignmentMutation,
} from '../client/@tanstack/react-query.gen';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { Field, controlClasses } from '../components/forms';
import { Button, Card, ErrorNotice, LoadingState, buttonClasses, cx } from '../components/ui';
import { ApiError, errorText, isNotFound, toToast } from '../lib/api';
import { HANDIN_LABELS, kindLabel, stateOf } from '../lib/assignments';
import { useHousehold } from '../lib/household';
import { useNow } from '../lib/now';
import { formatClock, formatDay, utcToZonedInput, zonedInputToUtc } from '../lib/time';
import { notify, notifyError, notifySuccess } from '../lib/toast';
import { NotFoundPage } from './NotFoundPage';

const SUBJECTS = ['Math', 'Science', 'Thai', 'English', 'Social studies', 'Other'];
const WORK_TYPES: Array<{ value: WorkType; label: string }> = [
  { value: 'paper', label: 'Paper' }, { value: 'screen', label: 'Screen' }, { value: 'mixed', label: 'Both' },
];
const MINUTES = [15, 20, 30, 45, 60, 90, 120, 180];
const METHODS: HandinMethod[] = ['photo', 'file', 'mark_done'];

interface Draft {
  kind: AssignmentKind; title: string; subject: string; workType: WorkType;
  start: string; due: string; minutes: number; methods: HandinMethod[]; handinDefault: HandinMethod | null; allowLate: boolean;
}

function newDraft(timezone: string, minutes: number): Draft {
  const quarter = 15 * 60000;
  const start = new Date(Math.ceil(Date.now() / quarter) * quarter);
  const due = new Date(start.getTime() + 3 * 3600000);
  return {
    kind: 'homework', title: '', subject: 'Math', workType: 'paper',
    start: utcToZonedInput(start, timezone), due: utcToZonedInput(due, timezone), minutes,
    methods: ['photo', 'mark_done'], handinDefault: 'photo', allowLate: true,
  };
}

function draftOf(assignment: Assignment, timezone: string): Draft {
  return {
    kind: assignment.kind, title: assignment.title, subject: assignment.subject, workType: assignment.work_type,
    start: utcToZonedInput(assignment.start_after, timezone), due: utcToZonedInput(assignment.due_by, timezone),
    minutes: assignment.expected_minutes, methods: [...assignment.handin_methods], handinDefault: assignment.handin_default, allowLate: assignment.allow_late,
  };
}

function problems(draft: Draft, timezone: string, now: number): { start: Date | null; due: Date | null; error: string | null } {
  const start = zonedInputToUtc(draft.start, timezone);
  const due = zonedInputToUtc(draft.due, timezone);
  let error: string | null = null;
  if (draft.kind === 'homework' && draft.methods.length === 0) error = 'Choose at least one hand-in method';
  else if (start && due && due <= start) error = 'The due time must be after the start time.';
  else if (start && due && due.getTime() - start.getTime() < draft.minutes * 60000) error = 'Expected time must fit between the start and due times.';
  else if (due && due.getTime() <= now) error = 'This due time has already passed.';
  return { start, due, error };
}

function saveError(error: unknown): string {
  if (error instanceof ApiError && error.status === 409 && /started|no longer be edited/i.test(error.message)) return 'The assignment has already started.';
  return errorText(error);
}

/** P-05, new: a blank assignment. */
export function NewAssignmentPage() {
  const { device, student, timezone } = useHousehold();
  const defaultMinutes = student.age_profile === 'elementary' ? 30 : 45;
  const [draft] = useState(() => newDraft(timezone, defaultMinutes));
  if (!device) {
    return <ErrorNotice tone="info" action={<Link to="/pair" className={buttonClasses({ variant: 'secondary' })}>Pair a desk</Link>}>
      Pair {student.display_name}’s desk first. Assignments go to the desk.
    </ErrorNotice>;
  }
  return <AssignmentForm key="new" thingId={device.thing_id} initial={draft} timezone={timezone} studentName={student.display_name} />;
}

/** P-05, edit: only while the assignment is still SCHEDULED. */
export function EditAssignmentPage() {
  const { assignmentId = '' } = useParams();
  const { device, student, timezone } = useHousehold();
  const report = useQuery(getReportOptions({ path: { assignmentId } }));
  if (report.isPending) return <LoadingState variant="form" />;
  if (isNotFound(report.error)) return <NotFoundPage />;
  if (report.isError) {
    return <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={() => { void report.refetch(); }}>Try again</Button>}>We couldn’t load this assignment. Check your connection and try again.</ErrorNotice>;
  }
  const assignment = report.data.assignment;
  if (!device) {
    return <ErrorNotice tone="info" action={<Link to="/pair" className={buttonClasses({ variant: 'secondary' })}>Pair a desk</Link>}>
      Pair {student.display_name}’s desk first. Assignments go to the desk.
    </ErrorNotice>;
  }
  if (stateOf(assignment) !== 'SCHEDULED') {
    return <ErrorNotice tone="info" action={<Link to={`/assignments/${assignmentId}`} className={buttonClasses({ variant: 'secondary' })}>Open the report</Link>}>
      The assignment has already started, so it can’t be edited here.
    </ErrorNotice>;
  }
  return <AssignmentForm key={assignmentId} thingId={device.thing_id} initial={draftOf(assignment, timezone)} existing={assignment} timezone={timezone} studentName={student.display_name} />;
}

function AssignmentForm({ thingId, initial, existing, timezone, studentName }: { thingId: string; initial: Draft; existing?: Assignment; timezone: string; studentName: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const create = useMutation(createAssignmentMutation());
  const update = useMutation(updateAssignmentMutation());
  const cancel = useMutation(cancelAssignmentMutation());
  const [draft, setDraft] = useState(initial);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const set = (patch: Partial<Draft>) => setDraft(previous => ({ ...previous, ...patch }));
  const editing = existing !== undefined;
  const homework = draft.kind === 'homework';

  const now = useNow(15000);
  const check = useMemo(() => problems(draft, timezone, now), [draft, timezone, now]);
  const effectiveDefault = homework ? (draft.handinDefault && draft.methods.includes(draft.handinDefault) ? draft.handinDefault : draft.methods[0] ?? null) : null;
  const valid = draft.title.trim() !== '' && draft.subject.trim() !== '' && check.start !== null && check.due !== null && check.error === null;
  const busy = create.isPending || update.isPending;

  function toggleMethod(method: HandinMethod, on: boolean) {
    set({ methods: METHODS.filter(candidate => (candidate === method ? on : draft.methods.includes(candidate))) });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || !check.start || !check.due) return;
    const fields = {
      title: draft.title.trim(), subject: draft.subject.trim(), start_after: check.start.toISOString(), due_by: check.due.toISOString(),
      expected_minutes: draft.minutes, handin_methods: homework ? draft.methods : [], handin_default: effectiveDefault, allow_late: homework ? draft.allowLate : false,
    };
    try {
      if (existing) {
        const body: UpdateAssignmentRequest = {};
        if (fields.title !== existing.title) body.title = fields.title;
        if (fields.subject !== existing.subject) body.subject = fields.subject;
        if (Date.parse(fields.start_after) !== Date.parse(existing.start_after)) body.start_after = fields.start_after;
        if (Date.parse(fields.due_by) !== Date.parse(existing.due_by)) body.due_by = fields.due_by;
        if (fields.expected_minutes !== existing.expected_minutes) body.expected_minutes = fields.expected_minutes;
        if (fields.allow_late !== existing.allow_late) body.allow_late = fields.allow_late;
        if (homework && (fields.handin_methods.join() !== existing.handin_methods.join() || fields.handin_default !== existing.handin_default)) {
          body.handin_methods = fields.handin_methods;
          body.handin_default = fields.handin_default;
        }
        await update.mutateAsync({ path: { assignmentId: existing.assignment_id }, body });
      } else {
        const body: CreateAssignmentRequest = { thing_id: thingId, kind: draft.kind, work_type: draft.workType, ...fields };
        await create.mutateAsync({ body });
      }
      await queryClient.invalidateQueries();
      notifySuccess(editing ? 'Assignment updated.' : 'Assignment created.');
      void navigate('/assignments');
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return;
      notifyError(saveError(error));
    }
  }

  async function cancelAssignment() {
    if (!existing) return;
    try {
      await cancel.mutateAsync({ path: { assignmentId: existing.assignment_id } });
      await queryClient.invalidateQueries();
      notify({ message: 'Assignment cancelled.', tone: 'info' });
      void navigate('/assignments');
    } catch (error) {
      setConfirmCancel(false);
      toToast(error);
    }
  }

  const summary = check.start && check.due
    ? `${kindLabel(draft.kind)} · ${draft.title.trim() || 'Untitled'}` : null;

  return <form onSubmit={submit} className="grid gap-5" noValidate>
    <div className="flex items-center gap-3">
      <h1 className="type-display-m m-0 grow">{editing ? 'Edit assignment' : 'New assignment'}</h1>
      <Link to="/assignments" className={buttonClasses({ variant: 'ghost' })}>Cancel</Link>
    </div>

    <div role="radiogroup" aria-label="Kind" className="grid grid-cols-2 gap-1 rounded-lg bg-sage-light p-1">
      {(['study_block', 'homework'] as const).map(kind => <label key={kind} className={cx(
        'grid min-h-11 place-items-center rounded-md text-sm font-semibold has-focus-visible:outline-2 has-focus-visible:outline-pine',
        editing ? 'cursor-not-allowed opacity-60' : 'cursor-pointer',
        draft.kind === kind ? 'bg-surface text-ink shadow-sm' : 'text-muted-strong',
      )}>
        <input type="radio" name="kind" className="sr-only" disabled={editing} checked={draft.kind === kind} onChange={() => set({ kind, methods: kind === 'homework' && draft.methods.length === 0 ? ['photo'] : draft.methods })} />
        {kindLabel(kind)}
      </label>)}
    </div>

    <Field label="Title"><input className={controlClasses} value={draft.title} maxLength={80} onChange={event => set({ title: event.target.value })} autoComplete="off" /></Field>
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Subject">
        <select className={controlClasses} value={draft.subject} onChange={event => set({ subject: event.target.value })}>
          {[...new Set([...SUBJECTS, draft.subject])].map(subject => <option key={subject} value={subject}>{subject}</option>)}
        </select>
      </Field>
      <Field label="Work is on">
        <select className={controlClasses} value={draft.workType} disabled={editing} onChange={event => set({ workType: event.target.value as WorkType })}>
          {WORK_TYPES.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </Field>
    </div>
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Can start from"><input className={controlClasses} type="datetime-local" value={draft.start} onChange={event => set({ start: event.target.value })} /></Field>
      <Field label="Due by"><input className={controlClasses} type="datetime-local" value={draft.due} onChange={event => set({ due: event.target.value })} /></Field>
    </div>
    <Field label="Expected time">
      <select className={controlClasses} value={draft.minutes} onChange={event => set({ minutes: Number(event.target.value) })}>
        {[...new Set([...MINUTES, draft.minutes])].sort((a, b) => a - b).map(minutes => <option key={minutes} value={minutes}>{minutes} min</option>)}
      </select>
    </Field>

    {check.error && draft.methods.length + (homework ? 0 : 1) > 0 && check.error !== 'Choose at least one hand-in method' && <ErrorNotice tone="warning">{check.error}</ErrorNotice>}

    {homework && <Card className="px-4 py-1">
      <fieldset className="m-0 border-0 p-0">
        <legend className="py-3 text-[13px] font-semibold">How {studentName} can hand in</legend>
        {METHODS.map(method => <div key={method} className="flex min-h-11 items-center gap-3 border-b border-line py-2 text-[15px] last:border-b-0">
          <label className="flex min-h-11 grow items-center gap-3">
            <input type="checkbox" className="size-5" checked={draft.methods.includes(method)} onChange={event => toggleMethod(method, event.target.checked)} />
            {HANDIN_LABELS[method]}
          </label>
          {effectiveDefault === method && draft.methods.length > 1 && <span className="text-xs text-muted-strong">default</span>}
        </div>)}
      </fieldset>
      {draft.methods.length > 1 && <div className="pb-4"><Field label="Default hand-in">
        <select className={controlClasses} value={effectiveDefault ?? ''} onChange={event => set({ handinDefault: event.target.value as HandinMethod })}>
          {draft.methods.map(method => <option key={method} value={method}>{HANDIN_LABELS[method]}</option>)}
        </select>
      </Field></div>}
      {draft.methods.length === 0 && <p role="alert" className="m-0 pb-4 text-[13px] text-danger-ink">Choose at least one hand-in method</p>}
    </Card>}

    {homework && <label className="flex min-h-11 items-center justify-between gap-3 text-[15px]">
      Allow late hand-in
      <input type="checkbox" className="size-[22px]" checked={draft.allowLate} onChange={event => set({ allowLate: event.target.checked })} />
    </label>}

    {summary && check.start && check.due && <Card className="grid gap-1 p-4 text-sm leading-6">
      <b>{summary}</b>
      <span className="text-muted-strong">{formatDay(check.start.toISOString(), timezone)} {formatClock(check.start.toISOString(), timezone)} to {formatDay(check.due.toISOString(), timezone)} {formatClock(check.due.toISOString(), timezone)} · {draft.minutes} min{homework ? ` · ${draft.methods.map(method => HANDIN_LABELS[method].toLowerCase()).join(' or ') || 'no hand-in'}` : ''}{homework && draft.allowLate ? ' · late allowed' : ''}</span>
    </Card>}

    <Button type="submit" touch disabled={!valid || busy}>{editing ? 'Save changes' : 'Save assignment'}</Button>
    <p className="m-0 text-center text-xs leading-[18px] text-muted-strong">Shows “Waiting for the desk” until the desk confirms. Assignments more than 24 h away sync the day before.</p>
    {editing && <>
      <Button variant="danger" onClick={() => setConfirmCancel(true)}>Cancel assignment</Button>
      <ConfirmDialog open={confirmCancel} title="Cancel this assignment?" description={`${studentName} won’t see it on the desk any more. This can’t be undone.`}
        confirmLabel="Cancel assignment" busy={cancel.isPending} onConfirm={() => { void cancelAssignment(); }} onClose={() => setConfirmCancel(false)} />
    </>}
  </form>;
}
