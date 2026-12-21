import { useEffect, useRef } from "react";
import type { Segment, Token, VocabState } from "@/api/types";
import { useCreateCard, useSetVocab } from "@/api/hooks";
import { errorMessage } from "@/lib/format";
import { VOCAB_LABEL } from "@/lib/vocab";

interface Props {
  segment: Segment;
  token: Token;
  onClose: () => void;
}

export function WordPopover({ segment, token, onClose }: Props) {
  const createCard = useCreateCard();
  const setVocab = useSetVocab();
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const onClick = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [onClose]);

  const mark = (state: VocabState) => {
    setVocab.mutate({ word: token.word, state }, { onSuccess: onClose });
  };
  const error = createCard.error ?? setVocab.error;

  return (
    <div
      ref={box}
      role="dialog"
      aria-label={`Word ${token.display}`}
      className="absolute left-0 top-full z-30 mt-1 w-72 rounded-xl border border-slate-200 bg-white p-4 text-left shadow-lg"
    >
      <div className="flex items-baseline gap-2">
        <span className="text-2xl">{token.display}</span>
        <span className="text-slate-600">{token.pinyin}</span>
        {token.hsk_level !== null && (
          <span className="ml-auto rounded bg-slate-100 px-1.5 text-xs text-slate-600">
            HSK {token.hsk_level}
          </span>
        )}
      </div>
      <p className="mt-2 text-sm text-slate-700">{token.definition || "No dictionary entry."}</p>
      <p className="mt-2 text-xs text-slate-500">Status: {VOCAB_LABEL[token.vocab_state]}</p>
      <div className="mt-3 flex flex-wrap gap-2 text-sm">
        <button
          type="button"
          disabled={createCard.isPending || createCard.isSuccess}
          onClick={() => {
            createCard.mutate({ segment_id: segment.id, token_idx: token.idx });
          }}
          className="rounded-md bg-slate-900 px-3 py-1 text-white disabled:opacity-60"
        >
          {createCard.isSuccess ? "Card added" : "Add card"}
        </button>
        <button
          type="button"
          onClick={() => {
            mark("known");
          }}
          className="rounded-md border border-slate-300 px-3 py-1 hover:bg-slate-50"
        >
          Known
        </button>
        <button
          type="button"
          onClick={() => {
            mark("ignored");
          }}
          className="rounded-md border border-slate-300 px-3 py-1 hover:bg-slate-50"
        >
          Ignore
        </button>
        {token.vocab_state !== "unknown" && (
          <button
            type="button"
            onClick={() => {
              mark("unknown");
            }}
            className="rounded-md px-3 py-1 text-slate-500 hover:bg-slate-100"
          >
            Reset
          </button>
        )}
      </div>
      {error && <p className="mt-2 text-xs text-red-600">{errorMessage(error)}</p>}
    </div>
  );
}
