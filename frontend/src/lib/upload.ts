import { MAX_UPLOAD_BYTES, formatBytes } from "./format";

const ALLOWED_EXT = ["mp4", "mov", "webm", "mp3", "m4a", "wav"];

export function isAudioFile(file: File): boolean {
  return /\.(mp3|m4a|wav)$/i.test(file.name);
}

/** Client-side pre-check; the server re-validates by content (magic bytes + ffprobe). */
export function validateFile(file: File): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!ALLOWED_EXT.includes(ext)) return "Choose an mp4, mov, webm, mp3, m4a or wav file.";
  if (file.size > MAX_UPLOAD_BYTES) return `Files must be under ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  if (file.size === 0) return "That file is empty.";
  return null;
}
