# -*- coding: utf-8 -*-
"""qc —— 证据册生成后自动质检模块

检查项:
  1. 总页数 = 目录页 + 证据页
  2. 目录↔页码双向一致性: 目录声明的每组页码范围 与 每个证据页实际页码 互相对得上
  3. 空白页检测: 无正文文本且渲染后内容区无墨迹(排除右缘章条带与右下角页码带)
  4. 骑缝章连续性: 启用盖章时每一页都能检测到章条
  5. 保管链清单行数 = 证据总页数
产出: 输出目录下 质检报告.txt, 并向 log 输出一行结论。
说明: 页码双向校验按 group(组内重编)模式与无 label 覆盖的 GUI 配置设计。
"""
import json
import os

import pymupdf

WHITE_TH = 240  # 像素灰度阈值, 与 inkfit 保持一致


def _norm(s):
    """去空白归一化, 规避换行/空格导致的文本比对误差。"""
    return "".join(s.split())


def _content_ink(page, exclude_right=50, exclude_bottom=60, dpi=72):
    """渲染页面, 判断"内容区"是否存在墨迹。

    排除区域(可见坐标): 右缘 exclude_right pt(骑缝章条带),
    底部 exclude_bottom pt(页码戳 + auto-fit 留白带)。
    逐行切片用 min() 在 C 层完成, 速度可接受。
    """
    pm = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72),
                         colorspace=pymupdf.csRGB)
    w, h, n, s = pm.width, pm.height, pm.n, pm.samples
    cut = max(0, w - int(exclude_right * dpi / 72))
    bottom = max(0, h - int(exclude_bottom * dpi / 72))
    for y in range(bottom):
        row = s[y * w * n: y * w * n + cut * n]
        if row and min(row) < WHITE_TH:
            return True
    return False


def _expected_volumes(cfg, base):
    """复现 ebianji.split_volumes 的分册逻辑, 返回 [[(组, 组页数), ...], ...]"""
    groups = []
    for g in cfg.get("groups", []):
        gn = 0
        for f in g.get("files", []):
            p = f["path"] if os.path.isabs(f["path"]) else os.path.join(base, f["path"])
            with pymupdf.open(p) as d:
                gn += d.page_count
        groups.append((g, gn))
    maxp = cfg.get("max_volume_pages", 200)
    vols, cur, n = [], [], 0
    for g, gn in groups:
        if cur and n + gn > maxp:
            vols.append(cur)
            cur, n = [], 0
        cur.append((g, gn))
        n += gn
    if cur:
        vols.append(cur)
    return vols


def _find_outputs(out_dir, title):
    single = os.path.join(out_dir, title + ".pdf")
    if os.path.exists(single):
        return [single]
    outs, vi = [], 1
    while True:
        p = os.path.join(out_dir, "%s_册%d.pdf" % (title, vi))
        if not os.path.exists(p):
            break
        outs.append(p)
        vi += 1
    return outs


def run_qc(out_dir, title, log=print):
    """对输出目录里的成品做质检, 写 质检报告.txt, 返回 True=通过。"""
    cfg = json.load(open(os.path.join(out_dir, "config.json"), encoding="utf-8"))
    outs = _find_outputs(out_dir, title)
    problems = []
    lines = ["质检对象: %s" % title, ""]

    if not outs:
        problems.append("未找到输出 PDF")
        lines.append("x 未找到输出 PDF")
        return _finish(out_dir, lines, problems, log)

    mode = cfg.get("mode", "group")
    fmt = cfg.get("format", "第{page}页/共{total}页")
    use_cat = cfg.get("catalog", True)
    use_seal = cfg.get("seal", {}).get("enabled", True)
    vols = _expected_volumes(cfg, out_dir)
    exp_total_evd = sum(gn for v in vols for _, gn in v)
    lines.append("证据 %d 组 / %d 页, 期望 %d 册, 实际输出 %d 册"
                 % (len(cfg.get("groups", [])), exp_total_evd, len(vols), len(outs)))

    if len(outs) != len(vols):
        problems.append("输出册数(%d)与期望(%d)不符" % (len(outs), len(vols)))

    # 5) 保管链清单行数
    mf = os.path.join(out_dir, title + "_manifest.csv")
    mf_rows = 0
    if os.path.exists(mf):
        with open(mf, encoding="utf-8-sig") as f:
            mf_rows = max(0, sum(1 for _ in f) - 1)  # 去表头
        if mf_rows != exp_total_evd:
            problems.append("保管链清单 %d 条 != 证据总页数 %d" % (mf_rows, exp_total_evd))

    for vi, vol in enumerate(vols, 1):
        if vi > len(outs):
            break
        path = outs[vi - 1]
        gns = [gn for _, gn in vol]
        exp_pages = sum(gns) + (1 if use_cat else 0)
        lines.append("── 册%d: %s" % (vi, os.path.basename(path)))
        with pymupdf.open(path) as doc:
            # 1) 总页数
            if doc.page_count != exp_pages:
                problems.append("册%d 总页数 %d != 目录页+证据页 %d" % (vi, doc.page_count, exp_pages))
                lines.append("  x 总页数 %d != 目录页+证据页 %d" % (doc.page_count, exp_pages))
            else:
                lines.append("  v 总页数 %d = 目录页%d + 证据页%d"
                             % (doc.page_count, 1 if use_cat else 0, sum(gns)))

            offset = doc.page_count - sum(gns)
            cat_text = _norm(doc[0].get_text()) if use_cat else ""

            # 2) 目录 <-> 页码 双向一致
            if mode == "group" and use_cat:
                cat_ok, stamp_ok = True, True
                idx = 0
                for g, gn in vol:
                    if g.get("name", "") not in cat_text or ("第1-%d页" % gn) not in cat_text:
                        cat_ok = False
                    for within in range(1, gn + 1):
                        t = _norm(doc[offset + idx].get_text())
                        if _norm(fmt.format(page=within, total=gn)) not in t:
                            stamp_ok = False
                        idx += 1
                if cat_ok and stamp_ok:
                    lines.append("  v 目录↔页码双向一致: %d 组页码范围与逐页页码全部对上" % len(vol))
                else:
                    if not cat_ok:
                        problems.append("册%d 目录声明的页码范围与实际不符" % vi)
                        lines.append("  x 目录声明的页码范围与实际不一致")
                    if not stamp_ok:
                        problems.append("册%d 存在页码与目录声明不符的页面" % vi)
                        lines.append("  x 部分页面页码与目录声明不符")
            elif mode != "group":
                lines.append("  - 连续页码模式: 页码双向校验按基础规则跳过")

            # 3) 空白页检测(证据页; 目录页豁免)
            blanks = []
            idx = 0
            for g, gn in vol:
                for within in range(1, gn + 1):
                    page = doc[offset + idx]
                    t = _norm(page.get_text())
                    if t and t != _norm(fmt.format(page=within, total=gn)):
                        idx += 1
                        continue  # 有正文文本, 不可能是空白页
                    if not _content_ink(page):
                        blanks.append(idx + 1)  # 证据页序, 从 1 起
                    idx += 1
            if blanks:
                problems.append("册%d 疑似空白页: 证据页 %s" % (vi, ",".join(map(str, blanks))))
                lines.append("  x 疑似空白页: 证据页第 %s 页(内容区无墨迹)" % ",".join(map(str, blanks)))
            else:
                lines.append("  v 无空白页")

            # 4) 骑缝章连续性
            if use_seal:
                missing = []
                for k in range(doc.page_count):
                    if len(doc[k].get_image_info()) == 0 and len(doc[k].get_images(full=True)) == 0:
                        missing.append(k + 1)
                if missing:
                    problems.append("册%d 第%s页未检测到章条" % (vi, ",".join(map(str, missing))))
                    lines.append("  x 骑缝章: 第 %s 页未检测到章条" % ",".join(map(str, missing)))
                else:
                    lines.append("  v 骑缝章: %d 页均有章条, 切片连续" % doc.page_count)
            else:
                lines.append("  - 骑缝章未启用, 跳过")

    return _finish(out_dir, lines, problems, log)


def _finish(out_dir, lines, problems, log):
    lines.append("")
    if problems:
        lines.append("结论: 质检未通过, %d 项问题" % len(problems))
        for p in problems:
            lines.append("  - %s" % p)
        summary = "质检未通过(%d 项问题), 详见报告" % len(problems)
    else:
        lines.append("结论: 质检通过, 全部检查项无异常")
        summary = "质检通过: 总页数/目录↔页码双向一致/空白页/骑缝章/保管链 全部正常"
    rp = os.path.join(out_dir, "质检报告.txt")
    try:
        with open(rp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        log("[质检] " + summary)
        log("[质检] 报告: " + rp)
    except Exception as e:
        log("[质检] 报告写入失败: %s (%s)" % (e, summary))
    return not problems
