import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type {
  ClipAccepted,
  ClipAnalysis,
  ClipDetail,
  Clip,
  Page,
  Script,
  Transcript,
  User,
} from "./types";

export const keys = {
  me: ["me"] as const,
  clips: ["clips"] as const,
  clip: (id: string) => ["clips", id] as const,
  transcript: (id: string, script?: Script) => ["clips", id, "transcript", script] as const,
  analysis: (id: string) => ["clips", id, "analysis"] as const,
  due: ["reviews", "due"] as const,
  cards: ["cards"] as const,
  vocab: (state?: string) => ["vocab", state] as const,
};

const ACTIVE = new Set(["queued", "processing"]);

export function useMe(enabled = true) {
  return useQuery({ queryKey: keys.me, queryFn: () => api.get<User>("/auth/me"), enabled });
}

export function useClips() {
  return useQuery({
    queryKey: keys.clips,
    queryFn: () => api.get<Page<Clip>>("/clips?limit=100"),
    // Live status: poll while anything is still processing.
    refetchInterval: (q) => (q.state.data?.items.some((c) => ACTIVE.has(c.status)) ? 1500 : false),
  });
}

export function useClip(id: string) {
  return useQuery({
    queryKey: keys.clip(id),
    queryFn: () => api.get<ClipDetail>(`/clips/${id}`),
    refetchInterval: (q) => (q.state.data && ACTIVE.has(q.state.data.status) ? 1500 : false),
  });
}

export function useTranscript(id: string, enabled: boolean, script?: Script) {
  return useQuery({
    queryKey: keys.transcript(id, script),
    queryFn: () =>
      api.get<Transcript>(`/clips/${id}/transcript${script ? `?script=${script}` : ""}`),
    enabled,
    placeholderData: keepPreviousData,
    // After an edit, poll until the segment is re-analysed.
    refetchInterval: (q) => (q.state.data?.segments.some((s) => !s.analyzed) ? 1500 : false),
  });
}

export function useAnalysis(id: string, enabled: boolean) {
  return useQuery({
    queryKey: keys.analysis(id),
    queryFn: () => api.get<ClipAnalysis>(`/clips/${id}/analysis`),
    enabled,
  });
}

export function useRetryClip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<ClipAccepted>(`/clips/${id}/retry`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.clips }),
  });
}

export function useDeleteClip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/clips/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.clips }),
  });
}
