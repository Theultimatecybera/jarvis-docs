import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

class MockWebSocket {
  static OPEN = 1;
  readyState = MockWebSocket.OPEN;
  onopen: (() => void) | null = null;
  onmessage: ((ev: MessageEvent<string>) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  sent: string[] = [];

  constructor() {
    setTimeout(() => this.onopen?.(), 0);
  }

  send(data: string) {
    this.sent.push(data);
    setTimeout(() => {
      this.onmessage?.({
        data: JSON.stringify({
          type: "message.delta",
          event_id: "evt_1",
          seq: 1,
          timestamp: new Date().toISOString(),
          conversation_id: "conv-1",
          payload: { message_id: "msg-1", delta: "नमस्ते ", done: false, language: "hi" }
        })
      } as MessageEvent<string>);
      this.onmessage?.({
        data: JSON.stringify({
          type: "message.delta",
          event_id: "evt_2",
          seq: 2,
          timestamp: new Date().toISOString(),
          conversation_id: "conv-1",
          payload: { message_id: "msg-1", delta: "JARVIS तैयार है", done: true, language: "hi" }
        })
      } as MessageEvent<string>);
    }, 0);
  }

  close() {
    this.readyState = 3;
  }
}

describe("Desktop shell login and streaming chat", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", MockWebSocket);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/api/v1/auth/login")) {
          return new Response(
            JSON.stringify({
              request_id: "req_1",
              data: {
                access_token: "acc-1",
                refresh_token: "ref-1",
                token_type: "Bearer",
                expires_in: 900,
                user_id: "u-1",
                device_id: "d-1",
                session_id: "s-1"
              },
              error: null
            })
          );
        }
        if (url.endsWith("/api/v1/conversations")) {
          return new Response(
            JSON.stringify({
              request_id: "req_2",
              data: {
                items: [
                  {
                    id: "conv-1",
                    title: "General Chat",
                    project_id: null,
                    created_at: new Date().toISOString(),
                    updated_at: new Date().toISOString(),
                    archived_at: null
                  }
                ]
              },
              error: null
            })
          );
        }
        if (url.endsWith("/api/v1/conversations/conv-1/messages")) {
          return new Response(
            JSON.stringify({ request_id: "req_3", data: { items: [] }, error: null })
          );
        }
        if (url.endsWith("/api/v1/auth/ws-ticket")) {
          return new Response(
            JSON.stringify({
              request_id: "req_4",
              data: { ticket: "ticket-1", expires_in: 30, expires_at: new Date().toISOString() },
              error: null
            })
          );
        }
        return new Response(JSON.stringify({ request_id: "req_x", data: null, error: null }), {
          status: 404
        });
      })
    );
  });

  it("logs in and streams a Hindi Devanagari reply", async () => {
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /continue with oidc/i }));

    await waitFor(() => {
      expect(screen.getByText(/cloud connected/i)).toBeInTheDocument();
    });

    const input = screen.getByLabelText(/message input/i);
    fireEvent.change(input, { target: { value: "नमस्ते जार्विस" } });
    fireEvent.click(screen.getByRole("button", { name: /^send$/i }));

    await waitFor(() => {
      expect(screen.getByText("नमस्ते JARVIS तैयार है")).toBeInTheDocument();
    });
  });

  it("renders approval modal from normalized args, handles mismatch, and toggles emergency stop", async () => {
    const expiresAt = new Date(Date.now() + 120_000).toISOString();
    let mismatchOnce = true;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/api/v1/auth/login")) {
          return new Response(
            JSON.stringify({
              request_id: "r1",
              data: {
                access_token: "acc-1",
                refresh_token: "ref-1",
                token_type: "Bearer",
                expires_in: 900,
                user_id: "u-1",
                device_id: "d-1",
                session_id: "s-1"
              },
              error: null
            })
          );
        }
        if (url.endsWith("/api/v1/conversations")) {
          return new Response(
            JSON.stringify({
              request_id: "r2",
              data: {
                items: [
                  {
                    id: "conv-1",
                    title: "General Chat",
                    project_id: null,
                    created_at: new Date().toISOString(),
                    updated_at: new Date().toISOString(),
                    archived_at: null
                  }
                ]
              },
              error: null
            })
          );
        }
        if (url.endsWith("/api/v1/conversations/conv-1/messages")) {
          return new Response(JSON.stringify({ request_id: "r3", data: { items: [] }, error: null }));
        }
        if (url.endsWith("/api/v1/auth/ws-ticket")) {
          return new Response(
            JSON.stringify({
              request_id: "r4",
              data: { ticket: "ticket-1", expires_in: 30, expires_at: expiresAt },
              error: null
            })
          );
        }
        if (url.includes("/api/v1/approvals")) {
          return new Response(JSON.stringify({ request_id: "r5", data: { items: [] }, error: null }));
        }
        if (url.endsWith("/api/v1/tasks") && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              request_id: "r6",
              data: {
                id: "task-1",
                conversation_id: "conv-1",
                status: "WAITING_APPROVAL",
                priority: "NORMAL",
                tainted: false,
                result: null,
                error_code: null,
                pending_approval: {
                  id: "app-1",
                  task_id: "task-1",
                  step_id: "step-1",
                  device_id: "dev-1",
                  tool_id: "app.launch",
                  tool_version: "1.0.0",
                  args_hash: "sha256:abc123",
                  args: { app_id: "notepad" },
                  target_resource: "app:notepad",
                  action_summary: "Launch allowlisted application 'notepad'",
                  risk_level: "L1",
                  status: "PENDING",
                  requires_step_up: false,
                  expires_at: expiresAt,
                  decided_at: null,
                  decision_reason: null
                }
              },
              error: null
            }),
            { status: 201 }
          );
        }
        if (url.endsWith("/api/v1/tasks/task-1/approve")) {
          if (mismatchOnce) {
            mismatchOnce = false;
            return new Response(
              JSON.stringify({
                request_id: "r7",
                data: null,
                error: { code: "APPROVAL_MISMATCH", message: "mismatch", retryable: false }
              }),
              { status: 409 }
            );
          }
          return new Response(
            JSON.stringify({
              request_id: "r8",
              data: {
                id: "task-1",
                conversation_id: "conv-1",
                status: "RUNNING",
                priority: "NORMAL",
                tainted: false,
                result: null,
                error_code: null,
                pending_approval: null
              },
              error: null
            })
          );
        }
        if (url.endsWith("/api/v1/emergency-stop") && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              request_id: "r9",
              data: { active: true, emergency_stop_at: new Date().toISOString() },
              error: null
            })
          );
        }
        return new Response(JSON.stringify({ request_id: "rx", data: null, error: null }), { status: 404 });
      })
    );

    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /continue with oidc/i }));
    await waitFor(() => {
      expect(screen.getByText(/cloud connected/i)).toBeInTheDocument();
    });

    const input = screen.getByLabelText(/message input/i);
    fireEvent.change(input, { target: { value: "open notepad" } });
    fireEvent.click(screen.getByRole("button", { name: /run action/i }));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });
    expect(screen.getByText(/Launch allowlisted application 'notepad'/)).toBeInTheDocument();

    // First approve click triggers APPROVAL_MISMATCH banner
    fireEvent.click(screen.getByRole("button", { name: /approve once/i }));
    await waitFor(() => {
      expect(screen.getByText(/This request changed, review again/i)).toBeInTheDocument();
    });

    // Second approve succeeds
    fireEvent.click(screen.getByRole("button", { name: /approve once/i }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    // Emergency Stop toggles active
    fireEvent.click(screen.getByRole("button", { name: /emergency stop/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /STOP ACTIVE/i })).toBeInTheDocument();
    });
  });
});
