import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type DragEvent } from "react";
import { uploadWithProgress } from "@/api/client";
import { keys } from "@/api/hooks";
import type { ClipAccepted } from "@/api/types";
import { ACCEPTED_TYPES, errorMessage } from "@/lib/format";
import { validateFile } from "@/lib/upload";

export function UploadDropzone({ onUploaded }: { onUploaded?: (r: ClipAccepted) => void }) {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  async function upload(file: File) {
    const problem = validateFile(file);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setProgress(0);
    const form = new FormData();
    form.append("file", file);
    form.append("title", file.name.replace(/\.[^.]+$/, ""));
    try {
      const res = await uploadWithProgress<ClipAccepted>("/clips", form, setProgress);
      await qc.invalidateQueries({ queryKey: keys.clips });
      onUploaded?.(res);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setProgress(null);
      if (input.current) input.current.value = "";
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files[0];
    if (file) void upload(file);
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => {
        setDragging(false);
      }}
      onDrop={onDrop}
      className={`rounded-xl border-2 border-dashed p-6 text-center transition ${
        dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 bg-white"
      }`}
    >
      <p className="font-medium">Drop a Mandarin clip here</p>
      <p className="mt-1 text-sm text-slate-500">
        Screen recordings, Douyin/Bilibili/Shorts exports or any audio/video file you own · mp4,
        mov, webm, mp3, m4a, wav · up to 200 MB / 5 min
      </p>
      <label className="mt-4 inline-block cursor-pointer rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white">
        Choose file
        <input
          ref={input}
          type="file"
          accept={ACCEPTED_TYPES}
          className="sr-only"
          data-testid="upload-input"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) void upload(f);
          }}
        />
      </label>
      {progress !== null && (
        <div className="mx-auto mt-4 h-2 max-w-sm overflow-hidden rounded bg-slate-200">
          <div
            className="h-full bg-blue-600 transition-all"
            style={{ width: `${Math.round(progress * 100)}%` }}
            role="progressbar"
            aria-valuenow={Math.round(progress * 100)}
          />
        </div>
      )}
      {error && (
        <p role="alert" className="mt-3 text-sm text-red-600">
          {error}
        </p>
      )}
    </div>
  );
}
