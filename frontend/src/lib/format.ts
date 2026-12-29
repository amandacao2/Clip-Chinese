export function formatMs(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".0", "")} MB`;
}

export const STAGE_LABEL: Record<string, string> = {
  queued: "Queued",
  extracting_audio: "Extracting audio",
  transcribing: "Transcribing",
  ocr: "Reading subtitles",
  merging: "Merging",
  analyzing: "Analysing",
  done: "Done",
  failed: "Failed",
};

export const ACCEPTED_TYPES = ".mp4,.mov,.webm,.mp3,.m4a,.wav,video/*,audio/*";
/** The most one clip may have; a bigger upload is split into two clips. */
export const MAX_CLIP_BYTES = 200 * 1024 * 1024;
export const MAX_UPLOAD_BYTES = 2 * MAX_CLIP_BYTES;

export function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong";
}
