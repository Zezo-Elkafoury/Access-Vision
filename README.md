# AccessVision

**A deterministic-first AI website accessibility auditor.**

Rules where rules work. A language model only where contextual judgment is required. A human adjudicating anything the model is unsure about.


[![CI](https://github.com/Zezo-Elkafoury/Access-Vision/actions/workflows/ci.yml/badge.svg)](https://github.com/Zezo-Elkafoury/Access-Vision/actions/workflows/ci.yml)
[![Tests](https://img.shields.io/badge/tests-315-passing-brightgreen)](https://github.com/accessvision/accessvision)
[![Lint](https://img.shields.io/badge/ruff-passed-brightgreen)](https://github.com/astral-sh/ruff)
[![Type check](https://img.shields.io/badge/mypy-strict-brightgreen)](https://github.com/python/mypy)
[![Python](https://img.shields.io/badge/python-3.12+-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

## The problem it solves

Automated accessibility tools catch what rules can measure — missing alt text, contrast failures, empty buttons. They cannot judge whether an image's alt text actually conveys its meaning, or whether a chart is decorative or informative. That requires vision and context.

AccessVision is built around that split:

1. **Deterministic checks run in code** — axe-core, custom accessible-name, heading, target-size, and keyboard checks. Never calls a model.
2. **AI judgment runs only when rules are inconclusive** — images that need contextual alt-text review are sent to Gemini as element crops with inline image upload, DOM context, and bounded retries for free-tier rate limits.
3. **Humans make the final call** — AI findings land in `ai_findings`, structurally separate from deterministic findings. Nothing becomes an issue without either a deterministic rule or a human accept/reject action.
4. **AI never gates CI** — the CI gate fails only on *new* serious/critical deterministic regressions.

## The pipeline

Every stage is a separate CLI command that reads and writes a portable JSON artifact. Any stage can be run and tested on its own.

```text
URL
 |
 v
page        one page: load, settle, axe, custom checks, keyboard walk
 |          -> PageResult JSON (no DB, no AI)
 v
crawl       many pages, BFS, same-host scoped -> scan.json
 |
 +--> graph  AiCandidate list -> ai_findings (LangGraph, Gemini vision)
 |   |
 |   v
 |   review  human accept / reject -> issues (source=ai)
 |
 v
diff        fingerprint rematch -> new / persistent / fixed
 |
 v
report      self-contained HTML -> report.html (self-audited)
 |
 v
ci          diff vs baseline -> annotations, exit code
```

## Quick start

```powershell
# 1. Install
git clone https://github.com/Zezo-Elkafoury/Access-Vision.git
cd accessvision
uv sync
uv run playwright install chromium

# 2. Verify the environment
uv run accessvision doctor

# 3. Run against the built-in fixture site
uv run accessvision fixtures serve --port 4321
uv run accessvision crawl http://localhost:4321/ --max-pages 10 --out out/scan.json

# 4. Let Gemini judge the ambiguous images (real vision, real crops)
uv run accessvision graph alt --candidates out/scan.json --provider=gemini --ai-mode=on --out out/scan.graph.json

# 5. Review in the dashboard
uv run accessvision web    # open http://localhost:8501, load out/scan.graph.json

# 6. Gate CI against a baseline
uv run accessvision ci --url http://localhost:4321/ --baseline accessvision.baseline.json --ai-mode degraded
```

## CLI reference

| Command | Purpose |
|---|---|
| `accessvision page <url>` | Audit one page; deterministic checks only; JSON out |
| `accessvision crawl <url>` | Crawl many pages; `scan.json` out; auto-detects AI candidates |
| `accessvision graph alt` | AI adjudication over candidates; LangGraph + Gemini vision |
| `accessvision review` | Human accept/reject of AI findings |
| `accessvision report` | Self-contained HTML report |
| `accessvision ci` | Baseline diff gate; fails on new serious/critical regressions |
| `accessvision eval` | Metrics against the labelled synthetic corpus |
| `accessvision web` | Streamlit dashboard (local-only) |
| `accessvision doctor` | Environment and dependency health check |

All AI-related settings come from `.env` — `GEMINI_API_KEY`, `AI_JUDGE_MODEL`, `AI_CLASSIFY_MODEL`. The `.env` file is authoritative and outranks system environment variables, so a stale shell variable can never silently mask your key. Use `--model` per-command to override the model id when needed.

## AI engineering approach

### Determinism boundary (non-negotiable)

The crawler, checks, diff, and CI gate **never call a model**. AI output goes only to `ai_candidates` / `ai_findings`, never to deterministic findings. AI findings never gate CI by default.

```
Layer                    | May call a model?
-------------------------|------------------
crawler/                 | no
checks/                  | no
core/                    | no
db/                      | no
report/                  | no
cli/ (gate path)         | no
graphs/                  | yes — and only here
```

### Real vision, not text-only

Each AI candidate gets a PNG element crop captured by Playwright (works for SVG, JPEG, PNG, WebP). The crop is sent to Gemini as `inline_data` base64-encoded image data, alongside DOM context (enclosing link text, figure caption, surrounding block text, filename, role, dimensions). The model judges what it can actually see, not just the alt string.

### Free-tier resilience

Gemini's free tier is bursty. The client retries 429/5xx errors, honors `Retry-After` / `retryDelay`, caps per-attempt and total wait, and fails honestly instead of hanging. When quota is exhausted, remaining candidates are marked `deferred` — the scan still completes.

### Human review loop

AI findings are provisional. They appear in a separate Streamlit dashboard section with the exact image crop the model judged. A human accepts or rejects each one. Accepted findings promote to canonical issues; rejected ones are dismissed. Nothing reaches `issues` without either a deterministic rule or a human action.

## Checkpoints

Built incrementally, one independently testable checkpoint at a time. All 315 tests pass across C00–C14.

| Ckpt | Area | State |
|------|------|-------|
| C00 | Skeleton, CLI, doctor, DB config | done |
| C01 | Fixture site + ground truth | done |
| C02 | Playwright + axe, single page | done |
| C03 | Accessible name, headings, target size | done |
| C04 | Keyboard walk + focus candidates | done |
| C05 | Crawler | done |
| C06 | Persistence, fingerprints, diff | done |
| C07 | HTML report + self audit | done |
| C08 | Gemini single-candidate judge | done |
| C09 | LangGraph alt-text graph | done |
| C10 | Human review loop | done |
| C11 | Streamlit dashboard | done |
| C12 | CI gate + baseline | done |
| C13 | Eval harness + synthetic corpus | done |
| C14 | Element crops + inline image upload | done |

See `docs/checkpoints/` for per-checkpoint test packs.

## Architecture

Two rules hold the system together:

1. **Determinism lives in code; judgment lives in the model.** Crawling, axe, accessible-name computation, keyboard walks, diffing, and the CI gate are pure Python with no model in the path.
2. **Nothing reaches `issues` without either a deterministic rule or a human.** AI output lands in `ai_findings`. Promotion to a canonical issue is an explicit, human action.

Key implementation details:

- **Vendored axe-core** and `dom-accessibility-api`, SHA-256 pinned in `checks/vendor/CHECKSUMS.txt`. Nothing is fetched at runtime.
- **Deterministic browser contract** — fixed viewport (1280×720), explicit settle when the DOM stops mutating for 500 ms, unstable-page detection, stable element keys (rejecting generated IDs like `:r3:`).
- **Fingerprints** — `sha256(source | rule_id | page_url_key | element_key)` with semantic and HTML-hash fallback for selector churn detection.
- **AI budget** — persisted per day and per model; node-level content-hash caching means a repeated scan costs nothing.

## Limits

What this tool deliberately does not claim:

- Automated rules catch a minority of WCAG failures. This tool measures its own recall against a labelled corpus rather than asserting a number.
- AI findings are provisional until a human confirms them. They never gate CI by default.
- No screen-reader emulation. Keyboard and accessible-name checks are programmatic approximations, not a substitute for testing with a real screen reader.
- No compliance certification. Output is not a VPAT, an ACR, or legal advice.
- Scans are limited to sites you own or are authorized to test.

## Project structure

```
accessvision/
├── src/accessvision/          # Core library
│   ├── cli/                   # CLI stages (page, crawl, graph, report, ci, eval, web, review)
│   ├── checks/                # Deterministic checks (axe + custom)
│   ├── ci/                    # CI gate
│   ├── crawler/               # Browser + Playwright crawling
│   ├── core/                  # Schema, URLs, paths
│   ├── db/                    # Postgres ORM + Alembic
│   ├── eval/                  # Eval harness + synthetic corpus
│   ├── graph/                 # LangGraph alt-text adjudication
│   ├── review/                # Human review threads + store
│   ├── scan/                  # Page audit + AI candidate detection
│   ├── vision/                # Vision client (Gemini + fake providers)
│   └── web/                   # Streamlit dashboard
├── tests/                     # 315 tests, checkpoint-marked (c00-c14)
├── docs/                      # Architecture, limits, checkpoint docs
├── eval/                      # Synthetic corpus + ground truth
├── fixtures/                  # Built-in test site (32 routes)
├── pyproject.toml             # Package + tool config
├── .env.example               # Copy to .env and add your GEMINI_API_KEY
├── docker-compose.yml         # Postgres on host port 5433
└── README.md
```

## Installation

```powershell
uv sync                      # installs runtime + dev dependencies
uv run playwright install chromium
```

Optional, for persistence against real Postgres:

```powershell
docker compose up -d         # Postgres on localhost:5433
```

## Configuration

Copy `.env.example` to `.env` and add your Gemini API key:

```ini
GEMINI_API_KEY=your_actual_key
AI_JUDGE_MODEL=gemini-3.5-flash
AI_CLASSIFY_MODEL=gemini-3.5-flash
AI_MAX_CONCURRENCY=2
AI_MAX_COST_USD=1.50
```

The `.env` file is authoritative — it outranks system environment variables, so a stale shell variable cannot silently mask your key.

## Contributing

1. Fork the repo
2. Create a feature branch from `master`
3. Add or update tests for your change
4. Run `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`
5. Open a pull request

## License

[MIT](LICENSE)

---

*Built as an AI engineering portfolio project. Deterministic-first, human-in-the-loop, local-only by design.*
