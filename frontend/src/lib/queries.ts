import { useEffect, useRef } from 'react';
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { ApiError } from './api';
import { getVisionStatus } from './vision-api';
import { events as eventsRequest, history_ as historyRequest, metrics as metricsRequest,
  sessionDetail, sessions as sessionsRequest, state as stateRequest } from '../client';
import { notifyError } from './toast';
import type { DataMode, DeskState } from './types';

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
    queryFn: async ({ signal }) => (await stateRequest({ signal, throwOnError: true })).data,
    refetchInterval: 1000,
    staleTime: 500,
    retry: 1,
  });
}

export function useHistory(mode: DataMode, minutes = 60) {
  return useQuery({
    queryKey: deskKeys.history(mode, minutes),
    queryFn: async ({ signal }) => (await historyRequest({ query: { mode, minutes, limit: 10000 }, signal, throwOnError: true })).data,
    refetchInterval: 7000,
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

export function useVisionStatus() {
  return useQuery({
    queryKey: visionStatusKey,
    queryFn: ({ signal }) => getVisionStatus(signal),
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
    queryFn: async ({ signal }) => (await eventsRequest({ query: { mode, limit: 1000 }, signal, throwOnError: true })).data,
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
