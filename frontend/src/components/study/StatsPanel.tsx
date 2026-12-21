import type { ClipAnalysis } from "@/api/types";

export function StatsPanel({ analysis }: { analysis: ClipAnalysis }) {
  const levels = Object.entries(analysis.hsk_distribution).sort(([a], [b]) =>
    a.localeCompare(b, undefined, { numeric: true }),
  );
  const max = Math.max(1, ...levels.map(([, n]) => n));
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
      <ul className="mt-3 space-y-1 text-xs">
        {levels.map(([level, n]) => (
          <li key={level} className="flex items-center gap-2">
            <span className="w-14 text-slate-500">
              {level === "none" ? "No HSK" : level === "7" ? "HSK 7–9" : `HSK ${level}`}
            </span>
            <span className="h-2 rounded bg-sky-400" style={{ width: `${(n / max) * 70}%` }} />
            <span className="text-slate-600">{n}</span>
          </li>
        ))}
      </ul>
      {analysis.top_unknown.length > 0 && (
        <>
          <h3 className="mt-4 text-sm font-medium">Most useful new words</h3>
          <ul className="mt-1 divide-y divide-slate-100 text-sm">
            {analysis.top_unknown.slice(0, 10).map((w) => (
              <li key={w.word} className="flex gap-2 py-1">
                <span lang="zh">{w.word}</span>
                <span className="text-slate-500">{w.pinyin}</span>
                <span className="truncate text-slate-600">{w.definition}</span>
                <span className="ml-auto text-xs text-slate-400">×{w.count}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
