---
name: financial-report-pdf-rag
description: |
  Parse Chinese and English financial-report PDFs into RAG-ready folders for local models.
  Use when a user needs TOC or bookmark splitting, shallow folder trees, Markdown plus JSON metadata,
  and conservative handling of tables, risk disclosures, and "重要提示" in annual reports,
  interim reports, prospectuses, or exchange filings.
---

# Financial Report PDF RAG

Use this skill when the job is document preprocessing for a local model, not end-user PDF viewing.

## What This Skill Does

- Splits a financial PDF into a shallow folder tree that is easier for local-model RAG to index.
- Prefers explicit TOC or bookmarks, then text TOC pages, then a page-chunk fallback.
- Writes Markdown text plus JSON metadata so downstream retrieval can cite source pages.
- Extracts per-section table artifacts as `tables.json` and `tables.md` by default, including conservative cross-page continuation merging.
- Applies finance-first caution: preserve structure and metadata, while ignoring standard notice-only sections by default unless explicitly kept.

## Workflow

1. Inspect the PDF type before choosing a parser.
   - Use `scripts/split_by_toc.py` for text PDFs with usable bookmarks or TOC pages.
   - If layout fidelity or table preservation is the main priority and MinerU or OpenDataLoader is already available locally, read `references/backend-selection.md` first and prefer those parsers for extraction, then keep this skill's output contract.

2. Run a dry run first.

```powershell
python scripts/split_by_toc.py "C:\path\report.pdf" --dry-run
```

3. If the structure looks correct, run the real export.

```powershell
python scripts/split_by_toc.py "C:\path\report.pdf" --output "C:\path\out" --max-folder-level 2
```

Use `--no-tables` only when speed matters more than table fidelity.

4. Validate the result before feeding it to a local model.
   - Confirm level-1 and level-2 folders follow the report's printed TOC.
   - Spot-check any level-3 sections that were merged upward.
   - Confirm financial tables were not flattened beyond recognition.
   - Confirm ignored notice-only sections are acceptable for this indexing run.
   - Use `--keep-important-notice` when those sections should remain first-class retrieval targets.

## Output Contract

The parser writes:

- `report-name/INDEX.json`
- `report-name/<section>/content.md`
- `report-name/<section>/_meta.json`
- `report-name/<section>/tables.json`
- `report-name/<section>/tables.md`

The important fields are:

- `page_start`, `page_end`, `content_start`, `content_end`
- `parent`, `children`
- `rolled_up_titles`, `rolled_up_sections`
- `tables_count`
- `toc_source`

Use those fields for retrieval citations and for debugging hierarchy mistakes.

## Finance-Specific Rules

- Default stance: keep structure and evidence, but this skill ignores standard notice-only sections by default for cleaner retrieval.
- Use `--keep-important-notice` when "重要提示" or similar sections must stay in the main folder tree.
- Material tables should remain tables whenever possible. If the active parser only emits plain text, treat the output as lower-confidence for financial Q&A.
- Prefer `tables.json` as the machine-readable source for finance extraction and `tables.md` as the readable fallback.
- When hierarchy and content conflict, trust page evidence over guessed indentation.

Read `references/financial-guards.md` when accuracy matters more than speed.

## When To Escalate

Escalate from the built-in TOC splitter to a layout-aware parser when:

- TOC level 3 or deeper repeatedly attaches to the wrong parent
- page reading order is visibly broken
- key financial tables lose rows, columns, or merged-cell meaning
- scanned or image-heavy PDFs need OCR

Read `references/backend-selection.md` for parser selection guidance.
