import fs from "node:fs";
import path from "node:path";
import { describe, expect, it, vi } from "vitest";
import type { AuthTokens } from "../api/client";
import { DEFAULT_EMULATOR_API_BASE, resolveApiBaseUrl } from "../config/env";
import {
  clearAuthSession,
  loadAuthSession,
  saveAuthSession,
  type SecureStoreAdapter,
  type SecureStoreOptions
} from "../storage/tokenStorage";

vi.mock("expo-secure-store", () => ({
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 6,
  setItemAsync: vi.fn(),
  getItemAsync: vi.fn(),
  deleteItemAsync: vi.fn()
}));

function makeMemorySecureStore() {
  const backing = new Map<string, string>();
  let lastOptions: SecureStoreOptions | undefined;
  const adapter: SecureStoreAdapter = {
    async setItemAsync(key, value, options) {
      lastOptions = options;
      backing.set(key, value);
    },
    async getItemAsync(key, options) {
      lastOptions = options;
      return backing.get(key) ?? null;
    },
    async deleteItemAsync(key, options) {
      lastOptions = options;
      backing.delete(key);
    }
  };
  return { adapter, backing, getLastOptions: () => lastOptions };
}

const SAMPLE_TOKENS: AuthTokens = {
  access_token: "acc-keystore-1",
  refresh_token: "00000000-0000-4000-8000-000000000001.secret-part",
  token_type: "Bearer",
  expires_in: 900,
  user_id: "00000000-0000-4000-8000-000000000001",
  device_id: "00000000-0000-4000-8000-000000000002",
  session_id: "00000000-0000-4000-8000-000000000003"
};

describe("Android Keystore-backed tokenStorage and environment API URL", () => {
  it("saves, loads, and clears tokens using SecureStore device-only options", async () => {
    const { adapter, backing, getLastOptions } = makeMemorySecureStore();

    expect(await loadAuthSession(adapter)).toBeNull();

    await saveAuthSession(SAMPLE_TOKENS, adapter);
    expect(backing.size).toBe(1);
    expect(getLastOptions()?.keychainAccessible).toBe(6);

    const loaded = await loadAuthSession(adapter);
    expect(loaded).toEqual(SAMPLE_TOKENS);

    await clearAuthSession(adapter);
    expect(backing.size).toBe(0);
    expect(await loadAuthSession(adapter)).toBeNull();
  });

  it("wipes corrupt or incomplete stored session data fail-closed", async () => {
    const { adapter, backing } = makeMemorySecureStore();
    await adapter.setItemAsync("jarvis.auth.session.v1", "{bad-json");
    expect(await loadAuthSession(adapter)).toBeNull();
    expect(backing.size).toBe(0);

    await adapter.setItemAsync("jarvis.auth.session.v1", JSON.stringify({ access_token: "" }));
    expect(await loadAuthSession(adapter)).toBeNull();
    expect(backing.size).toBe(0);
  });

  it("never depends on AsyncStorage in package.json or source files", () => {
    const pkgPath = path.resolve(__dirname, "../../package.json");
    const pkgRaw = fs.readFileSync(pkgPath, "utf-8");
    expect(pkgRaw).not.toContain("async-storage");

    const storageSrc = fs.readFileSync(
      path.resolve(__dirname, "../storage/tokenStorage.ts"),
      "utf-8"
    );
    expect(storageSrc).toContain('from "expo-secure-store"');
    expect(storageSrc).not.toContain("@react-native-async-storage");
  });

  it("resolves emulator 10.0.2.2 in local dev and requires HTTPS in production", () => {
    expect(resolveApiBaseUrl({ appEnv: "local" })).toBe(DEFAULT_EMULATOR_API_BASE);
    expect(
      resolveApiBaseUrl({
        appEnv: "staging",
        publicApiBaseUrl: "https://staging.jarvis.example/"
      })
    ).toBe("https://staging.jarvis.example");
    expect(() =>
      resolveApiBaseUrl({
        appEnv: "production",
        publicApiBaseUrl: "http://10.0.2.2:8000"
      })
    ).toThrow(/https:\/\//);
  });
});
