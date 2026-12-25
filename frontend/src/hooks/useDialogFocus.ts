import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(", ");

interface UseDialogFocusOptions {
  active?: boolean;
  disabled?: boolean;
  onEscape?: () => void;
  initialFocusRef?: RefObject<HTMLElement | null>;
}

/**
 * Manages accessible dialog/drawer focus:
 * - Saves previously focused element on open and restores focus on close.
 * - Moves focus to initialFocusRef or first focusable descendant.
 * - Traps Tab / Shift+Tab inside the dialog container.
 * - Handles Escape key unless disabled.
 */
export function useDialogFocus<T extends HTMLElement = HTMLDivElement>({
  active = true,
  disabled = false,
  onEscape,
  initialFocusRef,
}: UseDialogFocusOptions = {}) {
  const containerRef = useRef<T | null>(null);
  const onEscapeRef = useRef(onEscape);
  const disabledRef = useRef(disabled);

  useEffect(() => {
    onEscapeRef.current = onEscape;
    disabledRef.current = disabled;
  }, [onEscape, disabled]);

  useEffect(() => {
    if (!active) return;
    const container = containerRef.current;
    if (!container) return;

    const previouslyFocused =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;

    const target =
      initialFocusRef?.current ??
      container.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
    if (target && !container.contains(document.activeElement)) {
      target.focus();
    }

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        if (!disabledRef.current && onEscapeRef.current) {
          e.preventDefault();
          onEscapeRef.current();
        }
        return;
      }
      if (e.key !== "Tab" || !container) return;

      const focusables = Array.from(
        container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
      ).filter((el) => {
        if (el.hasAttribute("hidden") || el.closest("[hidden]")) return false;
        const style = window.getComputedStyle(el);
        return style.display !== "none" && style.visibility !== "hidden";
      });

      if (focusables.length === 0) {
        e.preventDefault();
        return;
      }

      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const current = document.activeElement as HTMLElement | null;

      if (e.shiftKey) {
        if (!current || current === first || !container.contains(current)) {
          e.preventDefault();
          last.focus();
        }
      } else if (!current || current === last || !container.contains(current)) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      if (previouslyFocused && previouslyFocused.isConnected) {
        previouslyFocused.focus();
      }
    };
  }, [active, initialFocusRef]);

  return containerRef;
}
