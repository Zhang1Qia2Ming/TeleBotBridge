import { useState, useEffect, useRef, useCallback } from 'react';
import { useAgentSocket } from '../../hooks/useAgentSocket';
import { AGENT_WS_URL } from '../../backendUrls';
import { ChatBubble } from './ChatBubble';

const STATUS_LABEL = {
  connected: '已连接',
  connecting: '连接中',
  disconnected: '未连接',
};

export function AgentChat() {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState('');
  const { status, messages, streaming, cancelling, sessionId, sendChat, cancelChat, clearMessages } = useAgentSocket(AGENT_WS_URL);
  const bottomRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (open && bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, open]);

  useEffect(() => {
    if (open && !streaming && inputRef.current) {
      inputRef.current.focus();
    }
  }, [open, streaming]);

  const handleSend = useCallback(() => {
    const text = input.trim();
    if (!text || streaming) return;
    if (sendChat(text)) {
      setInput('');
    }
  }, [input, streaming, sendChat]);

  const handleKeyDown = useCallback((e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  }, [handleSend]);

  const lastIdx = messages.length - 1;

  return (
    <>
      {open && (
        <div className="agent-dialog">
          <div className="agent-dialog-header">
            <div className="agent-dialog-title">
              <span>AI 助手</span>
              {sessionId && (
                <span className="agent-session-id" title={sessionId}>
                  #{sessionId.slice(0, 8)}
                </span>
              )}
            </div>
            <div className="agent-dialog-header-right">
              <div className="agent-status">
                <div className={`agent-status-dot agent-status-dot-${status}`} />
                <span>{STATUS_LABEL[status] ?? status}</span>
              </div>
              <button
                type="button"
                className="agent-close-btn"
                onClick={() => setOpen(false)}
                aria-label="关闭"
              >
                ✕
              </button>
            </div>
          </div>

          <div className="agent-messages">
            {messages.length === 0 && (
              <div className="agent-empty">发送消息开始对话</div>
            )}
            {messages.map((msg, i) => (
              <ChatBubble
                key={i}
                message={msg}
                isStreaming={streaming && i === lastIdx && msg.role === 'assistant'}
              />
            ))}
            <div ref={bottomRef} />
          </div>

          <div className="agent-input-area">
            <textarea
              ref={inputRef}
              className="agent-input"
              placeholder="输入消息…"
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={streaming || status !== 'connected'}
              rows={2}
            />
            <div className="agent-input-actions">
              <button
                type="button"
                className="agent-voice-btn"
                disabled
                title="语音输入（暂未开放）"
              >
                🎤
              </button>
              {streaming ? (
                <button
                  type="button"
                  className={`agent-stop-btn${cancelling ? ' agent-stop-btn-cancelling' : ''}`}
                  onClick={cancelChat}
                  disabled={cancelling}
                >
                  {cancelling ? '中断中…' : '■ 停止'}
                </button>
              ) : (
                <button
                  type="button"
                  className="agent-send-btn"
                  onClick={handleSend}
                  disabled={!input.trim() || status !== 'connected'}
                >
                  发送
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      <button
        type="button"
        className={`agent-fab ${open ? 'agent-fab-active' : ''}`}
        onClick={() => setOpen(o => !o)}
        title="AI 助手"
        aria-label="AI 助手"
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="8" r="4" />
          <path d="M8 14h8a4 4 0 0 1 4 4v1H4v-1a4 4 0 0 1 4-4z" />
          <line x1="12" y1="2" x2="12" y2="4" />
          <line x1="6" y1="4" x2="8" y2="6" />
          <line x1="18" y1="4" x2="16" y2="6" />
        </svg>
      </button>
    </>
  );
}
