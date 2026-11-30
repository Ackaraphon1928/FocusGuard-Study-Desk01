import { zSamplePoint, zSessionRecord } from '../client/zod.gen';
import type { HistoryPoint, StudySession } from './types';

/** Current records can be graphed; older stored JSON may lack required fields. */
export function isHistoryPoint(value: unknown): value is HistoryPoint {
  return zSamplePoint.safeParse(value).success;
}

export function isStudySession(value: unknown): value is StudySession {
  return zSessionRecord.partial({ longest_sitting_seconds: true }).safeParse(value).success;
}
