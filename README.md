# PDF TOC Splitter Skill

`financial-report-pdf-rag` is a Codex skill for turning Chinese and English financial-report PDFs into RAG-ready folders for local models.

It is designed for finance-heavy retrieval where directory hierarchy, source-page traceability, and table preservation matter more than visual fidelity.

## What It Does

- prefers PDF bookmarks, then printed TOC pages, then a page-chunk fallback
- writes `content.md` and `_meta.json` for every section
- writes `tables.json` and `tables.md` for table-bearing sections
- conservatively merges cross-page continuation tables
- ignores notice-only sections such as `重要提示` by default, with an explicit keep flag

## Install

```powershell
python -m pip install -r requirements.txt
```

## Run

Dry run:

```powershell
python scripts/split_by_toc.py "C:\path\report.pdf" --dry-run
```

Export:

```powershell
python scripts/split_by_toc.py "C:\path\report.pdf" --output "C:\path\out" --max-folder-level 2
```

Keep notice-only sections:

```powershell
python scripts/split_by_toc.py "C:\path\report.pdf" --output "C:\path\out" --keep-important-notice
```

## Repo Layout

- `SKILL.md`: Codex skill definition
- `agents/openai.yaml`: invocation defaults
- `scripts/split_by_toc.py`: parser entry point
- `references/backend-selection.md`: when to switch to MinerU or OpenDataLoader
- `references/financial-guards.md`: finance-specific guardrails

## Notes

- `tables.json` is the machine-readable output to prefer for downstream finance extraction.
- `tables.md` is the readable fallback for manual inspection and lightweight retrieval.
- When layout fidelity is the top priority, use MinerU or OpenDataLoader and keep this skill's output contract.
