import { useQuery } from '@tanstack/react-query';
import { Navigate, Outlet } from 'react-router-dom';
import { getMeOptions, listStudentsOptions } from '../client/@tanstack/react-query.gen';
import { HouseholdContext } from '../lib/household';
import { ErrorNotice, LoadingState, Button } from './ui';

/** Loads the guardian's household and students. Sends a new guardian to setup. Renders the matching route. */
export function HouseholdGate() {
  const me = useQuery(getMeOptions());
  const household = me.data?.households[0];
  const students = useQuery({ ...listStudentsOptions({ path: { householdId: household?.household_id ?? '' } }), enabled: Boolean(household) });

  if (me.isError || students.isError) {
    // refetch() ignores `enabled`, so only retry students once there is a household to ask about.
    const retry = () => { void me.refetch(); if (household) void students.refetch(); };
    return <main className="mx-auto max-w-md p-5"><ErrorNotice tone="danger" action={<Button variant="secondary" onClick={retry}>Try again</Button>}>
      We couldn’t load your household. Check your connection and try again.
    </ErrorNotice></main>;
  }
  if (me.isPending) return <LoadingState variant="shell" />;
  if (!household) return <Navigate replace to="/setup" />;
  if (students.isPending) return <LoadingState variant="shell" />;
  const first = students.data[0];
  if (!first) return <Navigate replace to="/setup" />;

  const device = household.devices?.[0];
  const student = students.data.find(candidate => candidate.student_id === device?.student_id) ?? first;
  return <HouseholdContext.Provider value={{ household, students: students.data, device, student, timezone: household.timezone }}>
    <Outlet />
  </HouseholdContext.Provider>;
}
