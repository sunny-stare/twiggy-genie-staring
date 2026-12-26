import { useEffect, useRef, useState } from "react";
import {
  cancelSpeech,
  formatVoiceError,
  getSpeechRecognitionCtor,
  isSpeechSynthesisSupported,
  type SpeechRecognitionLike,
  type VoiceLang,
} from "../lib/voice";
import { IconMic, IconMicOff, IconVolume, IconVolumeX } from "./Icons";

const SILENCE_TIMEOUT_MS = 1800;

interface VoiceControlProps {
  lang: VoiceLang;
  onLangChange: (lang: VoiceLang) => void;
  ttsEnabled: boolean;
  onToggleTts: () => void;
  /** Inserts recognized speech into the editable composer; NEVER auto-sends. */
  onTranscript: (text: string) => void;
  onListeningChange?: (listening: boolean) => void;
  onVoiceError?: (message: string | null) => void;
  disabled?: boolean;
}

/**
 * E2-D Voice IN (SpeechRecognition) + OUT (opt-in speechSynthesis) control.
 * - Starts ONLY on explicit button click (no ambient recording).
 * - Populates editable input text only (never auto-sends spoken "yes"/approvals).
 * - Stops recording and cancels speech output immediately on unmount / logout.
 * - Uses browser speech service when available; never stores raw audio.
 */
export function VoiceControl({
  lang,
  onLangChange,
  ttsEnabled,
  onToggleTts,
  onTranscript,
  onListeningChange,
  onVoiceError,
  disabled = false,
}: VoiceControlProps) {
  const [listening, setListening] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const silenceTimerRef = useRef<number | null>(null);
  const onTranscriptRef = useRef(onTranscript);
  const onListeningChangeRef = useRef(onListeningChange);
  const onVoiceErrorRef = useRef(onVoiceError);

  const sttSupported = getSpeechRecognitionCtor() !== null;
  const ttsSupported = isSpeechSynthesisSupported();

  function clearSilenceTimer() {
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  }

  useEffect(() => {
    onTranscriptRef.current = onTranscript;
    onListeningChangeRef.current = onListeningChange;
    onVoiceErrorRef.current = onVoiceError;
  }, [onTranscript, onListeningChange, onVoiceError]);

  useEffect(() => {
    return () => {
      clearSilenceTimer();
      if (recognitionRef.current) {
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
        recognitionRef.current = null;
      }
      cancelSpeech();
    };
  }, []);

  useEffect(() => {
    if (disabled && recognitionRef.current) {
      clearSilenceTimer();
      try {
        recognitionRef.current.stop();
      } catch {
        // ignore
      }
      recognitionRef.current = null;
      setListening(false);
      onListeningChangeRef.current?.(false);
    }
  }, [disabled]);

  function stopListening() {
    clearSilenceTimer();
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // ignore
      }
      recognitionRef.current = null;
    }
    setListening(false);
    onListeningChangeRef.current?.(false);
  }

  function handleMicClick() {
    if (listening) {
      stopListening();
      return;
    }
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) {
      onVoiceErrorRef.current?.("Voice input unavailable in this browser — type instead.");
      return;
    }
    onVoiceErrorRef.current?.(null);
    const recognition = new Ctor();
    recognition.lang = lang;
    recognition.interimResults = true;
    recognition.continuous = true;

    recognition.onresult = (ev) => {
      const parts: string[] = [];
      for (let i = 0; i < ev.results.length; i += 1) {
        const res = ev.results[i];
        const phrase = res?.[0]?.transcript;
        if (phrase) parts.push(phrase);
      }
      const combined = parts.join(" ").trim();
      if (combined) {
        onTranscriptRef.current(combined);
      }
      clearSilenceTimer();
      silenceTimerRef.current = window.setTimeout(() => {
        stopListening();
      }, SILENCE_TIMEOUT_MS);
    };

    recognition.onerror = (ev) => {
      clearSilenceTimer();
      if (ev.error !== "aborted") {
        onVoiceErrorRef.current?.(formatVoiceError(ev.error));
      }
      recognitionRef.current = null;
      setListening(false);
      onListeningChangeRef.current?.(false);
    };

    recognition.onend = () => {
      clearSilenceTimer();
      recognitionRef.current = null;
      setListening(false);
      onListeningChangeRef.current?.(false);
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
      setListening(true);
      onListeningChangeRef.current?.(true);
    } catch {
      recognitionRef.current = null;
      setListening(false);
      onListeningChangeRef.current?.(false);
      onVoiceErrorRef.current?.("Could not start microphone — please type your message.");
    }
  }

  function handleToggleTts() {
    if (ttsEnabled) {
      cancelSpeech();
    }
    onToggleTts();
  }

  return (
    <div className="voice-controls" role="group" aria-label="Voice controls">
      <button
        type="button"
        className={`icon-btn voice-btn${listening ? " active" : ""}`}
        onClick={handleMicClick}
        disabled={disabled || !sttSupported}
        aria-pressed={listening}
        aria-label={
          !sttSupported
            ? "Voice input unavailable in this browser"
            : listening
              ? "Stop voice input"
              : "Start voice input"
        }
        title={
          !sttSupported
            ? "Voice input unavailable in this browser — type instead"
            : "Speak message (uses browser speech service; transcript stays editable before send)"
        }
      >
        {listening ? <IconMicOff size={15} /> : <IconMic size={15} />}
      </button>

      {sttSupported && (
        <button
          type="button"
          className="voice-lang-btn mono"
          disabled={disabled || listening}
          onClick={() => onLangChange(lang === "en-IN" ? "hi-IN" : "en-IN")}
          aria-label={`Voice language: ${lang === "en-IN" ? "English" : "Hindi"}. Click to switch.`}
          title={`Switch speech language (${lang === "en-IN" ? "EN-IN → HI-IN" : "HI-IN → EN-IN"})`}
        >
          {lang === "en-IN" ? "EN" : "HI"}
        </button>
      )}

      {ttsSupported && (
        <button
          type="button"
          className={`icon-btn voice-btn${ttsEnabled ? " active" : ""}`}
          onClick={handleToggleTts}
          aria-pressed={ttsEnabled}
          aria-label={ttsEnabled ? "Mute reply speech" : "Read replies aloud"}
          title={
            ttsEnabled
              ? "Read replies aloud: ON (click to mute)"
              : "Read replies aloud: OFF (opt-in browser speech output)"
          }
        >
          {ttsEnabled ? <IconVolume size={15} /> : <IconVolumeX size={15} />}
        </button>
      )}
    </div>
  );
}
