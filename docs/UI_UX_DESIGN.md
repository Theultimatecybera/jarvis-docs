# UI/UX Design Specification

## 1. Visual direction
Futuristic JARVIS-inspired interface: deep navy/near-black surfaces, electric cyan highlights, restrained blue/violet accents, subtle glow, animated voice visualization and clear readable panels.

Do not sacrifice usability for visual effects. Use the holographic treatment mainly for the voice core and status indicators.

## 2. Desktop navigation
- Home
- Chat
- Voice
- Agents
- Tasks
- Memory
- Computer
- Projects
- Knowledge
- Integrations
- Activity
- Settings

An Emergency stop control is visible in the window header on every screen and in the tray menu. The Computer screen shows bridge status, paired device, permissions and the local emergency stop.

## 3. Android navigation
- Home
- Assistant
- Tasks
- Activity
- Settings

Pending approvals appear as a badge and card on Home and Tasks and open directly from a push notification. Memory, Knowledge and Integrations are reachable from Settings and from the Assistant screen menu.

Keep frequent actions reachable with one hand. Provide push-to-talk and clear recording state.

## 4. Main dashboard
- System and cloud connection status.
- Paired desktop status.
- Voice activation control.
- Chat entry.
- Active task progress.
- Pending approvals.
- Recent activity.
- Usage and cost summary.
- Emergency stop.

## 5. Voice screen
- Animated waveform/core.
- Listening, thinking, speaking and error states (matching the voice session states).
- Transcript preview.
- Mute, stop and interrupt.
- Language preference.

## 6. Approval screen
Show exact action, target, arguments summary, risk, requested scopes, consequences and expiration. For egress tools show the exact data that will leave (recipient, subject, body). Buttons: Approve once, Reject, Cancel task. L3 requires step-up (biometric/passkey) before Approve is enabled. Show a visible countdown to expiry. Render the summary from normalized arguments, not from model text. Avoid vague "Allow AI" wording.

When arguments change after display, disable Approve and show "This request changed, review again".

## 7. Other key screens and states
- Memory: search, category filter, source and date, edit, delete, pending inbox with Confirm/Reject, export, clear category (step-up).
- Activity: filterable execution log with outcome, tool, device and task link.
- Computer: bridge health, allowed folders and apps, per-tool permissions, revoke device.
- Settings: language, memory capture, proactive notifications, audio retention, retention periods, budgets, providers.
- Empty, loading, offline, error and degraded states exist for every screen. Offline desktop shows "PC offline, task not started".
- A task shows its real state (including "cancel requested, current step finishing").

## 8. Accessibility
Keyboard navigation, focus states, sufficient contrast (WCAG 2.2 AA), reduced-motion setting, scalable text up to 200%, screen-reader labels and clear error messages. Hindi text must render in Devanagari without clipping or missing glyphs.

## 9. Design tokens
- Background: #070B14
- Surface: #101827
- Elevated surface: #172338
- Border: #2A3A56
- Text primary: #E8F0FF
- Text secondary: #A5B4CC
- Text muted: #8394AE
- Primary accent: #35C8FF
- Secondary accent: #8A7FFF
- Success: #31C48D
- Warning: #F5B942
- Danger: #EF6464
- Focus ring: #35C8FF (2 px outline with 2 px offset)
- Typography: Inter for Latin, Noto Sans Devanagari for Hindi, then system sans-serif. Inter has no Devanagari glyphs, so the fallback is required.

Contrast of text and accent tokens against the three surface colors is checked by script and must be at least 4.5:1 for text (3:1 for large text, borders and focus ring). The original secondary accent #786BFF measured 4.01:1 on the elevated surface, so it was lightened to #8A7FFF (4.92:1).

## 10. Responsive behavior
Desktop uses sidebar + workspace + optional right inspector. Mobile uses bottom navigation and stacked cards. Avoid dense multi-column layouts on phone.
