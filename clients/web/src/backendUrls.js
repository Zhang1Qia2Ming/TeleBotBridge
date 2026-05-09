const WS_PROTOCOL = window.location.protocol === 'https:' ? 'wss' : 'ws';

function trimEnv(value) {
  return typeof value === 'string' ? value.trim() : '';
}

function getDevBackendHost() {
  return trimEnv(import.meta.env.VITE_BACKEND_HOST) || window.location.hostname;
}

function getDevBackendPort() {
  return trimEnv(import.meta.env.VITE_BACKEND_PORT) || '8000';
}

function getDevWsOrigin() {
  const explicitOrigin = trimEnv(import.meta.env.VITE_BACKEND_WS_ORIGIN);
  if (explicitOrigin) {
    return explicitOrigin;
  }
  return `${WS_PROTOCOL}://${getDevBackendHost()}:${getDevBackendPort()}`;
}

export const HTTP_API_BASE = '';
export const WS_API_BASE = import.meta.env.DEV ? getDevWsOrigin() : `${WS_PROTOCOL}://${window.location.host}`;

export function getWsUrl(path) {
  return `${WS_API_BASE}${path}`;
}

function getAgentWsPort() {
  return trimEnv(import.meta.env.VITE_AGENT_WS_PORT) || '8765';
}

export const AGENT_WS_URL = import.meta.env.DEV
  ? `${WS_PROTOCOL}://${getDevBackendHost()}:${getAgentWsPort()}`
  : `${WS_PROTOCOL}://${window.location.hostname}:8765`;
