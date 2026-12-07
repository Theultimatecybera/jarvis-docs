import React, { useState } from "react";

interface LoginScreenProps {
  onSignedIn: (email: string, displayName: string) => Promise<void>;
  errorMessage: string | null;
}

export function LoginScreen({ onSignedIn, errorMessage }: LoginScreenProps) {
  const [email, setEmail] = useState("owner@jarvis.local");
  const [displayName, setDisplayName] = useState("JARVIS Owner");
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || busy) return;
    setBusy(true);
    try {
      await onSignedIn(email.trim(), displayName.trim() || "JARVIS Owner");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main
      style={{
        minHeight: "100%",
        display: "grid",
        placeItems: "center",
        padding: "1.5rem"
      }}
    >
      <section
        className="card"
        style={{ width: "100%", maxWidth: "420px" }}
        aria-labelledby="login-heading"
      >
        <div style={{ marginBottom: "1rem" }}>
          <span className="badge">Phase 1 • Local OIDC Dev Auth</span>
          <h1 id="login-heading" style={{ margin: "0.75rem 0 0.25rem", fontSize: "1.5rem" }}>
            Sign in to JARVIS
          </h1>
          <p style={{ margin: 0, color: "var(--text-secondary)", fontSize: "0.9rem" }}>
            Hindi, English, and Hinglish personal AI assistant.
          </p>
        </div>

        <form onSubmit={handleSubmit} style={{ display: "grid", gap: "0.9rem" }}>
          <label style={{ display: "grid", gap: "0.35rem" }}>
            <span style={{ fontSize: "0.875rem", color: "var(--text-secondary)" }}>Email</span>
            <input
              className="input"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </label>

          <label style={{ display: "grid", gap: "0.35rem" }}>
            <span style={{ fontSize: "0.875rem", color: "var(--text-secondary)" }}>
              Display name
            </span>
            <input
              className="input"
              type="text"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
            />
          </label>

          {errorMessage && (
            <div
              role="alert"
              style={{
                padding: "0.65rem",
                borderRadius: "0.5rem",
                border: "1px solid var(--danger)",
                color: "var(--danger)",
                fontSize: "0.875rem"
              }}
            >
              {errorMessage}
            </div>
          )}

          <button className="btn btn-primary" type="submit" disabled={busy}>
            {busy ? "Signing in..." : "Continue with OIDC"}
          </button>
        </form>
      </section>
    </main>
  );
}
