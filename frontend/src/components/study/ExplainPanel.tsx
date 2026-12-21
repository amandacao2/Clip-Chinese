import { useEffect, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Explanation, Segment } from "@/api/types";
import { useExplain } from "@/api/hooks";
import { errorMessage } from "@/lib/format";

/** Turn "[2]" markers into links to the matching citation. */
function withCitations(text: string, ex: Explanation): ReactNode[] {
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const m = /^\[(\d+)\]$/.exec(part);
    if (!m) return part;
    const n = Number(m[1]);
    if (!ex.citations.some((c) => c.n === n)) return part;
    return (
      <a key={i} href={`#cite-${n}`} className="text-sky-700 hover:underline">
        [{n}]
      </a>
    );
  });
}

export function ExplainPanel({ segment }: { segment: Segment }) {
  const explain = useExplain();
  const { mutate } = explain;

  useEffect(() => {
    mutate({ segmentId: segment.id });
  }, [segment.id, mutate]);

  const ex = explain.data?.segment_id === segment.id ? explain.data : undefined;

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4" aria-label="Explanation">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Explain</h2>
        {ex && (
          <button
            type="button"
            onClick={() => {
              mutate({ segmentId: segment.id, refresh: true });
            }}
            className="text-xs text-slate-500 hover:text-slate-900"
          >
            Regenerate
          </button>
        )}
      </div>
      <p className="mt-2 text-lg" lang="zh">
        {segment.display_text}
      </p>
      {explain.isPending && <p className="mt-3 text-sm text-slate-500">Thinking…</p>}
      {explain.error && <p className="mt-3 text-sm text-red-600">{errorMessage(explain.error)}</p>}
      {ex && (
        <div className="mt-3 space-y-3 text-sm">
          {!ex.grounded && (
            <p className="rounded bg-amber-50 p-2 text-amber-900">
              No grammar point in the knowledge base matches this sentence closely.
            </p>
          )}
          <div className="whitespace-pre-wrap text-slate-800">{withCitations(ex.body, ex)}</div>
          {ex.citations.length > 0 && (
            <ol className="space-y-2 border-t border-slate-100 pt-3">
              {ex.citations.map((c) => (
                <li key={c.n} id={`cite-${c.n}`} className="text-xs text-slate-600">
                  <span className="font-medium text-slate-900">
                    [{c.n}] {c.title}
                  </span>{" "}
                  {c.kind === "sentence" && c.clip_id ? (
                    <Link to={`/clips/${c.clip_id}?t=${c.start_ms ?? 0}`} className="text-sky-700">
                      {c.snippet}
                    </Link>
                  ) : (
                    <span>{c.snippet}</span>
                  )}
                </li>
              ))}
            </ol>
          )}
          <p className="text-[11px] text-slate-400">
            {ex.model}
            {ex.cached ? " · cached" : ""}
          </p>
        </div>
      )}
    </section>
  );
}
