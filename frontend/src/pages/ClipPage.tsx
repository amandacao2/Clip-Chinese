import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import type { Script } from "@/api/types";
import { useAnalysis, useClip, useRetryClip, useTranscript } from "@/api/hooks";
import { ClipStatusBadge } from "@/components/ClipStatusBadge";
import { ExplainPanel } from "@/components/study/ExplainPanel";
import { MediaPlayer, type PlayerHandle } from "@/components/study/MediaPlayer";
import { SegmentRow } from "@/components/study/SegmentRow";
import { StatsPanel } from "@/components/study/StatsPanel";
import { activeSegmentIndex } from "@/lib/vocab";

export function ClipPage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const clip = useClip(id);
  const retry = useRetryClip();
  const done = clip.data?.status === "done";
  const [script, setScript] = useState<Script | undefined>(undefined);
  const [showPinyin, setShowPinyin] = useState(true);
  const [follow, setFollow] = useState(true);
  const transcript = useTranscript(id, done, script);
  const analysis = useAnalysis(id, done);
  const player = useRef<PlayerHandle>(null);
  const [now, setNow] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const segments = useMemo(() => transcript.data?.segments ?? [], [transcript.data]);
  const active = activeSegmentIndex(segments, now);
  const selected = segments.find((s) => s.id === selectedId);

  // Deep link (?t=ms) from search results and citations.
  const startAt = params.get("t");
  const seeked = useRef(false);
  useEffect(() => {
    if (startAt && !seeked.current && clip.data?.media_url && segments.length) {
      seeked.current = true;
      player.current?.seek(Number(startAt), false);
      setNow(Number(startAt));
    }
  }, [startAt, clip.data?.media_url, segments.length]);

  const activeId = active >= 0 ? segments[active]?.id : undefined;
  useEffect(() => {
    if (!follow || !activeId) return;
    document
      .querySelector(`[data-segment-id="${activeId}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeId, follow]);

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
      {done && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0 space-y-3">
            {c.media_url && (
              <div className="sticky top-14 z-10 bg-slate-50 pb-2">
                <MediaPlayer ref={player} src={c.media_url} video={c.has_video} onTime={setNow} />
              </div>
            )}
            <div className="flex flex-wrap items-center gap-4 text-sm text-slate-600">
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={showPinyin}
                  onChange={(e) => {
                    setShowPinyin(e.target.checked);
                  }}
                />
                Pinyin
              </label>
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={follow}
                  onChange={(e) => {
                    setFollow(e.target.checked);
                  }}
                />
                Follow playback
              </label>
              <label className="flex items-center gap-1">
                Script
                <select
                  value={script ?? transcript.data?.script ?? "simplified"}
                  onChange={(e) => {
                    setScript(e.target.value as Script);
                  }}
                  className="rounded border border-slate-300 px-1 py-0.5"
                >
                  <option value="simplified">简体</option>
                  <option value="traditional">繁體</option>
                </select>
              </label>
              <span className="ml-auto flex gap-2 text-xs">
                <span className="rounded bg-amber-100 px-1.5">new</span>
                <span className="rounded bg-sky-100 px-1.5">learning</span>
                <span className="px-1.5">known</span>
              </span>
            </div>
            {transcript.isLoading && <p className="text-slate-500">Loading transcript…</p>}
            {segments.length === 0 && !transcript.isLoading && (
              <p className="text-slate-500">No speech or subtitles were found in this clip.</p>
            )}
            <ol className="space-y-1">
              {segments.map((s, i) => (
                <SegmentRow
                  key={s.id}
                  clipId={id}
                  segment={s}
                  active={i === active}
                  selected={s.id === selectedId}
                  showPinyin={showPinyin}
                  onPlay={() => player.current?.seek(s.start_ms)}
                  onSelect={() => {
                    setSelectedId(s.id);
                  }}
                />
              ))}
            </ol>
          </div>
          <aside className="space-y-4 lg:sticky lg:top-14 lg:max-h-[calc(100vh-4rem)] lg:overflow-y-auto">
            {selected && <ExplainPanel segment={selected} />}
            {analysis.data && <StatsPanel analysis={analysis.data} />}
          </aside>
        </div>
      )}
    </div>
  );
}
