import { useEffect, useRef, useState } from "react";
import { EMOJI_CHOICES, lastEmoji } from "@/lib/emoji";

/** A button showing the chosen emoji that opens a small grid of others. */
export function EmojiPicker({
  value,
  onChange,
  disabled = false,
}: {
  value: string;
  onChange: (emoji: string) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    function onPointer(e: PointerEvent) {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    }
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  function choose(emoji: string) {
    onChange(emoji);
    setOpen(false);
    button.current?.focus();
  }

  return (
    <div ref={root} className="relative">
      <button
        ref={button}
        type="button"
        disabled={disabled}
        aria-label={`Icon ${value}, change`}
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
        className="flex size-14 items-center justify-center rounded-2xl border border-slate-200 bg-slate-50 text-3xl transition hover:border-blue-300 hover:bg-blue-50 disabled:opacity-60"
      >
        {value}
      </button>
      {open && (
        <div
          role="dialog"
          aria-label="Choose an icon"
          className="absolute top-full left-0 z-10 mt-2 w-72 rounded-2xl border border-slate-200 bg-white p-3 shadow-xl"
        >
          <div className="grid grid-cols-8 gap-0.5">
            {EMOJI_CHOICES.map((e) => (
              <button
                key={e}
                type="button"
                aria-label={e}
                onClick={() => {
                  choose(e);
                }}
                className={`flex aspect-square items-center justify-center rounded-lg text-xl hover:bg-slate-100 ${
                  e === value ? "bg-blue-100" : ""
                }`}
              >
                {e}
              </button>
            ))}
          </div>
          <input
            aria-label="Another emoji"
            placeholder="Or type any other emoji"
            value=""
            onChange={(e) => {
              const emoji = lastEmoji(e.target.value);
              if (emoji) choose(emoji);
            }}
            className="mt-2 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-sm outline-none focus:border-blue-400"
          />
        </div>
      )}
    </div>
  );
}
