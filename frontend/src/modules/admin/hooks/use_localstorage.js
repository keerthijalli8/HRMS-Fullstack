import { useCallback, useEffect, useState } from "react";

function read(key, fallback) {
  try {
    const saved = localStorage.getItem(key);
    return saved ? JSON.parse(saved) : fallback;
  } catch {
    return fallback;
  }
}

/**
 * State kept in browser storage and shared with the company's other pages.
 * It is written only when it is changed here, and re-read when another
 * session changes it, so opening a page never overwrites saved settings.
 */
export default function useLocalStorage(key, initialValue) {
  const [value, setValue] = useState(() => read(key, initialValue));

  useEffect(() => {
    const refresh = (event) => {
      const changed = event.type === "storage" ? [event.key] : event.detail?.changedKeys || [];
      if (changed.includes(key)) setValue((current) => read(key, current));
    };
    window.addEventListener("hrms:state-hydrated", refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener("hrms:state-hydrated", refresh);
      window.removeEventListener("storage", refresh);
    };
  }, [key]);

  const update = useCallback((next) => {
    setValue((current) => {
      const result = typeof next === "function" ? next(current) : next;
      localStorage.setItem(key, JSON.stringify(result));
      return result;
    });
  }, [key]);

  return [value, update];
}
