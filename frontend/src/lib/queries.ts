import { useEffect, useRef } from 'react';
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { api, ApiError } from './api';
import { notifyError } from './toast';
import type { VisionSnapshot } from './vision/protocol';
import type { DataMode, DeskEvent, DeskState, HistoryPoint, Metrics, StudySession } from './types';

export const deskKeys = {
  all: ['focusguard'] as const,
  state: ['focusguard', 'state'] as const,
  history: (mode: DataMode, minutes: number) => ['focusguard', 'history', mode, minutes] as const,
  sessions: (mode: DataMode) => ['focusguard', 'sessions', mode] as const,
  events: (mode: DataMode) => ['focusguard', 'events', mode] as const,
  metrics: ['focusguard', 'metrics'] as const,
  session: (id: string) => ['focusguard', 'session', id] as const,
};

/** Shared with the PC camera lab, which polls the same route. */
export const visionStatusKey = ['focusguard', 'vision', 'status'] as const;

export function useDesk() {
  return useQuery({
    queryKey: deskKeys.state,
    queryFn: ({ signal }) => api<DeskState>('/state', { signal }),
    refetchInterval: 1000,
    staleTime: 500,
    retry: 1,
  });
}

export function useHistory(mode: DataMode, minutes = 60) {
  return useQuery({
    queryKey: deskKeys.history(mode, minutes),
    queryFn: ({ signal }) => api<HistoryPoint[]>(`/history?mode=${mode}&minutes=${minutes}&limit=10000`, { signal }),
    refetchInterval: 7000,
    staleTime: 5000,
  });
}

export function useSessions(mode: DataMode) {
  return useQuery({
    queryKey: deskKeys.sessions(mode),
    queryFn: ({ signal }) => api<StudySession[]>(`/sessions?mode=${mode}`, { signal }),
    refetchInterval: 7000,
    staleTime: 3000,
  });
}

export function useSession(id: string) {
  return useQuery({
    queryKey: deskKeys.session(id),
    queryFn: ({ signal }) => api<StudySession>(`/sessions/${encodeURIComponent(id)}`, { signal }),
    // A missing session stays missing: don't retry a 404.
    retry: (failures, error) => !(error instanceof ApiError && error.status === 404) && failures < 1,
    refetchInterval: query => query.state.data?.state === 'ENDED' ? false : 5000,
    staleTime: 3000,
  });
}

export function useVisionStatus() {
  return useQuery({
    queryKey: visionStatusKey,
    queryFn: ({ signal }) => api<VisionSnapshot>('/vision/status', { signal }),
    refetchInterval: 1000,
    staleTime: 500,
    retry: false,
  });
}

/**
 * One error toast with Retry when a query starts failing (not on every failed poll).
 * The toast carries the message the API gave, falling back to `fallback`.
 */
export function useQueryErrorToast(query: Pick<UseQueryResult, 'isError' | 'error' | 'refetch'>, fallback: string) {
  const latest = useRef(query);
  useEffect(() => { latest.current = query; });
  const failing = query.isError;
  useEffect(() => {
    if (!failing) return;
    const { error, refetch } = latest.current;
    notifyError(error instanceof Error && error.message ? error.message : fallback, { label: 'Retry', onAction: () => { void refetch(); } });
  }, [failing, fallback]);
}

export function useEvents(mode: DataMode) {
  return useQuery({
    queryKey: deskKeys.events(mode),
    queryFn: ({ signal }) => api<DeskEvent[]>(`/events?mode=${mode}&limit=1000`, { signal }),
    refetchInterval: 5000,
    staleTime: 3000,
  });
}

export function useMetrics() {
  return useQuery({
    queryKey: deskKeys.metrics,
    queryFn: ({ signal }) => api<Metrics>('/metrics', { signal }),
    refetchInterval: 7000,
    staleTime: 5000,
  });
}

export function useDeskMutation<TVariables, TData = DeskState>(mutationFn: (variables: TVariables) => Promise<TData>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: async (data) => {
      if (data && typeof data === 'object' && 'sensors' in data && 'mode' in data) {
        queryClient.setQueryData(deskKeys.state, data);
      }
      await queryClient.invalidateQueries({ queryKey: deskKeys.all });
    },
  });
}
