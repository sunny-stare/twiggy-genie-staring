import { useRef } from "react";
import { useDialogFocus } from "../hooks/useDialogFocus";
import { IconAlert, IconX } from "./Icons";

interface ConfirmDialogProps {
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void | Promise<void>;
  onCancel: () => void;
}

export function ConfirmDialog({
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  danger = false,
  busy = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);
  const dialogRef = useDialogFocus<HTMLDivElement>({
    disabled: busy,
    onEscape: onCancel,
    initialFocusRef: cancelBtnRef,
  });

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-dialog-title"
      aria-describedby="confirm-dialog-desc"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div ref={dialogRef} className="modal modal-compact">
        <div className="modal-header">
          <div className="row" style={{ gap: "0.5rem" }}>
            <span className={`dialog-icon ${danger ? "dialog-icon-danger" : ""}`}>
              <IconAlert size={18} />
            </span>
            <h2 id="confirm-dialog-title">{title}</h2>
          </div>
          <button
            type="button"
            className="icon-btn icon-btn-ghost"
            onClick={onCancel}
            disabled={busy}
            aria-label="Close dialog"
          >
            <IconX size={17} />
          </button>
        </div>

        <p id="confirm-dialog-desc" className="muted" style={{ margin: 0, lineHeight: 1.55 }}>
          {description}
        </p>

        <div className="row" style={{ justifyContent: "flex-end", marginTop: "0.35rem" }}>
          <button
            ref={cancelBtnRef}
            type="button"
            className="btn"
            onClick={onCancel}
            disabled={busy}
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            className={`btn ${danger ? "btn-danger-solid" : "btn-primary"}`}
            onClick={() => void onConfirm()}
            disabled={busy}
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
