import type { Clip } from "@/api/types";

/** Suggestions in the icon picker; any other emoji can be typed. */
export const EMOJI_CHOICES = [
  "🎬 🎧 🎤 🎵 📺 📱 🎮 📚",
  "🍜 🥟 🍚 🍵 🧋 🍣 🍲 🍰",
  "🐼 🐱 🐶 🐉 🌸 🌙 ☔ 🔥",
  "😂 🥰 😭 😎 🤔 👋 💪 🎉",
  "🏠 🚇 🛫 🏯 🛒 💼 🏀 💕",
].flatMap((row) => row.split(" "));

/** The last emoji in the text, or null: typing a new one replaces the old one. */
export function lastEmoji(text: string): string | null {
  const parts = [...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(text)];
  const emoji = parts
    .map((p) => p.segment)
    .filter((g) =>
      /^(\p{Extended_Pictographic}|\p{Regional_Indicator}{2}|[\d#*]\uFE0F?\u20E3)/u.test(g),
    );
  return emoji.at(-1) ?? null;
}

export function defaultEmoji(hasVideo: boolean): string {
  return hasVideo ? "🎬" : "🎧";
}

export function clipEmoji(clip: Pick<Clip, "emoji" | "has_video">): string {
  return clip.emoji ?? defaultEmoji(clip.has_video);
}
