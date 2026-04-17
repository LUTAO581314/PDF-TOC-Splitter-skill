# PDF TOC Splitter Skill

`financial-report-pdf-rag` is a Codex skill for turning Chinese and English financial-report PDFs into RAG-ready folders for local models.

It is aimed at finance-heavy retrieval where directory hierarchy, source-page traceability, and table preservation matter more than visual fidelity.

## 中文说明

这是一个给本地大模型用的财报 PDF 预处理 skill。

它主要解决这几类问题：

- 按 PDF 书签或目录拆成适合 RAG 的浅层文件夹
- 给每个章节输出 `content.md` 和 `_meta.json`
- 给表格型章节额外输出 `tables.json` 和 `tables.md`
- 对跨页续表做保守合并，减少财务三大表被按页打断
- 默认忽略 `重要提示`、`重大风险提示` 这类 notice-only 章节，但支持显式保留

适合的场景：

- 年报、半年报、招股书、交易所公告
- 本地知识库构建
- 财报问答、指标抽取、引用页码回溯

不适合的场景：

- 追求版面高保真还原
- 图片型 PDF 的重 OCR 解析
- 极复杂表格版式的一步到位抽取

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

## Quick Start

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

Disable extra table artifacts:

```powershell
python scripts/split_by_toc.py "C:\path\report.pdf" --output "C:\path\out" --no-tables
```

## Output Example

```text
report-name/
  INDEX.json
  01_第一节释义/
    content.md
    _meta.json
    tables.json
    tables.md
  02_第二节公司简介和主要财务指标/
    content.md
    _meta.json
```

Important metadata fields:

- `page_start`, `page_end`
- `content_start`, `content_end`
- `parent`, `children`
- `rolled_up_titles`, `rolled_up_sections`
- `tables_count`
- `toc_source`

## Repo Layout

- `SKILL.md`: Codex skill definition
- `agents/openai.yaml`: invocation defaults
- `scripts/split_by_toc.py`: parser entry point
- `references/backend-selection.md`: when to switch to MinerU or OpenDataLoader
- `references/financial-guards.md`: finance-specific guardrails

## Parser Boundary

- Prefer this parser for text PDFs with usable bookmarks or TOC pages.
- Prefer `tables.json` for downstream financial extraction.
- Prefer `tables.md` for human inspection and lightweight retrieval.
- When layout fidelity is the main priority, switch to MinerU or OpenDataLoader and keep the same output contract.
