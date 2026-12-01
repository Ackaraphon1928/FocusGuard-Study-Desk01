import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { decideHandinMutation } from '../client/@tanstack/react-query.gen';
import { toToast } from '../lib/api';
import { useNow } from '../lib/now';
import { zonedInputToUtc } from '../lib/time';
import { notifySuccess } from '../lib/toast';
import { Field, controlClasses } from './forms';
import { Button, Card, ErrorNotice } from './ui';

export const NOTE_LIMIT = 140;

/** Accept or ask for a redo (D10: a new due time and an optional note of at most 140 characters). */
export function DecisionBar({ handinId, timezone, studentName }: { handinId: string; timezone: string; studentName: string }) {
  const queryClient = useQueryClient();
  const decide = useMutation(decideHandinMutation());
  const [due, setDue] = useState('');
  const [note, setNote] = useState('');
  const [sent, setSent] = useState(false);

  const now = useNow(15000);
  const dueAt = zonedInputToUtc(due, timezone);
  const past = dueAt !== null && dueAt.getTime() <= now;
  const tooLong = note.length > NOTE_LIMIT;

  async function send(body: { action: 'ACCEPT' } | { action: 'REDO'; due_by: string; note?: string }) {
    try {
      await decide.mutateAsync({ path: { handinId }, body });
      setSent(true);
      notifySuccess(body.action === 'ACCEPT' ? 'Decision sent.' : 'Redo request sent.');
      await queryClient.invalidateQueries();
    } catch (error) {
      toToast(error);
    }
  }

  if (sent) return <ErrorNotice tone="info">Your decision is on its way to the desk. This page updates when the desk confirms.</ErrorNotice>;

  return <Card className="grid gap-4 p-4 sm:p-5">
    <h2 className="m-0 text-base font-semibold">Your decision</h2>
    <Button touch disabled={decide.isPending} onClick={() => { void send({ action: 'ACCEPT' }); }}>Accept</Button>
    <div className="h-px bg-line" />
    <Field label="Redo by" error={past ? 'Choose a time in the future.' : null}><input className={controlClasses} type="datetime-local" value={due} onChange={event => setDue(event.target.value)} /></Field>
    <Field label={`Note to ${studentName} (optional)`} error={tooLong ? 'Keep it under 140 characters' : null}>
      <textarea className={`${controlClasses} h-auto min-h-20 py-2.5 leading-6`} rows={2} value={note} onChange={event => setNote(event.target.value)} />
    </Field>
    <span className="-mt-3 text-right text-xs text-muted-strong tabular-nums">{note.length} / {NOTE_LIMIT}</span>
    <Button variant="secondary" touch disabled={decide.isPending || dueAt === null || past || tooLong}
      onClick={() => { if (dueAt) void send({ action: 'REDO', due_by: dueAt.toISOString(), ...(note.trim() ? { note: note.trim() } : {}) }); }}>
      Ask for a redo
    </Button>
  </Card>;
}
