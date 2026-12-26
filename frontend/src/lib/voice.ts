/**
 * Browser-native Voice IN (SpeechRecognition) + OUT (speechSynthesis) helpers.
 * Zero external API keys or raw audio storage. Recognition uses the browser vendor's
 * speech service when supported; transcripts stay editable and are NEVER auto-sent.
 */

export type VoiceLang = "en-IN" | "hi-IN";

export interface SpeechRecognitionResultLike {
  isFinal: boolean;
  [index: number]: { transcript: string };
}

export interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
}

export interface SpeechRecognitionErrorEventLike {
  error: string;
}

export interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onerror: ((ev: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

export type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

export function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as Record<string, unknown>;
  const ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition;
  return typeof ctor === "function" ? (ctor as SpeechRecognitionCtor) : null;
}

export function isSpeechSynthesisSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof window.SpeechSynthesisUtterance === "function"
  );
}

export function stripMarkdownForSpeech(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^\s*[-*•]\s+/gm, "")
    .replace(/\|/g, " ")
    .replace(/[-]{3,}/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function truncateSpeechAtWord(text: string, maxChars = 500): string {
  if (text.length <= maxChars) return text;
  const slice = text.slice(0, maxChars);
  const lastSpace = slice.lastIndexOf(" ");
  const clean = lastSpace > maxChars * 0.5 ? slice.slice(0, lastSpace) : slice;
  return clean.trimEnd();
}

export function speakReply(text: string, lang: VoiceLang = "en-IN"): boolean {
  if (!isSpeechSynthesisSupported()) return false;
  const clean = truncateSpeechAtWord(stripMarkdownForSpeech(text), 500);
  if (!clean) return false;
  try {
    window.speechSynthesis.cancel();
    const utter = new window.SpeechSynthesisUtterance(clean);
    utter.lang = lang;
    utter.rate = 1.0;
    window.speechSynthesis.speak(utter);
    return true;
  } catch {
    return false;
  }
}

export function cancelSpeech(): void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
  } catch {
    // ignore cleanup failure
  }
}

export function formatVoiceError(code: string): string {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return "Microphone permission denied — you can still type your message.";
    case "audio-capture":
      return "No microphone detected — you can still type your message.";
    case "no-speech":
      return "No speech detected. Try again or type your message.";
    case "network":
      return "Speech service unavailable right now — please type your message.";
    default:
      return "Voice input stopped — please edit or type your message.";
  }
}
