# Simon — WhatsApp Real-Estate Agent

**Simon** is a FastAPI application for **Realtors Round Tables**, a Kenya-focused real-estate customer-service assistant. It receives WhatsApp Cloud API messages, keeps per-customer context, searches property listings, schedules viewings, handles selected M-Pesa flows, and can notify the owner through Telegram.

The application combines:

- WhatsApp Cloud API webhooks and message delivery
- Redis for short-lived conversation context and deduplication
- Supabase/PostgreSQL for durable application data and conversation write-through
- Qdrant plus Cloudflare Workers AI embeddings for semantic property search
- A LangChain `create_agent` customer agent using `ChatNVIDIA` and ordered `ModelFallbackMiddleware` (Step 5 Preview → MiniMax M3.1 Flash → Nemotron 3.5 Lightning)
- Optional Tavily web search, Groq Whisper transcription, Telegram notifications, and Safaricom Daraja M-Pesa

> This README documents the behavior implemented in the repository. Some entries in the Makefile and some older helper modules are legacy utilities and are not the application entrypoint.

---

## Architecture

```text
WhatsApp Cloud API
        |
        v
GET /webhook                    POST /webhook
  verification                    |
                                  v
                    HMAC-SHA256 signature verification
                                  |
                                  v
                    parse first inbound message / WAMID
                                  |
                    Redis WAMID deduplication (1 hour)
                                  |
                                  v
                         message type router
                    +-------------+-------------+
                    |             |             |
                  text          audio       interactive
                    |             |             |
                    |       FFmpeg + Groq      |
                    |       Whisper transcript |
                    |             |             |
                    +-------------+-------------+
                                  |
                           handle_text()
                                  |
                Redis history + Supabase write-through
                                  |
                  profile and confirmed-viewing context
                                  |
                                  v
                    LangChain create_agent
                      + ModelFallbackMiddleware
                                  |
                         Native LangChain tools and transitional ToolRegistry adapters
                                  |
                    +-------------+-------------+
                    |             |             |
              Supabase        Qdrant        Telegram /
             properties      semantic       Daraja / Tavily
             and bookings     search          integrations
                                  |
                                  v
                    plain WhatsApp-safe text chunks
                                  |
                                  v
                         WhatsApp Cloud API
```

### Runtime components

| Layer | File | Responsibility |
|---|---|---|
| Application | [`src/main.py`](src/main.py) | Creates the FastAPI app and mounts WhatsApp, Telegram, M-Pesa, and uptime routes |
| Local launcher | [`main.py`](main.py) | Runs `src.main:app` on `0.0.0.0:8000` with reload and access logs disabled |
| WhatsApp routes | [`src/routes/webhook.py`](src/routes/webhook.py) | Webhook verification and inbound POST handling |
| Webhook pipeline | [`src/messages/webhook.py`](src/messages/webhook.py) | Signature validation, parsing, WAMID deduplication, dispatch, and acknowledgement |
| Validation | [`src/messages/validator.py`](src/messages/validator.py) | Verifies Meta's `X-Hub-Signature-256` header using HMAC-SHA256 |
| Parsing | [`src/messages/parser.py`](src/messages/parser.py) | Extracts the first message, sender, type, raw payload, and recipient phone-number ID |
| Message routing | [`src/messages/router.py`](src/messages/router.py) | Dispatches registered `text`, `audio`, and `interactive` handlers |
| Text handling | [`src/messages/chats/text_handler.py`](src/messages/chats/text_handler.py) | Builds customer context, calls the LLM, persists messages, and sends replies |
| Conversation cache | [`src/messages/chats/conversation.py`](src/messages/chats/conversation.py) | Stores bounded per-customer interaction history in Redis |
| Audio handling | [`src/messages/audios/`](src/messages/audios/) | Downloads, normalizes, validates, and transcribes WhatsApp voice notes |
| Interactive handling | [`src/messages/interactions/interactive_handler.py`](src/messages/interactions/interactive_handler.py) | Converts button, list, and flow replies into text conversations |
| WhatsApp sender | [`src/messages/sender.py`](src/messages/sender.py) | Sends text, typing indicators, CTAs, and quick replies through Meta's Graph API |
| Formatter | [`src/messages/formatter.py`](src/messages/formatter.py) | Converts model output to readable WhatsApp-safe text and splits long messages |
| LLM service | [`src/services/llm.py`](src/services/llm.py) | Converts application history, invokes the LangChain agent, and returns the legacy output shape |
| Agent | [`src/services/agent.py`](src/services/agent.py) | Builds `create_agent`, NVIDIA fallback middleware, runtime context, native LangChain tools, and transitional registry adapters |
| Tool registry | [`src/tools/registry.py`](src/tools/registry.py) | Transitional validation and execution layer for tools not yet migrated to native LangChain tools |
| Database service | [`src/services/db.py`](src/services/db.py) | Wraps Supabase operations for profiles, properties, messages, bookings, and payments |
| Redis service | [`src/core/redis.py`](src/core/redis.py) | Namespaced Redis store with circuit breaker and in-memory fallback |
| HTTP clients | [`src/clients/httpx_client.py`](src/clients/httpx_client.py) | Event-loop-scoped shared `httpx.AsyncClient` instances and shutdown handling |
| Lifecycle | [`src/uptime.py`](src/uptime.py) | Starts keep-alive tasks and closes shared clients on shutdown |

---

## Supported WhatsApp messages

The dispatcher currently registers only these handlers:

| Message type | Handler | Behavior |
|---|---|---|
| `text` | `handle_text` | Persists the message, adds customer context, invokes the LLM, and sends the reply |
| `audio` | `handle_audio` | Downloads and transcribes the voice note, then sends the transcript through the text flow |
| `interactive` | `handle_interactive` | Supports `button_reply`, `list_reply`, and `nfm_reply` by converting them to synthetic text |

Image, document, video, reaction, and other message directories exist in the source tree, but they are not currently registered in [`src/messages/router.py`](src/messages/router.py). Unsupported message types are logged and ignored.

### Webhook behavior

1. `GET /webhook` checks `hub.mode`, `hub.verify_token`, and `hub.challenge`.
2. `POST /webhook` verifies the raw request body against `X-Hub-Signature-256`.
3. The first inbound message is parsed from the Meta payload.
4. Its WhatsApp message ID (`wamid`) is deduplicated in Redis for one hour.
5. The registered handler is called.
6. A validly signed webhook is acknowledged with HTTP 200 even if handler execution fails. This prevents Meta from repeatedly retrying work that has already reached the application.

Outside explicit local-development mode, `META_APP_SECRET` must be set. If it is missing, verification is bypassed only when `LOCAL_DEV` is `1`, `true`, or `yes`; otherwise the webhook is rejected.

---

## LLM integration

The customer-facing assistant runs through LangChain `create_agent`. NVIDIA models use the dedicated `ChatNVIDIA` integration; explicitly configured OpenRouter, Groq, and custom OpenAI-compatible endpoints use `ChatOpenAI`.

`ask_llm()`:

1. Adds the system prompt from [`src/configs/prompts.py`](src/configs/prompts.py).
2. Adds the current customer profile and confirmed-viewing context when available.
3. Converts persisted conversation history into LangChain messages, retaining Step 5 reasoning metadata on assistant tool-call turns.
4. Imports native LangChain tools directly and adapts the remaining Pydantic ToolRegistry entries into structured tools without rewriting their handlers.
5. Runs the customer-facing agent through LangChain `create_agent`, which manages tool calls, tool results, and subsequent model turns.
6. Applies model-call and tool-call limits to stop runaway agent execution.

Tool failures are classified, sanitized, and returned to the model as structured output where possible. API keys, tokens, passwords, passkeys, and likely secrets are redacted from logs and error details.

### Provider resolution and model fallback middleware

[`resolve_llm_config()`](src/services/llm.py) retains the existing provider selection order:

1. An explicit `LLM_BASE_URL` together with `LLM_API_KEY`.
2. An explicit `LLM_PROVIDER` with the corresponding configured key.
3. Automatic detection in this order:
   - NVIDIA
   - OpenRouter
   - Groq

Poolside is not a supported chat provider. NVIDIA is the default provider and uses only NVIDIA model IDs and NVIDIA credentials.

The customer-facing assistant is built with LangChain `create_agent` in [`src/services/agent.py`](src/services/agent.py). For the NVIDIA configuration, `ModelFallbackMiddleware` supplies the following ordered fallback models:

| Priority | Model ID | Role |
|---|---|---|
| Primary | `stepfun-ai/step-5-preview` | StepFun reasoning model |
| Fallback 1 | `minimaxai/minimax-m3.1-flash` | NVIDIA-hosted MiniMax M3.1 Flash |
| Fallback 2 | `nvidia/nemotron-3.5-lightning-30b-a3b` | NVIDIA Nemotron 3.5 Lightning |

If a model call raises an exception, LangChain tries the configured fallback models in order. There is no application-level active-model rotation or cooldown timer: each new agent invocation starts with Step 5 Preview. Model-call and tool-call middleware enforce per-run limits.

**MiniMax deployment note:** NVIDIA lists MiniMax-M3.1-Flash as research-and-development-only. Check the NVIDIA evaluation terms and MiniMax Community License before using this fallback in a commercial production deployment.

The NVIDIA integration uses `ChatNVIDIA` rather than a generic OpenAI-compatible wrapper. Step 5 reasoning metadata remains attached to assistant messages during multi-step tool execution and is not emitted as customer-facing text. The final response strips visible `<think>...</think>` blocks.

### Tool identity and action authorization

Customer phone numbers are supplied by the WhatsApp request context and injected into the existing Pydantic tool payloads. Phone-number fields are omitted from the tool schemas shown to the model. The web channel has no trusted customer phone by default, so customer-specific tools requiring that identity are unavailable there.

Property creation is restricted to requests carrying a trusted `actor_role="staff"` context. WhatsApp and CLI sender identities are checked against the server-side comma-separated `SIMON_STAFF_PHONE_NUMBERS` allowlist; the model cannot grant itself staff privileges. M-Pesa STK initiation is blocked unless the current inbound WhatsApp message contains a clear affirmative request for an STK push or payment prompt and one unambiguous whole-KES amount. Negated, hypothetical, conditional, and information-seeking requests do not authorize a charge. The amount submitted by the model must match it exactly. The web channel cannot initiate payments.

---

## Registered agent tools

Legacy registry-backed tools are imported for side-effect registration in [`src/tools/__init__.py`](src/tools/__init__.py). Native LangChain tools are imported explicitly by the agent. Pydantic schemas define the JSON contracts exposed to the LLM.

### Property search and comparison

| Tool | Purpose |
|---|---|
| `search_properties` | Native LangChain tool with Pydantic input and result validation, decimal-safe listing prices, range validation, and structured Supabase filters; database failures are surfaced instead of reported as empty results |
| `semantic_search_properties` | Native LangChain tool using Cloudflare embeddings and Qdrant; Pydantic-validated results and decimal-safe prices, with optional structured filters; provider and vector-store failures surface as tool errors |
| `get_property_details` | Native LangChain read-only tool returning validated property details, decimal-safe prices, and an explicit listing-agent status |
| `compare_properties` | Native LangChain tool with Pydantic-validated listing records and outcomes, Decimal-safe prices and price-per-square-metre calculations, family fit, amenity overlap, and explicit missing IDs |
| `create_property` | Native LangChain staff-only listing write; reads authorization from trusted `ToolRuntime.context` and reports `success` or `partial_success` with explicit image-gallery and Qdrant indexing status |

Supported property types include `house`, `apartment`, `land`, `commercial`, `townhouse`, `villa`, `cottage`, `penthouse`, and `studio`. Supported listing types are `sale` and `rent`.

### Viewings and customer support

| Tool | Purpose |
|---|---|
| `schedule_property_viewing` | Creates a physical or virtual viewing only after Supabase returns a persisted booking ID; optional profile-enrichment failures are reported separately |
| `get_my_scheduled_viewings` | Native LangChain read tool; retrieves the active customer's viewings using trusted runtime identity |
| `cancel_property_viewing` | Cancels only a viewing owned by the active customer; repeated cancellation is idempotent and database failures are surfaced |
| `get_support_contact` | Native LangChain tool that returns Simon's contact details and an explicit listing-agent lookup status |

### Customer memory and conversation history

| Tool | Purpose |
|---|---|
| `save_customer_fact` | Persists a named customer fact; the tool only reports success after the Supabase profile upsert returns a saved row |
| `get_customer_preferences` | Native LangChain read tool; retrieves the active customer's profile using trusted runtime identity |
| `update_conversation_summary` | Persists the authoritative `conversation_summaries` row; the customer-profile metadata copy is a secondary best-effort backup |
| `notify_owner` | Sends a Telegram alert; latest-summary enrichment is best-effort and does not suppress the notification if the summary store is unavailable |
| `check_payment_history` | Native LangChain read tool; checks the active customer's successful M-Pesa history using trusted runtime identity |
| `search_past_conversations` | Native LangChain read tool; retrieves bounded history for the active customer using trusted runtime identity |

Unknown customer fact fields are stored in the `customer_profiles.metadata` JSONB column. The prompt asks the model to refresh conversation summaries after every three to four meaningful exchanges and to alert the owner for bookings, hot leads, human escalation, and meaningful negotiations.

### Finance and web search

| Tool | Purpose |
|---|---|
| `calculate_mortgage` | Native LangChain tool; uses Pydantic models and `Decimal` for deposit, loan principal, repayments, interest, acquisition costs, and affordability estimates |
| `web_search` | Native LangChain tool backed by Tavily's async SDK; validates search inputs and provider results with Pydantic and surfaces API failures |

Mortgage calculations are intentionally restricted to explicit customer requests. The calculator uses KES, a default 20% deposit, a default 13.5% annual rate, and a default 20-year term; these are estimates, not lending approvals.

### M-Pesa tools

| Tool | Purpose |
|---|---|
| `send_stk_push` | Starts a Safaricom Daraja STK Push, persists the transaction in Supabase without overwriting an early terminal callback, and reports persistence degradation explicitly |
| `check_transaction_status` | Queries or resolves an STK transaction and reports `pending`, `success`, `failed`, or `cancelled` |

The internal Daraja client is not exposed directly to the LLM. The LLM sees only the validated Pydantic tool wrappers.

---

## Property data and semantic search

The property service stores structured listings in Supabase and indexes searchable text in Qdrant.

- Qdrant collection: `properties`
- Vector size: `1024`
- Distance: cosine similarity
- Embedding model: Cloudflare Workers AI `@cf/qwen/qwen3-embedding-0.6b`
- Embedding batches: up to 20 texts; every vector must contain exactly 1024 dimensions
- Bulk indexing waits for Qdrant upserts to complete and raises with the failed-batch summary instead of returning a partial count
- Embedding provider failures are propagated; no silent provider fallback is attempted
- Qdrant payload indexes: `price`, `bedrooms`, `city`, `location`, `property_type`, `listing_type`, and `status`

[`src/tools/properties/__init__.py`](src/tools/properties/__init__.py) builds rich listing text, creates the collection when needed, indexes individual or all available properties, and applies Qdrant filters before semantic search. Bulk indexing returns `0` only when no available listings were found; failed embedding or Qdrant batches raise after the concurrent batch outcomes are collected.

There are two data paths:

- [`src/data/seed_properties.py`](src/data/seed_properties.py) contains a curated dataset covering Nairobi, the coast, Kangundo Road, and other Kenyan locations.
- [`src/data/ingest_properties.py`](src/data/ingest_properties.py) normalizes larger scraped CSV datasets, generates descriptions and image URLs, and adds a dedicated Kangundo Road dataset.

---

## Persistence and conversation state

### Redis

Redis is used for fast, short-lived state:

- Conversation history uses the `history` key prefix.
- Seen WhatsApp message IDs use the `seen_msg` prefix.
- M-Pesa pending transaction state and owner-chat state also use Redis-backed stores.
- History is capped by `MAX_HISTORY` entries, default `10`.
- History keys expire after `CONVERSATION_TTL_SECONDS`, default `604800` seconds (seven days).
- Redis operations use a circuit breaker with a 60-second cooldown.
- When Redis is unavailable, each `RedisStore` instance falls back to an instance-local in-memory dictionary. This keeps the process usable, but it is not shared across workers and is lost on restart.

### Supabase/PostgreSQL

Supabase is the durable store for:

- Properties and property metadata
- Customer profiles and free-form customer metadata
- Scheduled viewings
- M-Pesa transactions
- Conversation summaries
- Conversation messages
- Bot settings, including the owner Telegram chat ID

The text handler writes inbound and assistant messages through to `conversation_messages` while also maintaining the Redis context window. Inbound messages use the unique `wamid` column for database-level idempotency; assistant/system messages may have a null `wamid`.

`search_past_conversations` reads from this durable store with bounded pagination. There is currently no application deletion job for `conversation_messages`, so durable message retention is not the same as the seven-day Redis cache retention. Review [`PRIVACY_POLICY.md`](PRIVACY_POLICY.md) before production use and make its retention statement match the actual deployment policy.

---

## Outgoing WhatsApp formatting

Every normal text response passes through [`format_for_whatsapp()`](src/messages/formatter.py) in [`src/messages/sender.py`](src/messages/sender.py).

The formatter is a readability and transport layer. It does **not** convert Markdown into WhatsApp `*bold*`, `_italic_`, or `~strikethrough~` markup, and it does not render Unicode box-drawing tables.

Current behavior includes:

- Headings become uppercase text.
- Bold, italic, and strikethrough markers are removed.
- Images are removed.
- Links become `text (url)`.
- Blockquotes keep their `> ` prefix.
- Lists remain readable as plain `-` or numbered lines.
- Code blocks are rendered as an indented `Code:` section.
- Tables are summarized as simple property/detail lines rather than a grid.
- Long messages are split at block and paragraph boundaries where possible.
- Multiple chunks receive numeric prefixes.
- A hard split is used when an individual block cannot fit within the configured limit.

Relevant settings:

| Variable | Default | Description |
|---|---:|---|
| `WHATSAPP_MAX_MESSAGE_LENGTH` | `4096` | Maximum outgoing text length per WhatsApp message |
| `WHATSAPP_TABLE_MODE` | `text` | Retained formatter setting; current table output is plain readable text |
| `WHATSAPP_FORMAT_DEBUG` | `false` | Enables formatter diagnostics |

The sender also supports typing indicators, interactive CTA messages, and quick replies. Interactive send failures fall back to text where implemented.

---

## Audio messages

Voice notes follow this pipeline:

1. Extract the WhatsApp media ID and MIME type.
2. Resolve the media URL through Meta's two-step media API.
3. Download the original bytes into a temporary file.
4. Normalize the audio with FFmpeg to 16 kHz, mono WAV.
5. Validate the RIFF/WAVE output.
6. Transcribe with Groq Whisper (`GROQ_STT_MODEL`, default `whisper-large-v3`).
7. Build a synthetic text message from the transcript.
8. Reuse `handle_text()` so the transcript receives the same tools, memory, persistence, and response behavior as typed text.
9. Remove temporary files in a `finally` block.

If processing fails, the customer receives a retry message asking them to resend the voice note or type the request. Logs use a privacy-safe short sender tag rather than exposing the raw phone number. FFmpeg is required unless audio normalization is explicitly disabled with `NORMALISER_DISABLED=true`.

---

## Telegram owner integration

Telegram is used for owner alerts and owner-side status checks.

### Routes

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/telegram/webhook` | Telegram webhook health endpoint |
| `POST` | `/telegram/webhook` | Receives Telegram updates |
| `GET` | `/api/telegram/webhook` | Compatibility health endpoint |
| `POST` | `/api/telegram/webhook` | Compatibility receive endpoint |
| `POST` | `/telegram/set-webhook` | Registers the Telegram webhook with the Bot API |
| `GET` | `/telegram/info` | Returns Telegram bot/webhook information |

Supported owner commands include `/start` (or `.start`), `/setup` (or `.setup`), `/status`, `/summary <phone>`, and `/help`.

`/start` captures the owner's chat ID and persists it in memory, Redis, and Supabase. Notification lookup uses this order:

1. In-memory cache
2. Redis/memory store
3. Supabase `bot_settings`
4. `SIMON_CHAT_ID`

Telegram messages are split below Telegram's 4096-character limit. If Markdown parsing fails, the sender retries as plain text.

---

## M-Pesa and Daraja

The application uses the Safaricom Daraja **sandbox** by default (`MPESA_BASE_URL` is currently hardcoded to the sandbox URL in settings).

Implemented capabilities:

- OAuth client-credentials token generation with caching
- STK Push
- STK status query
- C2B URL registration
- Validation and confirmation callbacks
- Redis deduplication of callback work
- Best-effort persistence of successful transactions to Supabase

The STK state lifecycle exposed to the model is `pending`, `success`, `failed`, or `cancelled`. A newly submitted push remains `pending` until a callback or direct status query establishes a definitive result. STK request timeouts are not blindly retried because Safaricom may have accepted the request even when the response was delayed.

### Callback routes

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/mpesa/callback/{secret}` | STK callback |
| `POST` | `/mpesa/c2b/validation/{secret}` | C2B validation callback |
| `POST` | `/mpesa/c2b/confirmation/{secret}` | C2B confirmation callback |

The secret path segment is an application-level guard, not a Safaricom cryptographic signature. Daraja callbacks are not cryptographically signed by this implementation. For real-money deployments, also restrict access at the network or reverse-proxy layer to Safaricom's documented source ranges and keep the callback secret private.

The client generates STK timestamps using `Africa/Nairobi` time, validates Kenyan phone numbers in `254XXXXXXXXX` form, and avoids claiming payment success until a definitive result is available.

---

## HTTP API

The application entrypoint is `src.main:app`.

| Method | Path | Notes |
|---|---|---|
| `GET` | `/uptime` | Returns a simple service status message |
| `GET` | `/webhook` | Meta webhook verification |
| `POST` | `/webhook` | Meta inbound WhatsApp webhook |
| `GET`/`POST` | `/telegram/webhook` | Telegram health and update receiver |
| `GET`/`POST` | `/api/telegram/webhook` | Telegram compatibility aliases |
| `POST` | `/telegram/set-webhook` | Configure Telegram webhook |
| `GET` | `/telegram/info` | Inspect Telegram bot/webhook state |
| `POST` | `/mpesa/callback/{secret}` | Daraja STK callback |
| `POST` | `/mpesa/c2b/validation/{secret}` | Daraja C2B validation |
| `POST` | `/mpesa/c2b/confirmation/{secret}` | Daraja C2B confirmation |
| `GET` | `/api/properties/` | Search/list available properties with filters and pagination |
| `GET` | `/api/properties/{id}` | Retrieve full details for a single property |
| `POST` | `/api/properties/` | Create or update a property listing (requires HTTP Basic auth) |
| `DELETE` | `/api/properties/{id}` | Delete a property from Supabase and Qdrant (requires HTTP Basic auth) |
| `GET` | `/api/properties/total` | Count of matching available properties |

---

## Project structure

```text
.
├── main.py                         # Local uvicorn launcher
├── pyproject.toml                  # Package metadata and dependencies
├── uv.lock                         # Locked Python dependencies
├── .env.example                    # Environment variable template
├── SQl/
│   └── schema.sql                  # PostgreSQL/Supabase schema
├── scripts/
│   ├── check_db.py                 # Database diagnostics
│   ├── keep_alive.py               # Standalone Supabase/Qdrant pings
│   ├── migrate.py                  # Applies SQl/schema.sql
│   ├── seed_database.py            # Full ingest + seed + Qdrant indexing
│   └── seed_properties.py          # Curated sample seed + indexing
├── src/
│   ├── main.py                     # FastAPI application
│   ├── cli.py                      # Status, seed, sync, search, and chat CLI
│   ├── uptime.py                   # Application lifecycle keep-alive tasks
│   ├── clients/
│   │   └── httpx_client.py         # Shared async HTTP clients
│   ├── configs/
│   │   ├── constants.py            # Model constants
│   │   ├── prompts.py              # Assistant system prompt
│   │   └── settings.py             # Environment-backed settings
│   ├── core/
│   │   └── redis.py                # Redis store and fallback
│   ├── data/
│   │   ├── ingest_properties.py    # Scraped-data normalization
│   │   └── seed_properties.py      # Curated property records
│   ├── messages/
│   │   ├── audios/                 # Download, normalize, transcribe
│   │   ├── chats/                  # Text handling and Redis history
│   │   ├── interactions/           # Button/list/flow replies
│   │   ├── downloader.py            # Meta media downloader
│   │   ├── formatter.py             # WhatsApp-safe formatting/splitting
│   │   ├── parser.py                # Webhook payload parsing
│   │   ├── router.py                # Active message handlers
│   │   ├── sender.py                # WhatsApp API delivery
│   │   ├── validator.py             # HMAC signature checks
│   │   └── webhook.py               # Event-processing pipeline
│   ├── routes/
│   │   ├── telegram.py              # Telegram owner routes
│   │   ├── webhook.py               # WhatsApp routes
│   │   └── properties.py            # Property CRUD REST API routes
│   ├── services/
│   │   ├── db.py                    # Supabase data access
│   │   ├── llm.py                   # Chat Completions integration
│   │   └── telegram.py               # Telegram Bot API client
│   └── tools/
│       ├── embeddings.py             # Cloudflare Workers AI embeddings
│       ├── finance.py                # Mortgage calculator
│       ├── qdrant.py                 # Vector collection/client helpers
│       ├── registry.py               # LLM tool registry
│       ├── schedule_meeting.py       # Viewing tools
│       ├── support.py                # Contact/escalation tool
│       ├── tavily.py                 # Web search tool
│       ├── memory/                   # Profile, summaries, notifications, history
│       ├── mpesa/                    # Daraja client, tools, schemas, callbacks
│       └── properties/               # Structured and semantic property tools
├── tests/                            # Unit, integration, and live checks
└── .github/workflows/
    ├── ci.yml                        # Python 3.12/3.13 test and secret checks
    └── keep_alive.yml                # Scheduled Supabase/Qdrant pings
```

---

## Setup

### Prerequisites

- Python 3.12 or newer
- [`uv`](https://docs.astral.sh/uv/)
- FFmpeg for voice-note normalization
- A Meta WhatsApp Cloud API application and business phone number
- A Supabase project
- A Qdrant cluster
- Cloudflare Workers AI credentials for embeddings
- At least one configured LLM provider
- Redis is recommended for shared production state, but the application has an in-process fallback
- Optional: Groq for audio transcription, Tavily for web search, Telegram Bot API for owner notifications, and Safaricom Daraja for payments

### Install

```bash
git clone <repo-url>
cd Simon

# Create and activate a virtual environment if desired
uv venv
source .venv/bin/activate

# Install locked dependencies
uv sync

# Copy the repository template and fill in credentials
cp .env.example .env
```

`src/configs/settings.py` loads `.env` with override enabled, so local values should be reviewed carefully before starting the service.

### Start the API

Use the real FastAPI entrypoint:

```bash
uv run uvicorn src.main:app --reload
```

Or use the root launcher:

```bash
uv run python main.py
```

The launcher binds to `0.0.0.0:8000`, enables reload, and disables uvicorn access logs. For production, run a process manager with reload disabled and configure the platform's port and health checks appropriately.

The `webhook` Makefile target still points at the old `src.messages.webhook:app` path, and there is no `make dev` target. Prefer the direct uvicorn command above.

---

## CLI utilities

[`src/cli.py`](src/cli.py) provides operational and interactive commands:

```bash
# Check Supabase, Qdrant, embeddings, and the active LLM provider
uv run python -m src.cli status

# Seed the built-in curated dataset and index it in Qdrant
uv run python -m src.cli seed

# Index active Supabase properties in Qdrant
uv run python -m src.cli sync

# Run semantic property search
uv run python -m src.cli search "family home near schools in Nairobi" --limit 5

# Start an interactive LLM conversation
uv run python -m src.cli chat --phone 254700000000
```

Interactive chat accepts `exit`, `quit`, and `clear`.

---

## Database and indexing workflows

### Apply the schema

The schema is in [`SQl/schema.sql`](SQl/schema.sql) and creates:

- `properties`
- `customer_profiles`
- `mpesa_transactions`
- `scheduled_viewings`
- `property_inquiries`
- `conversation_summaries`
- `conversation_messages`
- `bot_settings`

It also defines property enums and indexes, a generated `price_per_sqm`, a unique property fingerprint, updated-at triggers, conversation indexes, and the unique inbound `wamid` constraint.

Apply it with a direct PostgreSQL connection:

```bash
uv run python scripts/migrate.py
```

`scripts/migrate.py` accepts `DATABASE_URL` or `SUPABASE_DB_URL`. If neither is present, it can build a Supabase pooler URL from `SUPABASE_URL` and `SUPABASE_DB_PASSWORD`.

### Seed data

Use the small curated seed:

```bash
uv run python scripts/seed_properties.py
```

Use the complete ingestion pipeline:

```bash
uv run python scripts/seed_database.py
```

The full seed combines normalized scraped records, Kangundo Road records, and curated exclusives. Both seed paths upsert into Supabase and index available properties into Qdrant.

### Diagnose the database

```bash
uv run python scripts/check_db.py
uv run python scripts/check_db.py --json
```

The diagnostic checks environment variables, DNS/TCP reachability, expected tables and columns, row access, and sample counts. Exit codes are:

- `0`: all checks passed
- `1`: one or more checks failed
- `2`: unexpected script failure

It distinguishes common discontinued-project/DNS, missing-schema, authentication, schema-mismatch, and empty-properties failures.

### Keep-alive pings

```bash
uv run python scripts/keep_alive.py
```

The standalone script performs harmless Supabase and Qdrant requests. The GitHub Actions workflow runs a similar keep-alive job every three days and supports manual dispatch. The application lifespan also starts background pings: Render every five minutes, and Supabase/Qdrant every six hours when configured.

---

## Environment variables

Copy `.env.example` to `.env`. Requiredness depends on which integrations are enabled; the table below describes the current settings rather than implying that every optional feature is needed for the API to boot.

### Core integrations

| Variable | Required for | Description |
|---|---|---|
| `SUPABASE_URL` | Durable data and customer context | Supabase project URL |
| `SUPABASE_KEY` | Durable data and customer context | Backend Supabase API key; never expose it to clients |
| `QDRANT_URL` | Semantic property search/indexing | Qdrant cluster URL |
| `QDRANT_API_KEY` | Authenticated Qdrant clusters | Qdrant API key |
| `CLOUDFLARE_ACCOUNT_ID` | Embeddings | Cloudflare account ID |
| `CLOUDFLARE_API_TOKEN` | Embeddings | Cloudflare Workers AI token |
| `META_ACCESS_TOKEN` | WhatsApp sending | Meta Graph API access token |
| `META_PHONE_NUMBER_ID` | WhatsApp sending | Business phone-number ID |
| `META_VERIFY_TOKEN` | `GET /webhook` verification | Token configured in Meta webhook settings |
| `META_APP_SECRET` | Secure webhook POST verification | Meta app secret used for HMAC-SHA256 |

### LLM providers

Configure either a custom endpoint or one of the automatically detected providers.

| Variable | Description |
|---|---|
| `LLM_PROVIDER` | Explicit provider selection when supported by the resolver |
| `LLM_BASE_URL` | Custom OpenAI-compatible API base URL |
| `LLM_API_KEY` | Key for the custom endpoint |
| `LLM_MODEL` | Model for the custom endpoint or explicit provider override |
| `LLM_TEMPERATURE` | Sampling temperature, default `0.7`, clamped to `0.0`–`2.0` |
| `LLM_MAX_OUTPUT_TOKENS` | Maximum model output tokens, default `4096` |
| `LLM_MAX_TOOL_ITERATIONS` | Maximum tool loop iterations, default `10` |
| `NVIDIA_API_KEY` | NVIDIA provider key; first automatic provider |
| `OPENROUTER_API_KEY` | OpenRouter provider key; second automatic provider |
| `GROQ_API_KEY` | Groq chat and transcription key |
| `GROQ_STT_MODEL` | Groq Whisper model, default `whisper-large-v3` |
| `GEMINI_API_KEY` | Loaded compatibility setting; Gemini is not currently selected by the active chat resolver |

### Conversation and formatting

| Variable | Default | Description |
|---|---:|---|
| `REDIS_URL` | `redis://localhost:6379` | Redis connection string |
| `MAX_HISTORY` | `10` | Number of recent Redis history entries per customer |
| `CONVERSATION_TTL_SECONDS` | `604800` | Redis history TTL; seven days by default |
| `WHATSAPP_MAX_MESSAGE_LENGTH` | `4096` | Maximum outgoing WhatsApp message length |
| `WHATSAPP_TABLE_MODE` | `text` | Table formatting setting; current output is readable plain text |
| `WHATSAPP_FORMAT_DEBUG` | `false` | Formatter debug logging |
| `NORMALISER_DISABLED` | unset | Set to `true` only when intentionally disabling audio normalization |
| `LOCAL_DEV` | unset | Allows missing Meta app-secret verification only for explicit local development values `1`, `true`, or `yes` |

### Optional tools and owner integrations

| Variable | Description |
|---|---|
| `TAVILY_API_KEY` | Enables `web_search` |
| `TELEGRAM_BOT_TOKEN` | Enables Telegram Bot API operations |
| `SIMON_CHAT_ID` | Fallback owner Telegram chat ID; `/start` can persist it dynamically |
| `RENDER_BASE_URL` | Public Render URL for keep-alive and Telegram webhook setup |
| `WEBHOOK_CALLBACK_URL` | Deployment callback URL used by deployment integrations |
| `SAMANTHA_API_KEY` | Compatibility/application setting |
| `SAMANTHA_API_KEY_ID` | Compatibility/application setting |
| `SAMANTHA_CLUSTER_ENDPOINT` | Compatibility/application setting |
| `SAMANTHA_CLUSTER_ID` | Compatibility/application setting |
| `PROPERTY_ADMIN_USER` | Username for property write API endpoints (default `admin`) |
| `PROPERTY_ADMIN_PASSWORD` | Password for property write API endpoints (default `changeme` — change in production) |
| `CORS_ALLOWED_ORIGINS` | Comma-separated allowed origins for cross-origin requests from external websites (default `*` — restrict in production) |

### M-Pesa and database migration settings

| Variable | Description |
|---|---|
| `CONSUMER_KEY` | Safaricom Daraja consumer key |
| `CONSUMER_SECRET` | Safaricom Daraja consumer secret |
| `PASSKEY` | Daraja STK Push passkey |
| `SHORTCODE` | Business shortcode or till configuration |
| `CALLBACK_URL` | Daraja STK callback URL |
| `MPESA_WEBHOOK_SECRET` | Secret path segment for M-Pesa callback routes |
| `DATABASE_URL` | Direct PostgreSQL URL for `scripts/migrate.py` |
| `SUPABASE_DB_URL` | Alternate direct PostgreSQL URL for migrations |
| `SUPABASE_DB_PASSWORD` | Used with `SUPABASE_URL` to construct a Supabase pooler URL |

Do not commit `.env`, API tokens, private keys, certificates, database URLs, or callback secrets. Backend keys such as `SUPABASE_KEY`, `META_ACCESS_TOKEN`, and M-Pesa credentials must remain server-side.

---

## Testing and CI

Install development dependencies with `uv sync` and run:

```bash
# Full test suite
uv run python -m pytest tests/ -v --tb=short

# Formatter tests
uv run python -m pytest tests/test_formatter.py -v
uv run python -m pytest tests/test_formatter_splitter.py -v

# A focused test file
uv run python -m pytest tests/test_llm.py -v
```

The GitHub Actions workflow runs on pushes and pull requests to `main` against Python 3.12 and 3.13. It installs the project, `pytest`, and `pytest-asyncio`, installs FFmpeg for audio-module test collection, runs the test suite, supplies test environment values, and performs a tracked-secret scan.

The repository includes unit tests, integration-style tests, data-integrity tests, provider checks, audio/downloader hardening tests, formatter tests, M-Pesa tests, tool-registry tests, and optional live-service checks. Tests that require live Supabase, Qdrant, Cloudflare, NVIDIA, or other external services should be run only when their credentials and service availability are intentionally configured.

---

## Operational and security notes

- Keep `META_APP_SECRET` configured in every non-local environment. The local bypass is explicit and should never be enabled for a public deployment.
- Treat `SUPABASE_KEY` as a backend credential. Do not put it in browser or mobile client code.
- The M-Pesa callback secret is not a cryptographic signature. Add network-level restrictions before handling real money.
- WhatsApp webhook deduplication is keyed by WAMID in Redis and inbound message persistence is protected by a unique database constraint. Use shared Redis in multi-worker deployments; the local fallback is process-local.
- The Redis window expires after seven days, but durable Supabase conversation messages currently do not have an automatic retention task.
- The default Daraja base URL is the sandbox. Verify all payment configuration before enabling a production account.
- The application acknowledges validly signed WhatsApp events even when downstream work fails. Monitor logs and durable message state for handler failures rather than relying on Meta retries.
- Shared HTTP clients are closed by the FastAPI lifespan. Avoid creating unbounded clients inside handlers.
- Audio files are temporary and removed after processing; FFmpeg and Groq credentials should be installed only in trusted runtime environments.
- Rotate any credential that has ever been committed to repository history or tracked deployment configuration, even if the file is later deleted.

---

## Makefile status

The Makefile contains useful convenience commands, but several entries are stale and should not be treated as the canonical interface:

- `make test` runs pytest.
- `make keep-alive` runs `scripts/keep_alive.py`.
- `make clean` removes Python caches.
- `make dev` does not exist.
- `make webhook` points to the obsolete `src.messages.webhook:app` target instead of `src.main:app`.
- `make gemini`, `make sql`, `make mpesa`, and some diagnostic targets reference modules or paths that are not current application entrypoints.

Use the direct `uv run` commands documented above until those targets are corrected.

---

## License

Proprietary — all rights reserved.
