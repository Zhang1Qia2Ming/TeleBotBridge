import { useState, useEffect, useRef, useCallback } from 'react';

function appendDelta(messages, content) {
  if (messages.length === 0 || messages[messages.length - 1].role !== 'assistant') {
    return [...messages, { role: 'assistant', content }];
  }
  const updated = [...messages];
  updated[updated.length - 1] = {
    ...updated[updated.length - 1],
    content: updated[updated.length - 1].content + content,
  };
  return updated;
}

function appendReasoningDelta(messages, content) {
  const idx = messages.findLastIndex(m => m.role === 'reasoning' && !m.done);
  if (idx === -1) return messages;
  const updated = [...messages];
  updated[idx] = { ...updated[idx], content: updated[idx].content + content };
  return updated;
}

function finishReasoning(messages) {
  const idx = messages.findLastIndex(m => m.role === 'reasoning' && !m.done);
  if (idx === -1) return messages;
  const updated = [...messages];
  updated[idx] = { ...updated[idx], done: true };
  return updated;
}

export function useAgentSocket(url) {
  const [status, setStatus] = useState('connecting');
  const [messages, setMessages] = useState([]);
  const [streaming, setStreaming] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [sessionId, setSessionId] = useState(null);
  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const streamingRef = useRef(false);

  useEffect(() => {
    streamingRef.current = streaming;
  }, [streaming]);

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
          if (data.type === 'reasoning_start') {
            setMessages(prev => [...prev, { role: 'reasoning', content: '', done: false }]);
          } else if (data.type === 'reasoning_delta') {
            setMessages(prev => appendReasoningDelta(prev, data.content));
          } else if (data.type === 'reasoning_end') {
            setMessages(prev => finishReasoning(prev));
          } else if (data.type === 'stream_delta') {
            setMessages(prev => appendDelta(prev, data.content));
          } else if (data.type === 'cancelled') {
            setStreaming(false);
            setCancelling(false);
          } else if (data.type === 'stream_end') {
            setStreaming(false);
            setCancelling(false);
            if (data.session_id) setSessionId(data.session_id);
          } else if (data.type === 'tool_use') {
            setMessages(prev => [
              ...prev,
              { role: 'tool', content: data.tool_name, args: data.args },
            ]);
          } else if (data.type === 'error') {
            setStreaming(false);
            setMessages(prev => [...prev, { role: 'error', content: data.message }]);
          }
        } catch (err) {
          console.error('Agent socket parse error:', err);
        }
      };

      ws.onclose = () => {
        setStatus('disconnected');
        setStreaming(false);
        setCancelling(false);
        if (disposed) return;
        reconnectTimerRef.current = window.setTimeout(() => {
          if (!disposed) {
            setStatus('connecting');
            openSocket();
          }
        }, 3000);
      };

      ws.onerror = (err) => {
        console.error('Agent socket error:', err);
      };
    };

    openSocket();

    return () => {
      disposed = true;
      if (reconnectTimerRef.current) window.clearTimeout(reconnectTimerRef.current);
      if (wsRef.current) wsRef.current.close();
    };
  }, [url]);

  const sendChat = useCallback((text) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return false;
    if (streamingRef.current) return false;
    setMessages(prev => [...prev, { role: 'user', content: text }]);
    setStreaming(true);
    wsRef.current.send(JSON.stringify({ type: 'chat', text }));
    return true;
  }, []);

  const cancelChat = useCallback(() => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
    if (!streamingRef.current) return;
    setCancelling(true);
    wsRef.current.send(JSON.stringify({ type: 'cancel' }));
  }, []);

  const clearMessages = useCallback(() => {
    setMessages([]);
    setSessionId(null);
  }, []);

  return { status, messages, streaming, cancelling, sessionId, sendChat, cancelChat, clearMessages };
}
