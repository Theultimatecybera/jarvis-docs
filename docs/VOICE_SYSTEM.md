# Voice System Design

## 1. Goals
Natural Hindi-English conversation, Hinglish recognition, low-latency response, interruption support and accessible controls.

## 2. Modes
- Push-to-talk: default on Android.
- Desktop hotkey or wake word: optional, opt-in. The wake-word detector runs on the device; no audio leaves the device until it triggers.
- Realtime voice session: streaming audio and response.
- Transcription fallback: upload/stream audio to speech-to-text.
- Text-only fallback: always available.

## 3. Pipeline
Microphone → echo cancellation and noise suppression → voice activity detection → speech recognition/realtime model → language and intent handling → orchestrator → response generation → text-to-speech/audio stream.

Transport: Opus or 16 kHz mono PCM over WebRTC or WebSocket to the provider using the short-lived credential from `POST /voice/sessions`. The backend never hands the client a permanent provider key. Verify the chosen provider's current Hindi and Hinglish support, pricing and limits against its documentation (Phase 0 spike).

## 4. Voice session states
`CONNECTING` → `LISTENING` → `THINKING` → `SPEAKING` → `LISTENING` (loop), with `ENDED` and `ERROR` terminal. Barge-in: user speech during `SPEAKING` stops playback immediately and returns to `LISTENING`. States are mirrored in the UI and in `voice_sessions.status`.

## 5. Hindi-English handling
- Detect language per utterance, not just per conversation.
- Support Devanagari, Roman-script Hindi (Hinglish) and mixed sentences; normalize before intent handling but keep the original transcript.
- Preserve names, code identifiers and technical terms.
- Allow user-selected preferred response language (`hi`, `en`, `hi-Latn`, or match the user).
- Check that the chosen TTS voice pronounces Hindi and code-mixed text acceptably.
- Maintain a test corpus of Hindi, English and Hinglish commands with varied accents and background noise. Start with at least 300 utterances (100 per language class) and track word/character error rate and intent success per class.
- Confirm ambiguous high-impact commands before execution.

## 6. Voice UX
- Visible microphone state.
- Clear recording indicator.
- Mute and end-session controls.
- Interrupt assistant playback.
- Show recognized transcript before sensitive actions.
- Offer text transcript and retry on recognition failure.

## 7. Voice safety
- Voice can request, but never approve, L2 or L3 actions. Ambient audio, a TV or another person's voice could otherwise authorize an action. Approvals are tapped in the approval UI (with step-up for L3).
- The transcript shown for confirmation comes from the recognizer, and the action summary is generated from the normalized tool arguments.
- Speaker verification is out of scope for V1.

## 8. Privacy
- Do not retain raw audio by default.
- If audio retention is enabled, disclose purpose and retention duration (maximum 30 days by default).
- Use short-lived session credentials.
- Never log raw audio or secrets in ordinary application logs.
- Transcripts follow the same retention and deletion rules as messages.

## 9. Android constraints
Do not promise unrestricted always-on background listening. Use push-to-talk, user-started foreground sessions (foreground service of type microphone with a visible notification) and notification actions consistent with current Android platform policies. Test on Android versions and OEM battery managers you intend to support. Request the microphone permission only when the user first starts a voice session.

## 10. Reliability
Handle network loss, provider timeout, audio permission denial, unsupported codec and transcription uncertainty. Fall back to text mode and report degraded functionality honestly. Low-confidence transcripts for high-impact commands trigger a read-back and confirmation instead of execution.

## 11. Targets
End of speech to first audio p50 ≤ 2 s and p95 ≤ 4 s; intent success per language class as set in the PRD. These are validated in Phase 2 against the test corpus.
