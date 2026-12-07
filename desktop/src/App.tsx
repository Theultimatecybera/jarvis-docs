import { useState } from "react";
import { AuthTokens, loginMockOidc, logoutSession } from "./api/client";
import { ChatScreen } from "./components/ChatScreen";
import { LoginScreen } from "./components/LoginScreen";

export function App() {
  const [auth, setAuth] = useState<AuthTokens | null>(null);
  const [loginError, setLoginError] = useState<string | null>(null);

  const handleLogin = async (email: string, displayName: string) => {
    setLoginError(null);
    try {
      const tokens = await loginMockOidc(email, displayName);
      setAuth(tokens);
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Sign-in failed");
    }
  };

  const handleLogout = async () => {
    if (auth) {
      try {
        await logoutSession(auth.access_token);
      } catch {
        // Clear local session regardless of network state
      }
    }
    setAuth(null);
  };

  if (!auth) {
    return <LoginScreen onSignedIn={handleLogin} errorMessage={loginError} />;
  }
  return <ChatScreen auth={auth} onLogout={handleLogout} />;
}

export default App;
