#!/usr/bin/env python3
"""证据卷合并 PDF 生成器（civil-litigation 举证编）

依赖：pip install pypdf reportlab pillow

用法：python3 build_evidence_pdf.py config.json

配置（JSON，示例见同目录 config.example.json）：
{
  "output": "输出 PDF 绝对路径",
  "tmp_dir": "页码映射等中间产物目录",
  "fonts": {"fangsong": "仿宋 ttf/ttc 路径"},   // 可省，省略时按 FONT_CANDIDATES 依次找；本脚本只用仿宋
  "cover": {
    "title": "被告《XX》证据",
    "lines": ["案件名称", "已明确且需列示的案号"],
    "signature_lines": ["申诉人：……", "申诉代理人：……律师", "二〇二六年十二月　　日"]
  },
  "items": [
    {"num": "1", "name": "证据名称（与目录docx一致）", "content": "目录中的证据内容", "purpose": "目录中的证明目的", "pdfs": ["内容PDF路径", ...], "images": [["图片路径", "图下说明或null"], ...]}
  ]
}

旧配置 cover.lines 仍可读取；新配置将落款单列 signature_lines。content/purpose 可含对应标签。
结构：封面(1页) + 目录页(项数多时自动续页) + 每项[分隔页 + 内容页]，全卷连续页码「第 X 页，共 Y 页」底部居中。
图片按 EXIF 方向转正；带旋转标记的扫描页先把旋转落到内容上，页码始终盖在阅读方向的底部。
页码映射写 tmp_dir/page_map.json（{"total": N, "map": {"1": [起,止], ...}}），供证据目录 docx 页码列回填。
特殊排版页（数据对照表等）：先自行生成单页 PDF（用宋体，与仿宋标示区分），再列入该项 pdfs。
"""

import json
import os
import sys
from io import BytesIO
from xml.sax.saxutils import escape

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle
from reportlab.lib.styles import ParagraphStyle

# 省略 fonts 时依次找：WPS 自带 → Windows → macOS 系统宋体（ttc 子字体序号）。
# macOS 系统「华文仿宋」在部分版本上只有少量字形，不列入。
FONT_CANDIDATES = [
    ("/Applications/wpsoffice.app/Contents/Resources/office6/fonts/FangS-SC.ttf", 0),
    ("C:/Windows/Fonts/simfang.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Songti.ttc", 4),
]

PW, PH = A4  # 595.27 x 841.89


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    for k in ("output", "tmp_dir", "cover", "items"):
        if k not in cfg:
            sys.exit(f"配置缺少必填项: {k}")
    given = cfg.get("fonts", {}).get("fangsong")
    if given:
        if not os.path.isfile(given):
            sys.exit(f"字体文件不存在（fangsong）: {given}")
        font = (given, 0)
    else:
        font = next(((p, i) for p, i in FONT_CANDIDATES if os.path.isfile(p)), None)
        if not font:
            sys.exit("找不到可用的仿宋字体。\n请在配置 fonts.fangsong 中给出本机可用的 ttf 路径")
    return cfg, font


def prep_image(path, max_side=1600, quality=82):
    im = ImageOps.exif_transpose(Image.open(path))  # 手机照片按 EXIF 方向转正
    if im.mode != "RGB":
        im = im.convert("RGB")
    w, h = im.size
    if max(w, h) > max_side:
        r = max_side / max(w, h)
        im = im.resize((round(w * r), round(h * r)), Image.LANCZOS)
    buf = BytesIO()
    im.save(buf, "JPEG", quality=quality)
    buf.seek(0)
    return buf, im.size


def image_page_pdf(path, caption=None):
    buf, (iw, ih) = prep_image(path)
    b = BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    margin = 1.6 * cm
    cap_h = 1.2 * cm if caption else 0
    maxw, maxh = PW - 2 * margin, PH - 2 * margin - cap_h
    r = min(maxw / iw, maxh / ih)
    w, h = iw * r, ih * r
    c.drawImage(ImageReader(buf), (PW - w) / 2, (PH - h) / 2 + cap_h / 2, w, h)
    if caption:
        c.setFont("FS", 9)
        c.drawCentredString(PW / 2, margin * 0.7, caption)
    c.showPage()
    c.save()
    b.seek(0)
    return b


def bold_text(c, text, x, y, size, center=False):
    """用填充加描边形成可见的仿宋加粗，避免同一字体换名却未加粗。"""
    c.saveState()
    c.setLineWidth(size * 0.026)
    if center:
        x -= pdfmetrics.stringWidth(text, "FS", size) / 2
    t = c.beginText(x, y)
    t.setFont("FS", size)
    t.setTextRenderMode(2)
    t.textOut(text)
    c.drawText(t)
    c.restoreState()


def divider_pdf(num, name, content="", purpose=""):
    b = BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    c.setFont("FS", 30)
    c.drawCentredString(PW / 2, PH - 6.5 * cm, f"证据{num}")
    c.line(4 * cm, PH - 7.2 * cm, PW - 4 * cm, PH - 7.2 * cm)
    p = Paragraph(escape(name), ParagraphStyle("n", fontName="FS", fontSize=15, leading=24, alignment=1, wordWrap="CJK"))
    _, h = p.wrap(PW - 6 * cm, PH)
    y = PH - 8.2 * cm - h
    c.saveState()
    c.setLineWidth(0.4)
    c._code.append("2 Tr")
    p.drawOn(c, 3 * cm, y)
    c._code.append("0 Tr")
    c.restoreState()
    y -= 32
    # 旧配置可以加载，但缺少说明时明确告知调用者补齐。
    for label, text in [("证据内容：", content), ("证明目的：", purpose)]:
        if not text:
            print(f"警告：证据{num}缺少{label}，请按当前证据目录补齐配置。")
            continue
        if text.startswith(label):
            text = text[len(label):]
        style = ParagraphStyle("body", fontName="FS", fontSize=14, leading=24,
                               firstLineIndent=70, wordWrap="CJK")
        p = Paragraph(escape(text).replace("\n", "<br/>"), style)
        _, h = p.wrap(PW - 150, PH)
        if y - h < 2.5 * cm:
            c.showPage()
            y = PH - 3 * cm
            c.setFont("FS", 15)
            c.drawCentredString(PW / 2, y, f"证据{num}（续）")
            y -= 32
        if y - h < 2.5 * cm:
            raise ValueError(f"证据{num}的{label}超过单页容量，请先调整名称页排版。")
        p.drawOn(c, 75, y - h)
        bold_text(c, label, 75, y - 14, 14)
        y -= h + 16
    c.showPage()
    c.save()
    b.seek(0)
    return b


def cover_pdf(title, lines, signature_lines=None):
    b = BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    bold_text(c, title, PW / 2, PH - 8 * cm, 26, center=True)
    c.setFont("FS", 13)
    y = PH - 10.5 * cm
    for ln in lines:
        # 兼容旧配置；空案号占位行省略，已填写案号保留。
        compact = ln.replace(" ", "").replace("：", ":")
        if compact in ("案号:", "案号:【待定】", "案号【待定】", "案号:待定"):
            continue
        if ln:
            if signature_lines is None and (ln.startswith(("提交人", "申诉人", "原告", "被告", "申请人", "委托诉讼代理人", "申诉代理人")) or ln.startswith("二〇")):
                c.drawRightString(PW - 90, y, ln)
            else:
                c.drawCentredString(PW / 2, y, ln)
        y -= 0.9 * cm
    if signature_lines is not None:
        y -= 0.9 * cm
        for ln in signature_lines:
            c.drawRightString(PW - 90, y, ln)
            y -= 0.9 * cm
    c.showPage()
    c.save()
    b.seek(0)
    return b


def toc_pdf(items, page_map):
    """目录页。项数多时自动续页，续页不再画「目录」标题。"""
    b = BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    left = ParagraphStyle("toc", fontName="FS", fontSize=12, leading=22)
    right = ParagraphStyle("tocr", fontName="FS", fontSize=12, leading=22, alignment=2)
    data = []
    for it in items:
        a, bb = page_map[it["num"]]
        pg = f"第{a}页" if a == bb else f"第{a}–{bb}页"
        data.append([Paragraph(f"证据{it['num']}　{it['name']}", left), Paragraph(pg, right)])
    style = TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ])
    x = (PW - (12.6 + 3.0) * cm) / 2
    bottom = 2.5 * cm  # 给底部页码留位
    rest = Table(data, colWidths=[12.6 * cm, 3.0 * cm])
    rest.setStyle(style)
    first = True
    while rest is not None:
        top = PH - 5.2 * cm if first else PH - 2.5 * cm
        if first:
            c.setFont("FS", 22)
            c.drawCentredString(PW / 2, PH - 3.5 * cm, "目　　录")
        avail = top - bottom
        parts = rest.split(15.6 * cm, avail)
        if not parts:  # 单行都放不下（名称极长），整表硬画，宁可溢出也不丢项
            parts = [rest]
        cur, rest = parts[0], (parts[1] if len(parts) > 1 else None)
        _, h = cur.wrapOn(c, 15.6 * cm, avail)
        cur.drawOn(c, x, top - h)
        c.showPage()
        first = False
    c.save()
    b.seek(0)
    return b


def main(cfg_path):
    cfg, (fs_path, fs_idx) = load_config(cfg_path)
    print("仿宋字体:", fs_path)
    pdfmetrics.registerFont(TTFont("FS", fs_path, subfontIndex=fs_idx))
    pdfmetrics.registerFont(TTFont("FS-B", fs_path, subfontIndex=fs_idx))
    os.makedirs(cfg["tmp_dir"], exist_ok=True)

    # 第一遍：生成各项内容到缓冲
    item_bufs = []
    for it in cfg["items"]:
        bufs = [divider_pdf(it["num"], it["name"], it.get("content", ""), it.get("purpose", ""))]
        for f in it.get("pdfs", []):
            if not os.path.isfile(f):
                sys.exit(f"内容 PDF 不存在: {f}")
            bufs.append(f)
        for entry in it.get("images", []):
            path, caption = entry[0], (entry[1] if len(entry) > 1 else None)
            if not os.path.isfile(path):
                sys.exit(f"图片不存在: {path}")
            bufs.append(image_page_pdf(path, caption))
        item_bufs.append((it["num"], bufs))

    # 内容页数只算一次；目录页数与页码映射互相依赖，迭代到稳定（项数固定，至多两轮）
    item_len = [(num, sum(len(PdfReader(b).pages) for b in bufs)) for num, bufs in item_bufs]
    toc_pages = 1
    for _ in range(4):
        page_map = {}
        cur = 1 + toc_pages  # 第1页封面，随后 toc_pages 页目录
        for num, n in item_len:
            page_map[num] = [cur + 1, cur + n]
            cur += n
        total = cur
        toc = toc_pdf(cfg["items"], page_map)
        n_toc = len(PdfReader(toc).pages)
        if n_toc == toc_pages:
            break
        toc_pages = n_toc
    else:
        sys.exit("目录页数未收敛，请检查证据项名称长度")

    writer = PdfWriter()
    for src in [cover_pdf(cfg["cover"]["title"], cfg["cover"].get("lines", []), cfg["cover"].get("signature_lines")), toc]:
        for p in PdfReader(src).pages:
            writer.add_page(p)
    for _, bufs in item_bufs:
        for b in bufs:
            for p in PdfReader(b).pages:
                writer.add_page(p)

    # 连续页码 overlay
    final = PdfWriter()
    raw = BytesIO()
    writer.write(raw)
    raw.seek(0)
    for i, page in enumerate(PdfReader(raw).pages, start=1):
        if page.rotation:  # 横向扫描件常带 /Rotate；先把旋转落到内容上，页码才会盖在阅读方向的底部
            page.transfer_rotation_to_content()
        ob = BytesIO()
        c = canvas.Canvas(ob, pagesize=(float(page.mediabox.width), float(page.mediabox.height)))
        c.setFont("FS", 9)
        c.drawCentredString(float(page.mediabox.width) / 2, 0.75 * cm, f"第 {i} 页，共 {total} 页")
        c.showPage()
        c.save()
        ob.seek(0)
        page = final.add_page(page)
        page.merge_page(PdfReader(ob).pages[0])

    with open(cfg["output"], "wb") as f:
        final.write(f)
    with open(os.path.join(cfg["tmp_dir"], "page_map.json"), "w", encoding="utf-8") as f:
        json.dump({"total": total, "map": page_map}, f, ensure_ascii=False, indent=1)

    print("saved:", cfg["output"])
    print("total pages:", total)
    for k, v in page_map.items():
        print(f"证据{k}: 第{v[0]}-{v[1]}页")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法: python3 build_evidence_pdf.py config.json")
    main(sys.argv[1])
