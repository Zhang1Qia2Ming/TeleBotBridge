import { useState, useEffect, useRef, useCallback } from 'react';

export function useNavigationSocket(url) {
  const [status, setStatus] = useState('connecting');
  const [robotPose, setRobotPose] = useState(null);
  const [mapImageUrl, setMapImageUrl] = useState(null);
  const [mapInfo, setMapInfo] = useState(null);
  const [navPath, setNavPath] = useState(null);
  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);

  const send = useCallback((data) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(typeof data === 'string' ? data : JSON.stringify(data));
      return true;
    }
    return false;
  }, []);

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
          if (data.type === 'robot_pose') {
            setRobotPose({ x: data.x, y: data.y, yaw: data.yaw });
          } else if (data.type === 'map_image') {
            const newUrl = `data:image/png;base64,${data.data}`;
            setMapImageUrl(prev => {
              if (prev && prev.startsWith('blob:')) URL.revokeObjectURL(prev);
              return newUrl;
            });
          } else if (data.type === 'map_info') {
            setMapInfo({
              resolution: data.resolution,
              width: data.width,
              height: data.height,
              origin: data.origin,
            });
          } else if (data.type === 'nav_path') {
            setNavPath(data.points);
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
      setMapImageUrl(prev => {
        if (prev && prev.startsWith('blob:')) URL.revokeObjectURL(prev);
        return null;
      });
    };
  }, [url]);

  return { status, robotPose, mapImageUrl, mapInfo, send };
}
