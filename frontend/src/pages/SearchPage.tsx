import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useSearch, type SearchParams } from "@/api/hooks";
import { errorMessage, formatMs } from "@/lib/format";

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const current: SearchParams = {};
  for (const k of ["word", "similar_to", "q"] as const) {
    const v = params.get(k);
    if (v) current[k] = v;
  }
  const [mode, setMode] = useState<"word" | "q">(current.q ? "q" : "word");
  const [text, setText] = useState(current.word ?? current.q ?? "");
  const search = useSearch(current);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Search your clips</h1>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const t = text.trim();
          if (t) setParams({ [mode]: t });
        }}
      >
        <select
          aria-label="Search mode"
          value={mode}
          onChange={(e) => {
            setMode(e.target.value as "word" | "q");
          }}
          className="rounded-md border border-slate-300 px-2"
        >
          <option value="word">Containing word</option>
          <option value="q">Similar meaning</option>
        </select>
        <input
          value={text}
          onChange={(e) => {
            setText(e.target.value);
          }}
          placeholder={mode === "word" ? "e.g. 已经" : "e.g. I'm so full"}
          aria-label="Search"
          className="min-w-0 flex-1 rounded-md border border-slate-300 px-3 py-2"
        />
        <button type="submit" className="rounded-md bg-slate-900 px-4 text-white">
          Search
        </button>
      </form>
      {current.similar_to && (
        <p className="text-sm text-slate-500">Sentences similar to the one you picked:</p>
      )}
      {search.isLoading && <p className="text-slate-500">Searching…</p>}
      {search.error && <p className="text-red-600">{errorMessage(search.error)}</p>}
      {search.data?.items.length === 0 && <p className="text-slate-500">No matches.</p>}
      <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
        {search.data?.items.map((h) => (
          <li key={h.segment_id} className="px-4 py-3" data-testid="search-hit">
            <Link
              to={`/clips/${h.clip_id}?t=${h.start_ms}`}
              className="text-lg hover:underline"
              lang="zh"
            >
              {h.text}
            </Link>
            {h.translation && <p className="text-sm text-slate-600">{h.translation}</p>}
            <p className="text-xs text-slate-400">
              {h.clip_title} · {formatMs(h.start_ms)}
              {h.score !== null ? ` · ${h.score.toFixed(2)}` : ""}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
