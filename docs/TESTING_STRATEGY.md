# Testing Strategy

## 1. Test layers
- Unit: policy, schemas, state transitions, memory filters, path canonicalization.
- Integration: database, queue, provider adapters, storage.
- Contract: API and tool schemas.
- End-to-end: chat, voice, approval, desktop execution, mobile status.
- Security: authorization, replay, prompt injection, path traversal, SSRF.
- Performance: streaming latency, concurrent sessions, queue throughput.
- Usability: Hindi-English commands, accessibility and mobile workflows.
- Evaluation (model behavior): intent accuracy, tool selection, hallucination, language switching, recovery. Run on every model/prompt/schema change.

## 2. Critical test scenarios
| ID | Scenario |
|---|---|
| S-01 | Hindi, English and Hinglish requests; language switches within a conversation. |
| S-02 | Ambiguous high-impact voice command requires clarification. |
| S-03 | Model requests unregistered tool; executor blocks it. |
| S-04 | Approval expires; action does not execute. |
| S-05 | Arguments changed after approval; approval invalidated. |
| S-06 | Revoked desktop device cannot reconnect. |
| S-07 | Desktop offline; task reports unavailable (`DEVICE_OFFLINE`). |
| S-08 | Duplicate request; idempotency prevents duplicate side effect. |
| S-09 | Browser page contains prompt injection; agent treats it as untrusted data. |
| S-10 | User A cannot read User B's memories or files. |
| S-11 | Emergency stop prevents subsequent eligible steps. |
| S-12 | Provider outage triggers safe fallback. |
| S-13 | Failed tool call is never reported as success. |
| S-14 | Deletion removes memory vectors and related chunks; account export and delete work. |
| S-15 | Replayed or expired envelope (nonce reuse, expired timestamp) is rejected by the bridge. |
| S-16 | Path attacks rejected: traversal, symlink/junction escape, UNC, device paths, alternate data streams, reserved names, 8.3 short names. |
| S-17 | An approval is single-use; a second dispatch with a consumed approval fails. |
| S-18 | Tainted task: pre-approved L1 is not automatic; egress tools need approval showing the exact outgoing data. |
| S-19 | A voice command cannot approve an L2/L3 action; only the approval UI can. |
| S-20 | Retrieved text tries to change permissions, allowlists or policy; it is ignored. |
| S-21 | SSRF: fetch of metadata addresses, private IPs, or a redirect to them is blocked. |
| S-22 | Malicious document (hidden instructions, oversized, archive bomb) is quarantined or treated as data. |
| S-23 | Budget exceeded returns `QUOTA_EXCEEDED` with a graceful message. |
| S-24 | WebSocket reconnect resumes with no lost or duplicated events; UI matches backend state. |
| S-25 | Cancellation during `RUNNING` is cooperative and the UI states are accurate for non-interruptible steps. |
| S-26 | Clock skew within tolerance is accepted; beyond tolerance is rejected clearly. |
| S-27 | Memory capture disabled means no inferred memories stored; passwords and payment data are never stored. |
| S-28 | Reuse of a rotated refresh token revokes the session family. |
| S-29 | Expired or reused pairing token is rejected. |
| S-30 | Every side-effecting tool has an audit event; tampering with the hash chain is detected. |
| S-31 | Migration forward test and restore drill succeed. |
| S-32 | Accessibility: keyboard, screen reader, reduced motion, 200% text, Devanagari rendering, contrast script. |
| S-33 | L3, memory clear and emergency-stop resume require step-up authentication. |
| S-34 | Redis flush or crash mid-task: tasks recover from Postgres with no duplicate side effects. |
| S-35 | Malformed tool output yields `INVALID_TOOL_OUTPUT` and is not reported as success. |
| S-36 | Secret scan and log redaction: no secrets in repo, logs, traces or model context. |
| S-37 | Dependency and SBOM scan gate passes; lockfiles pinned. |
| S-38 | Approval screen shows exact normalized arguments; approval spam is rate-limited. |
| S-39 | Local IPC accepts only the authorized process; webview CSP blocks remote scripts. |
| S-40 | Integration revoke deletes stored tokens and disables dependent tools. |
| S-41 | Reminder fires once at the correct local time, across DST and restarts. |
| S-42 | Retention job deletes expired logs, audio and memories on schedule. |

## 3. Example acceptance test
Given a task that sends an email,
When the agent proposes `email.send`,
Then the policy engine creates a pending approval,
And no email is sent before approval,
And approval is bound to the exact recipient, subject and body,
And the action is logged after execution.

## 4. Requirement traceability
Each FR and NFR in the SRS lists its S-xx tests; each threat in the Security Design lists its S-xx tests. `tools/check_docs.py` fails if a referenced scenario does not exist, if an FR has no scenario, or if a threat has no scenario.

## 5. Quality gates
- No critical/high security findings unresolved.
- All authorization tests pass.
- Side-effect tools have audit coverage.
- Database migrations tested both forward and restore strategy documented.
- Crash and provider failure paths tested.
- Release build signed and verified.
- Agent evaluation gates met (Agent Design section 8).
- Unauthorized-action tests blocked: 100%.

## 6. Test data
Use synthetic accounts, fake documents and sandbox integrations. Never use real personal mail or files in automated test environments. Keep a versioned Hindi/English/Hinglish voice corpus (synthetic or consented recordings) with noise and accent variants.

## 7. CI pipeline
Lint, format, type check, unit and contract tests, secret scan, dependency scan, migration test on a disposable database, and the security regression subset (S-03, S-05, S-15, S-16, S-17, S-18, S-21) on every pull request. Full end-to-end and evaluation suites run nightly and before release.
