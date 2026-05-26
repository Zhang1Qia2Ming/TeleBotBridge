import { useState, useEffect, useRef, useCallback } from 'react';

export function useRobotSocket(url) {
  const [stamp, setStamp] = useState(null);
  const [imus, setImus] = useState([]);
  const [motors, setMotors] = useState([]);
  const [status, setStatus] = useState('connecting');
  const [lastSocketEvent, setLastSocketEvent] = useState(null);
  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);

  useEffect(() => {
    let disposed = false;

    const openSocket = () => {
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        setStatus('connected');
        ws.send(JSON.stringify({
          type: 'subscribe_state',
          rate_hz: 10,
          sections: ['motors', 'imus'],
          names: { motors: [], imus: [] }
        }));
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'state_snapshot' || data.type === 'state_update') {
            setStamp(data.stamp);
            if (data.imus) setImus(data.imus);
            if (data.motors) setMotors(data.motors);
            return;
          }

          if (data.type === 'cmd_ack' || data.type === 'policy_ack' || data.type === 'walk_ack' || data.type === 'robot_ack' || data.type === 'error') {
            setLastSocketEvent(data);
          }
        } catch (err) {
          console.error('Socket parse err:', err);
        }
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

      ws.onerror = (err) => {
        console.error('Socket error:', err);
      };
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
    };
  }, [url]);

  const sendCommand = useCallback((cmd) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(cmd));
      return true;
    }
    return false;
  }, []);

  const clearLastSocketEvent = useCallback(() => {
    setLastSocketEvent(null);
  }, []);

  return { status, stamp, imus, motors, sendCommand, lastSocketEvent, clearLastSocketEvent };
}
