# 0003. Provider seam: offline by default, Gemini optional

`RAG_PROVIDER=offline` (default) or `gemini`.

- **Offline:** an extractive answerer (the top chunks, formatted) and a rule-based query rewrite (if a message names no invoice id, reuse the last one in the session).
- **Gemini:** generation and rewrite only; retrieval stays local. `google-genai` is an optional extra, imported lazily and not in the image.

The Gemini path is unit-tested against a stub and has **never been run live**, by us or by CI.
