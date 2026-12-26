# Habilidades y plugins de Hermes Agent en AXIOM

Fuente: [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) (commit `088f657`, MIT). Lista generada el 2026-10-29. Para verlas en vivo, pregúntale a AXIOM: «¿qué habilidades tienes?» (`listar_habilidades`) o «¿qué habilidades de Hermes puedo instalar?» (`instalar_habilidad_hermes` sin nombre). Para instalar una: «instala la habilidad de Hermes <nombre>» (te pide permiso).

## 1. Instaladas en AXIOM (33)

En `skills/hermes/<categoría>/`. AXIOM las usa solo cuando tu pedido calza con una.

| Categoría | Habilidad | Qué hace |
|---|---|---|
| creative | `architecture-diagram` | Dark-themed SVG architecture/cloud/infra diagrams as HTML. |
| creative | `ascii-video` | ASCII video: convert video/audio to colored ASCII MP4/GIF. |
| creative | `baoyu-infographic` | Infographics: 21 layouts x 21 styles (信息图, 可视化). |
| creative | `claude-design` | Design one-off HTML artifacts (landing, deck, prototype). |
| creative | `humanizer` | Humanize text: strip AI-isms and add real voice. |
| creative | `manim-video` | Manim CE animations: 3Blue1Brown math/algo videos. |
| creative | `p5js` | p5.js sketches: gen art, shaders, interactive, 3D. |
| creative | `popular-web-designs` | 54 real design systems (Stripe, Linear, Vercel) as HTML/CSS. |
| creative | `songwriting-and-ai-music` | Songwriting craft and Suno AI music prompts. |
| email | `email-inbox-triage` | Triage an inbox: prioritize threads, draft replies safely. |
| email | `himalaya` | Himalaya CLI: IMAP/SMTP email from terminal. |
| media | `youtube-content` | YouTube transcripts to summaries, threads, blogs. |
| note-taking | `obsidian` | Read, search, create, and edit notes in the Obsidian vault. |
| productivity | `document-to-action-items` | Extract cited obligations, deadlines, tasks from documents. |
| productivity | `google-workspace` | Gmail, Calendar, Drive, Docs, Sheets via gws CLI or Python. |
| productivity | `maps` | Geocode, POIs, routes, timezones via OpenStreetMap/OSRM. |
| productivity | `meeting-action-items` | Turn meeting notes into cited decisions, owners, tickets. |
| productivity | `microsoft-office` | Create, read, and edit Word, PowerPoint, and Excel files. |
| productivity | `pdf` | PDF files: create, read, merge, fill, OCR, edit text. |
| productivity | `product-price-monitor` | Watch product, flight, or listing prices; alert on target. |
| productivity | `weekly-review-planning` | Weekly reset: commitments, stalled work, next-week plan. |
| research | `arxiv` | Search arXiv papers by keyword, author, category, or ID. |
| research | `competitor-news-monitor` | Watch named companies for material news; cited digests. |
| research | `grounded-citations` | Ground answers and documents in cited, verifiable sources. |
| software-development | `codebase-inspection` | Inspect codebases w/ pygount: LOC, languages, ratios. |
| software-development | `dogfood` | Exploratory QA of web apps: find bugs, evidence, reports. |
| software-development | `github` | GitHub via gh CLI: PRs, issues, reviews, repos, auth. |
| software-development | `requesting-code-review` | Pre-commit review: security scan, quality gates, auto-fix. |
| software-development | `simplify-code` | Parallel 4-agent cleanup of recent code changes. |
| software-development | `spike` | Throwaway experiments to validate an idea before build. |
| software-development | `systematic-debugging` | 4-phase root cause debugging: understand bugs before fixing. |
| software-development | `test-driven-development` | TDD: enforce RED-GREEN-REFACTOR, tests before code. |
| web | `blocked-page-recovery` | Use when a fetch fails: 403/429, paywall, WAF, bot wall. |

## 2. Opcionales para instalar (149; 114 sirven en Windows)

✓ = se puede instalar en tu PC · ✗ = solo macOS/Linux o es del interior de Hermes (AXIOM no la instala).


### autonomous-ai-agents

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `agent-merge-conflict-arbiter` | Neutral arbiter for merge conflicts between two agents. |
| ✓ | `antigravity-cli` | Operate the Antigravity CLI (agy): plugins, auth, sandbox. |
| ✓ | `blackbox` | Delegate coding tasks to the Blackbox AI multi-model CLI. |
| ✓ | `dynamic-workflow` | Plan-in-code fan-outs, adversarial verification, waves. |
| ✓ | `grok` | Delegate coding to xAI Grok Build CLI (features, PRs). |
| ✓ | `honcho` | Configure and troubleshoot Honcho memory for Hermes. |
| ✓ | `opencode` | Delegate coding to OpenCode CLI (features, PR review). |
| ✗ | `openhands` | Delegate coding to OpenHands CLI (model-agnostic, LiteLLM). |

### blockchain

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `evm` | Read-only EVM client: wallets, tokens, gas across 8 chains. |
| ✓ | `hyperliquid` | Hyperliquid market data, account history, trade review. |
| ✓ | `solana` | Query Solana wallets, tokens, txs, and NFTs in USD. |

### communication

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `one-three-one-rule` | 1-3-1 decision briefs: problem, three options, one pick. |

### creative

| | Habilidad | Qué hace |
|---|---|---|
| ✗ | `ai-presenter-video` | Make a verified AI presenter video from script + image. |
| ✓ | `anatomy` | Explain an idea as an interactive isometric machine figure. |
| ✓ | `archify` | Validated interactive HTML diagrams, upstream-maintained. |
| ✓ | `ascii-art` | ASCII art: pyfiglet, cowsay, boxes, image-to-ascii. |
| ✓ | `auteur` | Design and build cinematic, award-level web pages. |
| ✓ | `baoyu-article-illustrator` | Article illustrations: type × style × palette consistency. |
| ✓ | `baoyu-comic` | Knowledge comics (知识漫画): educational, biography, tutorial. |
| ✓ | `brag` | Project launch video via Hyperframes, upstream-maintained. |
| ✓ | `brag-slim` | Launch video from a project or URL, upstream-maintained. |
| ✓ | `comfyui` | Generate images, video, and audio via diffusion workflows. |
| ✓ | `concept-diagrams` | Generate flat, minimal educational SVG visuals as HTML. |
| ✓ | `creative-ideation` | Generate ideas via named methods from creative practice. |
| ✓ | `design-md` | Author/validate/export Google's DESIGN.md token spec files. |
| ✓ | `draw-your-font` | Turn a handwriting photo into an installable TTF font. |
| ✗ | `dream-loop` | Build stunning 3D scenes via a concept-art fidelity loop. |
| ✓ | `excalidraw` | Hand-drawn Excalidraw JSON diagrams (arch, flow, seq). |
| ✗ | `heartmula` | HeartMuLa: Suno-like song generation from lyrics + tags. |
| ✓ | `hyperframes` | Render MP4/WebM videos from HTML compositions. |
| ✓ | `impeccable` | Frontend design guidance, upstream-maintained (impeccable). |
| ✓ | `ip-as-logo` | Design minimal cute IP mascot marks readable at 32px. |
| ✓ | `kanban-video-orchestrator` | Plan and run multi-agent video production pipelines. |
| ✓ | `meme-generation` | Create meme PNGs from templates with Pillow text overlay. |
| ✓ | `mono-color` | Generate one- or two-ink editorial print poster images. |
| ✓ | `pixel-art` | Pixel art w/ era palettes (NES, Game Boy, PICO-8). |
| ✓ | `pretext` | Build creative browser demos with DOM-free text layout. |
| ✓ | `simple-english` | Rewrite text to ASD-STE100 Simplified Technical English. |
| ✓ | `sketch` | Throwaway HTML mockups: 2-3 design variants to compare. |
| ✓ | `social-media-content-calendar` | Plan multi-platform social campaigns: briefs to posting. |
| ✗ | `system-atlas` | Build explorable isometric architecture atlases as HTML. |
| ✓ | `tldraw-offline` | Drive and script tldraw offline canvases with an agent. |
| ✓ | `unreal-mcp` | Automate Unreal Engine editor scenes, actors, and renders. |

### data-science

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `jupyter-notebook` | Iterative Python via live Jupyter kernel (hamelnb). |

### devops

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `actual-setup` | Set up Actual Computer (actual.inc) inference in Hermes. |
| ✓ | `docker-management` | Manage Docker containers, images, volumes, and Compose. |
| ✗ | `hermes-s6-container-supervision` | Modify or debug s6 services in the Hermes Docker image. |
| ✓ | `inference-sh-cli` | Run 150+ AI apps (image, video, LLM) via inference.sh CLI. |
| ✓ | `pinggy-tunnel` | Zero-install localhost tunnels over SSH via Pinggy. |
| ✗ | `setup-wizard-generator` | Generate a bash wizard guiding a human through manual setup. |
| ✗ | `watchers` | Poll RSS, JSON APIs, and GitHub with watermark dedup. |

### dogfood

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `adversarial-ux-test` | Roleplay a hostile user to find and triage UX pain points. |

### email

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `agentmail` | Use when an agent needs AgentMail CLI email inboxes. |

### finance

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `3-statement-model` | Build integrated IS/BS/CF financial workbooks in Excel. |
| ✓ | `comps-analysis` | Build comparable-company valuation workbooks in Excel. |
| ✓ | `dcf-model` | Build discounted cash flow valuation workbooks in Excel. |
| ✓ | `excel-author` | Build auditable financial workbooks headless via openpyxl. |
| ✓ | `lbo-model` | Build leveraged buyout workbooks with IRR/MOIC in Excel. |
| ✓ | `merger-model` | Build M&A accretion/dilution workbooks in Excel. |
| ✓ | `polymarket` | Query Polymarket: markets, prices, orderbooks, history. |
| ✓ | `pptx-author` | Build PowerPoint decks headless with python-pptx. |
| ✓ | `stocks` | Stock quotes, history, search, compare, crypto via Yahoo. |

### gaming

| | Habilidad | Qué hace |
|---|---|---|
| ✗ | `minecraft-modpack-server` | Host modded Minecraft servers (CurseForge, Modrinth). |
| ✓ | `pokemon-player` | Play Pokemon via headless emulator + RAM reads. |

### general

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `yuanbao` | Yuanbao (元宝) groups: @mention users, query info/members. |

### health

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `fitness-nutrition` | Workout planning, macros, and body metrics via wger/USDA. |
| ✓ | `neuroskill-bci` | Use live BCI cognitive and mood state from NeuroSkill. |

### mcp

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `fastmcp` | Build, test, and deploy Python MCP servers. |
| ✗ | `mcp-oauth-remote-gateway` | Manual OAuth for remote MCP servers on headless gateways. |
| ✓ | `mcporter` | List, auth, and call MCP servers/tools from the terminal. |

### media

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `gif-search` | Search/download GIFs from Tenor via curl + jq. |
| ✓ | `songsee` | Audio spectrograms/features (mel, chroma, MFCC) via CLI. |

### mlops

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `accelerate` | Run PyTorch training across GPUs with minimal changes. |
| ✗ | `axolotl` | Axolotl: YAML LLM fine-tuning (LoRA, DPO, GRPO). |
| ✓ | `chroma` | Embedding database for RAG and semantic search. |
| ✓ | `dspy` | DSPy: declarative LM programs, auto-optimize prompts, RAG. |
| ✗ | `evaluating-llms-harness` | lm-eval-harness: benchmark LLMs (MMLU, GSM8K, etc.). |
| ✗ | `faiss` | Fast vector similarity search at billion scale. |
| ✗ | `flash-attention` | Speed up long-sequence transformer training and inference. |
| ✓ | `lambda-labs` | On-demand GPU cloud instances for ML training. |
| ✓ | `llama-cpp` | llama.cpp local GGUF inference + HF Hub model discovery. |
| ✓ | `modal` | Serverless GPU cloud for ML jobs and model APIs. |
| ✗ | `nemo-curator` | Curate LLM training data: dedupe, filter, PII redaction. |
| ✗ | `obliteratus` | OBLITERATUS: abliterate LLM refusals (diff-in-means). |
| ✓ | `peft` | Fine-tune large LLMs with LoRA on limited GPU memory. |
| ✗ | `pytorch-fsdp` | Fully sharded data-parallel training for large models. |
| ✓ | `pytorch-lightning` | Clean training loops with built-in distributed support. |
| ✓ | `saelens` | Train sparse autoencoders to interpret model features. |
| ✓ | `segment-anything-model` | SAM: zero-shot image segmentation via points, boxes, masks. |
| ✗ | `serving-llms-vllm` | vLLM: high-throughput LLM serving, OpenAI API, quantization. |
| ✓ | `simpo` | Reference-free preference alignment, simpler than DPO. |
| ✗ | `slime` | RL post-training for LLMs with Megatron and SGLang. |
| ✗ | `tensorrt-llm` | High-throughput LLM inference on NVIDIA GPUs. |
| ✗ | `torchtitan` | Pretrain LLMs at scale with PyTorch 4D parallelism. |
| ✗ | `unsloth` | Unsloth: 2-5x faster LoRA/QLoRA fine-tuning, less VRAM. |

### payments

| | Habilidad | Qué hace |
|---|---|---|
| ✗ | `mpp-agent` | Pay HTTP 402 APIs via Machine Payments Protocol (MPP). |
| ✗ | `stripe-link-cli` | Agent payments via Stripe Link — cards, SPT, approvals. |
| ✗ | `stripe-projects` | Provision SaaS services + sync creds via Stripe Projects. |

### productivity

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `airtable` | Airtable REST API via curl. Records CRUD, filters, upserts. |
| ✓ | `box` | Box manages cloud files, sharing, search, and metadata. |
| ✓ | `canvas` | Fetch Canvas LMS courses and assignments via API token. |
| ✓ | `decision-questionnaire` | Turn an unanswerable decision into a questionnaire doc. |
| ✗ | `here-now` | Publish sites to {slug}.here.now and store files in Drives. |
| ✓ | `live-dashboard` | Build self-updating dashboards from live sources. |
| ✗ | `memento-flashcards` | Spaced-repetition flashcards: create, review, quiz, export. |
| ✓ | `notion` | Notion API + ntn CLI: pages, databases, markdown, Workers. |
| ✓ | `property-listings` | Present property and rental listings as desktop cards. |
| ✓ | `shop` | Shop catalog search, checkout, order tracking, returns. |
| ✓ | `shopify` | Query Shopify Admin/Storefront GraphQL APIs via curl. |
| ✓ | `siyuan` | Query and edit a SiYuan knowledge base via its API. |
| ✓ | `telephony` | Provision Twilio numbers, SMS/MMS, and AI outbound calls. |

### research

| | Habilidad | Qué hace |
|---|---|---|
| ✗ | `bioinformatics` | Gateway to 400+ genomics and computational biology skills. |
| ✓ | `blogwatcher` | Monitor blogs and RSS/Atom feeds via blogwatcher-cli tool. |
| ✗ | `darwinian-evolver` | Evolve prompts/regex/SQL/code with Imbue's evolution loop. |
| ✓ | `domain-intel` | Passive recon of subdomains, SSL certs, WHOIS, and DNS. |
| ✓ | `drug-discovery` | Drug discovery: ChEMBL search, drug-likeness, interactions. |
| ✓ | `duckduckgo-search` | Free keyless web, news, and image search via ddgs. |
| ✓ | `gitnexus-explorer` | Serve an interactive codebase knowledge graph web UI. |
| ✓ | `llm-wiki` | Karpathy's LLM Wiki: build/query interlinked markdown KB. |
| ✓ | `osint-investigation` | Follow the money via public records and sanctions data. |
| ✓ | `parallel-cli` | Agent-native web search, deep research, and enrichment. |
| ✗ | `qmd` | Hybrid local search over notes, docs, and transcripts. |
| ✗ | `research-paper-writing` | Write ML papers for NeurIPS/ICML/ICLR: design→submit. |
| ✓ | `rss-feeds` | Read RSS, Atom, JSON feeds; discover feeds behind a page. |
| ✓ | `scrapling` | Scrape sites with stealth browsing and Cloudflare bypass. |
| ✗ | `searxng-search` | Free keyless meta-search aggregating 70+ engines. |

### security

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `1password` | Set up op CLI, sign in, and read or inject secrets. |
| ✓ | `godmode` | Jailbreak LLMs: Parseltongue, GODMODE, ULTRAPLINIAN. |
| ✓ | `oss-forensics` | GitHub supply-chain forensics: recovery, IOCs, reporting. |
| ✓ | `sherlock` | Find accounts for a username across 400+ platforms. |
| ✓ | `unbroker` | Remove your info from data-broker sites, by name or phone. |
| ✗ | `web-pentest` | Authorized web pentest: recon, proof-based exploits, report. |

### smart-home

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `openhue` | Control Philips Hue lights, scenes, rooms via OpenHue CLI. |

### social-media

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `reddit-reading` | Read Reddit: subreddits, search, threads, users. No browser. |

### software-development

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `ast-grep` | AST-aware structural code search and rewrite via ast-grep. |
| ✓ | `code-wiki` | Generate wiki docs + Mermaid diagrams for any codebase. |
| ✓ | `grill-me` | Adversarial plan interview before implementation. |
| ✓ | `hermes-agent-skill-authoring` | Author in-repo SKILL.md files: frontmatter and structure. |
| ✓ | `inspecting-hermes-desktop-dom` | Read the live Hermes desktop DOM/CSS over CDP. |
| ✓ | `node-inspect-debugger` | Debug Node.js via --inspect + Chrome DevTools Protocol CLI. |
| ✗ | `pr-lens` | Draw code changes as animated architecture/data-flow SVGs. |
| ✗ | `python-debugpy` | Debug Python: pdb REPL + debugpy remote (DAP). |
| ✓ | `rest-graphql-debug` | Debug REST/GraphQL APIs: status codes, auth, schemas, repro. |
| ✓ | `subagent-driven-development` | Execute plans via delegate_task subagents (2-stage review). |

### web-development

| | Habilidad | Qué hace |
|---|---|---|
| ✓ | `cloudflare-temporary-deploy` | Deploy a Worker live, no account, via wrangler --temporary. |
| ✓ | `har-derived-api-client` | Record a site's XHR into a HAR, derive an HTTP client. |
| ✓ | `page-agent` | Embed an in-page natural-language GUI copilot in web apps. |
| ✓ | `publish-site` | Versioned site deploys to GitHub/Cloudflare/Netlify Pages. |
| ✓ | `scrollcraft` | Premium scroll-driven landing pages; scroll = timeline. |

## 3. Plugins de Hermes (107)

Se instalan copiando su carpeta a `axiom2/plugins_hermes/` y reiniciando AXIOM (corren dentro de AXIOM: instala solo los que leíste). Solo los **generales** corren en AXIOM; los demás tipos dependen del interior de Hermes (plataformas de chat, memoria, proveedores de modelos…) y AXIOM los rechaza con aviso.

| Plugin | Carpeta | Tipo | ¿En AXIOM? | Qué hace |
|---|---|---|---|---|
| `browser-browser-use` | `plugins/browser/browser_use` | backend | no | Browser Use (https://browser-use.com) cloud browser backend. Supports both direct BROWSER_USE_API_KEY and the managed… |
| `browser-browserbase` | `plugins/browser/browserbase` | backend | no | Browserbase (https://browserbase.com) cloud browser backend. Requires BROWSERBASE_API_KEY + BROWSERBASE_PROJECT_ID.… |
| `browser-firecrawl` | `plugins/browser/firecrawl` | backend | no | Firecrawl (https://firecrawl.dev) cloud browser backend. Requires FIRECRAWL_API_KEY. Distinct from the firecrawl WEB… |
| `cua` | `plugins/computer_use/cua` | general | probable | cua-driver (built-in) — background computer use on macOS, Windows and Linux; does not steal the cursor or focus.… |
| `remote` | `plugins/config_backends/remote` | general | probable | Remote Config — serves each profile's config from the config-config plane (the agent's effective document for this… |
| `chronos` | `plugins/cron_providers/chronos` | general | probable | Chronos — NAS-mediated managed cron provider for scale-to-zero hosted agents. Delegates the "wake me at time T" trigger… |
| `basic` | `plugins/dashboard_auth/basic` | backend | no | Dashboard auth provider — username/password (no OAuth IDP). A self-hosted 'just put a password on my dashboard'… |
| `drain` | `plugins/dashboard_auth/drain` | backend | no | Dashboard auth provider — non-interactive shared-bearer-secret for the gateway drain-control endpoint. The first… |
| `nous` | `plugins/dashboard_auth/nous` | backend | no | Dashboard auth provider — OAuth 2.0 (authorization-code + PKCE) against Nous Portal. Auto-activates when a client_id is… |
| `self-hosted` | `plugins/dashboard_auth/self_hosted` | backend | no | Dashboard auth provider — generic self-hosted OpenID Connect (authorization-code + PKCE, public client). Works against… |
| `session-token` | `plugins/dashboard_auth/session_token` | backend | no | Dashboard auth provider — the deployment session token (HERMES_DASHBOARD_SESSION_TOKEN, including the file:<path> form… |
| `default` | `plugins/delegation/default` | backend | no | Default delegation strategy: every delegate_task subagent follows the delegation section of config.yaml… |
| `disk-cleanup` | `plugins/disk-cleanup` | general | sí (probado) | Auto-track and clean up ephemeral files (test scripts, temp outputs, cron logs) created during Hermes sessions. Runs… |
| `google_meet` | `plugins/google_meet` | standalone | probable | Join a Google Meet call, transcribe live captions, speak in realtime, and follow up afterwards. v1 transcribe-only is… |
| `deepinfra` | `plugins/image_gen/deepinfra` | backend | no | DeepInfra image generation backend (FLUX, Qwen-Image, …) via OpenAI-compatible /v1/images/generations. Catalog… |
| `fal` | `plugins/image_gen/fal` | backend | no | FAL.ai image generation backend (flux-2-klein, flux-2-pro, nano-banana-2, nano-banana-pro, gpt-image-1.5, recraft-v3,… |
| `krea` | `plugins/image_gen/krea` | backend | no | Krea image generation backend: Krea 3 (generates and edits) and Krea 2 Medium, Large and Medium Turbo. Direct… |
| `meta-ai-image-gen` | `plugins/image_gen/meta-ai` | backend | no | Meta Model API image generation backend (muse-image). OpenAI-compatible /v1/images/generations. Saves images to… |
| `openai` | `plugins/image_gen/openai` | backend | no | OpenAI image generation backend (GPT Image 2 and GPT Image 2.5 Flare/Sunburst). Saves generated images to… |
| `openai-codex` | `plugins/image_gen/openai-codex` | backend | no | OpenAI image generation backed by ChatGPT/Codex OAuth (gpt-image-2 via the native Codex images/generations and… |
| `openrouter` | `plugins/image_gen/openrouter` | backend | no | OpenRouter + Nous Portal image generation. Chat-completions image output (reference-grounded) plus OpenRouter's… |
| `xai` | `plugins/image_gen/xai` | backend | no | xAI image generation backend (grok-imagine-image). Text-to-image. |
| `byterover` | `plugins/memory/byterover` | general | probable | ByteRover — persistent knowledge tree with tiered retrieval via the brv CLI. |
| `retaindb` | `plugins/memory/retaindb` | general | probable | RetainDB — cloud memory API with hybrid search and 7 memory types. |
| `actual-provider` | `plugins/model-providers/actual` | model-provider | no | Actual Computer inference |
| `ai-gateway-provider` | `plugins/model-providers/ai-gateway` | model-provider | no | Vercel AI Gateway |
| `alibaba-provider` | `plugins/model-providers/alibaba` | model-provider | no | Alibaba DashScope (international) |
| `alibaba-coding-plan-provider` | `plugins/model-providers/alibaba-coding-plan` | model-provider | no | Alibaba Cloud Coding Plan |
| `anthropic-provider` | `plugins/model-providers/anthropic` | model-provider | no | Anthropic (Claude) |
| `arcee-provider` | `plugins/model-providers/arcee` | model-provider | no | Arcee AI |
| `azure-foundry-provider` | `plugins/model-providers/azure-foundry` | model-provider | no | Microsoft Foundry |
| `bedrock-provider` | `plugins/model-providers/bedrock` | model-provider | no | AWS Bedrock |
| `commandcode-provider` | `plugins/model-providers/commandcode` | model-provider | no | CommandCode — unified multi-model API (OpenAI chat completions + Anthropic Messages) |
| `custom-provider` | `plugins/model-providers/custom` | model-provider | no | Custom / Ollama / local OpenAI-compatible endpoint |
| `deepinfra-provider` | `plugins/model-providers/deepinfra` | model-provider | no | DeepInfra — 100+ open models, pay-per-use |
| `deepseek-provider` | `plugins/model-providers/deepseek` | model-provider | no | DeepSeek |
| `fireworks-provider` | `plugins/model-providers/fireworks` | model-provider | no | Fireworks AI — fast inference for open and proprietary models |
| `gemini-provider` | `plugins/model-providers/gemini` | model-provider | no | Google Gemini (API key + Cloud Code OAuth) |
| `gmi-provider` | `plugins/model-providers/gmi` | model-provider | no | GMI Cloud |
| `huggingface-provider` | `plugins/model-providers/huggingface` | model-provider | no | HuggingFace Inference Providers |
| `kilocode-provider` | `plugins/model-providers/kilocode` | model-provider | no | Kilo Code |
| `kimi-coding-provider` | `plugins/model-providers/kimi-coding` | model-provider | no | Moonshot Kimi Coding (global + China) |
| `lmstudio-provider` | `plugins/model-providers/lmstudio` | model-provider | no | LM Studio |
| `meta-ai-provider` | `plugins/model-providers/meta-ai` | model-provider | no | Meta Model API — Muse Spark family (Meta Superintelligence Labs) |
| `minimax-provider` | `plugins/model-providers/minimax` | model-provider | no | MiniMax M-series (global + China + OAuth) |
| `nebius-token-factory-provider` | `plugins/model-providers/nebius-token-factory` | model-provider | no | Nebius Token Factory OpenAI-compatible inference |
| `nous-provider` | `plugins/model-providers/nous` | model-provider | no | Nous Research Portal |
| `novita-provider` | `plugins/model-providers/novita` | model-provider | no | NovitaAI AI-native cloud for builders and agents |
| `nvidia-provider` | `plugins/model-providers/nvidia` | model-provider | no | NVIDIA NIM |
| `ollama-cloud-provider` | `plugins/model-providers/ollama-cloud` | model-provider | no | Ollama Cloud |
| `openai-codex-provider` | `plugins/model-providers/openai-codex` | model-provider | no | OpenAI Codex (Responses API) |
| `opencode-zen-provider` | `plugins/model-providers/opencode-zen` | model-provider | no | OpenCode (Zen + Go) |
| `openrouter-provider` | `plugins/model-providers/openrouter` | model-provider | no | OpenRouter aggregator |
| `qwen-oauth-provider` | `plugins/model-providers/qwen-oauth` | model-provider | no | Qwen Portal (OAuth) |
| `router-provider` | `plugins/model-providers/router` | model-provider | no | Ramp Router (router.com) — OpenAI Responses-compatible LLM gateway |
| `solstice-provider` | `plugins/model-providers/solstice` | model-provider | no | Solstice (per-user-quota OAuth, pre-release) |
| `stepfun-provider` | `plugins/model-providers/stepfun` | model-provider | no | StepFun Step Plan |
| `tencent-tokenhub-provider` | `plugins/model-providers/tencent-tokenhub` | model-provider | no | Tencent TokenHub |
| `upstage-provider` | `plugins/model-providers/upstage` | model-provider | no | Upstage (Solar API) |
| `vertex-provider` | `plugins/model-providers/vertex` | model-provider | no | Google Vertex AI (Gemini via OpenAI-compatible endpoint, OAuth2) |
| `xai-provider` | `plugins/model-providers/xai` | model-provider | no | xAI Grok (Responses API) |
| `xiaomi-provider` | `plugins/model-providers/xiaomi` | model-provider | no | Xiaomi MiMo |
| `zai-provider` | `plugins/model-providers/zai` | model-provider | no | Z.AI / GLM |
| `a2a-platform` | `plugins/platforms/a2a` | platform | no | A2A (Agent-to-Agent) protocol v1.0 support for Hermes Agent — both directions of the open Linux Foundation standard for… |
| `bluebubbles-platform` | `plugins/platforms/bluebubbles` | platform | no | BlueBubbles (Apple iMessage) gateway adapter for Hermes Agent. Talks to a local BlueBubbles macOS server: outbound… |
| `buzz-platform` | `plugins/platforms/buzz` | platform | no | Buzz gateway adapter for Hermes Agent. Connects to a Buzz community relay (Block's open-source human+agent… |
| `dingtalk-platform` | `plugins/platforms/dingtalk` | platform | no | DingTalk gateway adapter for Hermes Agent. Connects to DingTalk via the dingtalk-stream SDK (Stream Mode) and relays… |
| `discord-platform` | `plugins/platforms/discord` | platform | no | Discord gateway adapter for Hermes Agent. Connects to Discord via the discord.py library and relays messages between… |
| `email-platform` | `plugins/platforms/email` | platform | no | Email gateway adapter for Hermes Agent. Polls an IMAP mailbox for inbound messages and replies over SMTP, relaying… |
| `feishu-platform` | `plugins/platforms/feishu` | platform | no | Feishu / Lark gateway adapter for Hermes Agent. Connects to Feishu (China) or Lark (International) via the official… |
| `google_chat-platform` | `plugins/platforms/google_chat` | platform | no | Google Chat gateway adapter for Hermes Agent. Connects through authenticated HTTP callbacks or an optional Cloud… |
| `irc-platform` | `plugins/platforms/irc` | platform | no | IRC gateway adapter for Hermes Agent. Connects to an IRC server and relays messages between an IRC channel (or DMs) and… |
| `line-platform` | `plugins/platforms/line` | platform | no | LINE Messaging API gateway adapter for Hermes Agent. Runs an aiohttp webhook server that receives LINE webhook events… |
| `matrix-platform` | `plugins/platforms/matrix` | platform | no | Matrix gateway adapter for Hermes Agent. Connects to a Matrix homeserver via mautrix (with optional E2EE) and relays… |
| `mattermost-platform` | `plugins/platforms/mattermost` | platform | no | Mattermost gateway adapter for Hermes Agent. Connects to a self-hosted or cloud Mattermost instance via the v4 REST API… |
| `ntfy-platform` | `plugins/platforms/ntfy` | platform | no | ntfy push-notification gateway adapter for Hermes Agent. Subscribes to a topic on ntfy.sh or any self-hosted ntfy… |
| `photon-platform` | `plugins/platforms/photon` | platform | no | Photon Spectrum gateway adapter for Hermes Agent. Connects to iMessage (and other Spectrum interfaces) through Photon's… |
| `qqbot-platform` | `plugins/platforms/qqbot` | platform | no | QQ Bot gateway adapter (Official QQ Bot API v2). WebSocket gateway for inbound events, REST for outbound text and media. |
| `raft-platform` | `plugins/platforms/raft` | platform | no | Raft gateway adapter for Hermes Agent. Connects to a Raft workspace as an external agent via a local wake-channel… |
| `signal-platform` | `plugins/platforms/signal` | platform | no | Signal gateway adapter for Hermes Agent via a signal-cli daemon in HTTP mode (SSE inbound, JSON-RPC 2.0 outbound).… |
| `simplex-platform` | `plugins/platforms/simplex` | platform | no | SimpleX Chat gateway adapter for Hermes Agent. Connects to a local simplex-chat daemon via WebSocket and relays… |
| `slack-platform` | `plugins/platforms/slack` | platform | no | Slack gateway adapter for Hermes Agent. Connects to Slack via slack-bolt in Socket Mode and relays messages between… |
| `sms-platform` | `plugins/platforms/sms` | platform | no | SMS gateway adapter for Hermes Agent via Twilio. Sends and receives SMS through the Twilio REST API + inbound webhook,… |
| `teams-platform` | `plugins/platforms/teams` | platform | no | Microsoft Teams gateway adapter for Hermes Agent. Connects to Microsoft Teams via the Bot Framework and relays messages… |
| `telegram-platform` | `plugins/platforms/telegram` | platform | no | Telegram gateway adapter for Hermes Agent. Connects to Telegram via python-telegram-bot and relays messages between… |
| `wecom-platform` | `plugins/platforms/wecom` | platform | no | WeCom / Enterprise WeChat gateway adapter for Hermes Agent. Registers two platforms: ``wecom`` (Smart Robot over… |
| `weixin-platform` | `plugins/platforms/weixin` | platform | no | Weixin (personal WeChat) gateway adapter for Hermes Agent over Tencent's iLink Bot API. Long-polls getupdates for… |
| `whatsapp-platform` | `plugins/platforms/whatsapp` | platform | no | WhatsApp gateway adapter for Hermes Agent. Connects to WhatsApp via a local Node.js bridge (WhatsApp Web client) over… |
| `whatsapp_cloud-platform` | `plugins/platforms/whatsapp_cloud` | platform | no | WhatsApp Business Cloud API adapter for Hermes Agent. Connects to WhatsApp via Meta's official Cloud API (Business… |
| `yuanbao-platform` | `plugins/platforms/yuanbao` | platform | no | Tencent Yuanbao gateway adapter for Hermes Agent. Connects to Yuanbao IM Bot over a persistent WebSocket (HMAC-signed… |
| `security-guidance` | `plugins/security-guidance` | general | probable | Append security warnings to file-write tool results when the new content contains known-dangerous patterns… |
| `teams_pipeline` | `plugins/teams_pipeline` | standalone | probable | Microsoft Teams meeting pipeline plugin with durable runtime state and operator CLI flows for Graph-backed… |
| `deepinfra` | `plugins/video_gen/deepinfra` | backend | no | DeepInfra video generation (text-to-video & image-to-video) via the OpenAI-compatible /v1/openai/videos endpoint.… |
| `fal` | `plugins/video_gen/fal` | backend | no | FAL.ai video generation backend. Multi-model — Veo 3.1, Kling, Pixverse — covering text-to-video and image-to-video via… |
| `openrouter` | `plugins/video_gen/openrouter` | backend | no | OpenRouter video generation backend. Every generative model on the /api/v1/videos API (Veo, Sora, Kling, Seedance, Wan,… |
| `xai` | `plugins/video_gen/xai` | backend | no | xAI Grok Imagine video generation backend. Supports text-to-video, image-to-video, reference-to-video, video editing,… |
| `web-brave-free` | `plugins/web/brave_free` | backend | no | Brave Search (free tier) — web search via Brave's Data-for-Search API. Requires BRAVE_SEARCH_API_KEY (free signup at… |
| `web-ddgs` | `plugins/web/ddgs` | backend | no | DuckDuckGo web search via the ddgs Python package — no API key required. Install with `pip install ddgs`. |
| `web-exa` | `plugins/web/exa` | backend | no | Exa web search and content extraction. Requires EXA_API_KEY — sign up at https://exa.ai. |
| `web-firecrawl` | `plugins/web/firecrawl` | backend | no | Firecrawl web search + content extraction. Supports keyless cloud, direct API, and Nous-hosted tool-gateway routing for… |
| `web-keenable` | `plugins/web/keenable` | backend | no | Keenable web search + page fetch (independent web index for AI apps). Works keyless on Keenable's free tier as part of… |
| `web-openai-native` | `plugins/web/openai_native` | backend | no | OpenAI native web search — declares the Responses API server-side ``web_search`` built-in instead of running a… |
| `web-parallel` | `plugins/web/parallel` | backend | no | Parallel.ai web search + content extraction. Search returns objective-tuned results; extract uses the async SDK for… |
| `web-perplexity` | `plugins/web/perplexity` | backend | no | Perplexity Search API web search and query-relevant page snippets. Requires PERPLEXITY_API_KEY — get one at… |
| `web-searxng` | `plugins/web/searxng` | backend | no | SearXNG web search — free, self-hosted, privacy-respecting metasearch engine. Requires SEARXNG_URL pointing at your… |
| `web-tavily` | `plugins/web/tavily` | backend | no | Tavily web search + extract. Opt-in keyless via hermes tools; set TAVILY_API_KEY for higher limits —… |
| `web-xai` | `plugins/web/xai` | backend | no | xAI Web Search — search the web via Grok's agentic web_search tool (Responses API). Requires xAI Grok OAuth (via… |
