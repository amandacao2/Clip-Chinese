import { useState } from "react";
import { Link } from "react-router-dom";
import type { Segment } from "@/api/types";
import { useEditSegment } from "@/api/hooks";
import { errorMessage, formatMs } from "@/lib/format";
import { tokenClass } from "@/lib/vocab";
import { WordPopover } from "./WordPopover";

interface Props {
  clipId: string;
  segment: Segment;
  active: boolean;
  selected: boolean;
  showPinyin: boolean;
  onPlay: () => void;
  onSelect: () => void;
}

export function SegmentRow({
  clipId,
  segment,
  active,
  selected,
  showPinyin,
  onPlay,
  onSelect,
}: Props) {
  const [openToken, setOpenToken] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(segment.display_text);
  const edit = useEditSegment(clipId);

  const save = () => {
    const text = draft.trim();
    if (!text || text === segment.display_text) {
      setEditing(false);
      return;
    }
    edit.mutate(
      { id: segment.id, text },
      {
        onSuccess: () => {
          setEditing(false);
        },
      },
    );
  };

  return (
    <li
      data-testid="segment"
      data-segment-id={segment.id}
      data-active={active || undefined}
      className={`group rounded-lg border p-3 transition-colors ${
        active
          ? "border-sky-300 bg-sky-50"
          : selected
            ? "border-slate-300 bg-white"
            : "border-transparent"
      }`}
    >
      <div className="flex items-start gap-3">
        <button
          type="button"
          onClick={onPlay}
          className="mt-1 shrink-0 font-mono text-xs text-slate-500 hover:text-sky-700"
          aria-label={`Play from ${formatMs(segment.start_ms)}`}
        >
          ▶ {formatMs(segment.start_ms)}
        </button>
        <div className="min-w-0 flex-1">
          {editing ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                save();
              }}
              className="flex gap-2"
            >
              <input
                value={draft}
                onChange={(e) => {
                  setDraft(e.target.value);
                }}
                aria-label="Segment text"
                className="flex-1 rounded border border-slate-300 px-2 py-1 text-lg"
                maxLength={500}
              />
              <button type="submit" className="rounded bg-slate-900 px-3 text-sm text-white">
                Save
              </button>
              <button
                type="button"
                onClick={() => {
                  setEditing(false);
                  setDraft(segment.display_text);
                }}
                className="rounded px-2 text-sm text-slate-500"
              >
                Cancel
              </button>
            </form>
          ) : (
            <p className="flex flex-wrap items-end text-xl leading-relaxed" lang="zh">
              {segment.tokens.length === 0 && <span>{segment.display_text}</span>}
              {segment.tokens.map((t) =>
                t.is_word ? (
                  <span key={t.idx} className="relative inline-flex flex-col items-center">
                    {showPinyin && <span className="text-[11px] text-slate-500">{t.pinyin}</span>}
                    <button
                      type="button"
                      data-testid="token"
                      data-state={t.vocab_state}
                      onClick={() => {
                        setOpenToken(openToken === t.idx ? null : t.idx);
                      }}
                      className={`rounded px-0.5 ${tokenClass(t)}`}
                    >
                      {t.display}
                    </button>
                    {openToken === t.idx && (
                      <WordPopover
                        segment={segment}
                        token={t}
                        onClose={() => {
                          setOpenToken(null);
                        }}
                      />
                    )}
                  </span>
                ) : (
                  <span key={t.idx} className="text-slate-500">
                    {t.display}
                  </span>
                ),
              )}
            </p>
          )}
          {segment.translation && (
            <p className="mt-1 text-sm text-slate-600">{segment.translation}</p>
          )}
          {!segment.analyzed && <p className="mt-1 text-xs text-slate-400">Re-analysing…</p>}
          {edit.error && <p className="mt-1 text-xs text-red-600">{errorMessage(edit.error)}</p>}
          <div className="mt-1 flex gap-3 text-xs text-slate-500 opacity-70 group-hover:opacity-100">
            <button type="button" onClick={onSelect} className="hover:text-slate-900">
              Explain
            </button>
            <button
              type="button"
              onClick={() => {
                setEditing(true);
              }}
              className="hover:text-slate-900"
            >
              Edit
            </button>
            <Link to={`/search?similar_to=${segment.id}`} className="hover:text-slate-900">
              Similar sentences
            </Link>
            <span
              className="ml-auto"
              title={`ASR: ${segment.asr_text ?? "—"}\nOCR: ${segment.ocr_text ?? "—"}`}
            >
              {segment.source} · {Math.round(segment.confidence * 100)}%
            </span>
          </div>
        </div>
      </div>
    </li>
  );
}
