import type { ReactNode } from "react";
import type { NewWord } from "@/api/types";

/** Relative to the card's width, so that every word fits on one line on any screen. */
function wordSize(word: string): string {
  return `${Math.min(word.length === 1 ? 46 : 32, 76 / word.length)}cqw`;
}

function Face({ back = false, children }: { back?: boolean; children: ReactNode }) {
  return (
    <span
      className={`absolute inset-0 flex flex-col items-center justify-center rounded-[1.75rem] border border-slate-200 bg-white px-7 py-14 shadow-xl shadow-slate-900/10 backface-hidden ${
        back ? "rotate-y-180" : ""
      }`}
    >
      {children}
    </span>
  );
}

/** Both sides of a word card. Fills its (relative) parent. */
export function CardFaces({ card, flipped }: { card: NewWord; flipped: boolean }) {
  return (
    <span
      className={`absolute inset-0 block transition-transform duration-500 ease-out transform-3d motion-reduce:transition-none ${
        flipped ? "rotate-y-180" : ""
      }`}
    >
      <Face>
        <span
          lang="zh"
          aria-hidden={flipped}
          style={{ fontSize: wordSize(card.word) }}
          className="leading-none font-medium whitespace-nowrap text-slate-900"
        >
          {card.word}
        </span>
      </Face>
      <Face back>
        <span aria-hidden={!flipped} className="flex max-h-full flex-col items-center text-center">
          <span lang="zh" className="text-5xl leading-tight font-medium text-slate-900">
            {card.word}
          </span>
          <span className="mt-3 text-xl text-sky-700">{card.pinyin}</span>
          <span className="my-6 h-px w-12 shrink-0 bg-slate-200" />
          <span className="overflow-y-auto text-lg leading-snug text-slate-700">
            {card.definition || "No translation found."}
          </span>
        </span>
      </Face>
    </span>
  );
}
