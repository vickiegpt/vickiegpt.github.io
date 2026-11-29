# OpenRouter provider application — ZettAgent (draft answers)

Form: https://openrouter.ai/providers/apply (needs 易为's OpenRouter account to submit)

- **Provider name**: ZettAgent (Zettai LLC)
- **Website**: https://zettai.us
- **Contact**: yizheng@zettai.us
- **API base URL**: https://zettai.us/v1
- **Compatibility**: OpenAI-compatible chat/completions/embeddings/models;
  SSE streaming supported; Bearer API-key auth; usage object returned on
  every response (required by OpenRouter for billing).
- **Models offered**: qwen3.5-27b (Qwen3.5-27B Q4_K_M) — more as hardware grows.
- **Infrastructure story (differentiator)**: inference served from Zettai's
  own RISC-V (RVV) infrastructure — the CXL/RISC-V agentic-infra company.
- **Pricing**: TBD per Mtok (易为 to decide; must be set before applying).
- **Honest caveat before submitting**: current decode throughput on the
  27B/RISC-V box is ~0.5–1 tok/s with 2 concurrent slots. OpenRouter expects
  production-grade throughput/uptime from providers; recommend applying only
  after a GPU upstream is online, or applying with a smaller/faster model.
  The API layer is ready either way (swap ZETTAI_LLM_UPSTREAM).
