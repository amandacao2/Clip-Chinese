import { Link, useNavigate } from "react-router-dom";
import { useClips, useDeleteClip, useRetryClip } from "@/api/hooks";
import { ClipStatusBadge } from "@/components/ClipStatusBadge";
import { UploadDropzone } from "@/components/UploadDropzone";
import { formatBytes, formatMs } from "@/lib/format";

export function LibraryPage() {
  const clips = useClips();
  const retry = useRetryClip();
  const del = useDeleteClip();
  const navigate = useNavigate();

  return (
    <div className="space-y-6">
      <UploadDropzone
        onUploaded={(r) => {
          void navigate(`/clips/${r.clip.id}`);
        }}
      />
      <section>
        <h2 className="mb-3 text-lg font-semibold">Your clips</h2>
        {clips.isLoading && <p className="text-slate-500">Loading…</p>}
        {clips.data?.items.length === 0 && (
          <p className="text-slate-500">No clips yet. Upload one to build your first study pack.</p>
        )}
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white">
          {clips.data?.items.map((c) => (
            <li key={c.id} className="flex items-center gap-4 p-4" data-testid="clip-row">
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
      </section>
    </div>
  );
}
