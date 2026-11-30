import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { getMeQueryKey, pairDeviceMutation } from '../client/@tanstack/react-query.gen';
import { Field, controlClasses } from '../components/forms';
import { Badge, Button, Card, buttonClasses, cx } from '../components/ui';
import { ApiError, errorText } from '../lib/api';
import { useHousehold } from '../lib/household';
import { notifyError } from '../lib/toast';

function pairError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 404) return 'That code didn’t match a desk. Check it and try again.';
    if (error.status === 429) return 'Too many tries. Wait 10 minutes.';
    if (error.status === 409 && /already paired/i.test(error.message)) return 'This desk is paired with another household.';
  }
  return errorText(error);
}

/** P-02: type the code the desk shows and choose who uses the desk. */
export function PairDeskPage() {
  const { household, students, device, student } = useHousehold();
  const queryClient = useQueryClient();
  const pair = useMutation(pairDeviceMutation());
  const [code, setCode] = useState('');
  const [studentId, setStudentId] = useState(student.student_id);
  const pairedStudent = students.find(candidate => candidate.student_id === (pair.data?.student_id ?? device?.student_id));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!code.trim()) return;
    try {
      await pair.mutateAsync({ path: { householdId: household.household_id }, body: { code: code.trim(), student_id: studentId } });
      await queryClient.invalidateQueries({ queryKey: getMeQueryKey() });
    } catch (error) {
      notifyError(pairError(error));
    }
  }

  if (pairedStudent) {
    return <div className="grid gap-5">
      <h1 className="type-display-m m-0">Pair a desk</h1>
      <Card className="grid gap-4 p-5">
        <div className="flex items-center gap-2.5"><Badge dot>Paired</Badge><p className="m-0 text-base font-semibold">Paired with {pairedStudent.display_name}’s desk</p></div>
        <p className="m-0 text-sm leading-6 text-muted-strong">Next, look over the family rules. The desk uses them from the next assignment.</p>
        <Link to="/rules" className={cx(buttonClasses({ touch: true }), 'justify-self-start')}>Set the family rules</Link>
      </Card>
    </div>;
  }

  return <div className="grid gap-5">
    <h1 className="type-display-m m-0">Pair a desk</h1>
    <ol className="m-0 grid gap-2 pl-5 text-sm leading-6">
      <li>Open the desk’s Console. The code is on the setup screen.</li>
      <li>Set a desk PIN there if it asks. It stays on the desk.</li>
      <li>Type the code the desk shows.</li>
    </ol>
    <form onSubmit={submit} className="grid gap-5" noValidate>
      <Field label="Code from the desk" hint="Letters and numbers, with or without the dash.">
        <input className={cx(controlClasses, 'font-mono text-xl font-semibold tracking-widest uppercase')} value={code} onChange={event => setCode(event.target.value)}
          autoComplete="off" autoCapitalize="characters" spellCheck={false} placeholder="K7Q2-M9XD" />
      </Field>
      <Field label="Who uses this desk">
        <select className={controlClasses} value={studentId} onChange={event => setStudentId(event.target.value)}>
          {students.map(candidate => <option key={candidate.student_id} value={candidate.student_id}>{candidate.display_name}</option>)}
        </select>
      </Field>
      <Button type="submit" touch disabled={!code.trim() || pair.isPending}>Pair desk</Button>
    </form>
  </div>;
}
