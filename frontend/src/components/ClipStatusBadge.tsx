import type { Clip } from "@/api/types";
import { STAGE_LABEL } from "@/lib/format";

export function ClipStatusBadge({ clip }: { clip: Clip }) {
  const tone =
    clip.status === "done"
      ? "bg-emerald-100 text-emerald-800"
      : clip.status === "failed"
        ? "bg-red-100 text-red-800"
        : "bg-amber-100 text-amber-800";
  return (
    <div className="space-y-1">
      <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${tone}`}>
        {STAGE_LABEL[clip.stage] ?? clip.stage}
      </span>
      {(clip.status === "queued" || clip.status === "processing") && (
        <div className="h-1.5 w-32 overflow-hidden rounded bg-slate-200">
          <div
            className="h-full bg-amber-500 transition-all"
            style={{ width: `${Math.round(clip.progress * 100)}%` }}
          />
        </div>
      )}
    </div>
  );
}
