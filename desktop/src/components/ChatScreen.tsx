import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiClientError,
  ApprovalItem,
  AuthTokens,
  ChatMessageItem,
  Conversation,
  WsServerEvent,
  activateEmergencyStop,
  approveTask,
  cancelTask,
  createConversation,
  createTask,
  getWsBase,
  listConversations,
  listMessages,
  listPendingApprovals,
  rejectTask,
  requestWsTicket,
  resumeEmergencyStop
} from "../api/client";
import { ApprovalModal } from "./ApprovalModal";

interface ChatScreenProps {
  auth: AuthTokens;
  onLogout: () => Promise<void>;
}

type LanguageHint = "auto" | "hi" | "en" | "hi-Latn";

export function ChatScreen({ auth, onLogout }: ChatScreenProps) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [streamingContent, setStreamingContent] = useState<string>("");
  const [input, setInput] = useState("");
  const [languageHint, setLanguageHint] = useState<LanguageHint>("auto");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [wsState, setWsState] = useState<"connecting" | "connected" | "offline">("connecting");
  const [error, setError] = useState<string | null>(null);
  const [pendingApproval, setPendingApproval] = useState<ApprovalItem | null>(null);
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [approvalMismatch, setApprovalMismatch] = useState(false);
  const [estopActive, setEstopActive] = useState(false);
  const [estopBusy, setEstopBusy] = useState(false);
  const [taskStatusNote, setTaskStatusNote] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const lastEventIdRef = useRef<string | null>(null);

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      let items = await listConversations(auth.access_token);
      if (items.length === 0) {
        const created = await createConversation(auth.access_token, "General Chat");
        items = [created];
      }
      setConversations(items);
      setActiveConvId((prev) => prev ?? items[0].id);
      try {
        const pending = await listPendingApprovals(auth.access_token);
        if (pending.length > 0) setPendingApproval(pending[0]);
      } catch {
        // Ignore if approvals endpoint is unavailable in lightweight test mocks
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load conversations");
    } finally {
      setLoading(false);
    }
  }, [auth.access_token]);

  useEffect(() => {
    void loadInitial();
  }, [loadInitial]);

  useEffect(() => {
    if (!activeConvId) return;
    let cancelled = false;
    void (async () => {
      try {
        const rows = await listMessages(auth.access_token, activeConvId);
        if (!cancelled) setMessages(rows);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load messages");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activeConvId, auth.access_token]);

  const connectWs = useCallback(async () => {
    setWsState("connecting");
    try {
      const ticket = await requestWsTicket(auth.access_token);
      const lastParam = lastEventIdRef.current
        ? `&last_event_id=${encodeURIComponent(lastEventIdRef.current)}`
        : "";
      const ws = new WebSocket(
        `${getWsBase()}/ws/v1/session?ticket=${encodeURIComponent(ticket)}${lastParam}`
      );
      wsRef.current = ws;

      ws.onopen = () => {
        setWsState("connected");
      };

      ws.onmessage = (event: MessageEvent<string>) => {
        const data = JSON.parse(event.data) as WsServerEvent;
        if (data.event_id) {
          lastEventIdRef.current = data.event_id;
        }
        if (data.type === "message.delta") {
          const delta = typeof data.payload.delta === "string" ? data.payload.delta : "";
          const done = data.payload.done === true;
          const msgId =
            typeof data.payload.message_id === "string" ? data.payload.message_id : data.event_id;
          const lang =
            typeof data.payload.language === "string" ? data.payload.language : "en";

          setStreamingContent((prev) => {
            const next = prev + delta;
            if (done) {
              setMessages((curr) => [
                ...curr,
                {
                  id: msgId,
                  conversation_id: data.conversation_id ?? activeConvId ?? "",
                  role: "assistant",
                  content: next,
                  language: lang,
                  created_at: data.timestamp
                }
              ]);
              setSending(false);
              return "";
            }
            return next;
          });
        } else if (data.type === "approval.required") {
          const item = data.payload as unknown as ApprovalItem;
          if (item && item.id) {
            setPendingApproval(item);
            setApprovalMismatch(false);
          }
        } else if (data.type === "approval.decided") {
          const decidedId = typeof data.payload.approval_id === "string" ? data.payload.approval_id : "";
          setPendingApproval((curr) => (curr && curr.id === decidedId ? null : curr));
        } else if (data.type === "task.updated") {
          const status = typeof data.payload.status === "string" ? data.payload.status : "";
          if (status) {
            setTaskStatusNote(`Task status: ${status}`);
          }
        } else if (data.type === "emergency_stop.changed") {
          setEstopActive(data.payload.active === true);
        } else if (data.type === "error") {
          const msg =
            typeof data.payload.message === "string" ? data.payload.message : "Stream error";
          setError(msg);
          setSending(false);
          setStreamingContent("");
        }
      };

      ws.onclose = () => {
        setWsState("offline");
      };
      ws.onerror = () => {
        setWsState("offline");
      };
    } catch {
      setWsState("offline");
    }
  }, [activeConvId, auth.access_token]);

  useEffect(() => {
    void connectWs();
    return () => {
      wsRef.current?.close();
    };
  }, [connectWs]);

  const handleNewConversation = async () => {
    try {
      const conv = await createConversation(
        auth.access_token,
        `Chat ${conversations.length + 1}`
      );
      setConversations((prev) => [conv, ...prev]);
      setActiveConvId(conv.id);
      setMessages([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create conversation");
    }
  };

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault();
    const content = input.trim();
    if (!content || !activeConvId || sending) return;
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      setError("WebSocket offline — reconnect before sending.");
      return;
    }

    const clientMessageId = crypto.randomUUID();
    setMessages((prev) => [
      ...prev,
      {
        id: clientMessageId,
        conversation_id: activeConvId,
        role: "user",
        content,
        language: languageHint,
        created_at: new Date().toISOString()
      }
    ]);
    setInput("");
    setError(null);
    setSending(true);
    setStreamingContent("");

    wsRef.current.send(
      JSON.stringify({
        type: "message.create",
        conversation_id: activeConvId,
        payload: {
          client_message_id: clientMessageId,
          content,
          input_mode: "text",
          language_hint: languageHint
        }
      })
    );
  };

  const handleRunTask = async () => {
    const goal = input.trim();
    if (!goal || approvalBusy) return;
    setError(null);
    setTaskStatusNote(null);
    setApprovalMismatch(false);
    try {
      const task = await createTask(auth.access_token, goal, activeConvId ?? undefined);
      setInput("");
      setTaskStatusNote(`Task status: ${task.status}`);
      if (task.pending_approval) {
        setPendingApproval(task.pending_approval);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Task request failed");
    }
  };

  const handleApprove = async () => {
    if (!pendingApproval || approvalBusy) return;
    setApprovalBusy(true);
    setError(null);
    try {
      const updated = await approveTask(
        auth.access_token,
        pendingApproval.task_id,
        pendingApproval.id,
        pendingApproval.args_hash
      );
      setPendingApproval(null);
      setApprovalMismatch(false);
      setTaskStatusNote(`Task status: ${updated.status}`);
    } catch (err) {
      if (err instanceof ApiClientError && err.code === "APPROVAL_MISMATCH") {
        setApprovalMismatch(true);
      } else {
        setError(err instanceof Error ? err.message : "Approval failed");
      }
    } finally {
      setApprovalBusy(false);
    }
  };

  const handleReject = async () => {
    if (!pendingApproval || approvalBusy) return;
    setApprovalBusy(true);
    try {
      const updated = await rejectTask(
        auth.access_token,
        pendingApproval.task_id,
        pendingApproval.id,
        pendingApproval.args_hash
      );
      setPendingApproval(null);
      setTaskStatusNote(`Task status: ${updated.status}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reject failed");
    } finally {
      setApprovalBusy(false);
    }
  };

  const handleCancelTask = async () => {
    if (!pendingApproval || approvalBusy) return;
    setApprovalBusy(true);
    try {
      const updated = await cancelTask(auth.access_token, pendingApproval.task_id);
      setPendingApproval(null);
      setTaskStatusNote(`Task status: ${updated.status}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancel failed");
    } finally {
      setApprovalBusy(false);
    }
  };

  const handleToggleEmergencyStop = async () => {
    if (estopBusy) return;
    setEstopBusy(true);
    setError(null);
    try {
      if (estopActive) {
        const res = await resumeEmergencyStop(auth.access_token);
        setEstopActive(res.active);
      } else {
        const res = await activateEmergencyStop(auth.access_token);
        setEstopActive(res.active);
        setPendingApproval(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Emergency stop action failed");
    } finally {
      setEstopBusy(false);
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateRows: "auto 1fr", height: "100%" }}>
      <header className="shell-header">
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
          <strong style={{ color: "var(--accent-primary)", letterSpacing: "0.08em" }}>
            JARVIS
          </strong>
          <span className="badge" aria-label="Stream connection status">
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: "50%",
                backgroundColor:
                  wsState === "connected"
                    ? "var(--success)"
                    : wsState === "connecting"
                      ? "var(--warning)"
                      : "var(--danger)"
              }}
            />
            {wsState === "connected"
              ? "Cloud Connected"
              : wsState === "connecting"
                ? "Connecting..."
                : "Offline"}
          </span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
          <button
            type="button"
            className="btn"
            disabled={estopBusy}
            onClick={() => void handleToggleEmergencyStop()}
            style={{
              borderColor: "var(--danger)",
              color: estopActive ? "#fff" : "var(--danger)",
              backgroundColor: estopActive ? "var(--danger)" : "transparent"
            }}
          >
            {estopActive ? "STOP ACTIVE — Resume" : "Emergency Stop"}
          </button>
          <button type="button" className="btn" onClick={() => void onLogout()}>
            Sign out
          </button>
        </div>
      </header>

      <div style={{ display: "grid", gridTemplateColumns: "240px 1fr", minHeight: 0 }}>
        <aside
          aria-label="Conversations"
          style={{
            backgroundColor: "var(--surface)",
            borderRight: "1px solid var(--border)",
            padding: "1rem",
            display: "flex",
            flexDirection: "column",
            gap: "0.75rem",
            overflowY: "auto"
          }}
        >
          <button type="button" className="btn btn-primary" onClick={handleNewConversation}>
            + New Chat
          </button>
          {conversations.map((conv) => (
            <button
              key={conv.id}
              type="button"
              className="btn"
              onClick={() => setActiveConvId(conv.id)}
              style={{
                textAlign: "left",
                borderColor:
                  conv.id === activeConvId ? "var(--accent-primary)" : "var(--border)"
              }}
            >
              {conv.title}
            </button>
          ))}
        </aside>

        <main style={{ display: "grid", gridTemplateRows: "1fr auto", minHeight: 0 }}>
          <section
            aria-label="Chat messages"
            aria-live="polite"
            style={{
              padding: "1.25rem",
              overflowY: "auto",
              display: "flex",
              flexDirection: "column",
              gap: "0.75rem"
            }}
          >
            {loading && <p style={{ color: "var(--text-secondary)" }}>Loading chats...</p>}
            {!loading && messages.length === 0 && !streamingContent && (
              <p style={{ color: "var(--text-muted)" }}>
                Ask JARVIS anything in English, हिन्दी (Devanagari), or Hinglish.
              </p>
            )}
            {messages.map((m) => (
              <article
                key={m.id}
                style={{
                  alignSelf: m.role === "user" ? "flex-end" : "flex-start",
                  maxWidth: "72%",
                  padding: "0.75rem 1rem",
                  borderRadius: "0.75rem",
                  border: "1px solid var(--border)",
                  backgroundColor:
                    m.role === "user" ? "var(--elevated)" : "var(--surface)"
                }}
              >
                <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                  {m.role === "user" ? "You" : "JARVIS"} • {m.language}
                </div>
                <div style={{ whiteSpace: "pre-wrap" }}>{m.content}</div>
              </article>
            ))}
            {streamingContent && (
              <article
                style={{
                  alignSelf: "flex-start",
                  maxWidth: "72%",
                  padding: "0.75rem 1rem",
                  borderRadius: "0.75rem",
                  border: "1px solid var(--accent-primary)",
                  backgroundColor: "var(--surface)"
                }}
              >
                <div style={{ fontSize: "0.75rem", color: "var(--accent-primary)" }}>
                  JARVIS • streaming...
                </div>
                <div style={{ whiteSpace: "pre-wrap" }}>{streamingContent}</div>
              </article>
            )}
          </section>

          <form
            onSubmit={handleSend}
            style={{
              padding: "1rem 1.25rem",
              borderTop: "1px solid var(--border)",
              backgroundColor: "var(--surface)",
              display: "grid",
              gap: "0.65rem"
            }}
          >
            {taskStatusNote && (
              <div style={{ color: "var(--text-secondary)", fontSize: "0.85rem" }}>
                {taskStatusNote}
              </div>
            )}
            {error && (
              <div role="alert" style={{ color: "var(--danger)", fontSize: "0.875rem" }}>
                {error}
                {wsState === "offline" && (
                  <button
                    type="button"
                    className="btn"
                    style={{ marginLeft: "0.75rem" }}
                    onClick={() => void connectWs()}
                  >
                    Reconnect
                  </button>
                )}
              </div>
            )}
            <div style={{ display: "flex", gap: "0.65rem" }}>
              <label htmlFor="lang-select" style={{ position: "absolute", left: "-9999px" }}>
                Response language
              </label>
              <select
                id="lang-select"
                className="input"
                style={{ width: "140px" }}
                value={languageHint}
                onChange={(e) => setLanguageHint(e.target.value as LanguageHint)}
              >
                <option value="auto">Auto</option>
                <option value="en">English</option>
                <option value="hi">हिन्दी (hi)</option>
                <option value="hi-Latn">Hinglish</option>
              </select>
              <input
                className="input"
                aria-label="Message input"
                placeholder="Type a message in Hindi, English, or Hinglish..."
                value={input}
                onChange={(e) => setInput(e.target.value)}
              />
              <button
                className="btn"
                type="button"
                disabled={!input.trim()}
                onClick={() => void handleRunTask()}
              >
                Run Action
              </button>
              <button className="btn btn-primary" type="submit" disabled={sending || !input.trim()}>
                {sending ? "Streaming..." : "Send"}
              </button>
            </div>
          </form>
        </main>
      </div>
      {pendingApproval && (
        <ApprovalModal
          approval={pendingApproval}
          busy={approvalBusy}
          mismatchWarning={approvalMismatch}
          onApprove={() => void handleApprove()}
          onReject={() => void handleReject()}
          onCancelTask={() => void handleCancelTask()}
        />
      )}
    </div>
  );
}
