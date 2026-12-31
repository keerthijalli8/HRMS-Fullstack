import React, { useEffect, useRef, useState } from "react";

let _enqueueDialog = null;

function _openDialog(opts) {
  if (typeof _enqueueDialog !== "function") {
    return Promise.resolve(opts.mode === "confirm" ? false : opts.mode === "prompt" ? null : undefined);
  }
  return new Promise((resolve) => {
    _enqueueDialog({ ...opts, resolve });
  });
}

export function appAlert(message, title = "Notice") {
  return _openDialog({ mode: "alert", title, message: String(message ?? "") });
}

export function appConfirm(message, options = {}) {
  const opts = typeof options === "string" ? { title: options } : options;
  return _openDialog({
    mode: "confirm",
    title: opts.title || "Confirm Action",
    message: String(message ?? ""),
    confirmLabel: opts.confirmLabel || "Confirm",
    cancelLabel: opts.cancelLabel || "Cancel",
    destructive: Boolean(opts.destructive),
  });
}

export function appPrompt(message, defaultValue = "", options = {}) {
  const opts = typeof options === "string" ? { title: options } : options;
  return _openDialog({
    mode: "prompt",
    title: opts.title || "Input Required",
    message: String(message ?? ""),
    inputLabel: opts.inputLabel || "",
    inputPlaceholder: opts.inputPlaceholder || "",
    defaultValue: String(defaultValue ?? ""),
    confirmLabel: opts.confirmLabel || "Submit",
    cancelLabel: opts.cancelLabel || "Cancel",
    required: Boolean(opts.required),
  });
}

/**
 * Reusable accessible replacement for native window.alert / window.confirm / window.prompt.
 * Supports Escape-to-cancel, Enter-to-submit, focus restoration, basic focus trapping,
 * required-input validation, and duplicate-submit protection.
 */
export function AppDialog({
  open,
  mode = "alert", // "alert" | "confirm" | "prompt"
  title = "Notice",
  message = "",
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  destructive = false,
  inputLabel = "",
  inputPlaceholder = "",
  defaultValue = "",
  required = false,
  onConfirm,
  onCancel,
}) {
  const [value, setValue] = useState(defaultValue);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const dialogRef = useRef(null);
  const inputRef = useRef(null);
  const confirmBtnRef = useRef(null);
  const cancelBtnRef = useRef(null);
  const prevFocusRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    prevFocusRef.current = document.activeElement;
    setValue(defaultValue || "");
    setError("");
    setSubmitting(false);
    const timer = window.setTimeout(() => {
      if (mode === "prompt" && inputRef.current) {
        inputRef.current.focus();
      } else if (destructive && cancelBtnRef.current) {
        // Never focus destructive action by default so Enter cannot trigger deletion accidentally.
        cancelBtnRef.current.focus();
      } else if (confirmBtnRef.current) {
        confirmBtnRef.current.focus();
      }
    }, 0);
    return () => {
      window.clearTimeout(timer);
      if (prevFocusRef.current && typeof prevFocusRef.current.focus === "function") {
        prevFocusRef.current.focus();
      }
    };
  }, [open, mode, defaultValue, destructive]);

  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCancel?.();
        return;
      }
      if (event.key === "Tab" && dialogRef.current) {
        const focusable = dialogRef.current.querySelectorAll(
          'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        );
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onCancel]);

  if (!open) return null;

  const handleSubmit = (event) => {
    event.preventDefault();
    if (submitting) return;
    if (mode === "prompt" && required && !String(value || "").trim()) {
      setError("This field is required.");
      return;
    }
    setSubmitting(true);
    onConfirm?.(mode === "prompt" ? String(value || "").trim() : true);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onCancel?.();
      }}
    >
      <form
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="app-dialog-title"
        onSubmit={handleSubmit}
        className="w-full max-w-md rounded-2xl border border-line bg-surface p-6 text-ink shadow-2xl"
      >
        <h2 id="app-dialog-title" className="text-lg font-bold text-ink">
          {title}
        </h2>
        {message && <p className="mt-2 whitespace-pre-wrap text-sm text-muted">{message}</p>}

        {mode === "prompt" && (
          <div className="mt-4">
            {inputLabel && (
              <label htmlFor="app-dialog-input" className="mb-1 block text-xs font-semibold text-ink">
                {inputLabel}
              </label>
            )}
            <input
              id="app-dialog-input"
              ref={inputRef}
              type="text"
              value={value}
              placeholder={inputPlaceholder}
              onChange={(e) => {
                setValue(e.target.value);
                if (error) setError("");
              }}
              className="w-full rounded-xl border border-line bg-surface2 px-3 py-2 text-sm text-ink outline-none focus:border-accent"
            />
            {error && (
              <p role="alert" className="mt-1 text-xs font-medium text-bad">
                {error}
              </p>
            )}
          </div>
        )}

        <div className="mt-6 flex justify-end gap-3">
          {mode !== "alert" && (
            <button
              ref={cancelBtnRef}
              type="button"
              disabled={submitting}
              onClick={onCancel}
              className="rounded-xl border border-line bg-surface2 px-4 py-2 text-sm font-semibold text-ink hover:opacity-90 disabled:opacity-60"
            >
              {cancelLabel}
            </button>
          )}
          <button
            ref={confirmBtnRef}
            type="submit"
            disabled={submitting}
            className={`rounded-xl px-4 py-2 text-sm font-semibold hover:opacity-90 disabled:opacity-60 ${
              destructive ? "bg-bad text-white" : "bg-accent text-on-accent"
            }`}
          >
            {mode === "alert" ? "OK" : confirmLabel}
          </button>
        </div>
      </form>
    </div>
  );
}

export function DialogProvider({ children }) {
  const [queue, setQueue] = useState([]);
  const active = queue[0] || null;

  useEffect(() => {
    _enqueueDialog = (item) => {
      setQueue((prev) => [...prev, item]);
    };
    return () => {
      _enqueueDialog = null;
    };
  }, []);

  const closeActive = (result) => {
    setQueue((prev) => {
      const [current, ...rest] = prev;
      if (current?.resolve) current.resolve(result);
      return rest;
    });
  };

  return (
    <>
      {children}
      <AppDialog
        open={Boolean(active)}
        mode={active?.mode || "alert"}
        title={active?.title || "Notice"}
        message={active?.message || ""}
        confirmLabel={active?.confirmLabel || "Confirm"}
        cancelLabel={active?.cancelLabel || "Cancel"}
        destructive={Boolean(active?.destructive)}
        inputLabel={active?.inputLabel || ""}
        inputPlaceholder={active?.inputPlaceholder || ""}
        defaultValue={active?.defaultValue || ""}
        required={Boolean(active?.required)}
        onConfirm={(val) =>
          closeActive(active?.mode === "prompt" ? val : active?.mode === "confirm" ? true : undefined)
        }
        onCancel={() =>
          closeActive(active?.mode === "prompt" ? null : active?.mode === "confirm" ? false : undefined)
        }
      />
    </>
  );
}

export default AppDialog;
