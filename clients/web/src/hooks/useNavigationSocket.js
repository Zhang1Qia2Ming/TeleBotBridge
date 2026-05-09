import { useState, useEffect, useRef } from 'react';

export function useNavigationSocket(url) {
  const [status, setStatus] = useState('connecting');
  const [robotPose, setRobotPose] = useState(null);
  const [mapImageUrl, setMapImageUrl] = useState(null);
  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);

  useEffect(() => {
    let disposed = false;

    const openSocket = () => {
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        setStatus('connected');
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          // Stub: future message types to handle:
          // { type: 'robot_pose', x, y, yaw }
          // { type: 'map_image', data: base64 }
          if (data.type === 'robot_pose') {
            setRobotPose({ x: data.x, y: data.y, yaw: data.yaw });
          }
        } catch {
          // binary map tiles — handled when map protocol is defined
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
    };
  }, [url]);

  return { status, robotPose, mapImageUrl };
}
