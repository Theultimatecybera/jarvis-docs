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
  task_id?: string | null;
  payload: Record<string, unknown>;
}

export interface ApprovalItem {
  id: string;
  task_id: string;
  step_id: string;
  device_id: string | null;
  tool_id: string;
  tool_version: string;
  args_hash: string;
  args: Record<string, unknown>;
  target_resource: string;
  action_summary: string;
  risk_level: "L1" | "L2" | "L3";
  status: string;
  requires_step_up: boolean;
  expires_at: string;
  decided_at: string | null;
  decision_reason: string | null;
}

export interface TaskItem {
  id: string;
  conversation_id: string | null;
  status: string;
  priority: string;
  tainted: boolean;
  result: Record<string, unknown> | null;
  error_code: string | null;
  pending_approval: ApprovalItem | null;
}

export interface EmergencyStopStatus {
  active: boolean;
  emergency_stop_at: string | null;
}

export class ApiClientError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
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
    throw new ApiClientError(
      body.error?.code ?? "HTTP_ERROR",
      body.error?.message ?? `Request failed (${resp.status})`
    );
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

export async function createTask(
  accessToken: string,
  goal: string,
  conversationId?: string
): Promise<TaskItem> {
  return apiRequest<TaskItem>(
    "/api/v1/tasks",
    {
      method: "POST",
      body: JSON.stringify({
        goal,
        conversation_id: conversationId ?? null
      })
    },
    accessToken
  );
}

export async function listPendingApprovals(accessToken: string): Promise<ApprovalItem[]> {
  const data = await apiRequest<{ items: ApprovalItem[] }>(
    "/api/v1/approvals?status=PENDING",
    { method: "GET" },
    accessToken
  );
  return data.items;
}

export async function approveTask(
  accessToken: string,
  taskId: string,
  approvalId: string,
  argsHash: string
): Promise<TaskItem> {
  return apiRequest<TaskItem>(
    `/api/v1/tasks/${taskId}/approve`,
    {
      method: "POST",
      body: JSON.stringify({ approval_id: approvalId, args_hash: argsHash })
    },
    accessToken
  );
}

export async function rejectTask(
  accessToken: string,
  taskId: string,
  approvalId: string,
  argsHash: string
): Promise<TaskItem> {
  return apiRequest<TaskItem>(
    `/api/v1/tasks/${taskId}/reject`,
    {
      method: "POST",
      body: JSON.stringify({ approval_id: approvalId, args_hash: argsHash, reason: "Rejected by user" })
    },
    accessToken
  );
}

export async function cancelTask(accessToken: string, taskId: string): Promise<TaskItem> {
  return apiRequest<TaskItem>(`/api/v1/tasks/${taskId}/cancel`, { method: "POST" }, accessToken);
}

export async function activateEmergencyStop(
  accessToken: string
): Promise<EmergencyStopStatus> {
  return apiRequest<EmergencyStopStatus>(
    "/api/v1/emergency-stop",
    { method: "POST" },
    accessToken
  );
}

export async function resumeEmergencyStop(
  accessToken: string,
  assertion = "mock-step-up"
): Promise<EmergencyStopStatus> {
  const stepUp = await apiRequest<{ step_up_token: string }>(
    "/api/v1/auth/step-up",
    {
      method: "POST",
      body: JSON.stringify({ method: "mock", assertion })
    },
    accessToken
  );
  return apiRequest<EmergencyStopStatus>(
    "/api/v1/emergency-stop",
    {
      method: "DELETE",
      headers: { "X-Step-Up-Token": stepUp.step_up_token }
    },
    accessToken
  );
}
