import { forwardRef, useImperativeHandle, useRef } from "react";

export interface PlayerHandle {
  seek: (ms: number, play?: boolean) => void;
}

interface Props {
  src: string;
  video: boolean;
  onTime: (ms: number) => void;
}

export const MediaPlayer = forwardRef<PlayerHandle, Props>(function MediaPlayer(
  { src, video, onTime },
  ref,
) {
  const el = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  useImperativeHandle(ref, () => ({
    seek(ms, play = true) {
      const m = el.current;
      if (!m) return;
      m.currentTime = ms / 1000;
      if (play) void m.play().catch(() => undefined);
    },
  }));
  const common = {
    ref: el,
    src,
    controls: true,
    preload: "metadata" as const,
    onTimeUpdate: () => {
      if (el.current) onTime(Math.round(el.current.currentTime * 1000));
    },
    "data-testid": "player",
  };
  return video ? (
    <video {...common} className="max-h-[50vh] w-full rounded-xl bg-black" playsInline />
  ) : (
    <audio {...common} className="w-full" />
  );
});
