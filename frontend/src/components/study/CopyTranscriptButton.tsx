import { useEffect, useState } from "react";
import type { Segment } from "@/api/types";

/** Copies the clip's plain Chinese text, one line per segment. */
export function CopyTranscriptButton({ segments }: { segments: Segment[] }) {
  const [status, setStatus] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (status === "idle") return;
    const timer = setTimeout(() => {
      setStatus("idle");
    }, 2000);
    return () => {
      clearTimeout(timer);
    };
  }, [status]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(segments.map((s) => s.text).join("\n"));
      setStatus("copied");
    } catch {
      // Denied, or missing because the page isn't on HTTPS or localhost.
      setStatus("failed");
    }
  };

  return (
    <button
      type="button"
      onClick={() => void copy()}
      className="rounded-md border border-slate-300 px-2 py-0.5 hover:bg-slate-50"
    >
      {status === "copied" ? "Copied" : status === "failed" ? "Couldn't copy" : "Copy transcript"}
    </button>
  );
}
