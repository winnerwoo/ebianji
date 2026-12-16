# -*- coding: utf-8 -*-
"""inkfit 验证: 冲突检测 + 缩放留白前后对比"""
import io
import json
import os

import pymupdf
from PIL import Image

from inkfit import auto_fit, ink_bbox, _raster_ink_bbox

BASE = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(BASE, "inkfit_out"), exist_ok=True)

# ---------- 造测试页 ----------
doc = pymupdf.open()
# 页0: 文字层页, 正文一直写到右下角页码区
p = doc.new_page(width=595, height=842)
p.insert_textbox(pymupdf.Rect(50, 80, 545, 120), "页边顶满的测试页", fontsize=18,
                 fontname="china-s", align=pymupdf.TEXT_ALIGN_CENTER)
# 逐行写到页底, 确保最后一行进入页码区(y>796)
y = 140
while y < 830:
    p.insert_text((60, y), "内容顶满页边的极端情况, 最后一行会撞上盖章区。",
                  fontsize=11, fontname="china-s")
    y += 16
p.insert_text((420, 812), "END OF PAGE 顶到右下角", fontsize=12, fontname="china-s")
# 页1: 正常页(底部留白)
p = doc.new_page(width=595, height=842)
p.insert_textbox(pymupdf.Rect(50, 80, 545, 500),
                 "本页底部留白充足, 不应触发缩放。" * 15,
                 fontsize=11, fontname="china-s")
# 页2: 扫描件页(无文字层, 全页图片, 墨迹到右下角)
img = Image.new("RGB", (595, 842), (255, 255, 255))
d = ImageDraw = Image.new  # noqa
from PIL import ImageDraw
dr = ImageDraw.Draw(img)
dr.rectangle([40, 60, 555, 830], outline=(0, 0, 0), width=2)
dr.text((60, 100), "Scanned exhibit - full page", fill=(0, 0, 0))
dr.rectangle([420, 790, 560, 830], fill=(0, 0, 0))  # 右下角墨迹块(页码区)
buf = io.BytesIO()
img.save(buf, format="JPEG", quality=92)
p = doc.new_page(width=595, height=842)
p.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=buf.getvalue())
src_path = os.path.join(BASE, "inkfit_out", "src.pdf")
doc.save(src_path)

doc = pymupdf.open(src_path)
# ---------- ink 检测 ----------
for i in range(doc.page_count):
    bb = ink_bbox(doc[i])
    print(f"页{i} ink bbox:", None if bb is None else [round(v, 1) for v in bb])

# ---------- auto_fit ----------
fitted, report = auto_fit(doc)
print(json.dumps(report, ensure_ascii=False, indent=1))
print("summary:", __import__('inkfit').summary(report))

out_path = os.path.join(BASE, "inkfit_out", "fitted.pdf")
fitted.save(out_path)

# ---------- 前后对比: 盖章区是否有墨迹 ----------
def stamp_ink_ratio(page):
    r = page.rect
    clip = pymupdf.Rect(r.width - 170, r.height - 46, r.width - 24, r.height - 16)
    pm = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=clip, colorspace=pymupdf.csRGB)
    s, n, w, h = pm.samples, pm.n, pm.width, pm.height
    dark = total = 0
    for y in range(h):
        row = s[y * w * n:(y + 1) * w * n]
        for x in range(w):
            total += 1
            if row[x * n] < 240 or row[x * n + 1] < 240 or row[x * n + 2] < 240:
                dark += 1
    return dark / total

for i in range(doc.page_count):
    b = stamp_ink_ratio(doc[i])
    a = stamp_ink_ratio(fitted[i])
    print(f"页{i} 盖章区墨迹占比 before={b:.3f} after={a:.3f} -> "
          + ("缩放后清空" if a < b * 0.5 else ("本就干净" if b < 0.01 else "仍冲突!")))

# ---------- 渲染对比图 ----------
def render(docx, idx, path):
    docx[idx].get_pixmap(matrix=pymupdf.Matrix(1.4, 1.4)).save(path)

render(doc, 0, os.path.join(BASE, "inkfit_out", "before_冲突页.png"))
render(fitted, 0, os.path.join(BASE, "inkfit_out", "after_冲突页.png"))
render(doc, 2, os.path.join(BASE, "inkfit_out", "before_扫描件.png"))
render(fitted, 2, os.path.join(BASE, "inkfit_out", "after_扫描件.png"))
# 拼一张 before/after 对比
b = Image.open(os.path.join(BASE, "inkfit_out", "before_冲突页.png")).resize((417, 590))
a = Image.open(os.path.join(BASE, "inkfit_out", "after_冲突页.png")).resize((417, 590))
comp = Image.new("RGB", (844, 590), (255, 255, 255))
comp.paste(b, (0, 0)); comp.paste(a, (427, 0))
comp.save(os.path.join(BASE, "inkfit_out", "对比_缩放留白.png"))
print("renders saved -> inkfit_out/")
