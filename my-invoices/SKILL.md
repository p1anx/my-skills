---
name: my-invoices
description: Extract invoice PDFs (电子发票) and create a new summary workbook 发票信息_汇总.xlsx based on the format of 发票信息.xlsx. Parses each PDF into a row: 文件名, 项目名称, 发票金额 (价税合计), 销售公司名称, 开票日期. Use when the user asks to 汇总发票 / 从 PDF 提取发票信息 / 生成发票汇总表 / create invoice summary xlsx / extract invoice PDFs to Excel / "根据 发票信息.xlsx 格式生成新的汇总表".
---

# my-invoices

Scans invoice PDFs in a folder, extracts each invoice's summary, and creates a **new**
`发票信息_汇总.xlsx` using `发票信息.xlsx` as the formatting template.

## Behavior

`scripts/fill_invoices.py` (default `--mode summary`):

1. Reads every PDF in the folder (sorted; `--recursive` to include subfolders).
2. Parses each PDF into one row:
   - 文件名 = actual PDF filename
   - 项目名称 = per-invoice summary of line items:
     - single item type -> item name (plus spec if only one line, e.g. `开发板 LCKFB-DQX-RA6E2`)
     - mixed electronic components -> `电子元器件`
     - all PCB items -> `线路板`
   - 发票金额 = 价税合计（小写）, falling back to 合计 金额 + 税额
   - 销售公司名称 = seller (`销售方`)
   - 开票日期 = normalized `YYYY年MM月DD日`
3. Creates a new workbook based on `发票信息.xlsx`:
   - preserves header, styles, column widths, blank styled rows and formulas
   - clears the template's old data rows and fills rows from the extracted PDFs
   - recalculates `=SUM(...)` total cells
4. Output file: `<folder>/发票信息_汇总.xlsx`.
   If it already exists, a timestamped name is used:
   `发票信息_汇总_YYYYMMDD_HHMMSS.xlsx` (adds `_2`, `_3` if needed).
5. The template `发票信息.xlsx` is never modified.

Legacy mode `--mode append` still appends only new PDFs into an existing
`发票信息.xlsx` in place (with `.bak` backup).

## Usage

```bash
SKILL=~/.claude/skills/my-invoices/scripts/fill_invoices.py

# Preview extraction (no file written)
python3 "$SKILL" "/path/to/发票文件夹" --dry-run

# Create 发票信息_汇总.xlsx
python3 "$SKILL" "/path/to/发票文件夹"

# Custom output path (timestamp still added if it exists)
python3 "$SKILL" "/path/to/发票文件夹" --output "/path/to/发票信息_汇总.xlsx"

# Override a 项目名称 for a specific PDF (repeatable)
python3 "$SKILL" "/path/to/发票文件夹" \
  --project "10727046A26957000000152321965.pdf=开发板"

# Other options
--xlsx PATH       template workbook (default: <folder>/发票信息.xlsx)
--recursive       also scan subfolders for PDFs
--mode append     legacy: append new rows to existing 发票信息.xlsx
```

If the user gives a folder, use that; otherwise use the current working directory.

## Workflow

1. Run with `--dry-run`. Check each row's 发票金额 equals the PDF's 价税合计, and
   seller/date look right.
2. If 项目名称 is a poor summary for a specific invoice, rerun with
   `--project "FILE=名称"` overrides.
3. Run without `--dry-run`. Report the output filename and the parsed rows.
4. If any PDF is listed as 解析失败, inspect it with `pdftotext -layout` and tell
   the user which file needs manual attention.

## Requirements

- Python 3 (standard library only)
- `pdftotext` (poppler-utils); falls back to `pypdf` or PyMuPDF if unavailable
- No `openpyxl` needed by the script

## Notes

- Expected sheet columns: `文件名 | 项目名称 | 发票金额 | 销售公司名称 | 开票日期`
  (column positions are read from the header row).
- Handles multi-page invoices, wrapped item names/specs, and negative discount lines.
- PDFs inside `.zip` archives are not read automatically; extract them first.
