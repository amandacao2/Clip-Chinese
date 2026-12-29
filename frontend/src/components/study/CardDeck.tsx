import { useState } from "react";
import { useCards, useDeleteCard } from "@/api/hooks";
import { downloadFile } from "@/lib/download";
import { errorMessage } from "@/lib/format";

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
    <div>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-lg font-semibold">
          Cards ({items.length}
          {cards.hasNextPage ? "+" : ""})
        </h2>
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
    </div>
  );
}

/** Every saved card, closed until asked for so it doesn't give away the review's answers. */
export function CardDeck() {
  const [open, setOpen] = useState(false);
  return (
    <section aria-label="All cards" data-card-deck className="mx-auto mt-8 max-w-2xl space-y-3">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
        className="text-sm font-medium text-slate-600 hover:text-slate-900"
      >
        {open ? "▾" : "▸"} All cards and export
      </button>
      {open && <CardList />}
    </section>
  );
}
