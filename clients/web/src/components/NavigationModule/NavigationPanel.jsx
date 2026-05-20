import { useRef, useEffect, useState } from 'react';

const ROBOT_COLOR = '#00d4ff';
const PREVIEW_COLOR = '#f59e0b';
const GOAL_COLOR = '#ef4444';
const PATH_COLOR = '#22c55e';
const ROBOT_RADIUS = 8;
const ARROW_LENGTH = 16;

function drawRobot(ctx, x, y, yaw, color = ROBOT_COLOR) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(yaw);

  ctx.beginPath();
  ctx.arc(0, 0, ROBOT_RADIUS, 0, Math.PI * 2);
  ctx.fillStyle = color;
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

function canvasToWorldX(cx, mapInfo, canvasWidth) {
  const px = cx / (canvasWidth / mapInfo.width);
  return px * mapInfo.resolution + mapInfo.origin.x;
}

function canvasToWorldY(cy, mapInfo, canvasHeight) {
  const py = (canvasHeight - cy) / (canvasHeight / mapInfo.height);
  return py * mapInfo.resolution + mapInfo.origin.y;
}

export function NavigationPanel({ mapImageUrl, robotPose, mapInfo, navPath, send }) {
  const canvasRef = useRef(null);
  const mapImageRef = useRef(null);
  const drawRef = useRef(() => {});
  const [activeTool, setActiveTool] = useState(null);
  const dragRef = useRef(null);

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

      // Draw navigation path
      if (navPath && navPath.length > 1 && mapInfo) {
        ctx.beginPath();
        for (let i = 0; i < navPath.length; i++) {
          const pt = navPath[i];
          const px = worldToCanvasX(pt.x, mapInfo, canvas.width);
          const py = worldToCanvasY(pt.y, mapInfo, canvas.height);
          if (i === 0) {
            ctx.moveTo(px, py);
          } else {
            ctx.lineTo(px, py);
          }
        }
        ctx.strokeStyle = PATH_COLOR;
        ctx.lineWidth = 2;
        ctx.stroke();
      }

      // Draw preview arrow for active tool placement
      if (dragRef.current && mapInfo) {
        const { start, current } = dragRef.current;
        const worldStartX = canvasToWorldX(start.x, mapInfo, canvasRef.current.width);
        const worldStartY = canvasToWorldY(start.y, mapInfo, canvasRef.current.height);
        const worldEndX = canvasToWorldX(current.x, mapInfo, canvasRef.current.width);
        const worldEndY = canvasToWorldY(current.y, mapInfo, canvasRef.current.height);
        const yaw = Math.atan2(worldEndY - worldStartY, worldEndX - worldStartX);
        const color = dragRef.current.tool === 'goal_pose' ? GOAL_COLOR : PREVIEW_COLOR;
        drawRobot(ctx, start.x, start.y, yaw, color);
      }
    };

    drawRef.current = draw;
    draw();
  }, [robotPose, mapImageUrl, mapInfo, navPath]);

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

  // Cancel tool on Escape key
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && activeTool) {
        dragRef.current = null;
        setActiveTool(null);
        drawRef.current();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeTool]);

  const handlePointerDown = (e) => {
    if (activeTool !== 'initial_pose' && activeTool !== 'goal_pose') return;
    if (e.button !== 0) return;
    const canvas = canvasRef.current;
    if (!canvas || !mapInfo) return;
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    dragRef.current = { tool: activeTool, start: { x, y }, current: { x, y } };
    canvas.setPointerCapture(e.pointerId);
    drawRef.current();
  };

  const handlePointerMove = (e) => {
    if (!dragRef.current) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    dragRef.current.current = { x, y };
    drawRef.current();
  };

  const handlePointerUp = (e) => {
    if (!dragRef.current) return;
    const canvas = canvasRef.current;
    if (canvas) {
      try {
        canvas.releasePointerCapture(e.pointerId);
      } catch {
        // ignore if not captured
      }
    }
    const { start, tool } = dragRef.current;
    const rect = canvas.getBoundingClientRect();
    const endX = e.clientX - rect.left;
    const endY = e.clientY - rect.top;

    const worldX = canvasToWorldX(start.x, mapInfo, canvas.width);
    const worldY = canvasToWorldY(start.y, mapInfo, canvas.height);
    const worldEndX = canvasToWorldX(endX, mapInfo, canvas.width);
    const worldEndY = canvasToWorldY(endY, mapInfo, canvas.height);
    const yaw = Math.atan2(worldEndY - worldY, worldEndX - worldX);

    if (send) {
      if (tool === 'initial_pose') {
        send({ type: 'set_initial_pose', x: worldX, y: worldY, yaw });
      } else if (tool === 'goal_pose') {
        send({ type: 'set_goal_pose', x: worldX, y: worldY, yaw });
      }
    }

    dragRef.current = null;
    setActiveTool(null);
    drawRef.current();
  };

  const canvasWrapClass = `navigation-canvas-wrap ${
    activeTool === 'initial_pose' ? 'setting-initial-pose' : ''
  } ${activeTool === 'goal_pose' ? 'setting-goal-pose' : ''}`;

  return (
    <div className="navigation-panel">
      <div className="navigation-panel-header">
        <span>导航地图</span>
        <div className="navigation-toolbar">
          <button
            className={`navigation-tool-btn ${activeTool === 'initial_pose' ? 'active' : ''}`}
            onClick={() => setActiveTool(prev => (prev === 'initial_pose' ? null : 'initial_pose'))}
            title="设定初始位姿 (2D Pose Estimate)"
          >
            设定初始位姿
          </button>
          <button
            className={`navigation-tool-btn ${activeTool === 'goal_pose' ? 'active' : ''}`}
            onClick={() => setActiveTool(prev => (prev === 'goal_pose' ? null : 'goal_pose'))}
            title="设定目标点 (Nav2 Goal)"
          >
            设定目标点
          </button>
        </div>
      </div>
      <div className={canvasWrapClass}>
        <canvas
          ref={canvasRef}
          className="navigation-canvas"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
        />
        {!mapImageUrl && (
          <div className="navigation-overlay">
            <span>等待地图数据...</span>
          </div>
        )}
      </div>
    </div>
  );
}
