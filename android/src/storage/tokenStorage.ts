import * as SecureStore from "expo-secure-store";
import type { AuthTokens } from "../api/client";

const SESSION_STORAGE_KEY = "jarvis.auth.session.v1";

export interface SecureStoreOptions {
  keychainAccessible?: number;
}

export interface SecureStoreAdapter {
  setItemAsync: (key: string, value: string, options?: SecureStoreOptions) => Promise<void>;
  getItemAsync: (key: string, options?: SecureStoreOptions) => Promise<string | null>;
  deleteItemAsync: (key: string, options?: SecureStoreOptions) => Promise<void>;
}

const defaultStore: SecureStoreAdapter = {
  setItemAsync: (key, value, options) => SecureStore.setItemAsync(key, value, options),
  getItemAsync: (key, options) => SecureStore.getItemAsync(key, options),
  deleteItemAsync: (key, options) => SecureStore.deleteItemAsync(key, options)
};

function storeOptions(): SecureStoreOptions {
  // Ensures Keystore entry stays bound to this device while unlocked; never backed up.
  return {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY
  };
}

function isValidAuthTokens(value: unknown): value is AuthTokens {
  if (!value || typeof value !== "object") return false;
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.access_token === "string" &&
    obj.access_token.length > 0 &&
    typeof obj.refresh_token === "string" &&
    obj.refresh_token.length > 0 &&
    obj.token_type === "Bearer" &&
    typeof obj.expires_in === "number" &&
    typeof obj.user_id === "string" &&
    typeof obj.device_id === "string" &&
    typeof obj.session_id === "string"
  );
}

/**
 * Persist auth tokens in Android Keystore-backed SecureStore (never AsyncStorage).
 */
export async function saveAuthSession(
  tokens: AuthTokens,
  store: SecureStoreAdapter = defaultStore
): Promise<void> {
  await store.setItemAsync(SESSION_STORAGE_KEY, JSON.stringify(tokens), storeOptions());
}

/**
 * Load auth tokens from Android Keystore-backed SecureStore.
 * Fails closed and wipes corrupt/incomplete payloads.
 */
export async function loadAuthSession(
  store: SecureStoreAdapter = defaultStore
): Promise<AuthTokens | null> {
  const raw = await store.getItemAsync(SESSION_STORAGE_KEY, storeOptions());
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!isValidAuthTokens(parsed)) {
      await store.deleteItemAsync(SESSION_STORAGE_KEY, storeOptions());
      return null;
    }
    return parsed;
  } catch {
    await store.deleteItemAsync(SESSION_STORAGE_KEY, storeOptions());
    return null;
  }
}

/**
 * Delete auth tokens from Android Keystore-backed SecureStore.
 */
export async function clearAuthSession(
  store: SecureStoreAdapter = defaultStore
): Promise<void> {
  await store.deleteItemAsync(SESSION_STORAGE_KEY, storeOptions());
}
