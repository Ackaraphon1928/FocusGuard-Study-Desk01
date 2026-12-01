import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Camera, Check, CircleCheck, CloudUpload } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import type { AssignmentView, HandinView } from '../client';
import {
  beginHandinMutation, cancelHandinMutation, getHandinQueryKey, listAssignmentsQueryKey, submitHandinMutation,
} from '../client/@tanstack/react-query.gen';
import { LockBanner } from '../components/assignments';
import { Badge, Button, buttonClasses, Card, ErrorNotice, LoadingState, Modal } from '../components/console';
import { ApiError } from '../lib/api';
import { useAssignments, useHandin } from '../lib/queries';
import { notifyError } from '../lib/toast';

type Method = 'photo' | 'mark_done';

const methodInfo = {
  photo: { title: 'Photo at the desk', detail: 'Hold your worksheet under the camera. Up to 5 pages.', strength: 'AI-checked photo' },
  mark_done: { title: 'Mark as done', detail: 'Add a note or a link if you like.', strength: 'Self-reported' },
};

const statusCopy = {
  capturing: 'Hand in homework',
  queued: 'Saved on the desk',
  uploading: 'Uploading your hand-in',
  checking: 'Checking your work',
  failed: "Couldn't upload. Retrying.",
  done: 'Handed in',
} satisfies Record<HandinView['status'], string>;

const bangkokTime = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Bangkok', hour: '2-digit', minute: '2-digit' });
const handinKey = (id: string) => `parentsense:handin:${id}`;
const handinPath = (id: string) => `/assignments/${id}/handin`;
const fieldClass = 'min-h-11 w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink';

function reportError(error: unknown) {
  notifyError(error instanceof ApiError ? error.message : "Couldn't reach the desk. Try again.");
}

export function HandinCancel({ assignmentId }: { assignmentId: string }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const client = useQueryClient();
  const cancel = useMutation({
    ...cancelHandinMutation(),
    onError: reportError,
    onSuccess: () => {
      localStorage.removeItem(handinKey(assignmentId));
      void client.invalidateQueries({ queryKey: listAssignmentsQueryKey() });
      navigate(`/assignments/${assignmentId}`, { replace: true });
    },
  });
  return <>
    <Button variant="ghost" touch onClick={() => setOpen(true)}>Cancel hand-in</Button>
    <Modal open={open} onClose={() => setOpen(false)} title="Cancel hand-in?"
      description="The assignment and sharing will resume. Your hand-in photos will be removed from this desk.">
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="secondary" touch onClick={() => setOpen(false)}>Keep handing in</Button>
        <Button variant="danger" touch disabled={cancel.isPending}
          onClick={() => cancel.mutate({ path: { assignment_id: assignmentId } })}>Cancel hand-in and resume sharing</Button>
      </div>
    </Modal>
  </>;
}

function StatusCard({ handin, assignment, busy, onRetry, onSwitch }: {
  handin: HandinView; assignment: AssignmentView; busy: boolean; onRetry: () => void; onSwitch: () => void;
}) {
  const decision = handin.decision;
  const due = decision?.due_by ? bangkokTime.format(new Date(decision.due_by)) : null;
  const redo = decision?.action === 'REDO'
    ? `Redo${due ? ` by ${due}` : ''}${decision.note ? `: ${decision.note}` : ''}`
    : null;
  const finished = handin.status === 'done';
  const accepted = decision?.action === 'ACCEPT' || assignment.state === 'ACCEPTED';
  const Icon = finished ? CircleCheck : CloudUpload;
  return <Card className="grid gap-4 p-5 sm:p-7">
    <div className="flex items-start gap-3">
      <Icon aria-hidden className="mt-1 size-6 shrink-0 text-pine" />
      <div className="min-w-0">
        <h1 className="type-display-m">{accepted ? 'Accepted' : statusCopy[handin.status]}</h1>
        <p className="mt-1 text-sm text-muted-strong">{assignment.title}</p>
      </div>
    </div>
    {handin.status === 'queued' && <p>The desk will upload your hand-in when it connects.</p>}
    {handin.status === 'checking' && <p>Your hand-in is uploaded. The desk is waiting for the result.</p>}
    {handin.status === 'failed' && <div className="flex flex-wrap gap-2">
      <Button touch disabled={busy} onClick={onRetry}>Retry now</Button>
      {handin.method === 'photo' && assignment.handin_methods.includes('mark_done') &&
        <Button variant="secondary" touch disabled={busy} onClick={onSwitch}>Mark as done instead</Button>}
    </div>}
    {finished && <>
      <div className="flex flex-wrap items-center gap-2">
        <Badge>{handin.method === 'mark_done' ? 'Self-reported' : 'AI-checked photo'}</Badge>
        {handin.verdict?.late && <Badge tone="warning">Late</Badge>}
      </div>
      {handin.verdict && handin.method === 'photo' && <p className="m-0 text-sm font-semibold">
        {{ EMPTY: 'Empty', PARTIAL: 'Partly complete', MOSTLY: 'Mostly complete', COMPLETE: 'Complete', UNCLEAR: 'Unclear', SELF_REPORTED: 'Marked as done' }[handin.verdict.completion]}
      </p>}
      {handin.verdict?.evidence && <p className="m-0 text-sm text-muted-strong">{handin.verdict.evidence}</p>}
      {redo
        ? <ErrorNotice tone="warning">{redo}</ErrorNotice>
        : !accepted && <p className="m-0 text-sm text-muted-strong">Waiting for your guardian.</p>}
    </>}
  </Card>;
}

function MethodPicker({ assignment, onContinue, busy }: {
  assignment: AssignmentView; onContinue: (method: Method) => void; busy: boolean;
}) {
  const methods = assignment.handin_methods.filter((method): method is Method => method !== 'file');
  const preferred = assignment.handin_default;
  const [selected, setSelected] = useState<Method | undefined>(
    preferred && preferred !== 'file' && methods.includes(preferred) ? preferred : methods[0],
  );
  return <div className="grid gap-4">
    <h1 className="type-display-l">How do you want to hand in?</h1>
    <p className="m-0 text-sm text-muted-strong">{assignment.title}</p>
    <fieldset className="grid gap-3">
      <legend className="sr-only">Hand-in method</legend>
      {methods.map(method => <label key={method}
        className={`flex cursor-pointer items-start gap-3 rounded-xl border bg-surface p-4 sm:p-5 ${selected === method ? 'border-pine' : 'border-line'}`}>
        <input type="radio" name="method" value={method} checked={selected === method}
          onChange={() => setSelected(method)} className="mt-1 size-4 accent-pine" />
        <span className="grid gap-1">
          <strong>{methodInfo[method].title}</strong>
          <span className="text-sm text-muted-strong">{methodInfo[method].detail}</span>
          <span className="justify-self-start"><Badge>{methodInfo[method].strength}</Badge></span>
        </span>
      </label>)}
    </fieldset>
    {methods.length === 0 && <p className="text-sm text-muted-strong">File hand-in arrives in a later update.</p>}
    <div className="flex flex-wrap justify-between gap-2">
      <Link to={`/assignments/${assignment.assignment_id}`} className={buttonClasses({ variant: 'ghost', touch: true })}>Cancel hand-in</Link>
      <Button touch disabled={!selected || busy} onClick={() => { if (selected) onContinue(selected); }}>
        {selected === 'photo' ? <><Camera aria-hidden /> Open the camera</> : 'Continue'}
      </Button>
    </div>
  </div>;
}

function SelfReport({ title, busy, onBack, onFinish }: {
  title: string; busy: boolean; onBack: () => void; onFinish: (note: string, link: string) => void;
}) {
  const [note, setNote] = useState('');
  const [link, setLink] = useState('');
  function finish(event: FormEvent) {
    event.preventDefault();
    onFinish(note.trim(), link.trim());
  }
  return <form onSubmit={finish} className="grid gap-4">
    <h1 className="type-display-l">Mark as done</h1>
    <p className="m-0 text-sm text-muted-strong">{title}</p>
    <ErrorNotice tone="info">This shows as self-reported.</ErrorNotice>
    <label className="grid gap-2 text-sm font-semibold">Note (optional)
      <textarea rows={4} value={note} onChange={event => setNote(event.target.value)} className={fieldClass} />
    </label>
    <label className="grid gap-2 text-sm font-semibold">Link (optional)
      <input type="url" value={link} onChange={event => setLink(event.target.value)} placeholder="https://" className={fieldClass} />
    </label>
    <div className="flex flex-wrap justify-between gap-2">
      <Button type="button" variant="ghost" touch onClick={onBack}>Back</Button>
      <Button type="submit" touch disabled={busy}><Check aria-hidden /> I’m finished</Button>
    </div>
  </form>;
}

function HandinFlow({ assignment }: { assignment: AssignmentView }) {
  const assignmentId = assignment.assignment_id;
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const path = handinPath(assignmentId);
  const id = search.get('draft') ?? (search.has('new') ? null : localStorage.getItem(handinKey(assignmentId)));
  const query = useHandin(id);
  const view = query.data?.assignment_id === assignmentId ? query.data : null;
  const [selfReport, setSelfReport] = useState(false);
  const begin = useMutation(beginHandinMutation());
  const submit = useMutation(submitHandinMutation());
  const busy = begin.isPending || submit.isPending;

  function remember(handin: HandinView) {
    localStorage.setItem(handinKey(assignmentId), handin.handin_id);
    client.setQueryData(getHandinQueryKey({ path: { handin_id: handin.handin_id } }), handin);
    void client.invalidateQueries({ queryKey: listAssignmentsQueryKey() });
  }

  async function openPhoto() {
    try {
      const handin = await begin.mutateAsync({ path: { assignment_id: assignmentId }, body: { method: 'photo' } });
      remember(handin);
      navigate(`${path}/capture?draft=${encodeURIComponent(handin.handin_id)}`);
    } catch (error) { reportError(error); }
  }

  async function finish(note: string, link: string) {
    try {
      const handin = view?.method === 'mark_done' && view.status === 'capturing' ? view
        : await begin.mutateAsync({ path: { assignment_id: assignmentId }, body: { method: 'mark_done' } });
      remember(handin);
      navigate(`${path}?draft=${encodeURIComponent(handin.handin_id)}`, { replace: true });
      const saved = await submit.mutateAsync({ path: { handin_id: handin.handin_id }, body: { note: note || null, link: link || null } });
      remember(saved);
      setSelfReport(false);
    } catch (error) { reportError(error); }
  }

  async function retry(handin: HandinView) {
    try {
      const saved = await submit.mutateAsync({ path: { handin_id: handin.handin_id }, body: {} });
      remember(saved);
    } catch (error) { reportError(error); }
  }

  const pending = assignment.state === 'HANDIN_PENDING' || Boolean(view && view.status !== 'done');
  const showForm = selfReport || (view?.method === 'mark_done' && view.status === 'capturing');
  return <div className="mx-auto grid max-w-2xl gap-4">
    <Link to={`/assignments/${assignmentId}`} className="inline-flex min-h-11 items-center gap-2 justify-self-start text-sm font-semibold text-pine">
      <ArrowLeft aria-hidden className="size-4" /> Back to assignment
    </Link>
    {pending && <LockBanner detail="hand-in in progress · settings locked" />}
    {id && query.isPending ? <LoadingState variant="card" message="Loading hand-in…" />
      : showForm ? <SelfReport title={assignment.title} busy={busy} onBack={() => {
        if (view?.method === 'mark_done' && view.status === 'capturing') navigate(`/assignments/${assignmentId}`);
        else setSelfReport(false);
      }} onFinish={(note, link) => { void finish(note, link); }} />
      : view?.status === 'capturing' ? <Link className={buttonClasses({ touch: true })}
        to={`${path}/capture?draft=${encodeURIComponent(view.handin_id)}`}>Open the camera</Link>
      : view ? <StatusCard handin={view} assignment={assignment} busy={busy}
        onRetry={() => { void retry(view); }} onSwitch={() => setSelfReport(true)} />
      : assignment.state === 'HANDIN_PENDING' ? <ErrorNotice tone="info">Open this hand-in on the Console that started it, or cancel to start again.</ErrorNotice>
      : <MethodPicker assignment={assignment} busy={busy} onContinue={method => {
        if (method === 'photo') void openPhoto();
        else setSelfReport(true);
      }} />}
    {pending && <div className="justify-self-start"><HandinCancel assignmentId={assignmentId} /></div>}
  </div>;
}

export function HandinPage() {
  const { id } = useParams();
  const assignments = useAssignments();
  const assignment = assignments.items.find(item => item.assignment_id === id && item.kind === 'homework');
  if (assignments.isLoading) return <LoadingState variant="card" message="Loading assignment…" />;
  if (!assignment) return <ErrorNotice>This assignment is unavailable.</ErrorNotice>;
  return <HandinFlow key={assignment.assignment_id} assignment={assignment} />;
}
