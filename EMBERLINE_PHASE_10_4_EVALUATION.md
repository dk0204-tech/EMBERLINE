# Emberline Phase 10.4 — Chat Model Evaluation Summary

Dataset: `backend/evaluations/chat_models_v1.jsonl` (`chat-eval-v1`, 12 curated synthetic cases).

Categories covered: factual, multi-step reasoning, long-context extraction (text and JSON), long-document summarization, code understanding, instruction following, data interpretation, technical explanation, multilingual input and insufficient-information honesty.

**Important:** Offline and mocked runs do not measure model answer accuracy. No live provider requests were made in this phase. Live mode is manual, needs explicit confirmation and may incur provider charges.

## Offline validation (no network)

Command: `cd backend && python scripts/evaluate_chat_models.py --mode offline`

Result: exit 0; dataset loaded (12 cases); payload, context and routing checks constructed for all four curated identities.

| Identity | Provider / model | Context | Profile output (standard) | Reasoning control (balanced) | Offline payload checks |
| --- | --- | --- | --- | --- | --- |
| `dk_alpha` | Gemini / `gemini-3.8-flash` | 1,048,576 | 4,096 | `thinkingLevel: MEDIUM` | No temperature/topP sent; thinking config built |
| `dk_beta` | Groq / `openai/gpt-oss-120b` | 131,072 | 4,096 | `reasoning_effort: medium`, `include_reasoning: false` | Uses `max_completion_tokens`; no `max_tokens`; no `reasoning_format`; documented effort only |
| `dk_gamma` | Groq / `qwen/qwen3.8-27b` | 131,072 | 4,096 | `reasoning_effort: medium`, `reasoning_format: hidden` | Uses `max_completion_tokens`; Fast uses `none`; Deep uses `high`; no `include_reasoning`; 2,048 image tokens |
| `dk_delta` | Browser-local Qwen2.5 0.5B | 4,096 | 256 fixed | None | Local-only metadata; never switches to hosted |

Offline checks also verified that no case modified the current user input and that every curated model resolves the expected generation profile. Offline mode explicitly reports that it does not measure answer quality.

## Mocked validation (no network)

Command: `cd backend && python scripts/evaluate_chat_models.py --mode mocked`

Result: exit 0; synthetic SSE responses parsed through the real provider adapters using `httpx.MockTransport`.

| Identity | Status | Parsed text | Finish reason |
| --- | --- | --- | --- |
| `dk_alpha` | `mock_transport_ok` | `mock answer` | `stop` |
| `dk_beta` | `mock_transport_ok` | `mock answer` | `stop` |
| `dk_gamma` | `mock_transport_ok` | `mock answer` | `stop` |
| `dk_delta` | `not_executed_browser_local` | n/a | n/a |

Additional mocked regression tests check Groq `length` finish reasons, Gemini `MAX_TOKENS` finish reasons and Gemini thought-part filtering. These checks prove payload and parsing behavior only, not live compatibility or answer accuracy.

## Live evaluation (not run in this phase)

Command template:

```bash
cd backend
python scripts/evaluate_chat_models.py --mode live --confirm-live \
  --models dk_alpha,dk_beta,dk_gamma \
  --cases factual-001,long-context-001,long-document-summary-001 \
  --report evaluations/reports/live.json
```

- Requires explicit `--confirm-live`; without it the command exits with status 2 and makes no requests.
- Uses only providers configured with keys in that process.
- Skips `dk_delta` because browser-local inference cannot run in the server CLI.
- Records model, profile, finish reason, duration, output hash and heuristic checks; stores no API secrets and no input prompts.
- Heuristic verification (`contains_all`, `contains_any`, `bullets_three`, `insufficient`) is not a full semantic grader. Review responses manually before making quality claims.

No live results are reported because no provider keys or paid-request approval were used.
