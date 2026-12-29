import type { ClipAnalysis } from "@/api/types";
import { useSetVocab } from "@/api/hooks";
import { errorMessage } from "@/lib/format";

export function StatsPanel({ analysis }: { analysis: ClipAnalysis }) {
  const setVocab = useSetVocab();
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4" aria-label="Clip stats">
      <h2 className="font-semibold">This clip</h2>
      <dl className="mt-2 grid grid-cols-3 gap-2 text-center">
        <div>
          <dt className="text-xs text-slate-500">Words</dt>
          <dd className="text-lg font-semibold">{analysis.total_words}</dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Unique</dt>
          <dd className="text-lg font-semibold">{analysis.unique_words}</dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Known</dt>
          <dd className="text-lg font-semibold" data-testid="known-pct">
            {Math.round(analysis.known_pct)}%
          </dd>
        </div>
      </dl>
      {analysis.top_unknown.length > 0 && (
        <>
          <h3 className="mt-4 text-sm font-medium">Most common new words</h3>
          <ul className="mt-1 divide-y divide-slate-100 text-sm">
            {analysis.top_unknown.slice(0, 10).map((w) => (
              <li key={w.word} className="flex items-baseline gap-2 py-1">
                <span lang="zh">{w.word}</span>
                <span className="text-slate-500">{w.pinyin}</span>
                <span className="min-w-0 flex-1 truncate text-slate-600">{w.definition}</span>
                <span className="text-xs text-slate-400">×{w.count}</span>
                <button
                  type="button"
                  aria-label={`Mark ${w.word} as known`}
                  disabled={setVocab.isPending}
                  onClick={() => {
                    setVocab.mutate({ word: w.word, state: "known" });
                  }}
                  className="shrink-0 rounded border border-slate-300 px-1.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-60"
                >
                  Known
                </button>
              </li>
            ))}
          </ul>
          {setVocab.error && (
            <p className="mt-2 text-xs text-red-600">{errorMessage(setVocab.error)}</p>
          )}
        </>
      )}
    </section>
  );
}
