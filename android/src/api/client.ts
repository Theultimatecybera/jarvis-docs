import { DEFAULT_EMULATOR_API_BASE } from "../config/env";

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

/** Android emulator reaches host localhost via 10.0.2.2 */
export const DEFAULT_ANDROID_API_BASE = DEFAULT_EMULATOR_API_BASE;

export function toWsBase(apiBase: string): string {
  return apiBase.replace(/\/+$/, "").replace(/^http/, "ws");
}

async function apiRequest<T>(
  apiBase: string,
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
  const resp = await fetch(`${apiBase.replace(/\/+$/, "")}${path}`, { ...options, headers });
  const body = (await resp.json()) as ApiEnvelope<T>;
  if (!resp.ok || body.error || body.data === null) {
    throw new Error(body.error?.message ?? `Request failed (${resp.status})`);
  }
  return body.data;
}

export async function loginMockOidc(
  apiBase: string,
  email: string,
  displayName: string,
  deviceName = "Android Companion"
): Promise<AuthTokens> {
  return apiRequest<AuthTokens>(apiBase, "/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({
      provider: "mock",
      email,
      display_name: displayName,
      device_name: deviceName,
      platform: "android"
    })
  });
}

export async function logoutSession(apiBase: string, accessToken: string): Promise<void> {
  await apiRequest<{ revoked: boolean }>(
    apiBase,
    "/api/v1/auth/logout",
    { method: "POST" },
    accessToken
  );
}

export async function listConversations(
  apiBase: string,
  accessToken: string
): Promise<Conversation[]> {
  const data = await apiRequest<{ items: Conversation[] }>(
    apiBase,
    "/api/v1/conversations",
    { method: "GET" },
    accessToken
  );
  return data.items;
}

export async function createConversation(
  apiBase: string,
  accessToken: string,
  title: string
): Promise<Conversation> {
  return apiRequest<Conversation>(
    apiBase,
    "/api/v1/conversations",
    { method: "POST", body: JSON.stringify({ title }) },
    accessToken
  );
}

export async function listMessages(
  apiBase: string,
  accessToken: string,
  conversationId: string
): Promise<ChatMessageItem[]> {
  const data = await apiRequest<{ items: ChatMessageItem[] }>(
    apiBase,
    `/api/v1/conversations/${conversationId}/messages`,
    { method: "GET" },
    accessToken
  );
  return data.items;
}

export async function requestWsTicket(apiBase: string, accessToken: string): Promise<string> {
  const data = await apiRequest<{ ticket: string }>(
    apiBase,
    "/api/v1/auth/ws-ticket",
    { method: "POST" },
    accessToken
  );
  return data.ticket;
}
