import { useEffect, useRef } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError } from './api';
import { errorMessage } from './format';
import {
  assignmentErrorMessage,
  isLockingState,
  isNotFoundError,
  isRunningState,
  upcomingSorted,
} from './assignments';
import { getVisionStatus } from './vision-api';
import type { VisionSnapshot } from './vision/protocol';
import {
  events as eventsRequest,
  historyBuckets as historyBucketsRequest,
  metrics as metricsRequest,
  sessionDetail,
  sessions as sessionsRequest,
  state as stateRequest,
  type AssignmentView,
} from '../client';
import {
  adminUnlockMutation,
  finishAssignmentMutation,
  getCurrentCheckOptions,
  getFamilyRulesOptions,
  getFamilyRulesQueryKey,
  getGuardianViewOptions,
  getGuardianViewQueryKey,
  getHandinOptions,
  getLedgerOptions,
  getLedgerQueryKey,
  getPairingOptions,
  getPairingQueryKey,
  listAssignmentsOptions,
  listAssignmentsQueryKey,
  listEvidenceOptions,
  markSeenMutation,
  pauseAssignmentMutation,
  resumeAssignmentMutation,
  setPinMutation,
  startAssignmentMutation,
} from '../client/@tanstack/react-query.gen';
import { notifyError } from './toast';
import type { DataMode, DeskState } from './types';

export const deskKeys = {
  all: ['focusguard'] as const,
  state: ['focusguard', 'state'] as const,
  historyBuckets: (mode: DataMode, edges: number[]) => ['focusguard', 'history-buckets', mode, edges] as const,
  sessions: (mode: DataMode) => ['focusguard', 'sessions', mode] as const,
  events: (mode: DataMode, since?: number) => ['focusguard', 'events', mode, since ?? null] as const,
  metrics: ['focusguard', 'metrics'] as const,
  session: (id: string) => ['focusguard', 'session', id] as const,
};

/** Shared with the PC camera lab, which polls the same route. */
export const visionStatusKey = ['focusguard', 'vision', 'status'] as const;

export function useDesk() {
  return useQuery({
    queryKey: deskKeys.state,
    queryFn: async ({ signal }) => (await stateRequest({ signal, throwOnError: true })).data,
    refetchInterval: 1000,
    staleTime: 500,
    retry: 1,
  });
}

export function useHistoryBuckets(mode: DataMode, edges: number[], refreshInterval: number) {
  return useQuery({
    queryKey: deskKeys.historyBuckets(mode, edges),
    queryFn: async ({ signal }) => (await historyBucketsRequest({ query: { mode, edges }, signal, throwOnError: true })).data,
    refetchInterval: refreshInterval,
    staleTime: 5000,
  });
}

export function useSessions(mode: DataMode) {
  return useQuery({
    queryKey: deskKeys.sessions(mode),
    queryFn: async ({ signal }) => (await sessionsRequest({ query: { mode }, signal, throwOnError: true })).data,
    refetchInterval: 7000,
    staleTime: 3000,
  });
}

export function useSession(id: string) {
  return useQuery({
    queryKey: deskKeys.session(id),
    queryFn: async ({ signal }) => (await sessionDetail({ path: { session_id: id }, signal, throwOnError: true })).data,
    // A missing session stays missing: don't retry a 404.
    retry: (failures, error) => !(error instanceof ApiError && error.status === 404) && failures < 1,
    refetchInterval: query => query.state.data?.state === 'ENDED' ? false : 5000,
    staleTime: 3000,
  });
}

/** Camera status is only worth a fast poll while the camera runs; the app shell polls it on every page. */
export function visionPollInterval(status: VisionSnapshot['status'] | undefined): number {
  return status === 'running' || status === 'loading' ? 1000 : 5000;
}

export function useVisionStatus() {
  return useQuery({
    queryKey: visionStatusKey,
    queryFn: ({ signal }) => getVisionStatus(signal),
    refetchInterval: query => visionPollInterval(query.state.data?.status),
    staleTime: 500,
    retry: false,
  });
}

/**
 * One error toast with Retry when a query starts failing (not on every failed poll).
 * The toast carries the message the API gave, falling back to `fallback`.
 */
export function useQueryErrorToast(query: { isError: boolean; error: unknown; refetch: () => unknown }, fallback: string) {
  const latest = useRef(query);
  useEffect(() => { latest.current = query; });
  const failing = query.isError;
  useEffect(() => {
    if (!failing) return;
    const { error, refetch } = latest.current;
    const message = error instanceof Error && error.message ? error.message : error ? errorMessage(error) : fallback;
    notifyError(message, { label: 'Retry', onAction: () => { void refetch(); } });
  }, [failing, fallback]);
}

/** The most events one request returns; a response this long may have left older ones out. */
export const EVENTS_LIMIT = 1000;

/** The newest events, newest first. `since` (epoch seconds) leaves out older ones. */
export function useEvents(mode: DataMode, since?: number) {
  return useQuery({
    queryKey: deskKeys.events(mode, since),
    queryFn: async ({ signal }) => (await eventsRequest({ query: { mode, limit: EVENTS_LIMIT, since }, signal, throwOnError: true })).data,
    refetchInterval: 5000,
    staleTime: 3000,
  });
}

export function useMetrics() {
  return useQuery({
    queryKey: deskKeys.metrics,
    queryFn: async ({ signal }) => (await metricsRequest({ signal, throwOnError: true })).data,
    refetchInterval: 7000,
    staleTime: 5000,
  });
}

export function useDeskMutation<TVariables, TData = DeskState>(mutationFn: (variables: TVariables) => Promise<TData>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: async (data) => {
      // Engine mutations return a partial state without runtime-owned sections.
      // Only a complete runtime response may replace the /state cache.
      if (data && typeof data === 'object' && 'sensors' in data && 'mode' in data
          && 'hardware' in data && 'chair' in data && 'vision_runtime' in data) {
        queryClient.setQueryData(deskKeys.state, data);
      }
      await queryClient.invalidateQueries({ queryKey: deskKeys.all });
    },
  });
}

function retryUnlessNotFound(failures: number, error: unknown): boolean {
  return !isNotFoundError(error) && failures < 1;
}

export function handinClientError(error: unknown): boolean {
  return error instanceof ApiError && error.status >= 400 && error.status < 500;
}

export function useHandin(id: string | null) {
  return useQuery({
    ...getHandinOptions({ path: { handin_id: id ?? '' } }),
    enabled: Boolean(id),
    retry: (failures, error) => failures < 1 && !handinClientError(error),
    refetchInterval: query => handinClientError(query.state.error) || query.state.data?.decision ? false : 1000,
  });
}

export function useEvidencePhotos(enabled: boolean) {
  return useQuery({
    ...listEvidenceOptions(),
    enabled,
    retry: (failures, error) => failures < 1 && !handinClientError(error),
    refetchInterval: query => enabled && !handinClientError(query.state.error) ? 1000 : false,
  });
}

export function useAssignments() {
  const query = useQuery({
    ...listAssignmentsOptions(),
    retry: retryUnlessNotFound,
    refetchInterval: (q) => {
      if (isNotFoundError(q.state.error)) return false;
      return q.state.data?.some(item => isLockingState(item.state)) ? 1000 : 10000;
    },
    staleTime: 500,
  });

  const disabled = isNotFoundError(query.error);
  const items = disabled ? [] : (query.data ?? []);
  const active = items.find(item => isRunningState(item.state)) ?? null;
  const locking = items.find(item => isLockingState(item.state)) ?? null;
  const locked = locking !== null;
  const upcoming = upcomingSorted(items).filter(item => !isLockingState(item.state));

  return {
    items,
    active,
    locking,
    locked,
    upcoming,
    disabled,
    isLoading: query.isLoading,
    isError: disabled ? false : query.isError,
    error: disabled ? null : query.error,
    refetch: query.refetch,
  };
}

/** The activity check in progress, polled while an assignment runs; an unavailable route reads as no check. */
export function useCurrentCheck(enabled: boolean) {
  return useQuery({
    ...getCurrentCheckOptions(),
    enabled,
    retry: false,
    refetchInterval: 1000,
    staleTime: 500,
  });
}

export function useLedger(id: string | undefined, options?: { active?: boolean; enabled?: boolean }) {
  return useQuery({
    ...getLedgerOptions({ path: { assignment_id: id ?? '' } }),
    enabled: Boolean(id) && (options?.enabled ?? true),
    retry: retryUnlessNotFound,
    refetchInterval: q => (isNotFoundError(q.state.error) ? false : (options?.active ? 1000 : false)),
    staleTime: 500,
  });
}

export function useFamilyRules() {
  const query = useQuery({
    ...getFamilyRulesOptions(),
    retry: retryUnlessNotFound,
    refetchInterval: q => (isNotFoundError(q.state.error) ? false : 10000),
    staleTime: 500,
  });
  const disabled = isNotFoundError(query.error);
  return {
    data: disabled ? undefined : query.data,
    disabled,
    isLoading: query.isLoading,
    isError: disabled ? false : query.isError,
    error: disabled ? null : query.error,
    refetch: query.refetch,
  };
}

export function useGuardianView() {
  const query = useQuery({
    ...getGuardianViewOptions(),
    retry: retryUnlessNotFound,
    refetchInterval: (q) => {
      if (isNotFoundError(q.state.error)) return false;
      return q.state.data?.active ? 1000 : 10000;
    },
    staleTime: 500,
  });
  const disabled = isNotFoundError(query.error);
  return {
    data: disabled ? undefined : query.data,
    disabled,
    isLoading: query.isLoading,
    isError: disabled ? false : query.isError,
    error: disabled ? null : query.error,
    refetch: query.refetch,
  };
}

export function usePairing() {
  const query = useQuery({
    ...getPairingOptions(),
    retry: retryUnlessNotFound,
    refetchInterval: q => (isNotFoundError(q.state.error) ? false : 10000),
    staleTime: 500,
  });
  const disabled = isNotFoundError(query.error);
  return {
    data: disabled ? undefined : query.data,
    disabled,
    isLoading: query.isLoading,
    isError: disabled ? false : query.isError,
    error: disabled ? null : query.error,
    refetch: query.refetch,
  };
}

export type AssignmentActionKind = 'start' | 'pause' | 'resume' | 'finish' | 'seen';

const ACTION_MUTATION_FACTORIES = {
  start: startAssignmentMutation,
  pause: pauseAssignmentMutation,
  resume: resumeAssignmentMutation,
  finish: finishAssignmentMutation,
  seen: markSeenMutation,
} as const;

export function useAssignmentAction(kind: AssignmentActionKind) {
  const queryClient = useQueryClient();
  const base = ACTION_MUTATION_FACTORIES[kind]();
  const mutation = useMutation<AssignmentView, unknown, string>({
    mutationFn: async (assignmentId, context) => {
      if (!base.mutationFn) throw new Error(`Missing mutation handler for assignment action: ${kind}`);
      return base.mutationFn({ path: { assignment_id: assignmentId } }, context);
    },
    onSuccess: async (updated, assignmentId) => {
      queryClient.setQueryData<AssignmentView[]>(listAssignmentsQueryKey(), (current) => {
        if (!Array.isArray(current)) return current;
        return current.map(item => (item.assignment_id === updated.assignment_id ? updated : item));
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: listAssignmentsQueryKey() }),
        queryClient.invalidateQueries({ queryKey: getLedgerQueryKey({ path: { assignment_id: assignmentId } }) }),
        queryClient.invalidateQueries({ queryKey: getGuardianViewQueryKey() }),
        queryClient.invalidateQueries({ queryKey: getFamilyRulesQueryKey() }),
        queryClient.invalidateQueries({ queryKey: deskKeys.state }),
      ]);
    },
    onError: (error, assignmentId) => {
      if (kind === 'seen') return;
      const message = assignmentErrorMessage(error);
      if (error instanceof ApiError && (error.status === 409 || error.status === 423)) {
        notifyError(message);
        return;
      }
      notifyError(message, { label: 'Retry', onAction: () => { mutation.mutate(assignmentId); } });
    },
  });
  return mutation;
}

export function useSetPinMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    ...setPinMutation(),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: getPairingQueryKey() });
    },
  });
}

export function useAdminUnlockMutation() {
  return useMutation({
    ...adminUnlockMutation(),
  });
}
