import { useCallback, useEffect, useRef, useState } from 'react';

export function useObserveSocket(url, enabled = true) {
  const [status, setStatus] = useState('disconnected');
  const [lastObserveEvent, setLastObserveEvent] = useState(null);
  const wsRef = useRef(null);
  const reconnectRef = useRef(true);
  const connectRef = useRef(() => {});

  const connect = useCallback(() => {
    if (!enabled) {
      return;
    }

    setStatus('connecting');
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => {
      setStatus('connected');
    };

    ws.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        setLastObserveEvent({ ...payload, _receivedAt: Date.now() });
      } catch (err) {
        console.error('Observe socket parse err:', err);
      }
    };

    ws.onclose = () => {
      setStatus('disconnected');
      wsRef.current = null;
      if (reconnectRef.current && enabled) {
        window.setTimeout(() => {
          connectRef.current();
        }, 3000);
      }
    };

    ws.onerror = (err) => {
      console.error('Observe socket error:', err);
    };
  }, [enabled, url]);

  useEffect(() => {
    connectRef.current = connect;
  }, [connect]);

  useEffect(() => {
    reconnectRef.current = true;
    let timerId = null;
    if (enabled) {
      timerId = window.setTimeout(() => {
        connectRef.current();
      }, 0);
    }
    return () => {
      reconnectRef.current = false;
      if (timerId !== null) {
        window.clearTimeout(timerId);
      }
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [connect, enabled]);

  const sendMessage = useCallback((payload) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(payload));
    }
  }, []);

  const clearLastObserveEvent = useCallback(() => {
    setLastObserveEvent(null);
  }, []);

  return { status, lastObserveEvent, clearLastObserveEvent, sendMessage };
}
