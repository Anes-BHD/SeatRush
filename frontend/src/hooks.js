import { useEffect, useRef, useState } from "react";

/**
 * Run load() now and then every `interval` ms, one request at a time.
 * Stops when `done(data)` is true or the server says the thing does not exist.
 */
export function usePolling(load, interval, done = () => false) {
  const [state, setState] = useState({ data: null, error: null });
  const latest = useRef({ load, done });
  latest.current = { load, done };

  useEffect(() => {
    let cancelled = false;
    let timer;
    async function tick() {
      try {
        const data = await latest.current.load();
        if (cancelled) return;
        setState({ data, error: null });
        if (latest.current.done(data)) return;
      } catch (error) {
        if (cancelled) return;
        setState((previous) => ({ ...previous, error }));
        if (error.status === 404) return;
      }
      timer = setTimeout(tick, interval);
    }
    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [interval]);

  return state;
}

export function useNow(interval = 250) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), interval);
    return () => clearInterval(timer);
  }, [interval]);
  return now;
}

/**
 * Latest totals from the SSE stream. Reconnects by itself: EventSource gives up
 * after an error response, and a sleeping phone can hold a dead connection open.
 */
export function useStats(eventId) {
  const [stats, setStats] = useState(null);
  const [live, setLive] = useState(false);

  useEffect(() => {
    let source;
    let retry;
    let silence;

    function reconnect() {
      source.close();
      clearTimeout(silence);
      clearTimeout(retry);
      setLive(false);
      retry = setTimeout(connect, 2000);
    }
    function watch() {
      clearTimeout(silence);
      silence = setTimeout(reconnect, 6000);
    }
    function connect() {
      source = new EventSource(`/api/stats/${encodeURIComponent(eventId)}/stream`);
      source.onmessage = (message) => {
        setStats(JSON.parse(message.data));
        setLive(true);
        watch();
      };
      source.onerror = reconnect;
      watch();
    }

    connect();
    return () => {
      source.close();
      clearTimeout(retry);
      clearTimeout(silence);
    };
  }, [eventId]);

  return { stats, live };
}
