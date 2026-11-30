import { createContext, useContext } from 'react';
import type { DeviceRef, Household, Student } from '../client';

export interface HouseholdContextValue {
  household: Household;
  students: Student[];
  /** The paired desk, if any (one desk per household in the MVP). */
  device: DeviceRef | undefined;
  /** The student who uses the paired desk, or the first student before a desk is paired. */
  student: Student;
  /** IANA zone every time is shown in. */
  timezone: string;
}

export const HouseholdContext = createContext<HouseholdContextValue | null>(null);

export function useHousehold(): HouseholdContextValue {
  const value = useContext(HouseholdContext);
  if (!value) throw new Error('useHousehold needs a HouseholdGate');
  return value;
}
