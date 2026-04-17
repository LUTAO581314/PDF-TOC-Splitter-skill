#!/usr/bin/env python3
"""
PDF TOC Splitter — 按目录结构自动拆解 PDF 为层级文件夹

Usage:
    python split_by_toc.py /path/to/report.pdf --output ./output
    python split_by_toc.py /path/to/report.pdf --output ./output --chunk-size 50
    python split_by_toc.py /path/to/report.pdf --output ./output --fallback-only

说明：
    1. 优先读取 PDF 内置书签 / TOC
    2. 若没有书签，会尝试从目录页文本自动识别 TOC
    3. 若仍无法识别，再回退到按页均分模式
"""
import argparse
import html
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path


TOC_HEADING_RE = re.compile(r"^(目录|目\s*录|contents|table\s+of\s+contents)$", re.IGNORECASE)
TOC_LINE_RE = re.compile(
    r"^(?P<title>.+?)(?:[\.．·•…—\-_]{2,}|\s{2,})(?:[Pp](?:age)?\s*)?(?P<page>\d{1,4})$"
)
LOOSE_TOC_LINE_RE = re.compile(r"^(?P<title>.*?[^\d\s])\s+(?P<page>\d{1,4})$")
PAGE_ONLY_RE = re.compile(r"^(?:第\s*)?(\d{1,4})(?:\s*页)?$")
PAGE_FRACTION_RE = re.compile(r"^(\d{1,4})\s*/\s*\d{1,4}$")
CHINESE_SECTION_RE = re.compile(r"^第[一二三四五六七八九十百零〇两0-9]+[章节篇部卷编]")
CHINESE_LIST_RE = re.compile(r"^[一二三四五六七八九十百零〇两]+[、.．]")
CHINESE_SUBLIST_RE = re.compile(r"^[（(][一二三四五六七八九十百零〇两0-9]+[)）]")
NUMERIC_HIERARCHY_RE = re.compile(r"^(\d+(?:\.\d+){0,5})(?:[、.．)]|\s)")
SIMPLE_NUMERIC_SECTION_RE = re.compile(r"^\d+(?:[、.．)]|\s)")
ROMAN_NUMERAL_RE = re.compile(r"^[IVXLCDM]+$", re.IGNORECASE)
IMPORTANT_NOTICE_RE = re.compile(
    r"^(重要提示|重大风险提示|特别提示|风险提示|重大事项提示|important notice|risk alert|risk warning)$",
    re.IGNORECASE,
)
TABLE_HEADER_KEYWORDS = (
    "项目", "附注", "金额", "本期", "上期", "期末", "期初", "本报告期", "上年同期",
    "资产", "负债", "权益", "收入", "利润", "现金流量", "股数", "名称", "日期",
)

CONTENT_FILENAME = "content.md"
TABLES_JSON_FILENAME = "tables.json"
TABLES_MD_FILENAME = "tables.md"


# ─────────────────────────────────────────────────────────────────────────────
# 1. TOC 解析（书签）
# ─────────────────────────────────────────────────────────────────────────────

def parse_toc(pdf_path: str) -> list[tuple[int, str, int]]:
    """
    使用 PyMuPDF 提取 PDF 内置书签/TOC。
    返回: [(level, title, page_number)], page_number 为 1-indexed
    """
    import fitz

    doc = fitz.open(pdf_path)
    toc = doc.get_toc()
    doc.close()

    cleaned = []
    for entry in toc:
        if len(entry) < 3:
            continue
        level, title, page = entry[:3]
        if isinstance(page, (int, float)) and int(page) > 0:
            cleaned.append((level, str(title).strip(), int(page)))
    return cleaned


# ─────────────────────────────────────────────────────────────────────────────
# 2. 文本目录页解析（无书签时）
# ─────────────────────────────────────────────────────────────────────────────

def clean_line_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def normalize_for_match(text: str) -> str:
    text = text or ""
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[\.．·•…—\-_]+", "", text)
    return text.lower()


def strip_title_prefix(title: str) -> str:
    stripped = re.sub(r"^第[一二三四五六七八九十百零〇两0-9]+[章节篇部卷编]\s*", "", title)
    stripped = re.sub(r"^[一二三四五六七八九十百零〇两]+[、.．]\s*", "", stripped)
    stripped = re.sub(r"^[（(][一二三四五六七八九十百零〇两0-9]+[)）]\s*", "", stripped)
    stripped = re.sub(r"^\d+(?:\.\d+){0,5}(?:[、.．)]|\s)+", "", stripped)
    stripped = re.sub(r"^[A-Za-z](?:[、.．)]|\s)+", "", stripped)
    return stripped.strip()


def title_search_variants(title: str) -> list[str]:
    variants = []
    for candidate in [title.strip(), strip_title_prefix(title).strip()]:
        normalized = normalize_for_match(candidate)
        if normalized and normalized not in variants and len(normalized) >= 2:
            variants.append(normalized)
    return variants


def extract_page_lines(page) -> list[dict]:
    """提取页面文本行，同时保留大致缩进（x0）和纵向位置（y0）。"""
    text_dict = page.get_text("dict")
    lines = []

    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(span.get("text", "") for span in spans).strip()
            if not text:
                continue
            bbox = line.get("bbox", [0, 0, 0, 0])
            lines.append({
                "text": text,
                "x0": float(bbox[0]),
                "y0": float(bbox[1]),
            })

    return sorted(lines, key=lambda item: (item["y0"], item["x0"]))


def looks_like_toc_heading(text: str) -> bool:
    return bool(TOC_HEADING_RE.match(clean_line_text(text)))


def parse_printed_page_number(text: str) -> int | None:
    text = clean_line_text(text)
    if not text:
        return None

    match = PAGE_ONLY_RE.match(text)
    if match:
        return int(match.group(1))

    match = PAGE_FRACTION_RE.match(text)
    if match:
        return int(match.group(1))

    if ROMAN_NUMERAL_RE.match(text):
        return None

    return None


def parse_toc_line(text: str) -> tuple[str, int] | None:
    text = clean_line_text(text)
    if not text or looks_like_toc_heading(text):
        return None

    match = TOC_LINE_RE.match(text)
    if not match:
        match = LOOSE_TOC_LINE_RE.match(text)

    if not match:
        return None

    title = match.group("title").strip(" .．·•…—-_\t")
    title = clean_line_text(title)
    if len(title) < 2:
        return None

    page = int(match.group("page"))
    if page <= 0:
        return None

    if PAGE_ONLY_RE.match(title):
        return None

    return title, page


def infer_explicit_level(title: str) -> int | None:
    title = title.strip()

    if CHINESE_SECTION_RE.match(title):
        return 1
    if CHINESE_LIST_RE.match(title):
        return 2
    if CHINESE_SUBLIST_RE.match(title):
        return 3

    match = NUMERIC_HIERARCHY_RE.match(title)
    if match:
        return match.group(1).count(".") + 1

    if SIMPLE_NUMERIC_SECTION_RE.match(title):
        return 1

    if re.match(r"^[A-Za-z](?:[、.．)]|\s)", title):
        return 2

    return None


def infer_level_from_title(title: str, indent: float, indent_levels: list[float]) -> int:
    explicit_level = infer_explicit_level(title)
    if explicit_level is not None:
        return explicit_level

    tolerance = 12.0
    closest_index = None
    closest_distance = None

    for idx, known_indent in enumerate(indent_levels):
        distance = abs(indent - known_indent)
        if distance <= tolerance and (closest_distance is None or distance < closest_distance):
            closest_index = idx
            closest_distance = distance

    if closest_index is not None:
        return closest_index + 1

    indent_levels.append(indent)
    indent_levels.sort()

    for idx, known_indent in enumerate(indent_levels):
        if abs(indent - known_indent) <= tolerance:
            return idx + 1

    return 1


def count_toc_like_lines(lines: list[dict]) -> int:
    count = 0
    for line in lines:
        if parse_toc_line(line["text"]):
            count += 1
    return count


def detect_toc_pages(doc, scan_pages: int = 20, max_toc_pages: int = 8) -> list[int]:
    """在前若干页中寻找目录页。返回 0-indexed 页码。"""
    toc_pages = []
    started = False

    for page_index in range(min(len(doc), scan_pages)):
        lines = extract_page_lines(doc[page_index])
        if not lines:
            if started:
                break
            continue

        heading = any(looks_like_toc_heading(line["text"]) for line in lines)
        toc_like_count = count_toc_like_lines(lines)

        if heading or toc_like_count >= 3:
            toc_pages.append(page_index)
            started = True
        elif started and toc_like_count >= 2 and len(toc_pages) < max_toc_pages:
            toc_pages.append(page_index)
        elif started:
            break

        if len(toc_pages) >= max_toc_pages:
            break

    return toc_pages


def merge_wrapped_toc_lines(lines: list[dict]) -> list[dict]:
    """尝试把跨行目录项拼回一行。"""
    merged = []
    i = 0

    while i < len(lines):
        current = lines[i]
        current_text = clean_line_text(current["text"])

        if not current_text or looks_like_toc_heading(current_text):
            i += 1
            continue

        if parse_toc_line(current_text):
            merged.append(current)
            i += 1
            continue

        if i + 1 < len(lines):
            next_line = lines[i + 1]
            combined_text = clean_line_text(f"{current_text} {next_line['text']}")
            if parse_toc_line(combined_text):
                merged.append({
                    "text": combined_text,
                    "x0": min(current["x0"], next_line["x0"]),
                    "y0": current["y0"],
                    "page_index": current.get("page_index", next_line.get("page_index")),
                })
                i += 2
                continue

        i += 1

    return merged


def extract_text_toc_entries(doc, toc_page_indexes: list[int]) -> list[dict]:
    raw_lines = []
    for page_index in toc_page_indexes:
        for line in extract_page_lines(doc[page_index]):
            raw_lines.append({**line, "page_index": page_index})

    merged_lines = merge_wrapped_toc_lines(raw_lines)
    indent_levels = []
    entries = []
    seen = set()

    for line in merged_lines:
        parsed = parse_toc_line(line["text"])
        if not parsed:
            continue

        title, printed_page = parsed
        key = (title, printed_page)
        if key in seen:
            continue
        seen.add(key)

        entries.append({
            "level": infer_level_from_title(title, line["x0"], indent_levels),
            "title": title,
            "printed_page": printed_page,
            "page_index": line.get("page_index", 0),
            "indent": line["x0"],
        })

    return entries


def build_printed_page_map(doc) -> dict[int, int]:
    """从页面页眉/页脚中提取印刷页码 -> PDF 物理页码映射。"""
    printed_to_physical = {}

    for physical_page in range(1, len(doc) + 1):
        page = doc[physical_page - 1]
        lines = extract_page_lines(page)
        page_height = float(page.rect.height)
        candidates = []

        for line in lines:
            number = parse_printed_page_number(line["text"])
            if number is None:
                continue

            position_score = 0
            if line["y0"] >= page_height * 0.78:
                position_score += 3
            elif line["y0"] <= page_height * 0.18:
                position_score += 2
            else:
                position_score += 1

            candidates.append((position_score, line["y0"], number))

        if not candidates:
            continue

        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        _, _, printed_page = candidates[0]
        printed_to_physical.setdefault(printed_page, physical_page)

    return printed_to_physical


def page_contains_title(page, title: str) -> bool:
    page_text = normalize_for_match(page.get_text("text"))
    if not page_text:
        return False

    for variant in title_search_variants(title):
        if len(variant) >= 2 and variant in page_text:
            return True

    return False


def find_title_page(
    doc,
    title: str,
    search_start: int,
    guessed_page: int | None,
    toc_end_page: int,
) -> int | None:
    total_pages = len(doc)
    minimum_page = max(search_start, toc_end_page + 1)

    candidate_pages = []
    seen = set()

    if guessed_page is not None:
        for page_number in range(max(minimum_page, guessed_page - 2), min(total_pages, guessed_page + 2) + 1):
            if page_number not in seen:
                candidate_pages.append(page_number)
                seen.add(page_number)

    for page_number in range(minimum_page, total_pages + 1):
        if page_number not in seen:
            candidate_pages.append(page_number)
            seen.add(page_number)

    for page_number in candidate_pages:
        if page_contains_title(doc[page_number - 1], title):
            return page_number

    return None


def map_text_toc_entries_to_physical_pages(
    doc,
    toc_entries: list[dict],
    toc_page_indexes: list[int],
) -> list[tuple[int, str, int]]:
    printed_page_map = build_printed_page_map(doc)
    toc_end_page = max(toc_page_indexes) + 1 if toc_page_indexes else 0

    inferred_offset = None
    if printed_page_map:
        offsets = Counter(physical - printed for printed, physical in printed_page_map.items())
        inferred_offset = offsets.most_common(1)[0][0]

    mapped_entries = []
    search_start = toc_end_page + 1

    for entry in toc_entries:
        guessed_page = printed_page_map.get(entry["printed_page"])
        if guessed_page is None and inferred_offset is not None:
            guessed_page = entry["printed_page"] + inferred_offset

        if guessed_page is not None:
            guessed_page = max(toc_end_page + 1, min(len(doc), guessed_page))

        physical_page = find_title_page(
            doc,
            entry["title"],
            search_start=search_start,
            guessed_page=guessed_page,
            toc_end_page=toc_end_page,
        )

        if physical_page is None:
            physical_page = guessed_page

        if physical_page is None:
            continue

        if mapped_entries and physical_page < mapped_entries[-1][2]:
            physical_page = mapped_entries[-1][2]

        mapped_entries.append((entry["level"], entry["title"], physical_page))
        search_start = max(search_start, physical_page)

    # 去重：保留顺序
    seen = set()
    deduped = []
    for item in mapped_entries:
        if item in seen:
            continue
        seen.add(item)
        deduped.append(item)

    return deduped


def parse_toc_from_pages(pdf_path: str) -> list[tuple[int, str, int]]:
    """
    当 PDF 没有内置书签时，尝试直接从“目录页文本”中解析 TOC。
    返回: [(level, title, physical_page)]
    """
    import fitz

    doc = fitz.open(pdf_path)
    try:
        toc_page_indexes = detect_toc_pages(doc)
        if not toc_page_indexes:
            return []

        toc_entries = extract_text_toc_entries(doc, toc_page_indexes)
        if len(toc_entries) < 2:
            return []

        mapped_entries = map_text_toc_entries_to_physical_pages(doc, toc_entries, toc_page_indexes)
        if len(mapped_entries) < 2:
            return []

        return mapped_entries
    finally:
        doc.close()


# ─────────────────────────────────────────────────────────────────────────────
# 3. 文件夹命名
# ─────────────────────────────────────────────────────────────────────────────

def sanitize_filename(title: str) -> str:
    """去除文件名非法字符，空格替换为下划线"""
    title = re.sub(r'[/\\:*?"<>|]', '_', title)
    title = title.replace(' ', '_')
    title = re.sub(r'_+', '_', title)
    return title.strip('._')


def normalize_title_for_compare(title: str) -> str:
    title = clean_line_text(title)
    title = re.sub(r"\s+", "", title)
    title = re.sub(r"[：:()（）\[\]【】]", "", title)
    return title.lower()


def is_important_notice_title(title: str) -> bool:
    normalized = normalize_title_for_compare(title)
    return bool(IMPORTANT_NOTICE_RE.match(normalized))


# ─────────────────────────────────────────────────────────────────────────────
# 4. 内容提取
# ─────────────────────────────────────────────────────────────────────────────

def extract_section_text(pdf_path: str, start_page: int, end_page: int) -> str:
    """
    提取 [start_page, end_page) 的文本，页码为 1-indexed。
    """
    import fitz

    doc = fitz.open(pdf_path)
    total = len(doc)

    if end_page <= 0:
        end_page = total + 1

    start_page = max(1, start_page)
    end_page = min(total + 1, end_page)

    if start_page >= end_page:
        doc.close()
        return ""

    parts = []
    for page_num in range(start_page - 1, end_page - 1):
        page = doc[page_num]
        text = page.get_text()
        if text.strip():
            parts.append(f"--- Page {page_num + 1} ---\n{text}")
    doc.close()
    return "\n\n".join(parts)


def normalize_table_cell(value) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r", "\n")
    lines = [clean_line_text(line) for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip()


def normalize_table_signature_cell(value: str) -> str:
    value = normalize_table_cell(value)
    value = re.sub(r"\s+", "", value)
    value = value.replace("<br>", "")
    return value


def is_meaningful_table(data: list[list[str]]) -> bool:
    if not data:
        return False
    row_count = len(data)
    col_count = max((len(row) for row in data), default=0)
    non_empty = sum(1 for row in data for cell in row if (cell or "").strip())
    return row_count >= 2 and col_count >= 2 and non_empty >= 4


def row_non_empty_count(row: list[str]) -> int:
    return sum(1 for cell in row if normalize_table_signature_cell(cell))


def row_has_numeric_value(row: list[str]) -> bool:
    for cell in row:
        text = normalize_table_signature_cell(cell)
        if re.search(r"\d", text):
            return True
    return False


def row_header_signature(row: list[str]) -> tuple[str, ...]:
    return tuple(normalize_table_signature_cell(cell) for cell in row)


def row_looks_like_table_header(row: list[str]) -> bool:
    non_empty_cells = [normalize_table_signature_cell(cell) for cell in row if normalize_table_signature_cell(cell)]
    if len(non_empty_cells) < 2:
        return False

    keyword_hits = sum(
        1
        for cell in non_empty_cells
        if any(keyword in cell for keyword in TABLE_HEADER_KEYWORDS)
    )
    if keyword_hits >= 2:
        return True

    # 只命中一个标题关键词但又带数值，通常是数据行而不是表头。
    if row_has_numeric_value(row):
        return False

    return keyword_hits >= 1 or len(non_empty_cells) >= 2


def table_to_markdown(data: list[list[str]], title: str | None = None) -> str:
    if not data:
        return ""

    col_count = max((len(row) for row in data), default=0)
    if col_count == 0:
        return ""

    normalized = [row + [""] * (col_count - len(row)) for row in data]
    header = normalized[0]
    separator = ["---"] * col_count
    lines = []

    if title:
        lines.append(f"### {title}")

    def escape_cell(cell: str) -> str:
        return cell.replace("|", "\\|").replace("\n", "<br>")

    lines.append("| " + " | ".join(escape_cell(cell) for cell in header) + " |")
    lines.append("| " + " | ".join(separator) + " |")

    for row in normalized[1:]:
        lines.append("| " + " | ".join(escape_cell(cell) for cell in row) + " |")

    return "\n".join(lines)


def table_to_html(data: list[list[str]]) -> str:
    rows = []
    for row in data:
        cells = "".join(f"<td>{html.escape(cell).replace(chr(10), '<br>')}</td>" for cell in row)
        rows.append(f"<tr>{cells}</tr>")
    return "<table>\n" + "\n".join(rows) + "\n</table>"


def should_merge_with_previous_table(previous: dict, current: dict) -> bool:
    if previous.get("page_end", previous["page"]) + 1 != current["page"]:
        return False

    if previous.get("col_count") != current.get("col_count"):
        return False

    if not previous.get("header_row"):
        return False

    prev_bbox = previous.get("last_bbox")
    curr_bbox = current.get("bbox")
    prev_height = previous.get("last_page_height")
    curr_height = current.get("page_height")
    if not prev_bbox or not curr_bbox or not prev_height or not curr_height:
        return False

    prev_bottom_ratio = float(prev_bbox[3]) / float(prev_height)
    curr_top_ratio = float(curr_bbox[1]) / float(curr_height)
    if prev_bottom_ratio < 0.82 or curr_top_ratio > 0.22:
        return False

    current_first_row = current["data"][0] if current.get("data") else []
    current_first_is_header = row_looks_like_table_header(current_first_row)
    if current_first_is_header:
        return row_header_signature(current_first_row) == row_header_signature(previous["header_row"])

    return True


def merge_continued_tables(tables: list[dict]) -> list[dict]:
    if not tables:
        return []

    merged = []
    for table in tables:
        current = {
            **table,
            "page_end": table["page"],
            "source_pages": [table["page"]],
            "source_tables": [{"page": table["page"], "table_index": table["table_index"]}],
            "header_row": table["data"][0] if table.get("data") and row_looks_like_table_header(table["data"][0]) else None,
            "last_bbox": table.get("bbox"),
            "last_page_height": table.get("page_height"),
        }

        if merged and should_merge_with_previous_table(merged[-1], current):
            previous = merged[-1]
            rows_to_add = current["data"]
            if (
                rows_to_add
                and previous.get("header_row")
                and row_looks_like_table_header(rows_to_add[0])
                and row_header_signature(rows_to_add[0]) == row_header_signature(previous["header_row"])
            ):
                rows_to_add = rows_to_add[1:]

            previous["data"].extend(rows_to_add)
            previous["page_end"] = current["page"]
            previous["source_pages"].extend(current["source_pages"])
            previous["source_tables"].extend(current["source_tables"])
            previous["row_count"] = len(previous["data"])
            previous["last_bbox"] = current.get("bbox")
            previous["last_page_height"] = current.get("page_height")
            previous["title"] = f"Pages {previous['page']}-{previous['page_end']} Table {previous['table_index']}"
            continue

        merged.append(current)

    for table in merged:
        table["markdown"] = table_to_markdown(table["data"], title=table["title"])
        table["html"] = table_to_html(table["data"])

    return merged


def extract_section_tables(pdf_path: str, start_page: int, end_page: int) -> list[dict]:
    """提取 [start_page, end_page) 范围内的表格，并保留页码与多种序列化形式。"""
    import fitz

    doc = fitz.open(pdf_path)
    total = len(doc)

    if end_page <= 0:
        end_page = total + 1

    start_page = max(1, start_page)
    end_page = min(total + 1, end_page)

    if start_page >= end_page:
        doc.close()
        return []

    results = []
    for page_num in range(start_page - 1, end_page - 1):
        page = doc[page_num]
        if not hasattr(page, "find_tables"):
            continue

        try:
            table_finder = page.find_tables()
        except Exception:
            continue

        for table_index, table in enumerate(table_finder.tables):
            raw_data = table.extract() or []
            data = [
                [normalize_table_cell(cell) for cell in row]
                for row in raw_data
            ]

            if not is_meaningful_table(data):
                continue

            title = f"Page {page_num + 1} Table {table_index + 1}"
            bbox = None
            if getattr(table, "bbox", None):
                bbox = [float(value) for value in table.bbox]

            results.append({
                "page": page_num + 1,
                "table_index": table_index + 1,
                "title": title,
                "bbox": bbox,
                "page_height": float(page.rect.height),
                "row_count": len(data),
                "col_count": max((len(row) for row in data), default=0),
                "data": data,
                "markdown": table_to_markdown(data, title=title),
                "html": table_to_html(data),
            })

    doc.close()
    return merge_continued_tables(results)


# ─────────────────────────────────────────────────────────────────────────────
# 5. 构建 sections 数据结构
# ─────────────────────────────────────────────────────────────────────────────

def build_sections_from_toc(toc: list[tuple[int, str, int]], pdf_path: str) -> list[dict]:
    """把 TOC 转换为 flat sections 列表"""
    import fitz

    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    doc.close()

    sections = []
    for i, (level, title, page) in enumerate(toc):
        if i + 1 < len(toc):
            next_page = toc[i + 1][2]
        else:
            next_page = total_pages + 1

        end_page = max(min(next_page, page + 100), page + 1)

        sections.append({
            "level": level,
            "title": title or f"unnamed_section_{i + 1:03d}",
            "page_start": page,
            "page_end": end_page,
        })
    return sections


def build_sections_fallback(total_pages: int, chunk_size: int = 50) -> list[dict]:
    """无 TOC 时，按页均分"""
    sections = []
    page = 1
    idx = 1
    while page <= total_pages:
        end_page = min(page + chunk_size, total_pages + 1)
        sections.append({
            "level": 1,
            "title": f"section_{idx:03d}_page_{page:03d}",
            "page_start": page,
            "page_end": end_page,
        })
        page = end_page
        idx += 1
    return sections


def filter_sections(
    sections: list[dict],
    ignore_important_notice: bool = True,
) -> tuple[list[dict], list[dict]]:
    """按财报场景过滤章节，但保留被忽略章节的元数据。"""
    kept = []
    ignored = []

    for sec in sections:
        sec = dict(sec)
        if ignore_important_notice and is_important_notice_title(sec["title"]):
            sec["ignore_reason"] = "important_notice"
            ignored.append(sec)
            continue
        kept.append(sec)

    return kept, ignored


def build_section_nodes(sections: list[dict], total_pages: int) -> list[dict]:
    """
    为 section 补充 parent / subtree_end / physical_order 信息。
    parent 判定优先使用物理页码顺序，避免书签顺序异常时目录挂错层级。
    """
    nodes = []
    for idx, sec in enumerate(sections):
        node = dict(sec)
        node["original_index"] = idx
        node["parent_index"] = None
        node["children_indices"] = []
        node["physical_order"] = idx
        node["subtree_end"] = sec.get("page_end", sec["page_start"] + 1)
        nodes.append(node)

    page_order = sorted(
        range(len(nodes)),
        key=lambda idx: (nodes[idx]["page_start"], nodes[idx]["level"], nodes[idx]["original_index"]),
    )

    for physical_order, idx in enumerate(page_order):
        nodes[idx]["physical_order"] = physical_order

    # 父子关系优先遵循 TOC 原始顺序，避免同页多级标题在按页重排后挂错父节点。
    stack = []
    for idx in range(len(nodes)):
        node = nodes[idx]
        while stack and nodes[stack[-1]]["level"] >= node["level"]:
            stack.pop()

        if stack:
            parent_idx = stack[-1]
            node["parent_index"] = parent_idx
            nodes[parent_idx]["children_indices"].append(idx)

        stack.append(idx)

    for position, idx in enumerate(page_order):
        node = nodes[idx]
        subtree_end = total_pages + 1
        for next_idx in page_order[position + 1:]:
            next_node = nodes[next_idx]
            if next_node["level"] <= node["level"] and next_node["page_start"] >= node["page_start"]:
                subtree_end = next_node["page_start"]
                break

        node["subtree_end"] = max(node.get("page_end", node["page_start"] + 1), subtree_end)

    return nodes


def build_storage_plan(
    nodes: list[dict],
    pdf_stem: str,
    max_folder_level: int = 2,
) -> dict:
    """
    把原始 sections 映射成更整齐的存储结构：
    - output/<PDF名>/
    - 第二层放一级标题
    - 第三层放二级标题
    - 更深层级不再继续建文件夹，而是并入最近保留文件夹的 content.md
    """
    root_folder = sanitize_filename(pdf_stem) or "document"
    ordered_nodes = sorted(nodes, key=lambda item: item["physical_order"])

    folders = []
    folder_by_index = {}
    sibling_counts = {}

    for node in ordered_nodes:
        if node["level"] > max_folder_level:
            continue

        parent_folder_index = node["parent_index"]
        while parent_folder_index is not None and nodes[parent_folder_index]["level"] > max_folder_level:
            parent_folder_index = nodes[parent_folder_index]["parent_index"]

        sibling_counts[parent_folder_index] = sibling_counts.get(parent_folder_index, 0) + 1
        folder_name = f"{sibling_counts[parent_folder_index]:02d}_{sanitize_filename(node['title'])}"

        if parent_folder_index is None:
            folder_path = f"{root_folder}/{folder_name}"
            parent_folder_path = root_folder
            folder_depth = 1
        else:
            parent_entry = folder_by_index[parent_folder_index]
            folder_path = f"{parent_entry['folder_path']}/{folder_name}"
            parent_folder_path = parent_entry["folder_path"]
            folder_depth = parent_entry["folder_depth"] + 1

        entry = {
            "original_index": node["original_index"],
            "title": node["title"],
            "level": node["level"],
            "folder_name": folder_name,
            "folder_path": folder_path,
            "parent_folder_index": parent_folder_index,
            "parent_folder_path": parent_folder_path,
            "folder_depth": folder_depth,
            "page_start": node["page_start"],
            "page_end": node["page_end"],
            "subtree_end": node["subtree_end"],
            "child_folder_indices": [],
            "rolled_up_titles": [],
            "rolled_up_sections": [],
        }

        folders.append(entry)
        folder_by_index[node["original_index"]] = entry

        if parent_folder_index is not None:
            folder_by_index[parent_folder_index]["child_folder_indices"].append(node["original_index"])

    for node in ordered_nodes:
        if node["level"] <= max_folder_level:
            continue

        nearest_folder_index = node["parent_index"]
        while nearest_folder_index is not None and nodes[nearest_folder_index]["level"] > max_folder_level:
            nearest_folder_index = nodes[nearest_folder_index]["parent_index"]

        if nearest_folder_index is None or nearest_folder_index not in folder_by_index:
            continue

        folder_by_index[nearest_folder_index]["rolled_up_titles"].append(node["title"])
        folder_by_index[nearest_folder_index]["rolled_up_sections"].append({
            "title": node["title"],
            "level": node["level"],
            "page_start": node["page_start"],
            "page_end": node["page_end"],
            "subtree_end": node["subtree_end"],
        })

    for entry in folders:
        if entry["child_folder_indices"]:
            first_child_start = min(nodes[idx]["page_start"] for idx in entry["child_folder_indices"])
            content_end = first_child_start
        else:
            content_end = entry["subtree_end"]

        entry["content_start"] = entry["page_start"]
        entry["content_end"] = content_end

    return {
        "root_folder": root_folder,
        "folders": folders,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 6. 文件夹树构建 & 文件写入
# ─────────────────────────────────────────────────────────────────────────────



def create_folder_tree(
    sections: list[dict],
    output_dir: Path,
    pdf_path: str,
    dry_run: bool = False,
    max_folder_level: int = 2,
    extract_tables: bool = True,
) -> tuple[dict, list[dict]]:
    """
    为保留层级的 section 创建文件夹，写入 content.md 和 _meta.json。
    返回 (folder_by_folder_path, all_folder_entries)
    """
    if not sections:
        return {}, []

    output_dir = Path(output_dir)
    pdf_path_obj = Path(pdf_path)
    max_folder_level = max(1, int(max_folder_level))

    total_pages = max(max(sec["page_start"], sec["page_end"] - 1) for sec in sections)
    nodes = build_section_nodes(sections, total_pages=total_pages)
    plan = build_storage_plan(nodes, pdf_stem=pdf_path_obj.stem, max_folder_level=max_folder_level)

    root_folder = plan["root_folder"]
    root_dir = output_dir / root_folder
    if not dry_run:
        root_dir.mkdir(parents=True, exist_ok=True)
    else:
        print(f"  {root_folder}/")

    actual_paths_by_index = {}
    actual_names_by_index = {}
    all_entries = []
    entry_by_index = {}
    plan_by_index = {item["original_index"]: item for item in plan["folders"]}

    for item in plan["folders"]:
        parent_index = item["parent_folder_index"]
        if parent_index is None:
            parent_dir = root_dir
            parent_rel_path = root_folder
            parent_entry_path = None
        else:
            parent_rel_path = actual_paths_by_index[parent_index]
            parent_dir = output_dir / parent_rel_path
            parent_entry_path = parent_rel_path

        desired_name = item["folder_name"]
        actual_name = desired_name
        folder_path = parent_dir / actual_name

        if not dry_run:
            candidate = folder_path
            if candidate.exists():
                stem = desired_name
                suffix = 1
                while candidate.exists():
                    actual_name = f"{stem}_{suffix}"
                    candidate = parent_dir / actual_name
                    suffix += 1
            candidate.mkdir(parents=True, exist_ok=True)
            folder_path = candidate

        actual_rel_path = f"{parent_rel_path}/{actual_name}"
        actual_paths_by_index[item["original_index"]] = actual_rel_path
        actual_names_by_index[item["original_index"]] = actual_name

        content = ""
        tables = []
        if not dry_run:
            try:
                content = extract_section_text(pdf_path, item["content_start"], item["content_end"])
            except Exception:
                content = "[Extraction failed]"
            (folder_path / CONTENT_FILENAME).write_text(content, encoding="utf-8")

            if extract_tables:
                try:
                    tables = extract_section_tables(pdf_path, item["content_start"], item["content_end"])
                except Exception:
                    tables = []

                if tables:
                    tables_payload = [
                        {
                            "page": table["page"],
                            "page_end": table.get("page_end", table["page"]),
                            "table_index": table["table_index"],
                            "title": table["title"],
                            "bbox": table["bbox"],
                            "row_count": table["row_count"],
                            "col_count": table["col_count"],
                            "source_pages": table.get("source_pages", [table["page"]]),
                            "source_tables": table.get("source_tables", [{"page": table["page"], "table_index": table["table_index"]}]),
                            "data": table["data"],
                            "html": table["html"],
                        }
                        for table in tables
                    ]
                    (folder_path / TABLES_JSON_FILENAME).write_text(
                        json.dumps(tables_payload, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    (folder_path / TABLES_MD_FILENAME).write_text(
                        "\n\n".join(table["markdown"] for table in tables if table["markdown"]),
                        encoding="utf-8",
                    )

        entry = {
            "original_index": item["original_index"],
            "level": item["level"],
            "title": item["title"],
            "folder": actual_rel_path,
            "content_file": CONTENT_FILENAME,
            "page_start": item["page_start"],
            "page_end": item["page_end"],
            "content_start": item["content_start"],
            "content_end": item["content_end"],
            "subtree_end": item["subtree_end"],
            "parent": parent_entry_path,
            "children": [],
            "rolled_up_titles": list(item["rolled_up_titles"]),
            "rolled_up_sections": list(item["rolled_up_sections"]),
            "folder_depth": item["folder_depth"],
            "folder_name": actual_name,
            "tables_count": len(tables),
        }
        all_entries.append(entry)
        entry_by_index[item["original_index"]] = entry

        if dry_run:
            indent = "  " * item["folder_depth"]
            display_end = max(item["content_start"], item["content_end"] - 1)
            print(f"{indent}└─ {actual_name}/  (pages {item['content_start']}-{display_end})")
            if item["rolled_up_titles"]:
                preview = "、".join(item["rolled_up_titles"][:3])
                ellipsis = "..." if len(item["rolled_up_titles"]) > 3 else ""
                print(f"{indent}   ↳ merged deeper sections: {preview}{ellipsis}")

    for entry in all_entries:
        item = plan_by_index[entry["original_index"]]
        entry["children"] = [
            actual_names_by_index[idx]
            for idx in item["child_folder_indices"]
            if idx in actual_names_by_index
        ]

    if not dry_run:
        for entry in all_entries:
            folder_path = output_dir / entry["folder"]
            (folder_path / "_meta.json").write_text(
                json.dumps({
                    "title": entry["title"],
                    "level": entry["level"],
                    "content_file": entry["content_file"],
                    "page_start": entry["page_start"],
                    "page_end": entry["page_end"],
                    "content_start": entry["content_start"],
                    "content_end": entry["content_end"],
                    "subtree_end": entry["subtree_end"],
                    "folder_name": entry["folder_name"],
                    "parent": entry["parent"],
                    "children": entry["children"],
                    "rolled_up_titles": entry["rolled_up_titles"],
                    "rolled_up_sections": entry["rolled_up_sections"],
                    "tables_count": entry["tables_count"],
                }, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    folder_name_to_entry = {entry["folder"]: entry for entry in all_entries}
    return folder_name_to_entry, all_entries


# ─────────────────────────────────────────────────────────────────────────────
# 7. 主流程
# ─────────────────────────────────────────────────────────────────────────────



def split_pdf(
    pdf_path: str,
    output_dir: str,
    chunk_size: int = 50,
    fallback_only: bool = False,
    dry_run: bool = False,
    max_folder_level: int = 2,
    keep_important_notice: bool = False,
    extract_tables: bool = True,
):
    import fitz

    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        print(f"Error: PDF not found: {pdf_path}")
        return

    output_dir = Path(output_dir)
    max_folder_level = max(1, int(max_folder_level))

    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    doc.close()

    print(f"Processing: {pdf_path.name} ({total_pages} pages)")
    print(f"Folder layout: {pdf_path.stem}/ + TOC levels 1-{max_folder_level} (deeper levels merged)")

    toc = []
    toc_source = None

    if not fallback_only:
        toc = parse_toc(str(pdf_path))
        print(f"Bookmark TOC entries found: {len(toc)}")
        if toc:
            toc_source = "bookmarks"
        else:
            toc = parse_toc_from_pages(str(pdf_path))
            print(f"Text TOC entries found: {len(toc)}")
            if toc:
                toc_source = "text_pages"

    if not toc:
        print("No TOC — using fallback (page chunking)")
        sections = build_sections_fallback(total_pages, chunk_size)
    else:
        print(f"Using TOC source: {toc_source}")
        sections = build_sections_from_toc(toc, str(pdf_path))

    sections, ignored_sections = filter_sections(
        sections,
        ignore_important_notice=not keep_important_notice,
    )

    print(f"Total source sections: {len(sections)}")
    if ignored_sections:
        print(f"Ignored sections: {len(ignored_sections)} (important notice filter)")

    if dry_run:
        print(f"\n[DRY RUN] Folder structure under {output_dir}")
    else:
        output_dir.mkdir(parents=True, exist_ok=True)

    storage_root = output_dir / (sanitize_filename(pdf_path.stem) or "document")
    _, folder_entries = create_folder_tree(
        sections,
        output_dir,
        str(pdf_path),
        dry_run=dry_run,
        max_folder_level=max_folder_level,
        extract_tables=extract_tables,
    )

    index = {
        "source_pdf": str(pdf_path.name),
        "source_path": str(pdf_path.resolve()),
        "output_root": storage_root.name,
        "output_path": str(storage_root),
        "content_filename": CONTENT_FILENAME,
        "total_pages": total_pages,
        "source_sections_count": len(sections),
        "ignored_sections_count": len(ignored_sections),
        "folders_count": len(folder_entries),
        "max_folder_level": max_folder_level,
        "toc_source": toc_source or "fallback",
        "keep_important_notice": keep_important_notice,
        "extract_tables": extract_tables,
        "created_at": datetime.now().isoformat(),
        "ignored_sections": ignored_sections,
        "sections": folder_entries,
    }

    if not dry_run:
        storage_root.mkdir(parents=True, exist_ok=True)
        index_path = storage_root / "INDEX.json"
        index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nDone! Output root: {storage_root}")
        print("  INDEX.json written")

        ok_folders = sum(1 for e in folder_entries if (output_dir / e["folder"] / CONTENT_FILENAME).exists())
        print(f"  {ok_folders}/{len(folder_entries)} folders have {CONTENT_FILENAME}")
    else:
        print(f"\n[DRY RUN] INDEX.json would be written to {storage_root / 'INDEX.json'}")
        print(f"[DRY RUN] Kept folders: {len(folder_entries)} / original sections: {len(sections)}")

    return index


# ─────────────────────────────────────────────────────────────────────────────
# 8. CLI 入口
# ─────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Split PDF by TOC into folder hierarchy (bookmarks first, then text TOC pages, then fallback)"
    )
    parser.add_argument("pdf", help="Path to PDF file")
    parser.add_argument("--output", default="./output", help="Parent output directory (default: ./output)")
    parser.add_argument("--chunk-size", type=int, default=50, help="Pages per chunk when no TOC (default: 50)")
    parser.add_argument("--max-folder-level", type=int, default=2, help="Keep TOC folders up to this level; deeper levels are merged into the nearest kept folder (default: 2)")
    parser.add_argument("--fallback-only", action="store_true", help="Ignore bookmarks/text TOC and use page chunking")
    parser.add_argument("--dry-run", action="store_true", help="Print folder tree without creating files")
    parser.add_argument("--keep-important-notice", action="store_true", help="Keep sections such as 重要提示/重大风险提示 instead of ignoring them")
    parser.add_argument("--no-tables", action="store_true", help="Do not extract extra tables.json and tables.md artifacts")
    args = parser.parse_args()

    split_pdf(
        args.pdf,
        args.output,
        chunk_size=args.chunk_size,
        fallback_only=args.fallback_only,
        dry_run=args.dry_run,
        max_folder_level=args.max_folder_level,
        keep_important_notice=args.keep_important_notice,
        extract_tables=not args.no_tables,
    )


if __name__ == "__main__":
    main()
