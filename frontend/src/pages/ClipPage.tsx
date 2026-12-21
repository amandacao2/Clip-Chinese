import { Link, useParams } from "react-router-dom";
import { useClip, useRetryClip } from "@/api/hooks";
import { ClipStatusBadge } from "@/components/ClipStatusBadge";

export function ClipPage() {
  const { id = "" } = useParams();
  const clip = useClip(id);
  const retry = useRetryClip();

  if (clip.isLoading) return <p className="text-slate-500">Loading…</p>;
  if (!clip.data) return <p className="text-red-600">Clip not found.</p>;
  const c = clip.data;

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <Link to="/" className="text-sm text-slate-500 hover:underline">
            ← Library
          </Link>
          <h1 className="text-2xl font-semibold">{c.title}</h1>
        </div>
        <ClipStatusBadge clip={c} />
      </div>
      {c.status === "failed" && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm">
          <p className="font-medium text-red-800">Processing failed</p>
          <p className="text-red-700">{c.error}</p>
          <button
            type="button"
            onClick={() => {
              retry.mutate(c.id);
            }}
            className="mt-2 rounded bg-red-700 px-3 py-1 text-white"
          >
            Retry
          </button>
        </div>
      )}
      {c.status !== "done" && c.status !== "failed" && (
        <p className="text-slate-500" data-testid="processing">
          Building your study pack… this page updates automatically.
        </p>
      )}
    </div>
  );
}
