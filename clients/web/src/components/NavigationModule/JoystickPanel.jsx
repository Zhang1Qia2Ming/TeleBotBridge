import { useRef, useState, useCallback } from 'react';

const MAX_XY = 0.6;
const MAX_VZ = 1.0;

export function JoystickPanel({ sendCommand, disabled }) {
  const [xyDragging, setXyDragging] = useState(false);
  const [xyOffset, setXyOffset] = useState({ x: 0, y: 0 });
  const [vzDragging, setVzDragging] = useState(false);
  const [vzOffset, setVzOffset] = useState(0);
  const [springBack, setSpringBack] = useState(true);
  const xyOffsetRef = useRef({ x: 0, y: 0 });
  const vzOffsetRef = useRef(0);
  const xyRef = useRef(null);
  const vzRef = useRef(null);

  const sendVelocity = useCallback((vx, vy, vz) => {
    if (!sendCommand || disabled) return;
    sendCommand({
      type: 'set_walk_velocity',
      request_id: `joy-${Date.now()}`,
      mode: 'hold',
      vx: Number(vx.toFixed(3)),
      vy: Number(vy.toFixed(3)),
      vz: Number(vz.toFixed(3)),
    });
  }, [sendCommand, disabled]);

  const sendZero = useCallback(() => {
    sendVelocity(0, 0, 0);
  }, [sendVelocity]);

  const handleReset = useCallback(() => {
    xyOffsetRef.current = { x: 0, y: 0 };
    setXyOffset({ x: 0, y: 0 });
    vzOffsetRef.current = 0;
    setVzOffset(0);
    sendZero();
  }, [sendZero]);

  // --- XY Joystick handlers ---
  // Coordinate mapping: vx = up/down, vy = left/right
  const updateXy = useCallback((clientX, clientY) => {
    const el = xyRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const radius = rect.width / 2;
    let dx = (clientX - (rect.left + radius)) / radius;
    let dy = (clientY - (rect.top + radius)) / radius;
    const dist = Math.sqrt(dx * dx + dy * dy);
    if (dist > 1) {
      dx /= dist;
      dy /= dist;
    }
    xyOffsetRef.current = { x: dx, y: dy };
    setXyOffset({ x: dx, y: dy });
    // vx = up/down (-dy), vy = left/right (dx)
    sendVelocity(-dy * MAX_XY, -dx * MAX_XY, vzOffsetRef.current * MAX_VZ);
  }, [sendVelocity]);

  const handleXyPointerDown = (e) => {
    if (disabled) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    setXyDragging(true);
    updateXy(e.clientX, e.clientY);
  };

  const handleXyPointerMove = (e) => {
    if (!xyDragging || disabled) return;
    updateXy(e.clientX, e.clientY);
  };

  const handleXyPointerUp = () => {
    setXyDragging(false);
    if (springBack) {
      xyOffsetRef.current = { x: 0, y: 0 };
      setXyOffset({ x: 0, y: 0 });
      sendZero();
    }
  };

  // --- VZ Slider handlers ---
  const updateVz = useCallback((clientX) => {
    const el = vzRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const halfWidth = rect.width / 2;
    let dz = (clientX - (rect.left + halfWidth)) / halfWidth;
    if (dz < -1) dz = -1;
    if (dz > 1) dz = 1;
    vzOffsetRef.current = dz;
    setVzOffset(dz);
    sendVelocity(
      -xyOffsetRef.current.y * MAX_XY,
      -xyOffsetRef.current.x * MAX_XY,
      -dz * MAX_VZ
    );
  }, [sendVelocity]);

  const handleVzPointerDown = (e) => {
    if (disabled) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    setVzDragging(true);
    updateVz(e.clientX);
  };

  const handleVzPointerMove = (e) => {
    if (!vzDragging || disabled) return;
    updateVz(e.clientX);
  };

  const handleVzPointerUp = () => {
    setVzDragging(false);
    if (springBack) {
      vzOffsetRef.current = 0;
      setVzOffset(0);
      sendZero();
    }
  };

  const xyKnobStyle = {
    transform: `translate(${xyOffset.x * 40}px, ${xyOffset.y * 40}px)`,
  };

  const vzKnobStyle = {
    transform: `translateX(${vzOffset * 80}px)`,
  };

  const currentVx = -xyOffset.y * MAX_XY;
  const currentVy = -xyOffset.x * MAX_XY;
  const currentVz = -vzOffset * MAX_VZ;

  return (
    <div className={`joystick-panel ${disabled ? 'joystick-disabled' : ''}`}>
      <div className="joystick-header">
        <span className="joystick-title">遥杆控制</span>
        <div className="joystick-header-actions">
          <button
            type="button"
            className={`joystick-mode-btn ${springBack ? 'joystick-mode-active' : ''}`}
            onClick={() => setSpringBack(true)}
            disabled={disabled}
          >
            弹回
          </button>
          <button
            type="button"
            className={`joystick-mode-btn ${!springBack ? 'joystick-mode-active' : ''}`}
            onClick={() => setSpringBack(false)}
            disabled={disabled}
          >
            保持
          </button>
          {!springBack && (
            <button
              type="button"
              className="joystick-reset-btn"
              onClick={handleReset}
              disabled={disabled}
            >
              归零
            </button>
          )}
        </div>
      </div>
      <div className="joystick-body">
        {/* XY Joystick */}
        <div className="joystick-xy-wrap">
          <div
            ref={xyRef}
            className="joystick-xy-base"
            onPointerDown={handleXyPointerDown}
            onPointerMove={handleXyPointerMove}
            onPointerUp={handleXyPointerUp}
            onPointerCancel={handleXyPointerUp}
            style={{ touchAction: 'none' }}
          >
            <div className="joystick-xy-crosshair-h" />
            <div className="joystick-xy-crosshair-v" />
            <div className={`joystick-xy-knob ${xyDragging ? 'joystick-knob-active' : ''}`} style={xyKnobStyle} />
          </div>
          <div className="joystick-labels">
            <span className="joystick-label">Vx {currentVx.toFixed(2)}</span>
            <span className="joystick-label">Vy {currentVy.toFixed(2)}</span>
          </div>
        </div>

        {/* VZ Slider */}
        <div className="joystick-vz-wrap">
          <div
            ref={vzRef}
            className="joystick-vz-base"
            onPointerDown={handleVzPointerDown}
            onPointerMove={handleVzPointerMove}
            onPointerUp={handleVzPointerUp}
            onPointerCancel={handleVzPointerUp}
            style={{ touchAction: 'none' }}
          >
            <div className="joystick-vz-center" />
            <div className={`joystick-vz-knob ${vzDragging ? 'joystick-knob-active' : ''}`} style={vzKnobStyle} />
          </div>
          <div className="joystick-labels">
            <span className="joystick-label">Vz {currentVz.toFixed(2)}</span>
          </div>
        </div>
      </div>
    </div>
  );
}
