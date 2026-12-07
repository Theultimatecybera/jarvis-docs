import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createConversation,
  loginMockOidc,
  requestWsTicket,
  toWsBase
} from "../api/client";
import { colors, typography } from "../theme/tokens";

describe("Android shell theme tokens and API client", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/api/v1/auth/login")) {
          return new Response(
            JSON.stringify({
              request_id: "req_a1",
              data: {
                access_token: "acc-android",
                refresh_token: "ref-android",
                token_type: "Bearer",
                expires_in: 900,
                user_id: "u-1",
                device_id: "d-android",
                session_id: "s-1"
              },
              error: null
            })
          );
        }
        if (url.endsWith("/api/v1/conversations")) {
          return new Response(
            JSON.stringify({
              request_id: "req_a2",
              data: {
                id: "conv-android",
                title: "Mobile Chat",
                project_id: null,
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
                archived_at: null
              },
              error: null
            })
          );
        }
        if (url.endsWith("/api/v1/auth/ws-ticket")) {
          return new Response(
            JSON.stringify({
              request_id: "req_a3",
              data: { ticket: "ticket-android", expires_in: 30, expires_at: new Date().toISOString() },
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

  it("matches UI_UX_DESIGN tokens and Devanagari font fallback", () => {
    expect(colors.background).toBe("#070B14");
    expect(colors.secondaryAccent).toBe("#8A7FFF");
    expect(typography.fontFamilyDevanagari).toContain("Devanagari");
  });

  it("authenticates, creates conversation, and fetches single-use ws ticket", async () => {
    const auth = await loginMockOidc("http://10.0.2.2:8000", "owner@jarvis.local", "Owner");
    expect(auth.access_token).toBe("acc-android");

    const conv = await createConversation("http://10.0.2.2:8000", auth.access_token, "Mobile Chat");
    expect(conv.id).toBe("conv-android");

    const ticket = await requestWsTicket("http://10.0.2.2:8000", auth.access_token);
    expect(ticket).toBe("ticket-android");
    expect(toWsBase("http://10.0.2.2:8000")).toBe("ws://10.0.2.2:8000");
  });
});
