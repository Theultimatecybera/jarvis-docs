export interface ApiErrorBody {
  code: string;
  message: string;
  retryable: boolean;
}

export interface ApiEnvelope<T> {
  request_id: string;
  data: T | null;
  error: ApiErrorBody | null;
}

export interface AuthTokens {
  access_token: string;
  refresh_token: string;
  token_type: "Bearer";
  expires_in: number;
  user_id: string;
  device_id: string;
  session_id: string;
}

export interface Conversation {
  id: string;
  title: string;
  project_id: string | null;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
}

export interface ChatMessageItem {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  language: string;
  created_at: string;
}

export interface WsServerEvent {
  type: string;
  event_id: string;
  seq: number;
  timestamp: string;
  conversation_id?: string | null;
  payload: Record<string, unknown>;
}

const DEFAULT_API_BASE = "http://localhost:8000";

export function getApiBase(): string {
  const configured = import.meta.env.VITE_API_BASE_URL as string | undefined;
  return (configured ?? DEFAULT_API_BASE).replace(/\/+$/, "");
}

export function getWsBase(): string {
  return getApiBase().replace(/^http/, "ws");
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  accessToken?: string
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  const resp = await fetch(`${getApiBase()}${path}`, { ...options, headers });
  const body = (await resp.json()) as ApiEnvelope<T>;
  if (!resp.ok || body.error || body.data === null) {
    throw new Error(body.error?.message ?? `Request failed (${resp.status})`);
  }
  return body.data;
}

export async function loginMockOidc(
  email: string,
  displayName: string,
  deviceName = "Windows Desktop"
): Promise<AuthTokens> {
  return apiRequest<AuthTokens>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({
      provider: "mock",
      email,
      display_name: displayName,
      device_name: deviceName,
      platform: "windows"
    })
  });
}

export async function logoutSession(accessToken: string): Promise<void> {
  await apiRequest<{ revoked: boolean }>(
    "/api/v1/auth/logout",
    { method: "POST" },
    accessToken
  );
}

export async function listConversations(accessToken: string): Promise<Conversation[]> {
  const data = await apiRequest<{ items: Conversation[] }>(
    "/api/v1/conversations",
    { method: "GET" },
    accessToken
  );
  return data.items;
}

export async function createConversation(
  accessToken: string,
  title: string
): Promise<Conversation> {
  return apiRequest<Conversation>(
    "/api/v1/conversations",
    { method: "POST", body: JSON.stringify({ title }) },
    accessToken
  );
}

export async function listMessages(
  accessToken: string,
  conversationId: string
): Promise<ChatMessageItem[]> {
  const data = await apiRequest<{ items: ChatMessageItem[] }>(
    `/api/v1/conversations/${conversationId}/messages`,
    { method: "GET" },
    accessToken
  );
  return data.items;
}

export async function requestWsTicket(accessToken: string): Promise<string> {
  const data = await apiRequest<{ ticket: string }>(
    "/api/v1/auth/ws-ticket",
    { method: "POST" },
    accessToken
  );
  return data.ticket;
}
