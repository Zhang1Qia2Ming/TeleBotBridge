import { useState } from 'react';

export function ChatBubble({ message, isStreaming }) {
  const { role, content, args, done } = message;
  const [expanded, setExpanded] = useState(false);

  if (role === 'reasoning') {
    return (
      <div className="agent-reasoning">
        <button
          type="button"
          className="agent-reasoning-toggle"
          onClick={() => setExpanded(e => !e)}
        >
          <span className="agent-reasoning-chevron">{expanded ? '▾' : '▸'}</span>
          <span>思考过程</span>
          {!done && <span className="agent-cursor" style={{ marginLeft: '0.3rem' }}>▌</span>}
        </button>
        {expanded && (
          <div className="agent-reasoning-body">{content}</div>
        )}
      </div>
    );
  }

  if (role === 'tool') {
    const argsStr = args ? JSON.stringify(args) : '';
    return (
      <div className="agent-bubble-tool">
        <span className="agent-tool-icon">🔧</span>
        <span className="agent-tool-name">{content}</span>
        {argsStr && <span className="agent-tool-args">{argsStr}</span>}
      </div>
    );
  }

  if (role === 'error') {
    return (
      <div className="agent-bubble-error">
        <span>{content}</span>
      </div>
    );
  }

  if (role === 'user') {
    return (
      <div className="agent-bubble-row agent-bubble-row-user">
        <div className="agent-bubble agent-bubble-user">{content}</div>
      </div>
    );
  }

  // assistant
  return (
    <div className="agent-bubble-row agent-bubble-row-assistant">
      <div className="agent-bubble agent-bubble-assistant">
        {content}
        {isStreaming && <span className="agent-cursor">▌</span>}
      </div>
    </div>
  );
}
