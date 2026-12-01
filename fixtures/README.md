# Fixture site

A deliberately broken static site, used to measure the auditor instead of
eyeballing it.

- Every fault page has a clean twin (a `*-control` or `*-correct` route) that
  must produce no findings. That is how false positives get measured.
- `ground_truth.json` is the answer key. `accessvision fixtures verify` checks
  it against the actual HTML without a browser.
- `detector` records how each fault is expected to be caught:
  `axe` (off-the-shelf rule), `custom` (deterministic code),
  `ai` (needs contextual judgement), `manual` (out of scope for automation,
  tracked so it is never counted as a miss).

## Routes

See `index.html`, or run `accessvision fixtures serve --open`.

## Regenerating

There is nothing to regenerate: the pages are hand-written HTML. Edit a page and
run `accessvision fixtures verify` — if you remove the fault, the verifier tells
you the selector no longer resolves.
