import { useState } from "react";
import type { VocabState } from "@/api/types";
import { useBulkVocab, useCards, useDeleteCard, useSetVocab, useVocab } from "@/api/hooks";
import { downloadFile } from "@/lib/download";
import { errorMessage } from "@/lib/format";
import { VOCAB_LABEL } from "@/lib/vocab";

const STATES: VocabState[] = ["learning", "known", "ignored", "unknown"];

function BulkHsk() {
  const bulk = useBulkVocab();
  const [level, setLevel] = useState(2);
  return (
    <form
      className="flex flex-wrap items-center gap-2 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        bulk.mutate({ state: "known", hsk_max_level: level });
      }}
    >
      <span>Mark every word up to</span>
      <select
        aria-label="HSK level"
        value={level}
        onChange={(e) => {
          setLevel(Number(e.target.value));
        }}
        className="rounded border border-slate-300 px-1 py-0.5"
      >
        {[1, 2, 3, 4, 5, 6, 7].map((n) => (
          <option key={n} value={n}>
            HSK {n === 7 ? "7–9" : n}
          </option>
        ))}
      </select>
      <span>as known</span>
      <button
        type="submit"
        disabled={bulk.isPending}
        className="rounded-md bg-slate-900 px-3 py-1 text-white disabled:opacity-60"
      >
        Apply
      </button>
      {bulk.data && <span className="text-emerald-700">{bulk.data.updated} words updated.</span>}
      {bulk.error && <span className="text-red-600">{errorMessage(bulk.error)}</span>}
    </form>
  );
}

function Exports() {
  const [error, setError] = useState<string | null>(null);
  const run = (path: string, name: string) => {
    setError(null);
    downloadFile(path, name).catch((e: unknown) => {
      setError(errorMessage(e));
    });
  };
  return (
    <div className="flex items-center gap-2 text-sm">
      <button
        type="button"
        onClick={() => {
          run("/export/anki", "clip-chinese.apkg");
        }}
        className="rounded-md border border-slate-300 px-3 py-1 hover:bg-slate-50"
      >
        Export Anki deck
      </button>
      <button
        type="button"
        onClick={() => {
          run("/export/csv", "clip-chinese.csv");
        }}
        className="rounded-md border border-slate-300 px-3 py-1 hover:bg-slate-50"
      >
        Export CSV
      </button>
      {error && <span className="text-red-600">{error}</span>}
    </div>
  );
}

function CardList() {
  const cards = useCards();
  const del = useDeleteCard();
  const items = cards.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Cards ({items.length})</h2>
        <Exports />
      </div>
      {items.length === 0 && !cards.isLoading && (
        <p className="text-sm text-slate-500">No cards yet.</p>
      )}
      <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
        {items.map((c) => (
          <li
            key={c.id}
            className="flex items-center gap-3 px-4 py-2 text-sm"
            data-testid="card-row"
          >
            <span className="text-lg" lang="zh">
              {c.word}
            </span>
            <span className="text-slate-500">{c.pinyin}</span>
            <span className="min-w-0 flex-1 truncate text-slate-600">{c.definition}</span>
            <span className="text-xs text-slate-400">
              due {new Date(c.due).toLocaleDateString()}
            </span>
            <button
              type="button"
              onClick={() => {
                del.mutate(c.id);
              }}
              className="text-xs text-slate-400 hover:text-red-600"
              aria-label={`Delete card ${c.word}`}
            >
              Delete
            </button>
          </li>
        ))}
      </ul>
      {cards.hasNextPage && (
        <button
          type="button"
          onClick={() => void cards.fetchNextPage()}
          className="mt-2 text-sm text-sky-700"
        >
          Load more
        </button>
      )}
    </section>
  );
}

export function VocabPage() {
  const [filter, setFilter] = useState<VocabState>("learning");
  const vocab = useVocab(filter);
  const setVocab = useSetVocab();
  const words = vocab.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <h1 className="text-2xl font-semibold">Vocabulary</h1>
        <BulkHsk />
        <div className="flex gap-1" role="tablist">
          {STATES.map((s) => (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={filter === s}
              onClick={() => {
                setFilter(s);
              }}
              className={`rounded-md px-3 py-1 text-sm ${
                filter === s ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {VOCAB_LABEL[s]}
            </button>
          ))}
        </div>
        {vocab.isLoading && <p className="text-slate-500">Loading…</p>}
        {words.length === 0 && !vocab.isLoading && (
          <p className="text-sm text-slate-500">No words here yet.</p>
        )}
        <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
          {words.map((w) => (
            <li
              key={w.word}
              data-testid="vocab-word"
              className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2"
            >
              <span lang="zh" className="text-lg">
                {w.word}
              </span>
              <span className="flex items-center gap-1">
                {w.hsk_level !== null && (
                  <span className="text-[10px] text-slate-400">HSK{w.hsk_level}</span>
                )}
                <select
                  aria-label={`State of ${w.word}`}
                  value={w.state}
                  onChange={(e) => {
                    setVocab.mutate({ word: w.word, state: e.target.value as VocabState });
                  }}
                  className="rounded border-none bg-transparent text-xs text-slate-500"
                >
                  {STATES.map((s) => (
                    <option key={s} value={s}>
                      {VOCAB_LABEL[s]}
                    </option>
                  ))}
                </select>
              </span>
            </li>
          ))}
        </ul>
        {vocab.hasNextPage && (
          <button
            type="button"
            onClick={() => void vocab.fetchNextPage()}
            className="text-sm text-sky-700"
          >
            Load more
          </button>
        )}
      </section>
      <CardList />
    </div>
  );
}
