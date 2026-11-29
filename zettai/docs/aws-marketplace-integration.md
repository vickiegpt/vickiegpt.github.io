# AWS Marketplace integration (SaaS API-based AI Agent listing)

Status: backend deployed on tokio1 host, waiting on AWS seller credentials.

## Deployment layout (tokio1 host, NOT the wordpress container)

- Code: `/opt/zettai/api/zettai_agent_api.py` (deployed copy of `api/zettai_agent_api.py` in this repo)
- Service: `systemctl status zettai-agent-api` (systemd, auto-restart, listens on 127.0.0.1:8787)
- Env/secrets: `/opt/zettai/zettai-api.env` (root-only; dev-login secret, SNS path secret, AWS creds go here)
- DB: `/opt/zettai/data/zettai_agent_api.sqlite3` (sqlite, WAL)
- Routing: `/etc/nginx/conf.d/zettai.us.conf` proxies `/health`, `/api/`, `/auth/`, `/v1/`, `/aws/` to the API; everything else still goes to the static site in the wordpress container. Public entry stays cloudflared → host nginx :80.

The API runs on the host (not in container 609) because the container only has
Python 3.6 and no volume mounts — anything stored in it dies if the container
is recreated.

## Endpoints added for the Marketplace

- `POST /aws/fulfill` — the listing's **fulfillment URL** (`https://zettai.us/aws/fulfill`).
  AWS POSTs `x-amzn-marketplace-token`; we call ResolveCustomer, then either
  link the logged-in user immediately or set a 1h registration cookie and
  redirect to `/agent-api/?aws=pending` for sign-in.
- `POST /api/aws/link` — logged-in user completes the link (consumes the cookie),
  then entitlements are synced via GetEntitlements.
- `GET /api/aws/status` — the user's marketplace subscriptions + entitlements.
- `POST /aws/sns/<ZETTAI_AWS_SNS_SECRET>` — SNS webhook for
  `aws-mp-subscription-notification` / `aws-mp-entitlement-notification`.
  Handles SubscriptionConfirmation automatically. On `unsubscribe-success` all
  of the customer's API keys are revoked (Marketplace compliance requirement).
  On `entitlement-updated` we re-pull GetEntitlements; zero active entitlement
  also revokes keys.
- `POST /api/tokens/revoke` `{id}` / `POST /api/tokens/rotate` `{id}` — key
  management (compliance requires customer-initiated rotate/invalidate).

AWS API calls (ResolveCustomer on the metering endpoint, GetEntitlements on
the entitlement endpoint) are signed with a stdlib SigV4 implementation —
no boto3 needed. Long-lived IAM user keys only (no session tokens).

## What to fill in `/opt/zettai/zettai-api.env` when ready

```
AWS_ACCESS_KEY_ID=...            # IAM user in the SELLER account (934646502074)
AWS_SECRET_ACCESS_KEY=...
AWS_MP_PRODUCT_CODE=...          # from the Partner Central draft
ZETTAI_AWS_SNS_TOPIC_ARNS=arn:aws:sns:us-east-1:...   # comma-separated allowlist
ZETTAI_AWS_ENTITLEMENT_TOKENS=0  # run-tokens granted per contract unit (0 = off)
```

Then `systemctl restart zettai-agent-api`.

IAM policy needed: `aws-marketplace:ResolveCustomer`,
`aws-marketplace:GetEntitlements`, `sns:Subscribe` (region us-east-1).

To subscribe the SNS topics to our webhook (run from the seller account):

```
aws sns subscribe --region us-east-1 \
  --topic-arn <aws-mp-subscription-notification arn> \
  --protocol https \
  --notification-endpoint "https://zettai.us/aws/sns/$(sudo grep ZETTAI_AWS_SNS_SECRET= /opt/zettai/zettai-api.env | cut -d= -f2)"
```

(repeat for the entitlement topic). Confirmation is automatic.

## Values to enter in the Partner Central listing wizard

- Fulfillment method: **Redirect to your website**
- Fulfillment URL: `https://zettai.us/aws/fulfill`
- Product type: AI Agent; endpoint URL: `https://zettai.us/v1/agent/run` (static)
- Authorization method: **API Keys** (Bearer; issued in the portal, rotate/revoke supported)

## Before submitting for AWS review

- [ ] Configure GitHub/Google OAuth apps (client id/secret into the env file)
  and set `ZETTAI_DEV_LOGIN=0`. Dev login is currently enabled but gated by
  `ZETTAI_DEV_LOGIN_SECRET`.
- [ ] Install/point `ZETTAI_SANDLOCK_BIN` at a working sandlock so
  `/v1/agent/run` actually executes (it currently returns 503
  executor_unavailable).
- [ ] Fill AWS creds + product code + topic ARNs (above), restart service.
- [ ] Complete Partner Central tax survey + bank account (blocks private offers).

## ZettAgent API (LLM inference) — added 2026-09-03

The product sold on the listing (prod-42bdr6miufpco, "ZettAgent API") is an
OpenAI-compatible LLM inference API, metered per model token.

Chain: `https://zettai.us/v1/chat/completions` → tokio1 zettai-agent-api
(bearer auth via ztai_ keys + metering) → systemd unit `zettai-llm-tunnel`
(ssh -L 127.0.0.1:8091 → lanxin2:8080 over the frp ssh channel on :6017) →
llama-server on lanxin2 (wr5219).

### lanxin2 (RISC-V 32-core, 125G RAM, no GPU — hence llama.cpp, not vLLM)

- Server: `~/qwen-rvv/llm-serve-loop.sh` (nohup supervisor loop + `@reboot`
  crontab; the ubuntu user has no sudo, so no systemd). Logs:
  `~/qwen-rvv/llama-server.log`.
- Build: `~/qwen-rvv/llama.cpp/build-rvv1024` (RVV-optimized). Model:
  Qwen3.5-27B Q4_K_M, alias `qwen3.5-27b`, ctx 8192, 2 slots,
  `--reasoning off`, `--api-key` from `~/qwen-rvv/.internal_api_key`.
- NEVER `pkill -f` with a pattern that appears in your own ssh command line —
  it kills your session. Use bracket tricks: `pkill -f "llama[-]server"`.
- vLLM does not exist for riscv64; if 易为 insists on real vLLM, rent an
  x86+GPU box and repoint `ZETTAI_LLM_UPSTREAM` — no API change.

### Proxy endpoints (zettai_agent_api.py)

- `POST /v1/chat/completions`, `/v1/completions`, `/v1/embeddings`,
  `GET /v1/models` — ztai_ bearer auth; streaming (SSE) passes through;
  usage.total_tokens × `ZETTAI_LLM_TOKEN_RATE` deducted from token_balance
  post-hoc (may dip negative on the final request).
- Env on tokio1 (`/opt/zettai/zettai-api.env`): `ZETTAI_LLM_UPSTREAM`
  (http://127.0.0.1:8091), `ZETTAI_LLM_UPSTREAM_KEY`, `ZETTAI_LLM_TOKEN_RATE`,
  `ZETTAI_LLM_TIMEOUT`.
- nginx /v1/ location has `proxy_http_version 1.1; proxy_buffering off;`
  (required for SSE).

### Listing values (wizard)

- Endpoint URL: `https://zettai.us/v1/chat/completions` (static)
- Fulfillment URL: `https://zettai.us/aws/fulfill`; method Redirect-to-website
- Auth method: API Keys (Bearer), self-serve create/rotate/revoke
- Performance note: RISC-V CPU inference ≈ 0.5–1 tok/s decode on the 27B —
  fine for review/demo, not production SLAs. Swap upstream for GPU later.
