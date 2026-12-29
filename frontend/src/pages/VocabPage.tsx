import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { NewWord } from "@/api/types";
import { useNewWords, useSetVocab } from "@/api/hooks";
import { CardFaces } from "@/components/study/Flashcard";
import { deckReducer, reinsertAt, startDeck } from "@/lib/deck";
import { errorMessage } from "@/lib/format";

const LEAVE_MS = 350;

export function VocabPage() {
  const words = useNewWords();
  if (words.isLoading) return <p className="text-slate-500">Loading…</p>;
  if (!words.data) return <p className="text-red-600">{errorMessage(words.error)}</p>;
  return <Deck words={words.data} />;
}

function Deck({ words }: { words: NewWord[] }) {
  // The deck is dealt once: saving an answer doesn't reload or reorder it.
  const [deck, dispatch] = useReducer(deckReducer, words, startDeck);
  const [flipped, setFlipped] = useState(false);
  // Counts answers, so that a card that comes straight back is still a fresh card.
  const [turn, setTurn] = useState(0);
  const [leaving, setLeaving] = useState<{
    card: NewWord;
    flipped: boolean;
    known: boolean;
    turn: number;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { mutateAsync } = useSetVocab();
  const leaveTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const card = deck.cards[0];

  useEffect(
    () => () => {
      clearTimeout(leaveTimer.current);
    },
    [],
  );

  const save = useCallback(
    (change: Parameters<typeof mutateAsync>[0], onError?: () => void) => {
      setError(null);
      mutateAsync(change).catch((e: unknown) => {
        setError(`Couldn't save "${change.word}": ${errorMessage(e)}`);
        onError?.();
      });
    },
    [mutateAsync],
  );

  const nextTurn = useCallback(() => {
    setFlipped(false);
    setTurn((n) => n + 1);
  }, []);

  const answer = useCallback(
    (known: boolean) => {
      if (!card) return;
      setLeaving({ card, flipped, known, turn });
      clearTimeout(leaveTimer.current);
      leaveTimer.current = setTimeout(() => {
        setLeaving(null);
      }, LEAVE_MS);
      if (known) {
        dispatch({ type: "known" });
        save({ word: card.word, state: "known" }, () => {
          dispatch({ type: "restore", card });
        });
      } else {
        dispatch({ type: "unknown", position: reinsertAt(deck.cards.length - 1) });
        if (!card.starred) save({ word: card.word, starred: true });
      }
      nextTurn();
    },
    [card, deck.cards.length, flipped, turn, save, nextTurn],
  );

  const undo = () => {
    if (!deck.last) return;
    const { word, state, starred } = deck.last.card;
    dispatch({ type: "undo" });
    save({ word, state, starred });
    setLeaving(null);
    nextTurn();
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Leave browser shortcuts (Alt+← goes back) and held-down keys alone.
      if (e.repeat || e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        answer(e.key === "ArrowRight");
      } else if (e.key === " " || e.key === "Enter") {
        // A focused button or link handles these itself.
        if (e.target instanceof Element && e.target.closest("button, a")) return;
        e.preventDefault();
        setFlipped((f) => !f);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [answer]);

  if (words.length === 0)
    return (
      <Finished
        title="No new words"
        text="Upload a clip and its words will show up here as flashcards."
      />
    );

  return (
    <div className="mx-auto flex max-w-md flex-col items-center">
      <div className="w-full">
        <div className="flex items-baseline justify-between">
          <h1 className="text-xl font-semibold">New words</h1>
          <p className="text-sm text-slate-500" data-testid="deck-progress">
            {deck.cards.length} left · {deck.known} known
          </p>
        </div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200">
          <div
            className="h-full rounded-full bg-emerald-500 transition-[width] duration-300"
            style={{ width: `${(deck.known / (deck.known + deck.cards.length)) * 100}%` }}
          />
        </div>
      </div>

      {card ? (
        <>
          <div className="@container relative mt-10 aspect-[5/7] w-[min(19rem,72vw,calc((100vh-20rem)*5/7))] min-w-52">
            {deck.cards.length > 1 && (
              <div
                aria-hidden
                data-testid="card-behind"
                className="absolute inset-0 origin-bottom translate-x-3 rotate-[7deg] rounded-[1.75rem] border border-sky-200 bg-gradient-to-br from-sky-100 to-sky-200 shadow-lg shadow-slate-900/10"
              />
            )}
            <div key={turn} className="absolute inset-0 animate-card-in motion-reduce:animate-none">
              <button
                type="button"
                data-testid="flashcard"
                data-flipped={flipped}
                aria-label={
                  flipped
                    ? `${card.word}, ${card.pinyin}, ${card.definition}. Show front`
                    : `${card.word}. Show translation`
                }
                onClick={() => {
                  setFlipped(!flipped);
                }}
                className="absolute inset-0 w-full cursor-pointer rounded-[1.75rem] perspective-distant focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-sky-500"
              >
                <CardFaces card={card} flipped={flipped} />
              </button>
              <button
                type="button"
                aria-label={card.starred ? "Remove star" : "Add star"}
                aria-pressed={card.starred}
                onClick={() => {
                  dispatch({ type: "star", starred: !card.starred });
                  save({ word: card.word, starred: !card.starred });
                }}
                className={`absolute top-3 right-3 flex size-11 items-center justify-center rounded-full text-2xl leading-none hover:bg-slate-100 ${
                  card.starred ? "text-amber-400" : "text-slate-300 hover:text-slate-400"
                }`}
              >
                {card.starred ? "★" : "☆"}
              </button>
            </div>
            {leaving && (
              <div
                key={`leaving-${leaving.turn}`}
                aria-hidden
                className={`pointer-events-none absolute inset-0 z-10 perspective-distant motion-reduce:hidden ${
                  leaving.known ? "animate-card-known" : "animate-card-unknown"
                }`}
              >
                <CardFaces card={leaving.card} flipped={leaving.flipped} />
              </div>
            )}
          </div>

          <div className="mt-8 grid w-full max-w-xs grid-cols-2 gap-3">
            <button
              type="button"
              onClick={() => {
                answer(false);
              }}
              className="rounded-xl border border-amber-200 bg-amber-50 py-3 font-medium text-amber-900 hover:bg-amber-100"
            >
              <span aria-hidden>← </span>Don't know
            </button>
            <button
              type="button"
              onClick={() => {
                answer(true);
              }}
              className="rounded-xl border border-emerald-200 bg-emerald-50 py-3 font-medium text-emerald-900 hover:bg-emerald-100"
            >
              Know it<span aria-hidden> →</span>
            </button>
          </div>
          <p className="mt-3 text-center text-xs text-slate-500">
            Click the card or press Space to flip it
          </p>
        </>
      ) : (
        <Finished
          title="You know every word in your clips"
          text={`You marked ${deck.known} ${deck.known === 1 ? "word" : "words"} as known this time.`}
        />
      )}
      {deck.last && (
        <button
          type="button"
          onClick={undo}
          className="mt-2 rounded-md px-3 py-1 text-sm text-slate-600 hover:bg-slate-100"
        >
          Undo last answer
        </button>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-600">
          {error}
        </p>
      )}
    </div>
  );
}

function Finished({ title, text }: { title: string; text: string }) {
  return (
    <div className="mx-auto mt-8 w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 text-center">
      <h2 className="text-xl font-semibold">{title}</h2>
      <p className="mt-2 text-slate-500">{text}</p>
      <Link to="/clips" className="mt-4 inline-block text-sky-700 hover:underline">
        Back to your clips
      </Link>
    </div>
  );
}
