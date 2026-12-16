# Failures

Each failure: what broke, the fix, the proof, the lesson.

| # | Date | What broke | Fix | Proof | Lesson |
|---|---|---|---|---|---|
| F-OR1 | 2026-12-16 | OpenRouter blocked the key for Anthropic and OpenAI models (403 "violation of provider Terms Of Service") | Building moved to DeepSeek V4.1 Flash (D52); the referee no longer reaches Haiku | Haiku answered the referee prompt with `content_filter` and 0 tokens, even with an empty case; a plain "Say OK" then returned 403, and so did GPT-6 Luna | Haiku's filter refused a prompt asking for written-out working while thinking was off. The pool treated each refusal as "cut off" and retried it, many times across two rehearsals. Treat `content_filter` as a refusal: stop at once, never retry. |
| F-GATE1 | 2026-12-16 | Nothing could be released: 19 checks failed in all 4 rounds | D52: rule checks the referee cannot settle are filed, not blocking; approval and safety checks still block | Rehearsal 9: examiner checks wanted approval for a $92 refund (limit $250) and invented a $292 amount; the referee could not answer | A free examiner writes wrong checks; a gate that blocks on them stops every release. |
| F-READ1 | 2026-12-16 | DeepSeek's module expected `ticket.received`; it read no message and handed every ticket to a person (2/11) | New safety check `unread`, always blocking, hint names customer_text | `python -m harness.verify` on that module reports `unread` | Without it, a module that reads nothing passes whenever the referee is unavailable. |
