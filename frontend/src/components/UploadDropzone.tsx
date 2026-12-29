import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type DragEvent, type SyntheticEvent } from "react";
import { api, uploadWithProgress } from "@/api/client";
import { keys } from "@/api/hooks";
import type { ClipAccepted } from "@/api/types";
import { EmojiPicker } from "@/components/EmojiPicker";
import { defaultEmoji } from "@/lib/emoji";
import {
  ACCEPTED_TYPES,
  MAX_CLIP_BYTES,
  MAX_UPLOAD_BYTES,
  errorMessage,
  formatBytes,
} from "@/lib/format";
import { isAudioFile, validateFile } from "@/lib/upload";

/** Pick or drop a file, name it and give it an icon, then upload it. */
export function UploadDropzone({ onUploaded }: { onUploaded?: (r: ClipAccepted) => void }) {
  const qc = useQueryClient();
  const root = useRef<HTMLDivElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [emoji, setEmoji] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const uploading = progress !== null;

  function choose(picked: File) {
    const problem = validateFile(picked);
    setError(problem);
    if (problem) return;
    setFile(picked);
    setTitle(picked.name.replace(/\.[^.]+$/, "").slice(0, 255));
    setEmoji(defaultEmoji(!isAudioFile(picked)));
  }

  async function upload(e: SyntheticEvent) {
    e.preventDefault();
    if (!file || uploading) return;
    setError(null);
    setProgress(0);
    const form = new FormData();
    form.append("file", file);
    form.append("title", title.trim());
    form.append("emoji", emoji);
    try {
      // A big file shouldn't be sent only to be refused because the session expired meanwhile.
      await api.refresh();
      const res = await uploadWithProgress<ClipAccepted>("/clips", form, setProgress);
      await qc.invalidateQueries({ queryKey: keys.clips });
      // Someone who went to another page while it uploaded stays there.
      if (root.current) onUploaded?.(res);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setProgress(null);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    const dropped = e.dataTransfer.files[0];
    if (dropped && !uploading) choose(dropped);
  }

  const percent = Math.round((progress ?? 0) * 100);

  return (
    <div
      ref={root}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={onDrop}
      className={`rounded-3xl border bg-white p-3 shadow-xl shadow-slate-200/60 transition ${
        dragging ? "border-blue-400 ring-4 ring-blue-100" : "border-slate-200"
      }`}
    >
      {file ? (
        <form onSubmit={(e) => void upload(e)} className="space-y-5 p-4 sm:p-5">
          <div className="flex items-end gap-3">
            <EmojiPicker value={emoji} onChange={setEmoji} disabled={uploading} />
            <label className="min-w-0 flex-1 text-sm font-medium text-slate-600">
              Name
              <input
                value={title}
                required
                maxLength={255}
                disabled={uploading}
                autoFocus
                onFocus={(e) => {
                  e.target.select();
                }}
                onChange={(e) => {
                  setTitle(e.target.value);
                }}
                className="mt-1 block w-full rounded-xl border border-slate-300 px-3 py-2 text-base font-normal text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50"
              />
            </label>
          </div>
          <p className="truncate text-sm text-slate-500">
            {file.name} · {formatBytes(file.size)}
          </p>
          {file.size > MAX_CLIP_BYTES && (
            <p className="rounded-xl bg-blue-50 px-4 py-3 text-sm text-blue-900">
              This file is over 200 MB, so it will be split in half and saved as two clips.
            </p>
          )}
          {uploading ? (
            <div className="space-y-2">
              <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full bg-blue-600 transition-all"
                  style={{ width: `${percent}%` }}
                  role="progressbar"
                  aria-label="Upload progress"
                  aria-valuenow={percent}
                />
              </div>
              <p className="text-center text-sm text-slate-500">
                {percent < 100 ? `Uploading… ${percent}%` : "Almost done, saving your clip…"}
              </p>
            </div>
          ) : (
            <div className="flex gap-3">
              <button
                type="button"
                onClick={() => {
                  setFile(null);
                  setError(null);
                }}
                className="rounded-full px-5 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-100"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="flex-1 rounded-full bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-700"
              >
                Upload clip
              </button>
            </div>
          )}
        </form>
      ) : (
        <label
          className={`flex cursor-pointer flex-col items-center rounded-2xl border-2 border-dashed px-6 py-14 text-center transition focus-within:border-blue-500 hover:border-blue-300 hover:bg-blue-50/50 ${
            dragging ? "border-blue-400 bg-blue-50" : "border-slate-200"
          }`}
        >
          <span className="flex size-16 items-center justify-center rounded-full bg-blue-50 text-blue-600">
            <svg
              viewBox="0 0 24 24"
              className="size-8"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 16V4m0 0L7 9m5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
            </svg>
          </span>
          <span className="mt-5 text-lg font-medium">Drop your clip here</span>
          <span className="mt-4 rounded-full bg-blue-600 px-6 py-2.5 text-sm font-medium text-white">
            Choose a file
          </span>
          <span className="mt-6 text-sm text-slate-500">
            Video or audio, up to {formatBytes(MAX_CLIP_BYTES)} and 5 minutes per clip.
            <br />
            Bigger files, up to {formatBytes(MAX_UPLOAD_BYTES)}, are split into two clips.
          </span>
          <input
            type="file"
            accept={ACCEPTED_TYPES}
            className="sr-only"
            data-testid="upload-input"
            onChange={(e) => {
              const picked = e.target.files?.[0];
              e.target.value = "";
              if (picked) choose(picked);
            }}
          />
        </label>
      )}
      {error && (
        <p role="alert" className="px-4 pt-3 pb-2 text-center text-sm text-red-600">
          {error}
        </p>
      )}
    </div>
  );
}
