# -*- coding: utf-8 -*-
"""inkfit —— ink 边界检测 + 等比缩放留白 + 固定盖章的核心模块

解决 Bates/证据册盖章的普适痛点: 内容顶到页边时, 章会压在原文上。
传统方案要么换角落(违背 Bates 同位置规范), 要么白底遮挡(遮住原文=污染证据)。
本模块路径: 检测 ink 边界 -> 冲突页等比缩放整页留出底部空白带 -> 章固定坐标。

检测策略:
  - 有文字层: 文本块 + 图像 bbox + 矢量绘图 bbox 取并集
  - 扫描件(无文字层/纯大图): 渲染后像素级分析找真实 ink bbox
"""
import pymupdf

WHITE_TH = 240  # 像素灰度阈值


def _raster_ink_bbox(page, dpi=72):
    pm = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72),
                         colorspace=pymupdf.csRGB)
    w, h, s = pm.width, pm.height, pm.samples
    n = pm.n
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        row = s[y * w * n:(y + 1) * w * n]
        for x in range(w):
            if row[x * n] < WHITE_TH or row[x * n + 1] < WHITE_TH or row[x * n + 2] < WHITE_TH:
                if x < minx: minx = x
                if x > maxx: maxx = x
                if y < miny: miny = y
                if y > maxy: maxy = y
    if maxx < 0:
        return None
    k = 72 / dpi
    return pymupdf.Rect(minx * k, miny * k, (maxx + 1) * k, (maxy + 1) * k)


def ink_bbox(page):
    """页面真实墨迹 bbox(可见坐标系)。无墨迹返回 None。"""
    boxes = []
    blocks = page.get_text("blocks")
    if sum(len(b[4]) for b in blocks) > 10:  # 有真实文字层
        boxes = [pymupdf.Rect(b[:4]) for b in blocks if b[6] == 0]
    for img in page.get_images(full=True):
        boxes.extend(page.get_image_rects(img[0]))
    for d in page.get_drawings():
        boxes.append(pymupdf.Rect(d["rect"]))
    if boxes:
        r = boxes[0]
        for b in boxes[1:]:
            r |= b
        return r
    # 扫描件: 像素级分析
    return _raster_ink_bbox(page)


def auto_fit(doc, band_h=40.0, pad=6.0, stamp_rect_fn=None):
    """对整册做 ink 冲突检测与缩放留白。

    stamp_rect_fn(page)->Rect: 盖章目标区域(可见坐标); 默认右下角页码区。
    返回 (new_doc, report)。冲突页内容等比缩放进 (0,0,W,H-band_h),
    底部留出 band_h 空白带; 无冲突页原样保留。
    """
    if stamp_rect_fn is None:
        stamp_rect_fn = lambda p: pymupdf.Rect(
            p.rect.width - 170, p.rect.height - 46, p.rect.width - 24, p.rect.height - 16)
    out = pymupdf.open()
    report = []
    for pno in range(doc.page_count):
        page = doc[pno]
        W, H = page.rect.width, page.rect.height
        stamp = stamp_rect_fn(page)
        ink = ink_bbox(page)
        conflict = bool(ink and ink.intersects(pymupdf.Rect(
            stamp.x0 - pad, stamp.y0 - pad, stamp.x1 + pad, stamp.y1 + pad)))
        if not conflict:
            out.insert_pdf(doc, from_page=pno, to_page=pno)
            report.append({"page": pno, "rotation": page.rotation,
                           "ink": None if ink is None else list(ink),
                           "conflict": False, "action": "keep", "scale": 1.0})
            continue
        s = min(W / W, (H - band_h) / H)  # = (H-band_h)/H
        tw, th = W * s, H * s
        x0 = (W - tw) / 2
        np = out.new_page(width=W, height=H)
        np.show_pdf_page(pymupdf.Rect(x0, 0, x0 + tw, th), doc, pno)
        report.append({"page": pno, "rotation": page.rotation,
                       "ink": list(ink), "conflict": True,
                       "action": "scaled", "scale": round(s, 4)})
    return out, report


def summary(report):
    n_scaled = sum(1 for r in report if r["action"] == "scaled")
    return f"{len(report)} 页, {n_scaled} 页冲突已缩放留白, 其余原样保留"
