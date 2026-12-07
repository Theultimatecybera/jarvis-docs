import { useEffect, useState } from "react";
import { ApprovalItem } from "../api/client";

interface ApprovalModalProps {
  approval: ApprovalItem;
  busy: boolean;
  mismatchWarning: boolean;
  onApprove: () => void;
  onReject: () => void;
  onCancelTask: () => void;
}

export function ApprovalModal({
  approval,
  busy,
  mismatchWarning,
  onApprove,
  onReject,
  onCancelTask
}: ApprovalModalProps) {
  const [secondsLeft, setSecondsLeft] = useState<number>(() =>
    Math.max(0, Math.ceil((Date.parse(approval.expires_at) - Date.now()) / 1000))
  );

  useEffect(() => {
    const update = () => {
      setSecondsLeft(
        Math.max(0, Math.ceil((Date.parse(approval.expires_at) - Date.now()) / 1000))
      );
    };
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, [approval.expires_at]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="approval-modal-title"
      style={{
        position: "fixed",
        inset: 0,
        backgroundColor: "rgba(10, 12, 16, 0.72)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "1rem",
        zIndex: 100
      }}
    >
      <div
        className="card"
        style={{
          width: "min(520px, 100%)",
          backgroundColor: "var(--surface)",
          border: "1px solid var(--border)",
          borderRadius: "0.75rem",
          padding: "1.25rem",
          display: "grid",
          gap: "0.75rem"
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 id="approval-modal-title" style={{ margin: 0, fontSize: "1.1rem" }}>
            Approval Required
          </h2>
          <span
            className="badge"
            style={{
              borderColor: approval.risk_level === "L3" ? "var(--danger)" : "var(--warning)",
              color: approval.risk_level === "L3" ? "var(--danger)" : "var(--warning)"
            }}
          >
            Risk {approval.risk_level}
          </span>
        </div>

        {mismatchWarning && (
          <div
            role="alert"
            style={{
              padding: "0.6rem 0.75rem",
              borderRadius: "0.5rem",
              border: "1px solid var(--danger)",
              color: "var(--danger)",
              fontWeight: 600
            }}
          >
            This request changed, review again.
          </div>
        )}

        <div style={{ fontSize: "0.95rem" }}>
          <div>
            <strong>Action:</strong> {approval.action_summary}
          </div>
          <div>
            <strong>Tool:</strong> <code>{approval.tool_id}</code>@{approval.tool_version}
          </div>
          <div>
            <strong>Target:</strong> <code>{approval.target_resource}</code>
          </div>
          <div>
            <strong>Expires in:</strong> {secondsLeft > 0 ? `${secondsLeft}s` : "Expired"}
          </div>
        </div>

        <div>
          <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", marginBottom: "0.25rem" }}>
            Normalized arguments (hash <code>{approval.args_hash.slice(0, 18)}…</code>)
          </div>
          <pre
            style={{
              margin: 0,
              padding: "0.75rem",
              borderRadius: "0.5rem",
              backgroundColor: "var(--elevated)",
              border: "1px solid var(--border)",
              overflowX: "auto",
              fontSize: "0.82rem"
            }}
          >
            {JSON.stringify(approval.args, null, 2)}
          </pre>
        </div>

        {approval.requires_step_up && (
          <div style={{ fontSize: "0.82rem", color: "var(--warning)" }}>
            Fresh passkey/biometric step-up verification required for {approval.risk_level}.
          </div>
        )}

        <div style={{ display: "flex", gap: "0.6rem", justifyContent: "flex-end" }}>
          <button type="button" className="btn" disabled={busy} onClick={onCancelTask}>
            Cancel task
          </button>
          <button type="button" className="btn" disabled={busy} onClick={onReject}>
            Reject
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || secondsLeft <= 0}
            onClick={onApprove}
          >
            Approve once
          </button>
        </div>
      </div>
    </div>
  );
}
