import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link, useLocation } from 'react-router-dom';
import { Bot, Copy, MessageCircle, Minus, Plus, Send, X, ChevronUp } from 'lucide-react';
import { useAuth } from '../../auth/AuthContext.jsx';
import { apiClient, hasBackendSession } from '../../api/client.js';
import { activeChatDashboard, chatIdentity, SafeMarkdown, safeDashboardLink } from './chatbotUtils.jsx';
import './chatbot.css';

const LIMIT = 600;

function AssistantAnswer({ response, dashboard }) {
  const [copyState, setCopyState] = useState('');
  async function copy() {
    const metrics = (response.statistics || []).map(item => `${item.label}: ${item.value}`).join('\n');
    const table = response.table ? [response.table.columns.join('\t'), ...response.table.rows.map(row => row.join('\t'))].join('\n') : '';
    try {
      await navigator.clipboard.writeText([response.answer, metrics, table].filter(Boolean).join('\n\n'));
      setCopyState('Copied');
    } catch {
      setCopyState('Copy unavailable');
    }
  }
  return <div className="hrms-chat-answer">
    <SafeMarkdown text={response.answer} />
    {!!response.statistics?.length && <dl className="hrms-chat-stats">{response.statistics.map((item, i) =>
      <div key={i}><dt>{item.label}</dt><dd>{String(item.value)}</dd></div>)}</dl>}
    {response.table && <div className="hrms-chat-table-wrap"><table><thead><tr>{response.table.columns.map((cell, i) => <th scope="col" key={i}>{cell}</th>)}</tr></thead>
      <tbody>{response.table.rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell == null ? '—' : String(cell)}</td>)}</tr>)}</tbody></table>
      {!response.table.rows.length && <div className="hrms-chat-muted">No matching records.</div>}</div>}
    {!!response.sources?.length && <details className="hrms-chat-sources"><summary>Sources</summary><ul>{response.sources.map((source, i) => <li key={i}><strong>{source.label}</strong> — {source.description}</li>)}</ul></details>}
    {response.links?.filter(link => safeDashboardLink(link.path, dashboard)).map(link => <Link className="hrms-chat-link" to={link.path} key={link.path}>{link.label} →</Link>)}
    {response.notice && <div className="hrms-chat-muted">{response.notice}</div>}
    <div className="hrms-chat-copy"><button type="button" onClick={copy} aria-label="Copy response"><Copy size={14} /> Copy</button><span role="status">{copyState}</span></div>
  </div>;
}

function ChatPanel({ dashboard }) {
  const [context, setContext] = useState(null);
  const [contextError, setContextError] = useState('');
  const [loadKey, setLoadKey] = useState(0);
  const [open, setOpen] = useState(false);
  const [minimized, setMinimized] = useState(false);
  const [messages, setMessages] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const [message, setMessage] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const conversation = useRef(null);
  const activeRequest = useRef(null);
  const logRef = useRef(null);
  const inputRef = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    setContextError('');
    apiClient.get(`/v1/chatbot/context?dashboard=${encodeURIComponent(dashboard)}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) { setContext(value); setSuggestions(value.suggested_questions || []); } })
      .catch(err => { if (!controller.signal.aborted && err.status !== 401 && err.status !== 403) setContextError('The assistant is temporarily unavailable. Retry to connect.'); });
    return () => controller.abort();
  }, [dashboard, loadKey]);
  useEffect(() => () => activeRequest.current?.abort(), []);
  useEffect(() => { if (open && !minimized) inputRef.current?.focus(); }, [open, minimized]);
  useEffect(() => { if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight; }, [messages, pending, open, minimized]);

  function reset() {
    activeRequest.current?.abort();
    activeRequest.current = null;
    conversation.current = null;
    setMessages([]); setMessage(''); setError(''); setPending(false); setSuggestions(context?.suggested_questions || []);
    inputRef.current?.focus();
  }

  async function send(value) {
    const text = value.trim();
    if (!text || text.length > LIMIT || pending || !context?.enabled || activeRequest.current) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    setMessages(previous => [...previous, { type: 'user', text }]);
    setMessage(''); setPending(true); setError('');
    try {
      const response = await apiClient.post('/v1/chatbot/chat', { dashboard, message: text, context_token: conversation.current },
        { signal: controller.signal, notifyMutation: false });
      if (controller.signal.aborted || activeRequest.current !== controller) return;
      conversation.current = response.context_token || conversation.current;
      setMessages(previous => [...previous, { type: 'assistant', response }]);
      setSuggestions(response.suggested_questions || []);
    } catch (err) {
      if (controller.signal.aborted || activeRequest.current !== controller) return;
      const code = err.data?.code;
      if (err.status === 401 || err.status === 403) {
        conversation.current = null;
        if (code === 'CHATBOT_CONTEXT_INVALID' || err.status === 401 || code === 'CHATBOT_ACCOUNT_RESTRICTED' || code === 'CHATBOT_DASHBOARD_DENIED' || code === 'CHATBOT_PERMISSION_DENIED' || code === 'CHATBOT_IDENTITY_REQUIRED') {
          setMessages([]);
        }
      }
      setError(err.status && err.message ? err.message : 'The assistant could not connect. Try again.');
      setMessage(text);
    } finally {
      if (activeRequest.current === controller) { activeRequest.current = null; setPending(false); }
    }
  }

  if ((!context && !contextError) || context?.enabled === false) return null;
  const show = open && !minimized;
  return createPortal(<div className="hrms-chat-root">
    {!open && <button className="hrms-chat-launcher" type="button" onClick={() => { setOpen(true); setMinimized(false); }} aria-label="Open HRMS assistant" title="HRMS assistant"><MessageCircle size={25} /><span>Ask HRMS</span></button>}
    {open && <section className={`hrms-chat-panel${minimized ? ' hrms-chat-minimized' : ''}`} role="region" aria-label="HRMS assistant">
      <header className="hrms-chat-header"><span className="hrms-chat-bot"><Bot size={22} /></span><div><h2>HRMS Assistant</h2><p>Authorized workspace data</p></div><div className="hrms-chat-actions">
        <button type="button" aria-label="New conversation" title="New conversation" onClick={reset}><Plus size={19} /></button>
        <button type="button" aria-label={minimized ? 'Expand assistant' : 'Minimize assistant'} title={minimized ? 'Expand' : 'Minimize'} onClick={() => setMinimized(value => !value)}>{minimized ? <ChevronUp size={18} /> : <Minus size={18} />}</button>
        <button type="button" aria-label="Close assistant" title="Close" onClick={() => setOpen(false)}><X size={20} /></button></div></header>
      {show && <><div className="hrms-chat-log" ref={logRef} role="log" aria-label="Conversation" aria-live="polite">
        {!messages.length && <div className="hrms-chat-welcome"><Bot size={24} /><p>{context?.welcome || 'Welcome to the HRMS assistant.'}</p></div>}
        {messages.map((item, i) => <div key={i} className={`hrms-chat-message hrms-chat-${item.type}`}>
          {item.type === 'user' ? <p>{item.text}</p> : <AssistantAnswer response={item.response} dashboard={dashboard} />}</div>)}
        {pending && <div role="status" className="hrms-chat-typing" aria-label="Assistant is preparing a response"><i /><i /><i /> <span>Checking authorized records</span></div>}
        {contextError && <div role="alert" className="hrms-chat-error">{contextError} <button type="button" onClick={() => setLoadKey(n => n + 1)}>Retry</button></div>}
        {error && <div role="alert" className="hrms-chat-error">{error}</div>}
      </div>
      {!pending && !!suggestions.length && <div className="hrms-chat-suggestions" aria-label="Suggested questions">{suggestions.slice(0, 5).map(value => <button key={value} type="button" onClick={() => send(value)}>{value}</button>)}</div>}
      <form className="hrms-chat-form" onSubmit={event => {event.preventDefault(); send(message);}}>
        <label className="hrms-chat-sr" htmlFor="hrms-chat-input">Ask about HRMS</label><input id="hrms-chat-input" ref={inputRef} maxLength={LIMIT} value={message} onChange={e => setMessage(e.target.value)} placeholder="Ask about your HRMS…" autoComplete="off" disabled={!context?.enabled} />
        <button type="submit" aria-label="Send question" disabled={pending || !message.trim() || !context?.enabled}><Send size={19} /></button>
      </form></>}
    </section>}
  </div>, document.body);
}

export default function DashboardChatbot() {
  const { user, loading, isAuthenticated, needsFaceEnrollment } = useAuth();
  const { pathname } = useLocation();
  const dashboard = activeChatDashboard(pathname, user);
  if (loading || !isAuthenticated || needsFaceEnrollment || !dashboard || !hasBackendSession()) return null;
  return <ChatPanel key={chatIdentity(user, dashboard)} dashboard={dashboard} />;
}
