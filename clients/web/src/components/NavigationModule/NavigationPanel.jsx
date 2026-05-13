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

function worldToCanvasX(wx, mapInfo, canvasWidth) {
  const px = (wx - mapInfo.origin.x) / mapInfo.resolution;
  return px * (canvasWidth / mapInfo.width);
}

function worldToCanvasY(wy, mapInfo, canvasHeight) {
  const py = (wy - mapInfo.origin.y) / mapInfo.resolution;
  // Map image is flipped vertically so world y-up corresponds to image bottom-up.
  // Canvas y=0 is top, so we invert.
  return canvasHeight - py * (canvasHeight / mapInfo.height);
}

export function NavigationPanel({ mapImageUrl, robotPose, mapInfo }) {
  const canvasRef = useRef(null);
  const mapImageRef = useRef(null);
  const drawRef = useRef(() => {});

  // Keep drawRef always pointing to the latest draw function
  useEffect(() => {
    const draw = () => {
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

      if (robotPose && mapInfo) {
        const px = worldToCanvasX(robotPose.x, mapInfo, canvas.width);
        const py = worldToCanvasY(robotPose.y, mapInfo, canvas.height);
        drawRobot(ctx, px, py, robotPose.yaw ?? 0);
      }
    };

    drawRef.current = draw;
    draw();
  }, [robotPose, mapImageUrl, mapInfo]);

  // Load map image whenever mapImageUrl changes
  useEffect(() => {
    if (!mapImageUrl) {
      mapImageRef.current = null;
      drawRef.current();
      return;
    }
    const img = new Image();
    img.onload = () => {
      mapImageRef.current = img;
      drawRef.current(); // image loaded -> redraw immediately
    };
    img.onerror = () => {
      mapImageRef.current = null;
      drawRef.current();
    };
    img.src = mapImageUrl;
  }, [mapImageUrl]);

  // Resize canvas to match container
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const observer = new ResizeObserver(entries => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        canvas.width = Math.floor(width);
        canvas.height = Math.floor(height);
        drawRef.current();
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
            <span>等待地图数据...</span>
          </div>
        )}
      </div>
    </div>
  );
}
