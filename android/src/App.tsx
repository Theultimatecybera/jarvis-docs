import { useState } from "react";
import {
  AuthTokens,
  DEFAULT_ANDROID_API_BASE,
  loginMockOidc,
  logoutSession
} from "./api/client";
import { ChatScreen } from "./screens/ChatScreen";
import { LoginScreen } from "./screens/LoginScreen";

export default function App() {
  const [apiBase, setApiBase] = useState(DEFAULT_ANDROID_API_BASE);
  const [auth, setAuth] = useState<AuthTokens | null>(null);
  const [loginError, setLoginError] = useState<string | null>(null);

  const handleLogin = async (base: string, email: string, displayName: string) => {
    setLoginError(null);
    try {
      const tokens = await loginMockOidc(base, email, displayName);
      setApiBase(base);
      setAuth(tokens);
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Sign-in failed");
    }
  };

  const handleLogout = async () => {
    if (auth) {
      try {
        await logoutSession(apiBase, auth.access_token);
      } catch {
        // Clear local state regardless of network failure
      }
    }
    setAuth(null);
  };

  if (!auth) {
    return <LoginScreen onSignedIn={handleLogin} errorMessage={loginError} />;
  }
  return <ChatScreen apiBase={apiBase} auth={auth} onLogout={handleLogout} />;
}
