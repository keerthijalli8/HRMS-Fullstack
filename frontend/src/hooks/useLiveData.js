import { useCallback, useEffect, useRef, useState } from 'react';
import { hasBackendSession } from '../api/index.js';
import { subscribeLiveSync } from '../services/liveSync.js';

/**
 * Runs `refresh` now and again whenever another page, tab or dashboard changes
 * one of `topics`, so the screen stays current without a page reload.
 */
export function useLiveRefresh(refresh, topics = ['all']) {
  const latest = useRef(refresh);
  latest.current = refresh;
  const key = topics.join(',');

  useEffect(() => {
    latest.current?.();
    return subscribeLiveSync(key.split(','), () => latest.current?.({ silent: true }));
  }, [key]);
}

/** Loads a value from the API and keeps it current. Old data stays visible while refreshing. */
export function useLiveData(load, topics, initial = []) {
  const [state, setState] = useState({ data: initial, loading: true, error: '' });
  const mounted = useRef(true);
  const requestId = useRef(0);
  const latestLoad = useRef(load);
  latestLoad.current = load;

  const reload = useCallback(async () => {
    const id = ++requestId.current;
    if (!hasBackendSession()) {
      setState((prev) => ({ ...prev, loading: false }));
      return;
    }
    try {
      const data = await latestLoad.current();
      if (mounted.current && id === requestId.current) setState({ data, loading: false, error: '' });
    } catch (err) {
      if (mounted.current && id === requestId.current) {
        setState((prev) => ({ ...prev, loading: false, error: err?.message || 'Unable to load this data.' }));
      }
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useLiveRefresh(reload, topics);
  return { ...state, reload };
}
