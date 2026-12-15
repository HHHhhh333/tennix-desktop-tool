# -*- coding: utf-8 -*-
"""Excel / CSV 导入：名字、敏感字、头像文件名。"""

import base64
import csv
import io
import shutil
from pathlib import Path

from batch_runner import DATA, FILES, write_list

TEMPLATES = {
    "names": [["name"], ["测试用户A"], ["测试用户B"]],
    "sensitive": [["word"], ["违规词测试"], ["广告"]],
    "avatars": [["avatar"], ["avatar_01.png"], ["avatar_02.png"]],
}


def parse_csv(text):
    if text.startswith("\ufeff"):
        text = text[1:]
    reader = csv.reader(io.StringIO(text))
    return [[cell.strip() for cell in row] for row in reader if any(cell.strip() for cell in row)]


def parse_excel(base64_text):
    raw = base64.b64decode(base64_text)
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise RuntimeError("服务器缺少 openpyxl，无法解析 Excel，请改用 CSV")
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    sheet = book.active
    rows = []
    for row in sheet.iter_rows(values_only=True):
        values = ["" if v is None else str(v).strip() for v in row]
        if any(values):
            rows.append(values)
    book.close()
    return rows


def extract_items(rows, column=0, has_header=True):
    start = 1 if has_header and rows else 0
    items = []
    for row in rows[start:]:
        if column < len(row) and row[column]:
            items.append(row[column])
    return items


def import_file(kind, filename, text=None, base64_text=None, column=0,
                has_header=True, mode="replace"):
    """根据扩展名解析文件并写入对应数据源。"""
    if kind not in ("names", "sensitive", "avatars"):
        raise RuntimeError("未知导入类型: " + str(kind))

    lower = filename.lower()
    if lower.endswith(".csv") or lower.endswith(".txt"):
        if text is None:
            raise RuntimeError("CSV 内容为空")
        rows = parse_csv(text)
    elif lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        if not base64_text:
            raise RuntimeError("Excel 内容为空")
        rows = parse_excel(base64_text)
    elif lower.endswith(".xls"):
        raise RuntimeError("不支持旧版 .xls，请另存为 .xlsx 或 .csv")
    else:
        raise RuntimeError("不支持的文件格式: " + filename)

    items = extract_items(rows, column=int(column), has_header=bool(has_header))
    if not items:
        raise RuntimeError("没有解析到有效数据，请检查列号和表头设置")

    if kind in ("names", "sensitive"):
        if mode == "append":
            old = FILES[kind].read_text(encoding="utf-8") if FILES[kind].exists() else ""
            lines = [ln for ln in old.splitlines() if ln.strip()] + items
            content = "\n".join(lines) + "\n"
        else:
            content = "\n".join(items) + "\n"
        write_list(kind, content)
        return {"kind": kind, "imported": len(items), "items": items[:20]}

    # avatars：名单是文件名，可自动从本地路径复制到 data/avatars
    folder = DATA / "avatars"
    folder.mkdir(exist_ok=True)
    copied = []
    for item in items:
        src = Path(item)
        if not src.exists() and not src.is_absolute():
            src = DATA / item
        if src.exists() and src.is_file():
            dst = folder / src.name
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
            copied.append(dst.name)
        elif (folder / item).exists():
            copied.append(item)
    if not copied:
        raise RuntimeError("未找到对应图片文件，请把图片放到 data/avatars/ 或填写完整路径")
    return {"kind": kind, "imported": len(copied), "items": copied[:20]}


def template_csv(kind):
    rows = TEMPLATES.get(kind, [])
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(rows)
    return "\ufeff" + buf.getvalue()
