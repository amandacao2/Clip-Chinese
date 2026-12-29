import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { DueCard, Rating } from "@/api/types";
import { keys, useDue, useReview } from "@/api/hooks";
import { CardDeck } from "@/components/study/CardDeck";
import { errorMessage } from "@/lib/format";

const RATINGS: { rating: Rating; key: string; label: string; cls: string }[] = [
  { rating: "again", key: "1", label: "Again", cls: "bg-red-600 hover:bg-red-700" },
  { rating: "hard", key: "2", label: "Hard", cls: "bg-amber-600 hover:bg-amber-700" },
  { rating: "good", key: "3", label: "Good", cls: "bg-emerald-600 hover:bg-emerald-700" },
  { rating: "easy", key: "4", label: "Easy", cls: "bg-sky-600 hover:bg-sky-700" },
];

function Sentence({ card }: { card: DueCard }) {
  const before = card.sentence.slice(0, card.highlight_start);
  const word = card.sentence.slice(card.highlight_start, card.highlight_end);
  const after = card.sentence.slice(card.highlight_end);
  return (
    <p className="text-3xl leading-relaxed" lang="zh">
      {before}
      <mark className="rounded bg-amber-200 px-0.5">{word}</mark>
      {after}
    </p>
  );
}

export function ReviewPage() {
  const due = useDue();
  if (due.isLoading) return <p className="text-slate-500">Loading…</p>;
  if (!due.data) return <p className="text-red-600">{errorMessage(due.error)}</p>;
  // Snapshot the due list once so refetches don't reshuffle the session.
  return (
    <>
      <ReviewSession initial={due.data.cards} total={due.data.total} />
      <CardDeck />
    </>
  );
}

function ReviewSession({ initial, total }: { initial: DueCard[]; total: number }) {
  const review = useReview();
  const qc = useQueryClient();
  const [queue, setQueue] = useState<DueCard[]>(initial);
  const [revealedId, setRevealedId] = useState<string | null>(null);
  const [reviewed, setReviewed] = useState(0);
  const shownAt = useRef(0);
  const audio = useRef<HTMLAudioElement>(null);

  const card = queue[0];
  const revealed = card !== undefined && revealedId === card.id;

  useEffect(() => {
    shownAt.current = performance.now();
  }, [card?.id]);

  const reveal = useCallback(() => {
    if (!card) return;
    setRevealedId(card.id);
    void audio.current?.play().catch(() => undefined);
  }, [card]);

  const grade = useCallback(
    (rating: Rating) => {
      if (!card || review.isPending) return;
      review.mutate(
        {
          cardId: card.id,
          rating,
          durationMs: Math.round(performance.now() - shownAt.current),
        },
        {
          onSuccess: () => {
            setReviewed((n) => n + 1);
            setRevealedId(null);
            shownAt.current = performance.now();
            // "Again" cards come back at the end of this session.
            setQueue((q) => {
              const rest = q.slice(1);
              return rating === "again" ? [...rest, card] : rest;
            });
            void qc.invalidateQueries({ queryKey: keys.cards });
            void qc.invalidateQueries({ queryKey: keys.due });
          },
        },
      );
    },
    [card, review, qc],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      // Space and Enter keep working on the buttons of the card list below.
      if (e.target instanceof Element && e.target.closest("[data-card-deck]")) return;
      if (e.key === " " || e.key === "Enter") {
        e.preventDefault();
        if (!revealed) reveal();
        else void audio.current?.play().catch(() => undefined);
        return;
      }
      if (!revealed) return;
      const r = RATINGS.find((x) => x.key === e.key);
      if (r) {
        e.preventDefault();
        grade(r.rating);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [revealed, reveal, grade]);

  if (!card)
    return (
      <div className="mx-auto max-w-xl rounded-xl border border-slate-200 bg-white p-8 text-center">
        <h1 className="text-xl font-semibold">
          {reviewed ? `Done! ${reviewed} reviews.` : "Nothing due right now."}
        </h1>
        <p className="mt-2 text-slate-500">
          {total ? `${total} cards in your deck.` : "Add cards from a clip's transcript."}
        </p>
        <Link to="/clips" className="mt-4 inline-block text-sky-700 hover:underline">
          Back to your clips
        </Link>
      </div>
    );

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <p className="text-sm text-slate-500" data-testid="remaining">
        {queue.length} left · {reviewed} reviewed
      </p>
      <div className="rounded-2xl border border-slate-200 bg-white p-8" data-testid="review-card">
        <Sentence card={card} />
        {card.audio_url && <audio ref={audio} src={card.audio_url} preload="auto" />}
        {revealed ? (
          <div className="mt-6 space-y-2 border-t border-slate-100 pt-4">
            <p className="text-2xl">
              <span lang="zh">{card.word}</span>{" "}
              <span className="text-lg text-slate-600">{card.pinyin}</span>
            </p>
            <p className="text-slate-700">{card.definition}</p>
            {card.translation && <p className="text-sm text-slate-500">{card.translation}</p>}
            {card.audio_url && (
              <button
                type="button"
                onClick={() => void audio.current?.play()}
                className="text-sm text-sky-700 hover:underline"
              >
                ▶ Replay audio
              </button>
            )}
          </div>
        ) : (
          <button
            type="button"
            onClick={reveal}
            className="mt-6 w-full rounded-lg bg-slate-900 py-3 text-white"
          >
            Show answer <kbd className="ml-2 text-xs opacity-70">Space</kbd>
          </button>
        )}
      </div>
      {revealed && (
        <div className="grid grid-cols-4 gap-2">
          {RATINGS.map((r) => (
            <button
              key={r.rating}
              type="button"
              disabled={review.isPending}
              onClick={() => {
                grade(r.rating);
              }}
              className={`rounded-lg py-3 text-white disabled:opacity-60 ${r.cls}`}
            >
              {r.label}
              <span className="block text-xs opacity-80">
                {card.intervals[r.rating]} · <kbd>{r.key}</kbd>
              </span>
            </button>
          ))}
        </div>
      )}
      {review.error && <p className="text-sm text-red-600">{errorMessage(review.error)}</p>}
    </div>
  );
}
