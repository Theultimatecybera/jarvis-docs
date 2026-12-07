import { useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View
} from "react-native";
import { DEFAULT_ANDROID_API_BASE } from "../api/client";
import { colors, typography } from "../theme/tokens";

interface LoginScreenProps {
  onSignedIn: (apiBase: string, email: string, displayName: string) => Promise<void>;
  errorMessage: string | null;
}

export function LoginScreen({ onSignedIn, errorMessage }: LoginScreenProps) {
  const [apiBase, setApiBase] = useState(DEFAULT_ANDROID_API_BASE);
  const [email, setEmail] = useState("owner@jarvis.local");
  const [displayName, setDisplayName] = useState("JARVIS Owner");
  const [busy, setBusy] = useState(false);

  const handleSubmit = async () => {
    if (!email.trim() || busy) return;
    setBusy(true);
    try {
      await onSignedIn(apiBase.trim(), email.trim(), displayName.trim() || "JARVIS Owner");
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.container}>
      <View style={styles.card}>
        <Text style={styles.badge}>Phase 1 • Android Companion</Text>
        <Text style={styles.title}>Sign in to JARVIS</Text>
        <Text style={styles.subtitle}>
          Hindi, English, and Hinglish assistant shell.
        </Text>

        <Text style={styles.label}>API Base URL</Text>
        <TextInput
          accessibilityLabel="API Base URL"
          style={styles.input}
          value={apiBase}
          onChangeText={setApiBase}
          autoCapitalize="none"
          placeholderTextColor={colors.textMuted}
        />

        <Text style={styles.label}>Email</Text>
        <TextInput
          accessibilityLabel="Email"
          style={styles.input}
          value={email}
          onChangeText={setEmail}
          autoCapitalize="none"
          keyboardType="email-address"
          placeholderTextColor={colors.textMuted}
        />

        <Text style={styles.label}>Display name</Text>
        <TextInput
          accessibilityLabel="Display name"
          style={styles.input}
          value={displayName}
          onChangeText={setDisplayName}
          placeholderTextColor={colors.textMuted}
        />

        {errorMessage ? (
          <Text accessibilityRole="alert" style={styles.errorText}>
            {errorMessage}
          </Text>
        ) : null}

        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Continue with OIDC"
          style={[styles.button, busy && styles.buttonDisabled]}
          onPress={() => void handleSubmit()}
          disabled={busy}
        >
          {busy ? (
            <ActivityIndicator color={colors.background} />
          ) : (
            <Text style={styles.buttonText}>Continue with OIDC</Text>
          )}
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background,
    justifyContent: "center",
    padding: 20
  },
  card: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 12,
    padding: 20
  },
  badge: {
    alignSelf: "flex-start",
    color: colors.textSecondary,
    backgroundColor: colors.elevatedSurface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 4,
    fontSize: 12,
    marginBottom: 12
  },
  title: {
    color: colors.textPrimary,
    fontSize: 22,
    fontWeight: "700",
    fontFamily: typography.fontFamilyLatin
  },
  subtitle: {
    color: colors.textSecondary,
    fontSize: 14,
    marginTop: 4,
    marginBottom: 16
  },
  label: {
    color: colors.textSecondary,
    fontSize: 13,
    marginTop: 10,
    marginBottom: 4
  },
  input: {
    backgroundColor: colors.elevatedSurface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 8,
    color: colors.textPrimary,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 15
  },
  errorText: {
    color: colors.danger,
    marginTop: 10,
    fontSize: 13
  },
  button: {
    marginTop: 18,
    backgroundColor: colors.primaryAccent,
    borderRadius: 8,
    paddingVertical: 12,
    alignItems: "center"
  },
  buttonDisabled: {
    opacity: 0.6
  },
  buttonText: {
    color: colors.background,
    fontWeight: "700",
    fontSize: 15
  }
});
