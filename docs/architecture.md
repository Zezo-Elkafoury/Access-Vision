# Architecture

Two rules hold the whole system together.

1. **Determinism lives in code; judgement lives in the model.**
   Crawling, axe, accessible-name computation, keyboard walks, diffing and the
   CI gate are pure Python with no model in the path. The model is only ever
   asked something a rule cannot answer.
2. **Nothing reaches `issues` without either a deterministic rule or a human.**
   AI output lands in `ai_findings`. Promotion to a canonical issue is an
   explicit, human action.

## The pipeline

Each stage is a separate CLI command that reads and writes a portable artifact,
so any stage can be run and tested on its own.

```
  URL
   |
   v
page      one page: load, settle, axe, custom checks, keyboard walk
   |      -> PageResult JSON          (no DB, no AI)
   v
crawl     many pages, BFS, scoped     -> scan.json
   |
   v
persist   scan.json                   -> Postgres (issues, occurrences)
   |
   +--> graph   AiCandidate list      -> ai_findings (LangGraph, bounded)
   |      |
   |      v
   |    review  human accept/reject   -> issues (source=ai) | ai_dismissals
   |
   v
diff      fingerprint rematch         -> new / persistent / fixed
   |
   v
report    self-contained HTML         -> report.html (self-audited)
   |
   v
ci        diff vs baseline            -> annotations, exit code
```

## The determinism boundary

| Layer | May call a model? |
|---|---|
| `crawler/` | no |
| `checks/` | no |
| `core/` | no |
| `db/` | no |
| `graphs/` | yes - and only here |
| `report/`, `scan/diff.py`, `cli/` gate path | no |

`core/`, `checks/` and `graphs/` never import `db/` or a provider client.
Adapters are injected, which is why `accessvision page` runs with no database
and no API key.

## Artifacts

Every stage boundary is a JSON document with a `schema_version`:

- `PageResult` - one page
- `ScanResult` - one crawl, containing `PageResult[]`
- verdict documents from `graph` (one per candidate, cached by content hash)

Because they are plain files, a stage can be replayed, edited by hand, diffed,
or fed to a different provider without rerunning the browser.

## AI budget and degradation

Free-tier API quota is a first-class constraint, not an afterthought.

- Candidates are only produced when deterministic signals are inconclusive
  (`on-ambiguous` gating).
- Request budget is persisted per day and per model (`ai_usage`).
- When budget runs out mid-scan, remaining candidates are marked `deferred`.
  The scan still completes; it just says so.
- `--ai-mode offline` replays verdicts from the cache. `--ai-mode degraded`
  skips AI entirely (used in CI).
- Node-level content-hash caching means a repeated scan costs nothing.

## Fingerprints

```
fingerprint = sha256(source | rule_id | page_url_key | element_key)
```

`element_key` resolves in order: stable `id` -> `data-testid` -> semantic tuple
(`role|accessible_name|tag`) -> structural path -> `outerHTML` hash.

On re-scan, an exact fingerprint miss falls back through semantic match,
HTML-hash match, then text similarity. The `matched_by` column records which
rung matched, so selector churn is measurable rather than invisible.

## Where state lives

| State | Location | Survives restart |
|---|---|---|
| Findings, diffs, occurrences | Postgres | yes |
| AI verdicts, budget counters, cache | Postgres | yes |
| In-flight graph state (interrupted) | Postgres checkpointer | yes |
| Screenshots and crops | `.accessvision/blobs/` | yes |
| Crawl progress | `scans.status` + heartbeat | yes |
