# Backend Selection

Use the lightest parser that still preserves the evidence needed for finance work.

## Default Choice

Use `scripts/split_by_toc.py` when all of the following are true:

- the PDF has bookmarks or readable TOC pages
- the PDF is text-based rather than scanned
- the main goal is stable folder splitting plus page-level metadata

This path is fast and easy to run locally, but its text extraction is still plain-text oriented.

## When MinerU Is Better

Prefer MinerU when:

- table fidelity matters
- layout order matters
- header, footer, page number, footnote, or block categories help post-processing
- structured JSON is needed for higher-precision retrieval

MinerU is the best learning reference in this group for finance-grade parsing because it keeps richer intermediate structure.

## When OpenDataLoader PDF Is Better

Prefer OpenDataLoader PDF when:

- you want structured blocks with heading hierarchy and coordinates
- you need stronger filtering of prompt-injection-like junk, headers, footers, or watermarks
- you want HTML-preserved tables in a RAG pipeline

It is a strong reference for safe document loading and block-level cleaning.

## When pdfplumber Is Better

Prefer pdfplumber as a helper tool when:

- you need page coordinates
- you need custom table extraction on selected pages
- you want to debug why a section or table was parsed incorrectly

Use it as a precise utility, not as a full replacement for a finance parser pipeline.

## PandaWiki

PandaWiki is useful after parsing, not for the parsing step itself.

Use it for:

- knowledge-base organization
- indexing and retrieval layers
- document-centric QA after clean content has already been extracted

Do not rely on it to solve TOC hierarchy, table preservation, or notice handling.
