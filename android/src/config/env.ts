export type AppEnvironment = "local" | "staging" | "production";

export const DEFAULT_EMULATOR_API_BASE = "http://10.0.2.2:8000";

export interface ResolveApiBaseOptions {
  appEnv?: string;
  publicApiBaseUrl?: string;
  extraApiBaseUrl?: string;
}

/**
 * Resolve API base URL per environment.
 * Android emulators route host localhost through 10.0.2.2 in local dev;
 * staging/production require HTTPS.
 */
export function resolveApiBaseUrl(options: ResolveApiBaseOptions = {}): string {
  const env = (options.appEnv ?? process.env.EXPO_PUBLIC_APP_ENV ?? "local") as AppEnvironment;
  const candidate = (
    options.publicApiBaseUrl ??
    process.env.EXPO_PUBLIC_API_BASE_URL ??
    options.extraApiBaseUrl ??
    DEFAULT_EMULATOR_API_BASE
  )
    .trim()
    .replace(/\/+$/, "");

  if (env === "production" && !candidate.startsWith("https://")) {
    throw new Error("Production builds require an https:// API base URL.");
  }

  return candidate;
}

export function getRuntimeApiBaseUrl(): string {
  return resolveApiBaseUrl({
    appEnv: process.env.EXPO_PUBLIC_APP_ENV,
    publicApiBaseUrl: process.env.EXPO_PUBLIC_API_BASE_URL
  });
}
