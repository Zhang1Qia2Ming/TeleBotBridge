import { useCallback, useEffect, useMemo, useState } from 'react';
import { useRobotSocket } from './hooks/useRobotSocket';
import { ObserveWorkspace } from './components/ObserveWorkspace';
import { NavigationModule } from './components/NavigationModule';
import { AgentChat } from './components/AgentChat';
import { HTTP_API_BASE, getWsUrl } from './backendUrls';

const MOTOR_FIELDS = ['position', 'velocity', 'effort', 'kp', 'kd'];
const WS_URL = getWsUrl('/ws/robot');
const UI_TEXT = {
  idle: '空闲',
  loading: '加载中',
  loaded: '已加载',
  error: '错误',
  connecting: '连接中',
  connected: '已连接',
  disconnected: '未连接',
  validating: '校验中',
  valid: '通过',
  invalid: '无效',
  sending: '发送中',
  published: '已发布',
  accepted: '已接受',
  once: '单次',
  hold: '持续',
  holding: '持续中',
  stopping: '停止中'
};

function createRequestId(prefix = 'cmd') {
  return `${prefix}-${Date.now()}`;
}

function prettyJson(value) {
  return JSON.stringify(value, null, 2);
}

function parseEditorText(text) {
  if (!text.trim()) {
    return { value: null, error: null };
  }

  try {
    const parsed = JSON.parse(text);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { value: null, error: '顶层 JSON 必须是对象' };
    }
    return { value: parsed, error: null };
  } catch (err) {
    return { value: null, error: err.message };
  }
}

function validateRawRequestLocally(request, configMeta) {
  if (!configMeta) {
    return { ok: false, message: '配置元数据尚未加载完成' };
  }
  if (!request || typeof request !== 'object' || Array.isArray(request)) {
    return { ok: false, message: '顶层 JSON 必须是对象' };
  }
  if (request.type !== 'publish_cmd') {
    return { ok: false, message: 'type 必须是 publish_cmd' };
  }
  if (request.mode !== 'raw') {
    return { ok: false, message: 'mode 必须是 raw' };
  }
  if (!request.payload || typeof request.payload !== 'object' || Array.isArray(request.payload)) {
    return { ok: false, message: 'payload 必须是对象' };
  }

  const { motor_cmds: motorCmds, pos_cmds: posCmds, direct_cmds: directCmds } = request.payload;
  if (!Array.isArray(motorCmds) || !Array.isArray(posCmds) || !Array.isArray(directCmds)) {
    return { ok: false, message: 'motor_cmds、pos_cmds 和 direct_cmds 必须是数组' };
  }

  if (motorCmds.length !== configMeta.counts.motors) {
    return { ok: false, message: 'motor_cmds 长度必须与后端配置的电机数量一致' };
  }
  if (posCmds.length !== configMeta.counts.positions) {
    return { ok: false, message: 'pos_cmds 长度必须与后端配置的位置通道数量一致' };
  }
  if (directCmds.length !== configMeta.counts.direct) {
    return { ok: false, message: 'direct_cmds 长度必须与后端配置的直接控制通道数量一致' };
  }

  for (let index = 0; index < motorCmds.length; index += 1) {
    const item = motorCmds[index];
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      return { ok: false, message: `motor_cmds[${index}] 必须是对象` };
    }
    for (const fieldName of MOTOR_FIELDS) {
      if (!(fieldName in item)) {
        return { ok: false, message: `motor_cmds[${index}] 缺少 ${fieldName}` };
      }
    }
  }

  return { ok: true, message: null };
}

function normalizeRequestForDispatch(request) {
  const requestId = String(request.request_id ?? '').trim() || createRequestId('cmd');
  return {
    requestId,
    payload: {
      ...request,
      request_id: requestId
    }
  };
}

function formatStamp(stamp) {
  if (!stamp) {
    return '—';
  }
  if (typeof stamp === 'string') {
    return stamp;
  }
  if (typeof stamp === 'object' && stamp !== null && 'sec' in stamp && 'nanosec' in stamp) {
    return `${stamp.sec}s / ${stamp.nanosec}ns`;
  }
  return '—';
}

function formatUiText(value) {
  return UI_TEXT[value] || value || '—';
}

function createEmptyControlState() {
  return {
    currentPolicy: null,
    pendingPolicy: null,
    walkEnabled: false,
    walkMode: 'idle',
    walkHoldActive: false,
    walkVelocity: { vx: 0, vy: 0, vz: 0 }
  };
}

function normalizeControlState(control) {
  return {
    currentPolicy: control?.current_policy ?? null,
    pendingPolicy: control?.pending_policy ?? null,
    walkEnabled: Boolean(control?.walk_enabled),
    walkMode: control?.walk_mode === 'hold' ? 'hold' : 'idle',
    walkHoldActive: Boolean(control?.walk_hold_active),
    walkVelocity: {
      vx: Number(control?.walk_velocity?.vx ?? 0),
      vy: Number(control?.walk_velocity?.vy ?? 0),
      vz: Number(control?.walk_velocity?.vz ?? 0)
    }
  };
}

function isWalkPolicyName(policyName, configMeta) {
  if (!policyName) {
    return false;
  }
  const walkPolicies = configMeta?.control?.walk_policies;
  if (Array.isArray(walkPolicies) && walkPolicies.length > 0) {
    return walkPolicies.includes(policyName);
  }
  return policyName === 'walk';
}

function parseWalkInputs(walkCmd) {
  const parsed = {};
  for (const fieldName of ['vx', 'vy', 'vz']) {
    const rawValue = String(walkCmd[fieldName] ?? '').trim();
    if (!rawValue) {
      return { ok: false, error: `${fieldName} 必须是数字` };
    }
    const numericValue = Number(rawValue);
    if (!Number.isFinite(numericValue)) {
      return { ok: false, error: `${fieldName} 必须是数字` };
    }
    parsed[fieldName] = numericValue;
  }
  return { ok: true, error: null, value: parsed };
}

function formatWalkVelocity(velocity) {
  if (!velocity) {
    return '—';
  }
  return `vx ${Number(velocity.vx ?? 0).toFixed(2)}, vy ${Number(velocity.vy ?? 0).toFixed(2)}, vz ${Number(velocity.vz ?? 0).toFixed(2)}`;
}

function getDisplayedWalkMode(healthStatus, controlState, walkMode) {
  if (walkMode !== 'idle') {
    return walkMode;
  }
  if (healthStatus === 'ready') {
    return controlState.walkMode === 'hold' ? 'holding' : 'idle';
  }
  return walkMode;
}

function App() {
  const {
    status,
    motors,
    imus,
    sendCommand,
    lastSocketEvent,
    clearLastSocketEvent
  } = useRobotSocket(WS_URL);

  const [configMeta, setConfigMeta] = useState(null);
  const [metaStatus, setMetaStatus] = useState('idle');
  const [metaError, setMetaError] = useState('');
  const [editorText, setEditorText] = useState('');
  const [validateState, setValidateState] = useState('idle');
  const [validateResult, setValidateResult] = useState(null);
  const [sendState, setSendState] = useState('idle');
  const [sendResult, setSendResult] = useState(null);
  const [pendingRawRequestId, setPendingRawRequestId] = useState(null);
  const [policyCmd, setPolicyCmd] = useState({ name: 'walk', context: '' });
  const [robotCmd, setRobotCmd] = useState({ name: 'M1' });
  const [robotResult, setRobotResult] = useState(null);
  const [walkCmd, setWalkCmd] = useState({ vx: '0', vy: '0', vz: '0' });
  const [healthStatus, setHealthStatus] = useState('loading');
  const [healthError, setHealthError] = useState('');
  const [controlState, setControlState] = useState(createEmptyControlState);
  const [walkMode, setWalkMode] = useState('idle');
  const [walkInputError, setWalkInputError] = useState('');
  const [walkResult, setWalkResult] = useState(null);
  const [activeWorkspace, setActiveWorkspace] = useState('control');

  const parsedEditor = useMemo(() => parseEditorText(editorText), [editorText]);
  const localValidation = useMemo(
    () => validateRawRequestLocally(parsedEditor.value, configMeta),
    [parsedEditor.value, configMeta]
  );
  const walkInputValidation = useMemo(() => parseWalkInputs(walkCmd), [walkCmd]);
  const countsSummary = configMeta
    ? `${configMeta.counts.motors} 路电机 / ${configMeta.counts.positions} 路位置 / ${configMeta.counts.direct} 路直接控制`
    : '正在加载通道数量...';
  const displayedWalkMode = useMemo(
    () => getDisplayedWalkMode(healthStatus, controlState, walkMode),
    [controlState, healthStatus, walkMode]
  );
  const canStartContinuous =
    status === 'connected' &&
    healthStatus === 'ready' &&
    controlState.walkEnabled &&
    !controlState.walkHoldActive;
  const canStopWalk =
    status === 'connected' &&
    (controlState.walkHoldActive || walkMode === 'holding');

  const loadConfigMeta = useCallback(async () => {
    setMetaStatus('loading');
    setMetaError('');

    try {
      const response = await fetch(`${HTTP_API_BASE}/config/meta`, { cache: 'no-store' });
      if (!response.ok) {
        throw new Error(`Failed to load config metadata (${response.status})`);
      }
      const payload = await response.json();
      setConfigMeta(payload);
      setEditorText(prettyJson(payload.templates.publish_cmd_raw));
      setMetaStatus('loaded');
    } catch (err) {
      setMetaStatus('error');
      setMetaError(err.message);
    }
  }, []);

  const loadHealthStatus = useCallback(async () => {
    try {
      const response = await fetch(`${HTTP_API_BASE}/healthz`, { cache: 'no-store' });
      if (!response.ok) {
        throw new Error(`Failed to load health status (${response.status})`);
      }
      const payload = await response.json();
      setControlState(normalizeControlState(payload.control));
      setHealthStatus('ready');
      setHealthError('');
    } catch (err) {
      setHealthStatus('error');
      setHealthError(err.message);
    }
  }, []);

  useEffect(() => {
    loadConfigMeta();
  }, [loadConfigMeta]);

  useEffect(() => {
    loadHealthStatus();
    const timerId = window.setInterval(() => {
      loadHealthStatus();
    }, 1000);
    return () => window.clearInterval(timerId);
  }, [loadHealthStatus]);

  useEffect(() => {
    setValidateState('idle');
    setValidateResult(null);
    setSendState('idle');
    setSendResult(null);
    setPendingRawRequestId(null);
  }, [editorText]);

  useEffect(() => {
    setWalkInputError('');
  }, [walkCmd.vx, walkCmd.vy, walkCmd.vz]);

  useEffect(() => {
    if (!lastSocketEvent) {
      return;
    }

    if (lastSocketEvent.type === 'cmd_ack') {
      if (pendingRawRequestId && lastSocketEvent.request_id === pendingRawRequestId) {
        if (lastSocketEvent.status === 'published') {
          setSendState('published');
          setSendResult({
            requestId: lastSocketEvent.request_id,
            stamp: lastSocketEvent.stamp,
            error: null
          });
        } else {
          setSendState('error');
          setSendResult({
            requestId: lastSocketEvent.request_id,
            stamp: null,
            error: lastSocketEvent.error || { message: '命令发布失败' }
          });
        }
        setPendingRawRequestId(null);
      }
      clearLastSocketEvent();
      return;
    }

    if (lastSocketEvent.type === 'walk_ack') {
      const holdActive = Boolean(lastSocketEvent.hold_active);
      setWalkResult({
        requestId: lastSocketEvent.request_id,
        mode: lastSocketEvent.mode ?? null,
        status: lastSocketEvent.status,
        walkVelocity: lastSocketEvent.walk_velocity || null,
        holdActive,
        timeoutSec: lastSocketEvent.timeout_sec ?? null,
        error: lastSocketEvent.error || null
      });

      if (lastSocketEvent.status === 'accepted') {
        setControlState((current) => ({
          ...current,
          currentPolicy: lastSocketEvent.current_policy ?? current.currentPolicy,
          walkEnabled: lastSocketEvent.current_policy
            ? isWalkPolicyName(lastSocketEvent.current_policy, configMeta)
            : current.walkEnabled,
          walkMode: holdActive ? 'hold' : 'idle',
          walkHoldActive: holdActive,
          walkVelocity: lastSocketEvent.walk_velocity || current.walkVelocity
        }));
        setWalkMode(lastSocketEvent.mode === 'once' ? 'idle' : holdActive ? 'holding' : 'idle');
      } else {
        setWalkMode('error');
      }

      clearLastSocketEvent();
      return;
    }

    if (lastSocketEvent.type === 'policy_ack') {
      if (lastSocketEvent.status !== 'error') {
        const nextCurrentPolicy = lastSocketEvent.current_policy ?? null;
        const nextWalkEnabled = isWalkPolicyName(nextCurrentPolicy, configMeta);
        setControlState((current) => ({
          ...current,
          currentPolicy: nextCurrentPolicy,
          pendingPolicy: lastSocketEvent.pending_policy ?? current.pendingPolicy,
          walkEnabled: nextWalkEnabled,
          ...(nextCurrentPolicy && !nextWalkEnabled
            ? {
                walkMode: 'idle',
                walkHoldActive: false,
                walkVelocity: { vx: 0, vy: 0, vz: 0 }
              }
            : {})
        }));

        if (nextCurrentPolicy && !nextWalkEnabled) {
          setWalkMode('idle');
        }
      }
      clearLastSocketEvent();
      return;
    }

    if (lastSocketEvent.type === 'robot_ack') {
      setRobotResult({
        requestId: lastSocketEvent.request_id,
        status: lastSocketEvent.status,
        robotName: lastSocketEvent.robot_name,
        error: lastSocketEvent.error || null
      });
      clearLastSocketEvent();
      return;
    }

    if (lastSocketEvent.type === 'error') {
      if (sendState === 'sending') {
        setSendState('error');
        setSendResult({
          requestId: pendingRawRequestId,
          stamp: null,
          error: lastSocketEvent.error || { message: 'WebSocket 命令发送失败' }
        });
        setPendingRawRequestId(null);
      }
      clearLastSocketEvent();
      return;
    }

    clearLastSocketEvent();
  }, [clearLastSocketEvent, configMeta, lastSocketEvent, pendingRawRequestId, sendState]);

  const loadTemplate = useCallback(() => {
    if (!configMeta) {
      return;
    }
    setEditorText(prettyJson(configMeta.templates.publish_cmd_raw));
  }, [configMeta]);

  const handlePrettyFormat = useCallback(() => {
    if (parsedEditor.error || !parsedEditor.value) {
      return;
    }
    setEditorText(prettyJson(parsedEditor.value));
  }, [parsedEditor.error, parsedEditor.value]);

  const handleValidateOnly = useCallback(async () => {
    if (parsedEditor.error) {
      setValidateState('invalid');
      setValidateResult({
        requestId: null,
        error: { message: parsedEditor.error }
      });
      return;
    }

    if (!parsedEditor.value) {
      setValidateState('invalid');
      setValidateResult({
        requestId: null,
        error: { message: '必须提供 JSON 请求内容' }
      });
      return;
    }

    if (!localValidation.ok) {
      setValidateState('invalid');
      setValidateResult({
        requestId: null,
        error: { message: localValidation.message }
      });
      return;
    }

    const request = normalizeRequestForDispatch(parsedEditor.value);
    setValidateState('validating');
    setValidateResult({
      requestId: request.requestId,
      error: null
    });

    try {
      const response = await fetch(`${HTTP_API_BASE}/commands/validate`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(request.payload)
      });
      const payload = await response.json();

      if (response.ok) {
        setValidateState('valid');
        setValidateResult({
          requestId: payload.request_id,
          error: null
        });
        return;
      }

      setValidateState(response.status === 422 ? 'invalid' : 'error');
      setValidateResult({
        requestId: payload.request_id || request.requestId,
        error: payload.error || { message: '命令校验失败' }
      });
    } catch (err) {
      setValidateState('error');
      setValidateResult({
        requestId: request.requestId,
        error: { message: err.message }
      });
    }
  }, [localValidation, parsedEditor.error, parsedEditor.value]);

  const handleSendSystemCmd = useCallback(() => {
    if (parsedEditor.error) {
      setSendState('error');
      setSendResult({
        requestId: null,
        stamp: null,
        error: { message: parsedEditor.error }
      });
      return;
    }

    if (!parsedEditor.value) {
      setSendState('error');
      setSendResult({
        requestId: null,
        stamp: null,
        error: { message: '必须提供 JSON 请求内容' }
      });
      return;
    }

    if (!localValidation.ok) {
      setSendState('error');
      setSendResult({
        requestId: null,
        stamp: null,
        error: { message: localValidation.message }
      });
      return;
    }

    const request = normalizeRequestForDispatch(parsedEditor.value);
    const sent = sendCommand(request.payload);
    if (!sent) {
      setSendState('error');
      setSendResult({
        requestId: request.requestId,
        stamp: null,
        error: { message: 'WebSocket 未连接' }
      });
      return;
    }

    setSendState('sending');
    setSendResult({
      requestId: request.requestId,
      stamp: null,
      error: null
    });
    setPendingRawRequestId(request.requestId);
  }, [localValidation, parsedEditor.error, parsedEditor.value, sendCommand]);

  const handlePolicySubmit = (e) => {
    e.preventDefault();
    if (!policyCmd.name) {
      return;
    }
    sendCommand({
      type: 'switch_policy',
      request_id: createRequestId('pol'),
      policy_name: policyCmd.name,
      policy_context: policyCmd.context
    });
  };

  const handleRobotStartSubmit = (e) => {
    e.preventDefault();
    if (!robotCmd.name) {
      return;
    }
    sendCommand({
      type: 'start_robot',
      request_id: createRequestId('robot'),
      robot_name: robotCmd.name
    });
  };

  const handleRobotStopSubmit = (e) => {
    e.preventDefault();
    if (!robotCmd.name) {
      return;
    }
    sendCommand({
      type: 'stop_robot',
      request_id: createRequestId('robot'),
      robot_name: robotCmd.name
    });
  };

  const dispatchWalkCommand = useCallback((mode, velocityOverride = null) => {
    const parsedVelocity = velocityOverride || walkInputValidation.value;
    if (!velocityOverride && !walkInputValidation.ok) {
      setWalkInputError(walkInputValidation.error);
      setWalkMode('error');
      setWalkResult({
        requestId: null,
        mode,
        status: 'error',
        walkVelocity: null,
        holdActive: false,
        timeoutSec: null,
        error: { message: walkInputValidation.error }
      });
      return;
    }

    const requestId = createRequestId('walk');
    const payload = {
      type: 'set_walk_velocity',
      request_id: requestId,
      mode,
      vx: parsedVelocity.vx,
      vy: parsedVelocity.vy,
      vz: parsedVelocity.vz
    };

    const sent = sendCommand(payload);
    if (!sent) {
      setWalkMode('error');
      setWalkResult({
        requestId,
        mode,
        status: 'error',
        walkVelocity: parsedVelocity,
        holdActive: false,
        timeoutSec: null,
        error: { message: 'WebSocket 未连接' }
      });
      return;
    }

    const isStopping =
      mode === 'hold' &&
      parsedVelocity.vx === 0 &&
      parsedVelocity.vy === 0 &&
      parsedVelocity.vz === 0;
    setWalkInputError('');
    setWalkMode(mode === 'once' ? 'once' : isStopping ? 'stopping' : 'holding');
    setWalkResult({
      requestId,
      mode,
      status: 'sending',
      walkVelocity: parsedVelocity,
      holdActive: mode === 'hold' && !isStopping,
      timeoutSec: null,
      error: null
    });
  }, [sendCommand, walkInputValidation]);

  const handleWalkSendOnce = useCallback(() => {
    dispatchWalkCommand('once');
  }, [dispatchWalkCommand]);

  const handleWalkStartContinuous = useCallback(() => {
    dispatchWalkCommand('hold');
  }, [dispatchWalkCommand]);

  const handleWalkStop = useCallback(() => {
    dispatchWalkCommand('hold', { vx: 0, vy: 0, vz: 0 });
  }, [dispatchWalkCommand]);

  return (
    <div className="layout">
      <header className="header">
        <div className="header-brand">
          <h1>Telelink</h1>
          <span className="subtitle">机器人控制台</span>
          <div className="header-nav">
            <button
              type="button"
              className={`header-tab ${activeWorkspace === 'control' ? 'header-tab-active' : ''}`}
              onClick={() => setActiveWorkspace('control')}
            >
              Control
            </button>
            <button
              type="button"
              className={`header-tab ${activeWorkspace === 'observe' ? 'header-tab-active' : ''}`}
              onClick={() => setActiveWorkspace('observe')}
            >
              Observability
            </button>
            <button
              type="button"
              className={`header-tab ${activeWorkspace === 'navigation' ? 'header-tab-active' : ''}`}
              onClick={() => setActiveWorkspace('navigation')}
            >
              Navigation
            </button>
          </div>
        </div>
        <div className="header-status">
          <div className={`status-dot ${status}`} />
          <span className="status-text">{formatUiText(status)}</span>
        </div>
      </header>

      <main className={activeWorkspace === 'control' ? 'content' : activeWorkspace === 'navigation' ? 'navigation-shell' : 'observe-shell'}>
        {activeWorkspace === 'navigation' ? (
          <NavigationModule sendCommand={sendCommand} robotStatus={status} />
        ) : activeWorkspace === 'control' ? (
          <>
        <div className="stream-section">
          <h2>遥测</h2>

          <div className="card">
            <h3 className="card-title">IMU 数据</h3>
            <div className="imu-grid">
              {imus.map((imu, idx) => (
                <div key={idx} className="imu-row">
                  <div className="data-box">
                    <span className="data-label">横滚</span>
                    <span className="data-val">{imu.rpy[0].toFixed(3)}</span>
                  </div>
                  <div className="data-box">
                    <span className="data-label">俯仰</span>
                    <span className="data-val">{imu.rpy[1].toFixed(3)}</span>
                  </div>
                  <div className="data-box">
                    <span className="data-label">偏航</span>
                    <span className="data-val">{imu.rpy[2].toFixed(3)}</span>
                  </div>
                </div>
              ))}
              {imus.length === 0 && <span className="empty-text">还没有收到 IMU 数据。</span>}
            </div>
          </div>

          <div className="card">
            <h3 className="card-title">电机状态（{motors.length}）</h3>
            <div className="motor-list">
              {motors.map((motor, idx) => (
                <div key={idx} className="motor-item">
                  <span className="motor-name">{motor.name}</span>
                  <div className="motor-stats">
                    <div className="stat"><sub>POS</sub>{motor.position.toFixed(2)}</div>
                    <div className="stat"><sub>VEL</sub>{motor.velocity.toFixed(2)}</div>
                    <div className="stat"><sub>EFF</sub>{motor.effort.toFixed(2)}</div>
                  </div>
                </div>
              ))}
              {motors.length === 0 && <span className="empty-text">还没有收到电机数据。</span>}
            </div>
          </div>
        </div>

        <div className="control-section">
          <h2>控制</h2>

          <div className="card">
            <div className="raw-debug-header">
              <div>
                <h3 className="card-title">Raw SystemCmd 调试</h3>
              </div>
              <span className="channel-summary">{countsSummary}</span>
            </div>

            {metaStatus === 'loading' && (
              <div className="info-box">
                <span className="empty-text">正在加载配置元数据...</span>
              </div>
            )}

            {metaStatus === 'error' && (
              <div className="result-block result-block-error">
                <div className="result-row">
                  <span className="result-label">元数据错误</span>
                  <span className="error-text">{metaError}</span>
                </div>
                <button type="button" className="btn-secondary" onClick={loadConfigMeta}>
                  重试
                </button>
              </div>
            )}

            {metaStatus === 'loaded' && (
              <div className="raw-debug-stack">
                <div className="form-group">
                  <label>可编辑的 WebSocket 请求 JSON</label>
                  <textarea
                    className="json-editor json-editor-tall"
                    value={editorText}
                    onChange={(event) => setEditorText(event.target.value)}
                    rows={18}
                    spellCheck={false}
                  />
                  {parsedEditor.error && <span className="error-text">JSON 错误：{parsedEditor.error}</span>}
                  {!parsedEditor.error && !localValidation.ok && (
                    <span className="error-text">本地校验：{localValidation.message}</span>
                  )}
                </div>

                <div className="action-row">
                  <button type="button" className="btn-secondary" onClick={loadTemplate}>
                    加载模板
                  </button>
                  <button type="button" className="btn-secondary" onClick={handlePrettyFormat}>
                    格式化
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={handleValidateOnly}
                    disabled={validateState === 'validating'}
                  >
                    {validateState === 'validating' ? '校验中...' : '仅校验'}
                  </button>
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={handleSendSystemCmd}
                    disabled={status !== 'connected' || sendState === 'sending'}
                  >
                    {sendState === 'sending' ? '发送中...' : '发送 SystemCmd'}
                  </button>
                </div>

                <div className="result-panel">
                  <div className="result-block">
                    <div className="result-row">
                      <span className="result-label">校验结果</span>
                      <span className={`result-badge result-badge-${validateState}`}>
                        {formatUiText(validateState)}
                      </span>
                    </div>
                    {validateResult?.requestId && (
                      <div className="result-detail">请求 ID：<code>{validateResult.requestId}</code></div>
                    )}
                    {validateResult?.error?.message && (
                      <div className="result-detail error-text">
                        {validateResult.error.code ? `${validateResult.error.code}: ` : ''}
                        {validateResult.error.message}
                      </div>
                    )}
                  </div>

                  <div className="result-block">
                    <div className="result-row">
                      <span className="result-label">发送结果</span>
                      <span className={`result-badge result-badge-${sendState}`}>
                        {formatUiText(sendState)}
                      </span>
                    </div>
                    {sendResult?.requestId && (
                      <div className="result-detail">请求 ID：<code>{sendResult.requestId}</code></div>
                    )}
                    {sendResult?.stamp && (
                      <div className="result-detail">时间戳：<code>{formatStamp(sendResult.stamp)}</code></div>
                    )}
                    {sendResult?.error?.message && (
                      <div className="result-detail error-text">
                        {sendResult.error.code ? `${sendResult.error.code}: ` : ''}
                        {sendResult.error.message}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>

          <div className="card">
            <h3 className="card-title">启动机器人</h3>
            <form className="control-form" onSubmit={handleRobotStartSubmit}>
              <div className="form-row">
                <div className="form-group" style={{ flex: 1 }}>
                  <label>机器人名称</label>
                  <select
                    value={robotCmd.name}
                    onChange={(event) => setRobotCmd({ ...robotCmd, name: event.target.value })}
                    required
                  >
                    <option value="M1">M1 机器人</option>
                  </select>
                </div>
              </div>
              <div className="form-row" style={{ gap: '8px' }}>
                <button type="submit" className="btn-primary" disabled={status !== 'connected'}>
                  启动
                </button>
                <button
                  type="button"
                  className="btn-primary"
                  style={{ backgroundColor: '#dc2626' }}
                  disabled={status !== 'connected'}
                  onClick={handleRobotStopSubmit}
                >
                  关闭
                </button>
              </div>
            </form>
            {robotResult && (
              <div className="result-block" style={{ marginTop: '12px' }}>
                <div className="result-row">
                  <span className="result-label">操作结果</span>
                  <span className={`result-badge result-badge-${robotResult.status}`}>
                    {robotResult.status === 'accepted' ? '已启动' : robotResult.status === 'stopped' ? '已关闭' : '失败'}
                  </span>
                </div>
                {robotResult.requestId && (
                  <div className="result-detail">请求 ID：<code>{robotResult.requestId}</code></div>
                )}
                {robotResult.error?.message && (
                  <div className="result-detail error-text">
                    {robotResult.error.code ? `${robotResult.error.code}: ` : ''}
                    {robotResult.error.message}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="card">
            <h3 className="card-title">策略控制</h3>
            <form className="control-form" onSubmit={handlePolicySubmit}>
              <div className="form-row">
                <div className="form-group" style={{ flex: 1.5 }}>
                  <label>策略名称</label>
                  <select
                    value={policyCmd.name}
                    onChange={(event) => setPolicyCmd({ ...policyCmd, name: event.target.value })}
                    required
                  >
                    <option value="default">默认（default）</option>
                    <option value="default_lock">默认锁定（default_lock）</option>
                    <option value="stand">站立（stand）</option>
                    <option value="walk">行走（walk）</option>
                  </select>
                </div>
                <div className="form-group" style={{ flex: 1 }}>
                  <label>上下文（可选）</label>
                  <input
                    type="text"
                    placeholder="可留空"
                    value={policyCmd.context}
                    onChange={(event) => setPolicyCmd({ ...policyCmd, context: event.target.value })}
                  />
                </div>
              </div>
              <button type="submit" className="btn-primary" disabled={status !== 'connected'}>
                切换策略
              </button>
            </form>
          </div>

          <div className="card">
            <h3 className="card-title">步态速度</h3>
            <p className="card-subtitle">精确输入 · 后端持续发送</p>
            <div className="control-form">
              <div className="walk-status-grid">
                <div className="walk-status-item">
                  <span className="walk-status-label">连接状态</span>
                  <span className={`walk-status-value walk-status-value-${status}`}>{formatUiText(status)}</span>
                </div>
                <div className="walk-status-item">
                  <span className="walk-status-label">当前策略</span>
                  <span className="walk-status-value">{controlState.currentPolicy || '—'}</span>
                </div>
                <div className="walk-status-item">
                  <span className="walk-status-label">Walk 可用</span>
                  <span className="walk-status-value">
                    {healthStatus === 'ready' ? (controlState.walkEnabled ? '是' : '否') : '未知'}
                  </span>
                </div>
                <div className="walk-status-item">
                  <span className="walk-status-label">当前模式</span>
                  <span className="walk-status-value">{formatUiText(displayedWalkMode)}</span>
                </div>
              </div>
              {healthError && (
                <div className="result-detail error-text">无法获取后端状态：{healthError}</div>
              )}
              <div className="form-row">
                <div className="form-group">
                  <label>Vx (m/s)</label>
                  <input
                    type="number"
                    step="0.05"
                    value={walkCmd.vx}
                    onChange={(event) => setWalkCmd({ ...walkCmd, vx: event.target.value })}
                  />
                </div>
                <div className="form-group">
                  <label>Vy (m/s)</label>
                  <input
                    type="number"
                    step="0.05"
                    value={walkCmd.vy}
                    onChange={(event) => setWalkCmd({ ...walkCmd, vy: event.target.value })}
                  />
                </div>
                <div className="form-group">
                  <label>Vz (rad/s)</label>
                  <input
                    type="number"
                    step="0.05"
                    value={walkCmd.vz}
                    onChange={(event) => setWalkCmd({ ...walkCmd, vz: event.target.value })}
                  />
                </div>
              </div>
              {walkInputError && <div className="error-text">{walkInputError}</div>}
              <div className="action-row">
                <button
                  type="button"
                  className="btn-primary"
                  disabled={status !== 'connected'}
                  onClick={handleWalkSendOnce}
                >
                  单次发送
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={!canStartContinuous}
                  onClick={handleWalkStartContinuous}
                >
                  开始持续
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={!canStopWalk}
                  onClick={handleWalkStop}
                >
                  停止
                </button>
              </div>
              <div className="result-block walk-result-block">
                <div className="result-row">
                  <span className="result-label">最近一次 Walk 结果</span>
                  <span className={`result-badge result-badge-${walkResult?.status || 'idle'}`}>
                    {formatUiText(walkResult?.status || 'idle')}
                  </span>
                </div>
                {walkResult?.requestId ? (
                  <>
                    <div className="result-detail">请求 ID：<code>{walkResult.requestId}</code></div>
                    {walkResult.mode && <div className="result-detail">模式：<code>{formatUiText(walkResult.mode)}</code></div>}
                    {walkResult.walkVelocity && (
                      <div className="result-detail">速度：<code>{formatWalkVelocity(walkResult.walkVelocity)}</code></div>
                    )}
                    {typeof walkResult.holdActive === 'boolean' && (
                      <div className="result-detail">持续激活：<code>{walkResult.holdActive ? '是' : '否'}</code></div>
                    )}
                    {walkResult.timeoutSec !== null && (
                      <div className="result-detail">超时时间：<code>{walkResult.timeoutSec}</code></div>
                    )}
                    {walkResult.error?.message && (
                      <div className="result-detail error-text">
                        {walkResult.error.code ? `${walkResult.error.code}: ` : ''}
                        {walkResult.error.message}
                      </div>
                    )}
                  </>
                ) : (
                  <div className="result-detail">还没有发送 Walk 命令。</div>
                )}
              </div>
            </div>
          </div>
        </div>
          </>
        ) : (
          <ObserveWorkspace />
        )}

      </main>
      <AgentChat />
    </div>
  );
}

export default App;
