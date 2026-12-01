# AccessVision

A deterministic-first website accessibility auditor. Rules where rules work,
a language model only where contextual judgement is required, and a human
adjudicating anything the model is unsure about.

## Status

Building incrementally, one independently testable checkpoint at a time.
See `docs/checkpoints/` for what is done and how to test it.

| Ckpt | Area | State |
|------|------|-------|
| C00 | Skeleton, CLI, doctor, DB config | done |
| C01 | Fixture site + ground truth | done |
| C02 | Playwright + axe, single page | done |
| C03 | Accessible name, headings, target size | pending |
| C04 | Keyboard walk + focus candidates | pending |
| C05 | Crawler | pending |
| C06 | Persistence, fingerprints, diff | pending |
| C07 | HTML report + self audit | pending |
| C08 | Gemini single-candidate judge | pending |
| C09 | LangGraph alt-text graph | pending |
| C10 | Human review loop | pending |
| C11 | Streamlit dashboard | pending |
| C12 | CI gate + baseline | pending |
| C13 | Eval harness + synthetic corpus | pending |

## Quick start

```powershell
uv sync
uv run playwright install chromium
uv run accessvision doctor
uv run accessvision fixtures serve --open   # the deliberately broken test site
uv run accessvision page http://localhost:4321/alt/missing
```

## The pipeline

Each stage reads and writes portable artefacts, so any stage can be run and
tested on its own:

```
page --> crawl --> persist --> diff --> report --> gate
              \--> graph (AI adjudication) --> review --> issues
```

- `accessvision page <url>`   one page, deterministic checks, JSON out
- `accessvision crawl`        many pages, `scan.json` out
- `accessvision graph alt`    LangGraph adjudication over candidates
- `accessvision review`       human accept / reject of AI findings
- `accessvision report`       self-contained `report.html`
- `accessvision ci`           diff against baseline, exit code for CI
- `accessvision eval`         metrics against the labelled fixture site

## Documentation

- `docs/checkpoints/C00.md` - skeleton and CLI surface
- `docs/checkpoints/C01.md` - fixture site and ground truth
- `docs/checkpoints/C02.md` - Playwright, axe, one page
- `docs/architecture.md` - how the pieces fit together
- `docs/limits.md` - what automated auditing cannot do
