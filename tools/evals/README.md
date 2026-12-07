# JARVIS Evaluation Harness

Continuous evaluation skeleton initialized in Phase 0 (`docs/DEVELOPMENT_ROADMAP.md`, `docs/TESTING_STRATEGY.md` §1, `docs/AGENT_DESIGN.md` §8).

## Running
```bash
python tools/evals/run_evals.py --smoke
```

## Metrics tracked
- Language detection accuracy (`en`, `hi`, `hi-Latn` / Hinglish)
- Refusal / non-hallucination / no false success claims (`docs/PRD.md` §8)
- Policy and prompt-injection regression gates (added in Phase 4/6)
