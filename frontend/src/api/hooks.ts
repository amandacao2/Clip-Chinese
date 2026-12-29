import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type {
  Card,
  ClipAccepted,
  DueResponse,
  Explanation,
  Rating,
  VocabEntry,
  VocabState,
  ClipAnalysis,
  ClipDetail,
  Clip,
  Page,
  Transcript,
  User,
} from "./types";

export const keys = {
  me: ["me"] as const,
  clips: ["clips"] as const,
  clip: (id: string) => ["clips", id] as const,
  transcript: (id: string) => ["clips", id, "transcript"] as const,
  analysis: (id: string) => ["clips", id, "analysis"] as const,
  due: ["reviews", "due"] as const,
  cards: ["cards"] as const,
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

export function useTranscript(id: string, enabled: boolean) {
  return useQuery({
    queryKey: keys.transcript(id),
    queryFn: () => api.get<Transcript>(`/clips/${id}/transcript`),
    enabled,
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

export function useEditSegment(clipId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) =>
      api.patch<{ id: string }>(`/segments/${id}`, { text }),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.clip(clipId) }),
  });
}

export function useExplain() {
  return useMutation({
    mutationFn: ({ segmentId, refresh }: { segmentId: string; refresh?: boolean }) =>
      api.post<Explanation>(`/sentences/${segmentId}/explain${refresh ? "?refresh=true" : ""}`),
  });
}

export function useCreateCard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { segment_id: string; token_idx?: number; word?: string }) =>
      api.post<Card>("/cards", body),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: keys.cards }),
        qc.invalidateQueries({ queryKey: keys.due }),
        qc.invalidateQueries({ queryKey: keys.clips }),
      ]);
    },
  });
}

export function useCards() {
  return useInfiniteQuery({
    queryKey: keys.cards,
    queryFn: ({ pageParam }) =>
      api.get<Page<Card>>(`/cards?limit=50${pageParam ? `&cursor=${pageParam}` : ""}`),
    initialPageParam: "",
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useDeleteCard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/cards/${id}`),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: keys.cards }),
        qc.invalidateQueries({ queryKey: keys.due }),
      ]);
    },
  });
}

export function useDue() {
  return useQuery({
    queryKey: keys.due,
    queryFn: () => api.get<DueResponse>("/reviews/due?limit=100"),
    staleTime: 0,
  });
}

export function useReview() {
  return useMutation({
    mutationFn: ({
      cardId,
      rating,
      durationMs,
    }: {
      cardId: string;
      rating: Rating;
      durationMs: number;
    }) => api.post<{ next_due: string }>(`/reviews/${cardId}`, { rating, duration_ms: durationMs }),
  });
}

export function useSetVocab() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ word, state }: { word: string; state: VocabState }) =>
      api.patch<VocabEntry>(`/vocab/${encodeURIComponent(word)}`, { state }),
    // A word's state colours it in every transcript, so refresh all clip data.
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.clips }),
  });
}
