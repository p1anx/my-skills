#!/usr/bin/env python3
"""Fill 发票信息.xlsx from invoice PDFs in the same folder.

Columns: 文件名 | 项目名称 | 发票金额 | 销售公司名称 | 开票日期

The script edits the .xlsx XML directly (zip + sharedStrings + sheet XML), so
existing styles, column widths, blank styled rows and formulas are preserved.
Existing rows with the same 文件名 are skipped (safe to run repeatedly).
"""

import argparse
import os
import posixpath
import re
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape, unescape as xml_unescape

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
HEADERS = ["文件名", "项目名称", "发票金额", "销售公司名称", "开票日期"]
DEFAULT_XLSX = "发票信息.xlsx"

ELECTRONIC_CATS = {
    "电子元件",
    "电子元器件",
    "微电子组件",
    "半导体",
    "真空电子器件",
    "光电子器件",
    "敏感元件及传感器",
    "配电控制设备",
}
NON_PRODUCT_WORDS = ("配送费", "运费", "快递费", "邮费", " freight", "shipping")
UNITS = {
    "个", "件", "台", "套", "片", "块", "只", "支", "袋", "份", "米", "条", "根",
    "卷", "张", "盒", "包", "瓶", "桶", "箱", "双", "对", "组", "次", "人", "项",
    "把", "副", "枚", "粒", "颗", "幅", "辆", "艘", "架", "册", "本", "令", "批",
    "千克", "kg", "g", "m", "pcs", "PCS",
}


# --------------------------------------------------------------------------
# PDF text extraction & invoice parsing
# --------------------------------------------------------------------------

def extract_text(pdf_path: Path) -> str:
    """Extract text from a PDF. Prefers pdftotext -layout, falls back to pypdf/fitz."""
    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf_path), "-"],
                capture_output=True,
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.decode("utf-8", "replace")
        except Exception:
            pass
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception:
        pass
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(str(pdf_path))
        return "\n".join(page.get_text() for page in doc)
    except Exception:
        return ""


def normalize_decimal(value: str) -> str:
    """Return a plain decimal string without trailing zeros (12.90 -> 12.9)."""
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return str(value)
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def extract_amount(text: str) -> str:
    # Preferred: 价税合计 (小写) ¥1208.29
    patterns = [
        r"[\(（]\s*小\s*写\s*[\)）]\s*[¥￥]?\s*([0-9][0-9,]*\.\d{1,2})",
        r"小\s*写\s*[¥￥]\s*([0-9][0-9,]*\.\d{1,2})",
    ]
    for pat in patterns:
        found = re.findall(pat, text)
        if found:
            return normalize_decimal(found[-1])
    # Fallback: 合计 amount + tax (total is repeated on every page of multi-page invoices)
    found = re.findall(
        r"合\s*计\s*[¥￥]\s*([0-9][0-9,]*\.\d{1,2})\s+[¥￥]\s*([0-9][0-9,]*\.\d{1,2})",
        text,
    )
    if found:
        amount, tax = found[-1]
        try:
            return normalize_decimal(Decimal(amount.replace(",", "")) + Decimal(tax.replace(",", "")))
        except InvalidOperation:
            pass
    return ""


def clean_cjk_spaces(text: str) -> str:
    """Remove spaces inserted between CJK characters by PDF text justification."""
    return re.sub(r"(?<=[\u4e00-\u9fff])[ \t\u3000]+(?=[\u4e00-\u9fff])", "", text)


def extract_seller(text: str) -> str:
    lines = text.splitlines()
    # Typical layout: "名称: 西安交通大学      名称: 深圳市立创电子商务有限公司"
    for line in lines:
        parts = re.split(r"名称\s*[:：]", line)
        if len(parts) >= 3:
            # Drop far-right column text (e.g. vertical sidebar "下载次数：1" leaving "载")
            seller = clean_cjk_spaces(re.split(r"\s{2,}", parts[-1].strip())[0])
            if seller:
                return seller
    names = re.findall(r"名称\s*[:：]\s*([^\n]+)", text)
    if len(names) >= 2:
        seller = clean_cjk_spaces(re.split(r"\s{2,}", names[1].strip())[0])
        if seller:
            return seller
    return ""


CONT_STOP_TOKENS = (
    "小计", "小 计", "合计", "合 计", "价税合计", "开票人", "备注", "备 注",
    "发票号码", "开票日期", "购买方", "销售方", "统一社会信用代码",
    "项目名称", "规格型号", "电子发票", "名称:", "名称：",
)


def extract_items(text: str):
    """Parse invoice line items.

    pdftotext -layout wraps long names/specs onto the following line:
      *类别*项目名    规格型号   单位 数量 单价 金额 税率 税额
    A continuation at column 0 continues 项目名; an indented continuation
    continues 规格型号. Discount lines (negative amount, no qty) are skipped.
    """
    lines = text.splitlines()
    items = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        m = re.match(r"^(\s*)\*([^*]+)\*(\S+)(.*)$", line)
        if not m:
            i += 1
            continue
        category = m.group(2).strip()
        name = m.group(3).strip()
        rest = m.group(4)

        # first non-space token after name is 规格型号 (or 单位 when spec is blank)
        first_token = ""
        spec_start = None
        sm = re.match(r"(\s+)(\S+)(.*)$", rest)
        if sm:
            first_token = sm.group(2)
            spec_start = m.start(4) + sm.start(2)
        # blank 规格型号 column: first token may be a unit or the quantity
        spec = "" if (first_token in UNITS or re.match(r"^-?\d+(\.\d+)?$", first_token)) else first_token

        # Discount line: "*电子元件*贴片电容        -0.35   13%   -0.05"
        is_discount = first_token.startswith("-")

        j = i + 1
        cont_lines = []
        while j < len(lines):
            l = lines[j]
            s = l.strip()
            if not s:
                break
            if s.startswith("*"):
                break
            if any(tok in s for tok in CONT_STOP_TOKENS):
                break
            if "¥" in s or "￥" in s:
                break
            # page/footer-like or numeric summary lines
            if re.match(r"^\s*\d+\.\d+\s+\d+\.\d+", l):
                break
            indent = len(l) - len(l.lstrip())
            cont_lines.append((indent, s))
            j += 1

        if spec_start is None:
            spec_start = 30
        for indent, s in cont_lines:
            if indent >= max(spec_start - 3, 10):
                spec += s
            else:
                name += s

        if not is_discount:
            items.append({"category": category, "name": name.strip(), "spec": spec.strip()})
        i = j
    return items


def summarize_project(items) -> str:
    """Summarize line items into a short 项目名称."""
    products = [
        it for it in items
        if not any(w in it["name"] for w in NON_PRODUCT_WORDS)
        and not any(w in it["category"] for w in NON_PRODUCT_WORDS)
    ]
    if not products:
        products = items
    if not products:
        return ""

    names = []
    for it in products:
        if it["name"] not in names:
            names.append(it["name"])

    if len(names) == 1:
        name = names[0]
        lines = [it for it in products if it["name"] == name]
        if len(lines) == 1 and lines[0]["spec"]:
            return f"{name} {lines[0]['spec']}".strip()
        return name

    # Multiple different items: use category if one dominates or all are electronics.
    cat_counts = {}
    for it in products:
        cat_counts[it["category"]] = cat_counts.get(it["category"], 0) + 1
    top_cat, top_count = max(cat_counts.items(), key=lambda kv: kv[1])
    total = len(products)
    if top_cat in ELECTRONIC_CATS and top_count / total >= 0.4:
        return "电子元器件"
    if top_count / total >= 0.5:
        return top_cat
    return "、".join(names[:3])


def parse_invoice(pdf_path: Path) -> dict:
    text = extract_text(pdf_path)
    head_text = clean_cjk_spaces(text)
    info = {
        "文件名": pdf_path.name,
        "发票号码": "",
        "项目名称": "",
        "发票金额": "",
        "销售公司名称": "",
        "开票日期": "",
        "items": [],
        "text_ok": bool(text.strip()),
    }
    m = re.search(r"发票号码\s*[:：]\s*(\d{8,30})", head_text)
    if m:
        info["发票号码"] = m.group(1)

    m = re.search(r"开票日期\s*[:：]\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", head_text)
    if not m:
        m = re.search(r"开票日期\s*[:：]\s*(\d{4})[-/\.](\d{1,2})[-/\.](\d{1,2})", head_text)
    if m:
        info["开票日期"] = f"{int(m.group(1)):04d}年{int(m.group(2)):02d}月{int(m.group(3)):02d}日"

    info["销售公司名称"] = extract_seller(text)
    info["发票金额"] = extract_amount(text)
    info["items"] = extract_items(text)
    info["项目名称"] = summarize_project(info["items"])
    return info


# --------------------------------------------------------------------------
# XLSX reading helpers
# --------------------------------------------------------------------------

def col_letters(ref: str) -> str:
    return re.match(r"([A-Z]+)", ref).group(1)


def col_index(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n


def shared_strings_list(ss_xml: str):
    root = ET.fromstring(ss_xml.encode("utf-8"))
    out = []
    for si in root.findall(f"{{{NS}}}si"):
        out.append("".join(t.text or "" for t in si.iter(f"{{{NS}}}t")))
    return out


def get_sheet_path(zf: zipfile.ZipFile) -> str:
    wb = zf.read("xl/workbook.xml").decode("utf-8")
    rels_raw = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    m = re.search(r"<sheet\b[^>]*\br:id=\"([^\"]+)\"", wb)
    if not m:
        # try attribute order r:id before others
        m = re.search(r"<sheet\b[^>]*\bid=\"([^\"]+)\"[^>]*/>", wb)
    if not m:
        return "xl/worksheets/sheet1.xml"
    rid = m.group(1)
    rels = ET.fromstring(rels_raw.encode("utf-8"))
    for rel in rels:
        if rel.attrib.get("Id") == rid:
            target = rel.attrib.get("Target", "")
            if target.startswith("/"):
                return target.lstrip("/")
            return posixpath.normpath(posixpath.join("xl", target))
    return "xl/worksheets/sheet1.xml"


def read_sheet_values(sheet_xml: str, strings):
    root = ET.fromstring(sheet_xml.encode("utf-8"))
    values = {}  # (row:int, col:str) -> value
    for row in root.findall(f"{{{NS}}}sheetData/{{{NS}}}row"):
        r = int(row.attrib["r"])
        for c in row.findall(f"{{{NS}}}c"):
            ref = c.attrib.get("r", "")
            cm = re.match(r"([A-Z]+)(\d+)", ref)
            if not cm:
                continue
            col = cm.group(1)
            t = c.attrib.get("t", "")
            v_el = c.find(f"{{{NS}}}v")
            is_el = c.find(f"{{{NS}}}is")
            val = None
            if t == "s" and v_el is not None and v_el.text is not None:
                idx = int(v_el.text)
                val = strings[idx] if 0 <= idx < len(strings) else ""
            elif t == "inlineStr" and is_el is not None:
                val = "".join(x.text or "" for x in is_el.iter(f"{{{NS}}}t"))
            elif v_el is not None and v_el.text is not None:
                val = v_el.text
            values[(r, col)] = val
    return values


def build_column_map(values, header_row):
    col_map = {}
    for (r, col), val in values.items():
        if r == header_row and val is not None:
            key = str(val).strip()
            if key in HEADERS:
                col_map[key] = col
    missing = [h for h in HEADERS if h not in col_map]
    if missing:
        raise ValueError(f"表头缺少列: {missing}；需要 {HEADERS}")
    return col_map


# --------------------------------------------------------------------------
# XLSX writing helpers
# --------------------------------------------------------------------------

def make_row_regex():
    return re.compile(r"<row\b[^>]*?(?:/>|>.*?</row>)", re.S)


def row_number(row_xml: str):
    m = re.search(r"<row\b[^>]*\br=\"(\d+)\"", row_xml)
    return int(m.group(1)) if m else None


def split_row(row_xml: str):
    """Return (attrs_string, inner_xml, self_closing)."""
    if row_xml.endswith("/>"):
        inner_attrs = row_xml[row_xml.index("<row") + 4:-2]
        return inner_attrs, "", True
    m = re.match(r"<row\b([^>]*)>(.*)</row>\s*$", row_xml, re.S)
    return m.group(1), m.group(2), False


def cell_style(cell_xml: str):
    m = re.match(r"<c\b([^>]*)", cell_xml)
    if not m:
        return None
    s = re.search(r"\bs=\"(\d+)\"", m.group(1))
    return s.group(1) if s else None


def extract_cell_styles(inner_xml: str):
    styles = {}
    for cm in re.finditer(r"<c\b[^>]*?(?:/>|>.*?</c>)", inner_xml, re.S):
        cx = cm.group(0)
        rm = re.search(r"\br=\"([A-Z]+)\d+\"", cx)
        if rm:
            styles[rm.group(1)] = cell_style(cx)
    return styles


def format_formula_value(d: Decimal) -> str:
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def update_sum_formulas(sheet_xml: str, header_row: int, last_data_row: int) -> str:
    """Recalculate simple =SUM(...) formulas and refresh cached <v> values."""
    values = {}
    root = ET.fromstring(sheet_xml.encode("utf-8"))
    for row in root.findall(f"{{{NS}}}sheetData/{{{NS}}}row"):
        r = int(row.attrib["r"])
        for c in row.findall(f"{{{NS}}}c"):
            ref = c.attrib.get("r", "")
            v_el = c.find(f"{{{NS}}}v")
            if v_el is not None and v_el.text:
                try:
                    values[ref] = Decimal(v_el.text)
                except InvalidOperation:
                    pass

    cell_re = re.compile(r"<c\b[^>]*?(?:/>|>.*?</c>)", re.S)

    def repl_cell(cm):
        cx = cm.group(0)
        if "<f" not in cx:
            return cx
        rm = re.search(r"\br=\"([A-Z]+)(\d+)\"", cx)
        fm = re.search(r"<f\b[^>]*>(.*?)</f>", cx, re.S)
        if not (rm and fm):
            return cx
        fcol, frow = rm.group(1), int(rm.group(2))
        formula = fm.group(1)
        total = Decimal(0)
        matched = False
        # Support SUM(SINGLECOL RANGE) possibly multiple comma-separated ranges
        ranges = re.findall(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", formula)
        if "SUM" in formula.upper() and ranges:
            new_formula = formula
            for c1, r1, c2, r2 in ranges:
                if c1 != c2:
                    continue
                start_row, end_row = int(r1), int(r2)
                # If the total row is below the data and the range is too short,
                # extend it to the new last data row.
                if frow > last_data_row and start_row <= header_row + 1 and end_row < last_data_row:
                    new_formula = new_formula.replace(f"{c1}{r1}:{c2}{r2}", f"{c1}{r1}:{c2}{last_data_row}")
                    end_row = last_data_row
                for rr in range(start_row, end_row + 1):
                    v = values.get(f"{c1}{rr}")
                    if v is not None:
                        total += v
                matched = True
            if matched:
                cx = re.sub(r"<f\b[^>]*>.*?</f>", f"<f>{new_formula}</f>", cx, count=1, flags=re.S)
                new_v = format_formula_value(total)
                if re.search(r"<v>.*?</v>", cx, re.S):
                    cx = re.sub(r"<v>.*?</v>", f"<v>{new_v}</v>", cx, count=1, flags=re.S)
                else:
                    cx = cx.replace("</c>", f"<v>{new_v}</v></c>", 1)
        return cx

    return cell_re.sub(repl_cell, sheet_xml)


# --------------------------------------------------------------------------
# Main workbook update
# --------------------------------------------------------------------------

def update_workbook(xlsx_path: Path, rows, dry_run: bool = False, backup: bool = True):
    """Append rows (list of dicts with HEADERS keys) to the workbook."""
    with zipfile.ZipFile(xlsx_path) as zf:
        infos = [(zi, zf.read(zi.filename)) for zi in zf.infolist()]
    data = {zi.filename: content for zi, content in infos}

    ss_path = "xl/sharedStrings.xml"
    if ss_path not in data:
        raise RuntimeError("xlsx 中没有 sharedStrings.xml（不支持的格式）")
    ss_xml = data[ss_path].decode("utf-8")
    sheet_path = get_sheet_path_from_data(data)
    sheet_xml = data[sheet_path].decode("utf-8")

    strings = shared_strings_list(ss_xml)
    values = read_sheet_values(sheet_xml, strings)

    # find header row
    header_row = None
    for (r, col), val in sorted(values.items()):
        if str(val).strip() in HEADERS:
            header_row = r if header_row is None else min(header_row, r)
    if header_row is None:
        raise RuntimeError(f"找不到表头行（需要包含 {HEADERS}）")
    col_map = build_column_map(values, header_row)

    data_rows = set()
    existing_files = set()
    for (r, col), val in values.items():
        if r > header_row and col == col_map["文件名"] and val not in (None, ""):
            data_rows.add(r)
            existing_files.add(str(val))
    last_data_row = max(data_rows) if data_rows else header_row
    first_new_row = last_data_row + 1

    # template styles from the last data row (fallback: any row after header)
    template_row_num = last_data_row if last_data_row > header_row else None
    template_styles = {}
    template_attrs = None
    if template_row_num:
        row_blocks = [m.group(0) for m in make_row_regex().finditer(sheet_xml)]
        for rb in row_blocks:
            if row_number(rb) == template_row_num:
                attrs, inner, _ = split_row(rb)
                template_attrs = attrs
                template_styles = extract_cell_styles(inner)
                break
    if template_styles:
        default_text_style = template_styles.get(col_map["项目名称"])
        default_num_style = template_styles.get(col_map["发票金额"])
    else:
        default_text_style = None
        default_num_style = None

    # shared string index helper
    def ss_index(text: str):
        text = str(text)
        if text in strings:
            return strings.index(text)
        strings.append(text)
        return len(strings) - 1

    # build new row XML
    sheet_data_m = re.search(r"(<sheetData[^>]*>)(.*?)(</sheetData>)", sheet_xml, re.S)
    if not sheet_data_m:
        raise RuntimeError("sheet XML 中找不到 sheetData")
    sheet_data_open, sheet_data_inner, sheet_data_close = sheet_data_m.groups()
    row_blocks = [m.group(0) for m in make_row_regex().finditer(sheet_data_inner)]
    row_map = {}
    for rb in row_blocks:
        rn = row_number(rb)
        if rn is not None:
            row_map[rn] = rb

    written_text_cells = 0
    added_unique_before = len(strings)
    new_rows_report = []
    for offset, row in enumerate(rows):
        r = first_new_row + offset
        existing = row_map.get(r)
        if existing:
            attrs, inner, _ = split_row(existing)
            attrs = re.sub(r"\br=\"\d+\"", f'r="{r}"', attrs)
            if "spans=" not in attrs:
                attrs = attrs + ' spans="1:5"'
        else:
            if template_attrs:
                attrs = re.sub(r"\br=\"\d+\"", f'r="{r}"', template_attrs)
            else:
                attrs = f' r="{r}" s="1" customFormat="1" spans="1:5"'
        cells = []
        for header in HEADERS:
            col = col_map[header]
            val = row[header]
            if header == "发票金额":
                style = default_num_style
                s_attr = f' s="{style}"' if style else ""
                cells.append(f'<c r="{col}{r}"{s_attr}><v>{normalize_decimal(val)}</v></c>')
            else:
                idx = ss_index(val)
                written_text_cells += 1
                style = default_text_style
                s_attr = f' s="{style}"' if style else ""
                cells.append(f'<c r="{col}{r}"{s_attr} t="s"><v>{idx}</v></c>')
        # sort cells by column order (A..E)
        cells.sort(key=lambda c: col_index(col_letters(re.search(r'r="([A-Z]+)', c).group(1))))
        row_map[r] = f"<row{attrs}>{''.join(cells)}</row>"
        new_rows_report.append(row)

    # rebuild sheetData sorted by row number
    new_sheet_data_inner = "".join(row_map[k] for k in sorted(row_map))
    sheet_xml = sheet_xml[:sheet_data_m.start(2)] + new_sheet_data_inner + sheet_xml[sheet_data_m.end(2):]

    # update sharedStrings counts and content
    added_unique = len(strings) - added_unique_before
    old_count_m = re.search(r'\bcount="(\d+)"', ss_xml)
    old_unique_m = re.search(r'\buniqueCount="(\d+)"', ss_xml)
    old_count = int(old_count_m.group(1)) if old_count_m else 0
    old_unique = int(old_unique_m.group(1)) if old_unique_m else len(shared_strings_list(ss_xml))
    head_end = ss_xml.index(">", ss_xml.index("<sst")) + 1
    head = ss_xml[:head_end]
    body_end = ss_xml.rindex("</sst>")
    body = ss_xml[head_end:body_end]
    new_count = old_count + written_text_cells
    new_unique = old_unique + added_unique
    if old_count_m:
        head = re.sub(r'\bcount="\d+"', f'count="{new_count}"', head, count=1)
    if old_unique_m:
        head = re.sub(r'\buniqueCount="\d+"', f'uniqueCount="{new_unique}"', head, count=1)
    # append the newly added strings only
    add_sis = []
    for s in strings[old_unique:]:
        esc = xml_escape(s)
        if s != s.strip():
            add_sis.append(f'<si><t xml:space="preserve">{esc}</t></si>')
        else:
            add_sis.append(f"<si><t>{esc}</t></si>")
    new_ss_xml = head + body + "".join(add_sis) + "</sst>"
    data[ss_path] = new_ss_xml.encode("utf-8")

    # update sum formula cached values and range
    last_new_row = first_new_row + len(rows) - 1
    sheet_xml = update_sum_formulas(sheet_xml, header_row, last_new_row)

    # update dimension if needed
    dm = re.search(r'<dimension ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"', sheet_xml)
    if dm:
        end_row = int(dm.group(4))
        if last_new_row > end_row:
            old_ref = f"{dm.group(1)}{dm.group(2)}:{dm.group(3)}{dm.group(4)}"
            new_ref = f"{dm.group(1)}{dm.group(2)}:{dm.group(3)}{last_new_row}"
            sheet_xml = sheet_xml.replace(f'ref="{old_ref}"', f'ref="{new_ref}"', 1)

    data[sheet_path] = sheet_xml.encode("utf-8")

    if not dry_run:
        # backup next to the original
        if backup:
            shutil.copy2(xlsx_path, xlsx_path.with_name(xlsx_path.name + ".bak"))
        tmp = xlsx_path.with_name(xlsx_path.name + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for zi, _ in infos:
                content = data[zi.filename]
                new_zi = zipfile.ZipInfo(zi.filename, date_time=zi.date_time)
                new_zi.compress_type = zi.compress_type
                new_zi.external_attr = zi.external_attr
                new_zi.internal_attr = zi.internal_attr
                new_zi.create_system = zi.create_system
                zout.writestr(new_zi, content)
        os.replace(tmp, xlsx_path)

    return new_rows_report


def get_sheet_path_from_data(data) -> str:
    wb = data["xl/workbook.xml"].decode("utf-8")
    rels_raw = data["xl/_rels/workbook.xml.rels"].decode("utf-8")
    m = re.search(r"<sheet\b[^>]*\br:id=\"([^\"]+)\"", wb)
    if not m:
        return "xl/worksheets/sheet1.xml"
    rid = m.group(1)
    rels = ET.fromstring(rels_raw.encode("utf-8"))
    for rel in rels:
        if rel.attrib.get("Id") == rid:
            target = rel.attrib.get("Target", "")
            if target.startswith("/"):
                return target.lstrip("/")
            return posixpath.normpath(posixpath.join("xl", target))
    return "xl/worksheets/sheet1.xml"


def resolve_output_path(output_arg, folder: Path) -> Path:
    """Return 发票信息_汇总.xlsx, adding a timestamp if the target already exists."""
    base = Path(output_arg).expanduser().resolve() if output_arg else folder / "发票信息_汇总.xlsx"
    if not base.exists():
        return base
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = base.with_name(f"{base.stem}_{ts}{base.suffix or '.xlsx'}")
    n = 2
    while candidate.exists():
        candidate = base.with_name(f"{base.stem}_{ts}_{n}{base.suffix or '.xlsx'}")
        n += 1
    return candidate


def rebuild_shared_strings(ss_xml: str, sheet_xml: str, strings):
    """Drop unused shared strings and renumber t="s" cells. Returns (ss_xml, sheet_xml)."""
    new_list = []
    new_index = {}
    total_refs = 0
    cell_re = re.compile(r'<c\b[^>]*\bt="s"[^>]*>.*?</c>', re.S)

    def repl(cm):
        nonlocal total_refs
        cx = cm.group(0)
        vm = re.search(r"<v>(\d+)</v>", cx)
        if not vm:
            return cx
        old_idx = int(vm.group(1))
        val = strings[old_idx] if 0 <= old_idx < len(strings) else ""
        if val not in new_index:
            new_index[val] = len(new_list)
            new_list.append(val)
        total_refs += 1
        return cx[:vm.start()] + f"<v>{new_index[val]}</v>" + cx[vm.end():]

    sheet_xml = cell_re.sub(repl, sheet_xml)

    head_end = ss_xml.index(">", ss_xml.index("<sst")) + 1
    head = ss_xml[:head_end]
    head = re.sub(r'\bcount="\d+"', f'count="{total_refs}"', head, count=1)
    head = re.sub(r'\buniqueCount="\d+"', f'uniqueCount="{len(new_list)}"', head, count=1)
    body_parts = []
    for val in new_list:
        esc = xml_escape(val)
        if val != val.strip():
            body_parts.append(f'<si><t xml:space="preserve">{esc}</t></si>')
        else:
            body_parts.append(f"<si><t>{esc}</t></si>")
    return head + "".join(body_parts) + "</sst>", sheet_xml


def create_summary_workbook(template_path: Path, output_path: Path, rows):
    """Create a fresh summary workbook based on template_path's format and fill rows."""
    with zipfile.ZipFile(template_path) as zf:
        infos = [(zi, zf.read(zi.filename)) for zi in zf.infolist()]
    data = {zi.filename: content for zi, content in infos}

    ss_path = "xl/sharedStrings.xml"
    if ss_path not in data:
        raise RuntimeError("xlsx 中没有 sharedStrings.xml（不支持的格式）")
    ss_xml = data[ss_path].decode("utf-8")
    sheet_path = get_sheet_path_from_data(data)
    sheet_xml = data[sheet_path].decode("utf-8")

    strings = shared_strings_list(ss_xml)
    values = read_sheet_values(sheet_xml, strings)

    header_row = None
    for (r, col), val in sorted(values.items()):
        if str(val).strip() in HEADERS:
            header_row = r if header_row is None else min(header_row, r)
    if header_row is None:
        raise RuntimeError(f"找不到表头行（需要包含 {HEADERS}）")
    col_map = build_column_map(values, header_row)
    file_col = col_map["文件名"]

    old_data_rows = sorted({
        r for (r, col), val in values.items()
        if r > header_row and col == file_col and val not in (None, "")
    })
    first_new_row = header_row + 1

    sheet_data_m = re.search(r"(<sheetData[^>]*>)(.*?)(</sheetData>)", sheet_xml, re.S)
    if not sheet_data_m:
        raise RuntimeError("sheet XML 中找不到 sheetData")
    row_map = {}
    for rb in (m.group(0) for m in make_row_regex().finditer(sheet_data_m.group(2))):
        rn = row_number(rb)
        if rn is not None:
            row_map[rn] = rb

    # Style template: prefer old data rows, else any styled row after header.
    template_attrs = None
    template_styles = {}
    candidate_rows = list(reversed(old_data_rows)) + sorted(
        r for r in row_map if r > header_row and r not in old_data_rows
    )
    for rn in candidate_rows:
        rb = row_map.get(rn)
        if not rb:
            continue
        attrs, inner, _ = split_row(rb)
        st = extract_cell_styles(inner)
        if st:
            template_attrs, template_styles = attrs, st
            break
    if template_attrs is None:
        template_attrs = ' s="1" customFormat="1" spans="1:5"'
    text_style = template_styles.get(col_map["项目名称"])
    num_style = template_styles.get(col_map["发票金额"])

    def ss_index(text: str):
        text = str(text)
        if text in strings:
            return strings.index(text)
        strings.append(text)
        return len(strings) - 1

    new_row_nums = set()
    for offset, row in enumerate(rows):
        r = first_new_row + offset
        existing = row_map.get(r)
        if existing is not None and "<f" in existing:
            raise RuntimeError(
                f"模板的空白数据行不足：新行 r={r} 会覆盖公式行，请先扩展模板的空白行"
            )
        if existing:
            attrs, _, _ = split_row(existing)
            attrs = re.sub(r'\br="\d+"', f'r="{r}"', attrs)
            if "spans=" not in attrs:
                attrs += ' spans="1:5"'
        else:
            attrs = re.sub(r'\br="\d+"', f'r="{r}"', template_attrs)
            if "spans=" not in attrs:
                attrs += ' spans="1:5"'
        cells = []
        for header in HEADERS:
            col = col_map[header]
            val = row[header]
            if header == "发票金额":
                s_attr = f' s="{num_style}"' if num_style else ""
                cells.append(f'<c r="{col}{r}"{s_attr}><v>{normalize_decimal(val)}</v></c>')
            else:
                idx = ss_index(val)
                s_attr = f' s="{text_style}"' if text_style else ""
                cells.append(f'<c r="{col}{r}"{s_attr} t="s"><v>{idx}</v></c>')
        cells.sort(key=lambda c: col_index(col_letters(re.search(r'r="([A-Z]+)', c).group(1))))
        row_map[r] = f"<row{attrs}>{''.join(cells)}</row>"
        new_row_nums.add(r)

    # Clear any leftover old data rows beyond the new row count.
    for r in old_data_rows:
        if r in new_row_nums:
            continue
        rb = row_map.get(r)
        if rb:
            attrs, _, _ = split_row(rb)
            if num_style:
                row_map[r] = f'<row{attrs}><c r="{col_map["发票金额"]}{r}" s="{num_style}"/></row>'
            else:
                row_map[r] = f"<row{attrs}></row>"

    new_sheet_data_inner = "".join(row_map[k] for k in sorted(row_map))
    sheet_xml = sheet_xml[:sheet_data_m.start(2)] + new_sheet_data_inner + sheet_xml[sheet_data_m.end(2):]

    ss_xml, sheet_xml = rebuild_shared_strings(ss_xml, sheet_xml, strings)
    data[ss_path] = ss_xml.encode("utf-8")

    last_new_row = first_new_row + len(rows) - 1 if rows else header_row
    sheet_xml = update_sum_formulas(sheet_xml, header_row, last_new_row)

    dm = re.search(r'<dimension ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"', sheet_xml)
    if dm:
        end_row = int(dm.group(4))
        if last_new_row > end_row:
            old_ref = f"{dm.group(1)}{dm.group(2)}:{dm.group(3)}{dm.group(4)}"
            new_ref = f"{dm.group(1)}{dm.group(2)}:{dm.group(3)}{last_new_row}"
            sheet_xml = sheet_xml.replace(f'ref="{old_ref}"', f'ref="{new_ref}"', 1)

    data[sheet_path] = sheet_xml.encode("utf-8")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_name(output_path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for zi, _ in infos:
            content = data[zi.filename]
            new_zi = zipfile.ZipInfo(zi.filename, date_time=zi.date_time)
            new_zi.compress_type = zi.compress_type
            new_zi.external_attr = zi.external_attr
            new_zi.internal_attr = zi.internal_attr
            new_zi.create_system = zi.create_system
            zout.writestr(new_zi, content)
    os.replace(tmp, output_path)
    return output_path


def parse_pdfs(pdfs, overrides):
    parsed_rows = []
    invalid = []
    for pdf in pdfs:
        info = parse_invoice(pdf)
        if pdf.name in overrides:
            info["项目名称"] = overrides[pdf.name]
        missing = [k for k in ("项目名称", "发票金额", "销售公司名称", "开票日期") if not info[k]]
        if missing:
            invalid.append((pdf.name, missing, info))
        else:
            parsed_rows.append(info)
    return parsed_rows, invalid


def print_parsed_rows(parsed_rows):
    if not parsed_rows:
        return
    print("\n提取结果:")
    for info in parsed_rows:
        print(f"  {info['文件名']} | {info['项目名称']} | {info['发票金额']} | "
              f"{info['销售公司名称']} | {info['开票日期']} | 发票号码:{info['发票号码']}")


def print_invalid(invalid):
    if not invalid:
        return
    print("\n解析失败（缺少字段）:", file=sys.stderr)
    for name, missing, info in invalid:
        print(f"  {name}: 缺少 {missing}; text_ok={info['text_ok']}", file=sys.stderr)


def rows_for_xlsx(parsed_rows):
    return [
        {
            "文件名": i["文件名"],
            "项目名称": i["项目名称"],
            "发票金额": i["发票金额"],
            "销售公司名称": i["销售公司名称"],
            "开票日期": i["开票日期"],
        }
        for i in parsed_rows
    ]


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description="Extract invoice PDFs and create 发票信息_汇总.xlsx based on 发票信息.xlsx."
    )
    ap.add_argument("folder", nargs="?", default=".", help="folder containing invoice PDFs and 发票信息.xlsx")
    ap.add_argument("--xlsx", default=None,
                    help="template/target xlsx (default: <folder>/发票信息.xlsx)")
    ap.add_argument("--mode", choices=["summary", "append"], default="summary",
                    help="summary (default): create a new 发票信息_汇总.xlsx; append: add rows into existing xlsx")
    ap.add_argument("--output", default=None,
                    help="summary output path (default: <folder>/发票信息_汇总.xlsx; timestamp added if exists)")
    ap.add_argument("--recursive", action="store_true", help="also scan subfolders for PDFs")
    ap.add_argument("--dry-run", action="store_true", help="parse and print rows without writing")
    ap.add_argument("--project", action="append", default=[], metavar="FILE=NAME",
                    help="override 项目名称 for a PDF (repeatable)")
    ap.add_argument("--no-backup", action="store_true", help="append mode: do not create <xlsx>.bak")
    args = ap.parse_args()

    folder = Path(args.folder).expanduser().resolve()
    xlsx_path = Path(args.xlsx).expanduser().resolve() if args.xlsx else folder / DEFAULT_XLSX
    if not xlsx_path.exists():
        print(f"ERROR: xlsx not found: {xlsx_path}", file=sys.stderr)
        return 2

    overrides = {}
    for item in args.project:
        if "=" not in item:
            print(f"ERROR: --project expects FILE=NAME, got: {item}", file=sys.stderr)
            return 2
        fname, pname = item.split("=", 1)
        overrides[Path(fname).name] = pname

    pattern = "**/*.pdf" if args.recursive else "*.pdf"
    pdfs = sorted(p for p in folder.glob(pattern) if p.is_file())

    if args.mode == "summary":
        if not pdfs:
            print(f"ERROR: 文件夹中没有 PDF: {folder}", file=sys.stderr)
            return 2
        parsed_rows, invalid = parse_pdfs(pdfs, overrides)
        print(f"PDF: {len(pdfs)} 个；解析成功: {len(parsed_rows)} 个")
        print_parsed_rows(parsed_rows)
        print_invalid(invalid)
        output_path = resolve_output_path(args.output, folder)
        if args.dry_run:
            print(f"\n[dry-run] 未生成文件；将输出到: {output_path}")
            return 1 if invalid else 0
        if not parsed_rows:
            return 1
        out = create_summary_workbook(xlsx_path, output_path, rows_for_xlsx(parsed_rows))
        print(f"\n已生成汇总表: {out}")
        print(f"基于模板: {xlsx_path.name}；写入 {len(parsed_rows)} 行。")
        return 1 if invalid else 0

    # ---- append mode (legacy): add only new PDFs to the existing workbook ----
    with zipfile.ZipFile(xlsx_path) as zf:
        strings = shared_strings_list(zf.read("xl/sharedStrings.xml").decode("utf-8"))
        sheet_path = get_sheet_path(zf)
        values = read_sheet_values(zf.read(sheet_path).decode("utf-8"), strings)
    header_row = None
    for (r, col), val in sorted(values.items()):
        if str(val).strip() == "文件名":
            header_row = r
            break
    if header_row is None:
        print("ERROR: 表头缺少 '文件名'", file=sys.stderr)
        return 2
    fn_col = None
    for (r, col), val in values.items():
        if r == header_row and val and str(val).strip() == "文件名":
            fn_col = col
            break
    existing = set()
    for (r, col), val in values.items():
        if r > header_row and col == fn_col and val not in (None, ""):
            existing.add(str(val))

    new_pdfs = [p for p in pdfs if p.name not in existing]
    skipped = len(pdfs) - len(new_pdfs)
    if not new_pdfs:
        print(f"没有新的 PDF 需要填写（已有 {skipped} 个文件在表中）。")
        return 0

    parsed_rows, invalid = parse_pdfs(new_pdfs, overrides)
    print(f"新 PDF: {len(new_pdfs)} 个；已存在跳过: {skipped} 个；解析成功: {len(parsed_rows)} 个")
    print_parsed_rows(parsed_rows)
    print_invalid(invalid)
    if args.dry_run:
        print("\n[dry-run] 未修改 xlsx。")
        return 1 if invalid else 0
    if invalid and not parsed_rows:
        return 1

    lock = xlsx_path.with_name(".~" + xlsx_path.name)
    if lock.exists():
        print(f"WARNING: 检测到锁文件 {lock}（WPS 可能正打开该表）。"
              f"请关闭 WPS 且不要保存旧内容，再重新打开表格。", file=sys.stderr)

    if parsed_rows:
        added = update_workbook(xlsx_path, rows_for_xlsx(parsed_rows), dry_run=False,
                                backup=not args.no_backup)
        print(f"\n已向 {xlsx_path.name} 写入 {len(added)} 行。")
        if not args.no_backup:
            print(f"原始文件备份: {xlsx_path.name}.bak")
    return 1 if invalid else 0

if __name__ == "__main__":
    sys.exit(main())
