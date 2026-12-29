import { Link } from "react-router-dom";
import { useClips, useDeleteClip, useRetryClip } from "@/api/hooks";
import { ClipStatusBadge } from "@/components/ClipStatusBadge";
import { clipEmoji } from "@/lib/emoji";
import { formatBytes, formatMs } from "@/lib/format";

export function LibraryPage() {
  const clips = useClips();
  const retry = useRetryClip();
  const del = useDeleteClip();

  return (
    <section>
      <h1 className="mb-4 text-2xl font-semibold">Your clips</h1>
      {clips.isLoading && <p className="text-slate-500">Loading…</p>}
      {clips.data?.items.length === 0 && (
        <p className="text-slate-500">
          No clips yet.{" "}
          <Link to="/" className="font-medium text-blue-700 hover:underline">
            Upload one
          </Link>{" "}
          to build your first study pack.
        </p>
      )}
      {clips.data && clips.data.items.length > 0 && (
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white">
          {clips.data.items.map((c) => (
            <li key={c.id} className="flex items-center gap-4 p-4" data-testid="clip-row">
              <span
                className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-2xl"
                aria-hidden="true"
              >
                {clipEmoji(c)}
              </span>
              <div className="min-w-0 flex-1">
                <Link to={`/clips/${c.id}`} className="font-medium hover:underline">
                  {c.title}
                </Link>
                <p className="text-xs text-slate-500">
                  {c.has_video ? "Video" : "Audio"} · {formatMs(c.duration_ms ?? 0)} ·{" "}
                  {formatBytes(c.size_bytes)} · {new Date(c.created_at).toLocaleString()}
                </p>
                {c.error && <p className="mt-1 text-xs text-red-600">{c.error}</p>}
              </div>
              <ClipStatusBadge clip={c} />
              <div className="flex gap-2 text-sm">
                {c.status === "failed" && (
                  <button
                    type="button"
                    onClick={() => {
                      retry.mutate(c.id);
                    }}
                    className="rounded border border-slate-300 px-2 py-1 hover:bg-slate-50"
                  >
                    Retry
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    if (window.confirm(`Delete “${c.title}”? Cards you made from it are kept.`))
                      del.mutate(c.id);
                  }}
                  className="rounded px-2 py-1 text-slate-500 hover:bg-slate-100"
                  aria-label={`Delete ${c.title}`}
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
