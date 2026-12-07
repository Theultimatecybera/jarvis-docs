import { useCallback, useEffect, useRef, useState } from "react";
import {
  FlatList,
  Pressable,
  SafeAreaView,
  StyleSheet,
  Text,
  TextInput,
  View
} from "react-native";
import {
  AuthTokens,
  ChatMessageItem,
  Conversation,
  WsServerEvent,
  createConversation,
  listConversations,
  listMessages,
  requestWsTicket,
  toWsBase
} from "../api/client";
import { colors, typography } from "../theme/tokens";

interface ChatScreenProps {
  apiBase: string;
  auth: AuthTokens;
  onLogout: () => Promise<void>;
}

function generateClientMessageId(): string {
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = Math.floor(Math.random() * 16);
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function ChatScreen({ apiBase, auth, onLogout }: ChatScreenProps) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [input, setInput] = useState("");
  const [wsState, setWsState] = useState<"connecting" | "connected" | "offline">("connecting");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const lastEventIdRef = useRef<string | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        let items = await listConversations(apiBase, auth.access_token);
        if (items.length === 0) {
          const created = await createConversation(apiBase, auth.access_token, "Mobile Chat");
          items = [created];
        }
        if (active) {
          setConversations(items);
          setActiveConvId(items[0].id);
        }
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load conversations");
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [apiBase, auth.access_token]);

  useEffect(() => {
    if (!activeConvId) return;
    let active = true;
    void (async () => {
      try {
        const rows = await listMessages(apiBase, auth.access_token, activeConvId);
        if (active) setMessages(rows);
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load messages");
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [activeConvId, apiBase, auth.access_token]);

  const connectWs = useCallback(async () => {
    setWsState("connecting");
    try {
      const ticket = await requestWsTicket(apiBase, auth.access_token);
      const lastParam = lastEventIdRef.current
        ? `&last_event_id=${encodeURIComponent(lastEventIdRef.current)}`
        : "";
      const ws = new WebSocket(
        `${toWsBase(apiBase)}/ws/v1/session?ticket=${encodeURIComponent(ticket)}${lastParam}`
      );
      wsRef.current = ws;

      ws.onopen = () => setWsState("connected");
      ws.onmessage = (event) => {
        const data = JSON.parse(String(event.data)) as WsServerEvent;
        if (data.event_id) lastEventIdRef.current = data.event_id;

        if (data.type === "message.delta") {
          const delta = typeof data.payload.delta === "string" ? data.payload.delta : "";
          const done = data.payload.done === true;
          const msgId =
            typeof data.payload.message_id === "string" ? data.payload.message_id : data.event_id;
          const lang = typeof data.payload.language === "string" ? data.payload.language : "en";

          setStreamingText((prev) => {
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
        } else if (data.type === "error") {
          const msg =
            typeof data.payload.message === "string" ? data.payload.message : "Stream error";
          setError(msg);
          setSending(false);
          setStreamingText("");
        }
      };
      ws.onclose = () => setWsState("offline");
      ws.onerror = () => setWsState("offline");
    } catch {
      setWsState("offline");
    }
  }, [activeConvId, apiBase, auth.access_token]);

  useEffect(() => {
    void connectWs();
    return () => {
      wsRef.current?.close();
    };
  }, [connectWs]);

  const handleNewChat = async () => {
    try {
      const conv = await createConversation(
        apiBase,
        auth.access_token,
        `Mobile Chat ${conversations.length + 1}`
      );
      setConversations((prev) => [conv, ...prev]);
      setActiveConvId(conv.id);
      setMessages([]);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create conversation");
    }
  };

  const handleSend = () => {
    const content = input.trim();
    if (!content || !activeConvId || sending) return;
    if (!wsRef.current || wsRef.current.readyState !== 1) {
      setError("Offline — tap reconnect before sending.");
      return;
    }

    const clientMessageId = generateClientMessageId();
    setMessages((prev) => [
      ...prev,
      {
        id: clientMessageId,
        conversation_id: activeConvId,
        role: "user",
        content,
        language: "auto",
        created_at: new Date().toISOString()
      }
    ]);
    setInput("");
    setError(null);
    setSending(true);
    setStreamingText("");

    wsRef.current.send(
      JSON.stringify({
        type: "message.create",
        conversation_id: activeConvId,
        payload: {
          client_message_id: clientMessageId,
          content,
          input_mode: "text",
          language_hint: "auto"
        }
      })
    );
  };

  return (
    <SafeAreaView style={styles.container}>
      <View style={styles.header}>
        <View>
          <Text style={styles.brand}>JARVIS</Text>
          <Text style={styles.statusText}>
            {wsState === "connected"
              ? "Connected"
              : wsState === "connecting"
                ? "Connecting..."
                : "Offline"}
            {conversations[0] ? ` • ${conversations[0].title}` : ""}
          </Text>
        </View>
        <View style={styles.headerActions}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="New chat"
            style={styles.headerBtn}
            onPress={() => void handleNewChat()}
          >
            <Text style={styles.headerBtnText}>+ New</Text>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Sign out"
            style={styles.headerBtn}
            onPress={() => void onLogout()}
          >
            <Text style={styles.headerBtnText}>Sign out</Text>
          </Pressable>
        </View>
      </View>

      <FlatList
        data={messages}
        keyExtractor={(item) => item.id}
        contentContainerStyle={styles.listContent}
        ListEmptyComponent={
          <Text style={styles.emptyText}>
            Send a message in English, हिन्दी, or Hinglish.
          </Text>
        }
        renderItem={({ item }) => (
          <View
            style={[
              styles.bubble,
              item.role === "user" ? styles.userBubble : styles.assistantBubble
            ]}
          >
            <Text style={styles.metaText}>
              {item.role === "user" ? "You" : "JARVIS"} • {item.language}
            </Text>
            <Text style={styles.messageText}>{item.content}</Text>
          </View>
        )}
        ListFooterComponent={
          streamingText ? (
            <View style={[styles.bubble, styles.assistantBubble, styles.streamingBorder]}>
              <Text style={styles.streamingLabel}>JARVIS • streaming...</Text>
              <Text style={styles.messageText}>{streamingText}</Text>
            </View>
          ) : null
        }
      />

      {error ? (
        <View style={styles.errorRow}>
          <Text accessibilityRole="alert" style={styles.errorText}>
            {error}
          </Text>
          {wsState === "offline" ? (
            <Pressable onPress={() => void connectWs()} style={styles.retryBtn}>
              <Text style={styles.retryText}>Reconnect</Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      <View style={styles.composer}>
        <TextInput
          accessibilityLabel="Message input"
          style={styles.input}
          value={input}
          onChangeText={setInput}
          placeholder="Message JARVIS..."
          placeholderTextColor={colors.textMuted}
        />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Send message"
          style={[styles.sendBtn, (sending || !input.trim()) && styles.sendDisabled]}
          onPress={handleSend}
          disabled={sending || !input.trim()}
        >
          <Text style={styles.sendText}>{sending ? "..." : "Send"}</Text>
        </Pressable>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background
  },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: 16,
    paddingVertical: 12,
    backgroundColor: colors.surface,
    borderBottomWidth: 1,
    borderBottomColor: colors.border
  },
  brand: {
    color: colors.primaryAccent,
    fontSize: 18,
    fontWeight: "700",
    letterSpacing: 1
  },
  statusText: {
    color: colors.textSecondary,
    fontSize: 12,
    marginTop: 2
  },
  headerBtn: {
    borderColor: colors.border,
    borderWidth: 1,
    backgroundColor: colors.elevatedSurface,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 8
  },
  headerActions: {
    flexDirection: "row",
    gap: 8
  },
  headerBtnText: {
    color: colors.textPrimary,
    fontSize: 13
  },
  listContent: {
    padding: 16,
    gap: 10
  },
  emptyText: {
    color: colors.textMuted,
    textAlign: "center",
    marginTop: 32
  },
  bubble: {
    padding: 12,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.border,
    maxWidth: "85%",
    marginBottom: 10
  },
  userBubble: {
    alignSelf: "flex-end",
    backgroundColor: colors.elevatedSurface
  },
  assistantBubble: {
    alignSelf: "flex-start",
    backgroundColor: colors.surface
  },
  streamingBorder: {
    borderColor: colors.primaryAccent
  },
  metaText: {
    color: colors.textMuted,
    fontSize: 11,
    marginBottom: 4
  },
  streamingLabel: {
    color: colors.primaryAccent,
    fontSize: 11,
    marginBottom: 4
  },
  messageText: {
    color: colors.textPrimary,
    fontSize: 15,
    lineHeight: 22,
    /** Devanagari fallback without clipping */
    fontFamily: typography.fontFamilyDevanagari
  },
  errorRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 16,
    paddingVertical: 6
  },
  errorText: {
    color: colors.danger,
    fontSize: 13
  },
  retryBtn: {
    borderColor: colors.primaryAccent,
    borderWidth: 1,
    borderRadius: 6,
    paddingHorizontal: 10,
    paddingVertical: 4
  },
  retryText: {
    color: colors.primaryAccent,
    fontSize: 12
  },
  composer: {
    flexDirection: "row",
    gap: 8,
    padding: 12,
    backgroundColor: colors.surface,
    borderTopWidth: 1,
    borderTopColor: colors.border
  },
  input: {
    flex: 1,
    backgroundColor: colors.elevatedSurface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 10,
    color: colors.textPrimary,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 15
  },
  sendBtn: {
    backgroundColor: colors.primaryAccent,
    borderRadius: 10,
    paddingHorizontal: 16,
    justifyContent: "center"
  },
  sendDisabled: {
    opacity: 0.55
  },
  sendText: {
    color: colors.background,
    fontWeight: "700"
  }
});
