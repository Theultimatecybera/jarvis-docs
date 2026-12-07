import Constants from "expo-constants";
import { useEffect, useState } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { AuthTokens, loginMockOidc, logoutSession } from "./api/client";
import { resolveApiBaseUrl } from "./config/env";
import { ChatScreen } from "./screens/ChatScreen";
import { LoginScreen } from "./screens/LoginScreen";
import { clearAuthSession, loadAuthSession, saveAuthSession } from "./storage/tokenStorage";
import { colors } from "./theme/tokens";

function initialBaseUrl(): string {
  const extra = Constants.expoConfig?.extra as
    | { appEnv?: string; apiBaseUrl?: string }
    | undefined;
  return resolveApiBaseUrl({
    appEnv: extra?.appEnv,
    extraApiBaseUrl: extra?.apiBaseUrl
  });
}

export default function App() {
  const [apiBase, setApiBase] = useState<string>(() => initialBaseUrl());
  const [auth, setAuth] = useState<AuthTokens | null>(null);
  const [hydrating, setHydrating] = useState(true);
  const [loginError, setLoginError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const stored = await loadAuthSession();
        if (active && stored) {
          setAuth(stored);
        }
      } finally {
        if (active) setHydrating(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const handleLogin = async (base: string, email: string, displayName: string) => {
    setLoginError(null);
    try {
      const tokens = await loginMockOidc(base, email, displayName);
      await saveAuthSession(tokens);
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
        // Clear secure local session regardless of network failure
      }
    }
    await clearAuthSession();
    setAuth(null);
  };

  if (hydrating) {
    return (
      <View style={styles.splash}>
        <ActivityIndicator color={colors.primaryAccent} />
      </View>
    );
  }

  if (!auth) {
    return (
      <LoginScreen
        initialApiBase={apiBase}
        onSignedIn={handleLogin}
        errorMessage={loginError}
      />
    );
  }
  return <ChatScreen apiBase={apiBase} auth={auth} onLogout={handleLogout} />;
}

const styles = StyleSheet.create({
  splash: {
    flex: 1,
    backgroundColor: colors.background,
    justifyContent: "center",
    alignItems: "center"
  }
});
