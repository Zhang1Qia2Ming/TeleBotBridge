import { useRef, useEffect } from 'react';

const ROBOT_COLOR = '#00d4ff';
const ROBOT_RADIUS = 8;
const ARROW_LENGTH = 16;

function drawRobot(ctx, x, y, yaw) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(yaw);

  ctx.beginPath();
  ctx.arc(0, 0, ROBOT_RADIUS, 0, Math.PI * 2);
  ctx.fillStyle = ROBOT_COLOR;
  ctx.fill();
  ctx.strokeStyle = '#fff';
  ctx.lineWidth = 2;
  ctx.stroke();

  // Direction arrow
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(ARROW_LENGTH, 0);
  ctx.strokeStyle = '#fff';
  ctx.lineWidth = 3;
  ctx.stroke();

  ctx.restore();
}

export function NavigationPanel({ mapImageUrl, robotPose }) {
  const canvasRef = useRef(null);
  const mapImageRef = useRef(null);

  // Load map image whenever mapImageUrl changes
  useEffect(() => {
    if (!mapImageUrl) {
      mapImageRef.current = null;
      return;
    }
    const img = new Image();
    img.onload = () => {
      mapImageRef.current = img;
    };
    img.src = mapImageUrl;
  }, [mapImageUrl]);

  // Redraw canvas when robotPose or map changes
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    if (mapImageRef.current) {
      ctx.drawImage(mapImageRef.current, 0, 0, canvas.width, canvas.height);
    } else {
      ctx.fillStyle = '#1a1a2e';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
    }

    if (robotPose) {
      drawRobot(ctx, robotPose.x, robotPose.y, robotPose.yaw ?? 0);
    }
  }, [robotPose, mapImageUrl]);

  // Resize canvas to match container
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const observer = new ResizeObserver(entries => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        canvas.width = Math.floor(width);
        canvas.height = Math.floor(height);
      }
    });
    observer.observe(canvas.parentElement);
    return () => observer.disconnect();
  }, []);

  return (
    <div className="navigation-panel">
      <div className="navigation-panel-header">导航地图</div>
      <div className="navigation-canvas-wrap">
        <canvas ref={canvasRef} className="navigation-canvas" />
        {!mapImageUrl && (
          <div className="navigation-overlay">
            <span>导航地图 (待接入)</span>
          </div>
        )}
      </div>
    </div>
  );
}
