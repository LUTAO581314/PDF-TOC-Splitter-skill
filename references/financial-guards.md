# Financial Guards

These rules are for financial-report ingestion where precision matters more than aggressive cleaning.

## Hierarchy Rules

- Trust explicit bookmarks first.
- If there are no bookmarks, compare text TOC evidence against actual page titles.
- If level-3 sections repeatedly attach to the wrong parent, treat the hierarchy as low-confidence and review the affected pages manually.
- Do not create deeper folders just because indentation changes by a small amount.

## Table Rules

- Preserve material financial tables as tables whenever the active parser supports it.
- Merge cross-page continuation tables conservatively; prefer a false split over a false merge when evidence is weak.
- Prefer `tables.json` for numeric QA and evidence alignment.
- Use `tables.md` for quick inspection, but treat it as a convenience rendering rather than the canonical structure.
- If extraction falls back to plain text only, mark that document as lower-confidence for numeric QA.
- Spot-check balance sheet, income statement, cash-flow statement, segment tables, and note tables before indexing.

## Important Notice Rules

- This skill ignores standard notice-only sections such as `重要提示` by default, but records them in `INDEX.json`.
- Use `--keep-important-notice` when the notice itself is relevant evidence.
- Keep risk disclosures, audit opinions, and accounting-policy notes unless they are clearly part of the ignored notice-only heading.
- Never drop a notice block just because it looks repetitive; many finance disclaimers are legally material.

## Retrieval Rules

- Prefer smaller chunks only after hierarchy is correct.
- Keep source page ranges in metadata so answers can cite evidence.
- If a table is critical to the user question, retrieve the table artifact directly instead of relying on a prose rewrite.
