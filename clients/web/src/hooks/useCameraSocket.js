import { useState, useEffect, useRef } from 'react';

export function useCameraSocket(url) {
  const [imageUrl, setImageUrl] = useState(null);
  const [status, setStatus] = useState('connecting');
  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const prevUrlRef = useRef(null);

  useEffect(() => {
    let disposed = false;

    const openSocket = () => {
      const ws = new WebSocket(url);
      ws.binaryType = 'arraybuffer';
      wsRef.current = ws;

      ws.onopen = () => {
        setStatus('connected');
      };

      ws.onmessage = (event) => {
        if (!(event.data instanceof ArrayBuffer)) return;
        const blob = new Blob([event.data], { type: 'image/jpeg' });
        const newUrl = URL.createObjectURL(blob);
        setImageUrl(prev => {
          if (prev) URL.revokeObjectURL(prev);
          return newUrl;
        });
      };

      ws.onclose = () => {
        if (disposed) {
          setStatus('disconnected');
          return;
        }
        setStatus('disconnected');
        reconnectTimerRef.current = window.setTimeout(() => {
          if (!disposed) {
            setStatus('connecting');
            openSocket();
          }
        }, 3000);
      };

      ws.onerror = () => {};
    };

    openSocket();

    return () => {
      disposed = true;
      if (reconnectTimerRef.current) {
        window.clearTimeout(reconnectTimerRef.current);
      }
      if (wsRef.current) {
        wsRef.current.close();
      }
      // Release the last ObjectURL on unmount
      setImageUrl(prev => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
    };
  }, [url]);

  return { imageUrl, status };
}
