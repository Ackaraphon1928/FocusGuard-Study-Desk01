import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Navigate, useNavigate } from 'react-router-dom';
import type { CreateStudentRequest, Household } from '../client';
import {
  createHouseholdMutation, createStudentMutation, getMeOptions, getMeQueryKey, listStudentsOptions,
} from '../client/@tanstack/react-query.gen';
import { useAuth } from '../components/AuthProvider';
import { Field, controlClasses } from '../components/forms';
import { Button, ErrorNotice, LoadingState } from '../components/ui';
import { toToast } from '../lib/api';
import { Wordmark } from './SignInPage';

type Grade = CreateStudentRequest['grade'];
const GRADES: Grade[] = ['P1', 'P2', 'P3', 'P4', 'P5', 'P6', 'M1', 'M2', 'M3'];

function timeZones(): string[] {
  try { return Intl.supportedValuesOf('timeZone'); } catch { return ['Asia/Bangkok']; }
}

/** P-01: name the household and add the student who uses the desk. */
export function SetupHouseholdPage() {
  const auth = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const me = useQuery(getMeOptions());
  const existing: Household | undefined = me.data?.households[0];
  const students = useQuery({ ...listStudentsOptions({ path: { householdId: existing?.household_id ?? '' } }), enabled: Boolean(existing) });

  const [name, setName] = useState('');
  const [timezone, setTimezone] = useState('Asia/Bangkok');
  const [studentName, setStudentName] = useState('');
  const [grade, setGrade] = useState<Grade | ''>('');
  // A household created by an earlier attempt of this form (the student step failed): don't create it twice.
  const [createdId, setCreatedId] = useState<string | null>(null);
  const createHousehold = useMutation(createHouseholdMutation());
  const createStudent = useMutation(createStudentMutation());
  const busy = createHousehold.isPending || createStudent.isPending;

  if (me.isPending || (existing && students.isPending)) return <LoadingState variant="setup" />;
  if ((me.isError && me.data === undefined) || (existing && students.isError && students.data === undefined)) {
    const retry = () => { void me.refetch(); if (existing) void students.refetch(); };
    return <main className="mx-auto grid min-h-dvh w-full max-w-md content-start gap-5 px-5 py-10">
      <div className="flex items-center justify-between gap-3">
        <Wordmark />
        <Button variant="ghost" onClick={() => { auth.signOut(); queryClient.clear(); void navigate('/sign-in', { replace: true }); }}>Sign out</Button>
      </div>
      <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={retry}>Try again</Button>}>
        We couldn’t load your household. Check your connection and try again.
      </ErrorNotice>
    </main>;
  }
  if (existing && (students.data?.length ?? 0) > 0) return <Navigate replace to={existing.devices?.length ? '/' : '/pair'} />;

  const householdId = createdId ?? existing?.household_id ?? null;
  const valid = (householdId !== null || name.trim() !== '') && studentName.trim() !== '' && grade !== '';

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid) return;
    try {
      let id = householdId;
      if (id === null) {
        const household = await createHousehold.mutateAsync({ body: { name: name.trim(), timezone } });
        id = household.household_id;
        setCreatedId(id);
      }
      await createStudent.mutateAsync({ path: { householdId: id }, body: { display_name: studentName.trim(), grade } });
      await queryClient.invalidateQueries({ queryKey: getMeQueryKey() });
      void navigate('/pair', { replace: true });
    } catch (error) {
      toToast(error);
    }
  }

  return <main className="mx-auto grid min-h-dvh w-full max-w-md content-start gap-5 px-5 py-10">
    <div className="flex items-center justify-between gap-3">
      <Wordmark />
      <Button variant="ghost" onClick={() => { auth.signOut(); queryClient.clear(); void navigate('/sign-in', { replace: true }); }}>Sign out</Button>
    </div>
    <h1 className="type-display-m m-0">Your household</h1>
    <form onSubmit={submit} className="grid gap-5" noValidate>
      {householdId === null
        ? <>
            <Field label="Household name"><input className={controlClasses} value={name} onChange={event => setName(event.target.value)} autoComplete="off" /></Field>
            <Field label="Time zone" hint="Times in the Portal are shown in this zone.">
              <select className={controlClasses} value={timezone} onChange={event => setTimezone(event.target.value)}>
                {timeZones().map(zone => <option key={zone} value={zone}>{zone}</option>)}
              </select>
            </Field>
          </>
        : <p className="m-0 text-sm text-muted-strong">{existing?.name ?? name} is saved. One more step.</p>}
      <div className="h-px bg-line" />
      <h2 className="m-0 text-base font-semibold">Who studies at the desk?</h2>
      <Field label="Student’s name"><input className={controlClasses} value={studentName} onChange={event => setStudentName(event.target.value)} autoComplete="off" /></Field>
      <Field label="Grade">
        <select className={controlClasses} value={grade} onChange={event => setGrade(event.target.value as Grade)}>
          <option value="" disabled>Choose a grade</option>
          {GRADES.map(value => <option key={value} value={value}>{value} ({value.startsWith('P') ? 'elementary' : 'lower secondary'})</option>)}
        </select>
      </Field>
      <ErrorNotice tone="info">Grade sets the defaults for family rules and expected time. You can change them later.</ErrorNotice>
      <Button type="submit" touch disabled={!valid || busy}>Continue</Button>
    </form>
  </main>;
}
