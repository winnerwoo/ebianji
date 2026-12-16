#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Court-evidence-booklet (ebianji) —— 中文证据册页码与骑缝章命令行工具

基于 2026-12 国内法院证据编号规则核实与原型技术验证:
  - 双模式页码: group(每组证据内重编, 页面下方右侧, 泾阳法院规则) / continuous(整册连续, 右上角, 法〔2013〕283号立卷风格)
  - 文本式证据目录(法院要求不得表格)
  - "页码-1" 插入补号(政法机关电子卷宗技术规范)
  - 程序化骑缝章: 印章 N 等分切片, 每页右缘贴条, 拼合复原
  - SHA-256 保管链清单
  - 200 页自动分册, 每册从 1 重编
  - 旋转页(/Rotate)坐标修复内置
  - 免责声明默认开启: 页码格式以受理法院要求为准
依赖: pymupdf, pillow
"""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import sys

import pymupdf
from PIL import Image, ImageDraw, ImageFont

VERSION = "0.1.2"
DEFAULT_SEAL_W = 42.0  # 条宽 pt, 约 15mm

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]


def find_font():
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    return None


def vis_to_unrot(page, rect):
    """pymupdf 在 /Rotate 旋转页上不自动补偿坐标(2026-12 实测:
    章条按 page.rect 画会落到可见页底部), 用 derotation_matrix 转回。"""
    if page.rotation:
        return rect * page.derotation_matrix
    return rect


def make_seal(top_text, bottom_text):
    """程序生成红章: 圆环 + 五角星 + 上下文字。无字体时仅图形。"""
    S = 420
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    red = (200, 30, 30, 235)
    d.ellipse([8, 8, S - 8, S - 8], outline=red, width=14)
    fpath = find_font()
    if fpath:
        f1 = ImageFont.truetype(fpath, 64)
        f2 = ImageFont.truetype(fpath, 34)
        tw = d.textlength(top_text, font=f1)
        d.text(((S - tw) / 2, S * 0.18), top_text, font=f1, fill=red)
        tw2 = d.textlength(bottom_text, font=f2)
        d.text(((S - tw2) / 2, S * 0.62), bottom_text, font=f2, fill=red)
    cx, cy, R, r = S / 2, S * 0.44, 52, 20
    pts = []
    for k in range(10):
        ang = -math.pi / 2 + k * math.pi / 5
        rad = R if k % 2 == 0 else r
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    d.polygon(pts, fill=red)
    return img


def stamp_page_no(page, text, position):
    r = page.rect
    if position == "top-right":
        target = pymupdf.Rect(r.width - 160, 24, r.width - 30, 50)
    else:
        target = pymupdf.Rect(r.width - 160, r.height - 42, r.width - 30, r.height - 20)
    page.insert_textbox(vis_to_unrot(page, target), text, fontsize=10,
                        fontname="china-s", align=pymupdf.TEXT_ALIGN_RIGHT)


def apply_seal(doc, seal_img, width_pt):
    n = doc.page_count
    img_w, img_h = seal_img.size
    strip_src_w = img_w / n
    for k in range(n):
        page = doc[k]
        r = page.rect
        strip = seal_img.crop((int(k * strip_src_w), 0,
                               int((k + 1) * strip_src_w), img_h))
        strip_h = width_pt * img_h / strip_src_w
        if strip_h > r.height * 0.5:
            scale = r.height * 0.5 / strip_h
            width_pt *= scale
            strip_h *= scale
        buf = io.BytesIO()
        strip.save(buf, format="PNG")
        y0 = (r.height - strip_h) / 2
        rot = page.rotation if page.rotation in (0, 90, 180, 270) else 0
        page.insert_image(
            vis_to_unrot(page, pymupdf.Rect(r.width - width_pt, y0, r.width, y0 + strip_h)),
            stream=buf.getvalue(), keep_proportion=False, rotate=rot)


def write_catalog(doc, cfg, rows):
    page = doc.new_page(width=595, height=842)
    page.insert_textbox(pymupdf.Rect(60, 60, 535, 100), cfg.get("title", "证据目录") + "目录",
                        fontsize=20, fontname="china-s", align=pymupdf.TEXT_ALIGN_CENTER)
    page.insert_text((60, 120), "序号    证据名称          来源        证明对象          页码",
                     fontname="china-s", fontsize=11)
    y = 142
    for row in rows:
        page.insert_text((60, y), row, fontname="china-s", fontsize=10)
        y += 20
    disc = cfg.get("disclaimer")
    if disc:
        page.insert_textbox(pymupdf.Rect(60, 780, 535, 810), disc,
                            fontsize=8, fontname="china-s", color=(0.45, 0.45, 0.45))
    return page


def split_volumes(groups, max_pages):
    """按组边界分册; 单组超限不拆(组内页码连续性优先), 仅告警。"""
    volumes, cur, cur_n = [], [], 0
    for g in groups:
        gn = sum(f["pages"] for f in g["files"])
        if cur and cur_n + gn > max_pages:
            volumes.append(cur)
            cur, cur_n = [], 0
        cur.append(g)
        cur_n += gn
    if cur:
        volumes.append(cur)
    return volumes


def cmd_check(cfg_path):
    cfg = json.load(open(cfg_path, encoding="utf-8"))
    base = os.path.dirname(os.path.abspath(cfg_path))
    ok = True
    total = 0
    for gi, g in enumerate(cfg.get("groups", []), 1):
        for f in g.get("files", []):
            p = os.path.join(base, f["path"])
            if not os.path.exists(p):
                print(f"[缺失] {p}")
                ok = False
                continue
            doc = pymupdf.open(p)
            f["pages"] = doc.page_count
            total += doc.page_count
            note = f" ({doc[0].rotation}° 旋转)" if doc[0].rotation else ""
            print(f"[OK] 第{gi}组 {g['name']} / {os.path.basename(p)}: {doc.page_count}页{note}")
            doc.close()
    maxp = cfg.get("max_volume_pages", 200)
    print(f"合计 {total} 页; 上限 {maxp} 页/册 -> {'1 册' if total <= maxp else str((total + maxp - 1)//maxp) + '+ 册(按组边界分)'}")
    if total > maxp:
        print("[提示] 存在单组超限或分组跨界, 分册以组为单位")
    print("check:", "通过" if ok else "存在缺失文件")
    return 0 if ok else 1


def court_rules_dir():
    """court_rules 模板目录: PyInstaller 打包时在 _MEIPASS, 运行时在脚本/exe 同级。"""
    for base in (getattr(sys, "_MEIPASS", None),
                 os.path.dirname(os.path.abspath(__file__)),
                 os.path.dirname(os.path.abspath(sys.executable))):
        if base:
            d = os.path.join(base, "court_rules")
            if os.path.isdir(d):
                return d
    return None


def load_court_template(name):
    """按名称/别名加载法院模板, 返回 (模板dict 或 None)。"""
    if not name:
        return None
    d = court_rules_dir()
    if not d:
        return None
    name_l = name.strip().lower()
    for fn in os.listdir(d):
        if not fn.endswith(".json"):
            continue
        try:
            t = json.load(open(os.path.join(d, fn), encoding="utf-8"))
        except Exception:
            continue
        aliases = [a.lower() for a in t.get("aliases", [])] + [fn[:-5].lower()]
        if name_l in aliases or name in t.get("court", ""):
            return t
    return None


def apply_court_template(cfg, court_name):
    """把法院模板值作为 cfg 未指定字段的默认值。返回 (生效模板 或 None, 生效说明列表)。"""
    t = load_court_template(court_name)
    if t is None:
        return None, []
    num = t.get("numbering", {})
    notes = []
    if "mode" not in cfg and num.get("mode"):
        cfg["mode"] = num["mode"]
        notes.append(f"页码模式={num['mode']}")
    if "position" not in cfg and num.get("position"):
        cfg["position"] = num["position"]
        notes.append(f"页码位置={num['position']}")
    if "format" not in cfg and num.get("format"):
        cfg["format"] = num["format"]
        notes.append(f"页码格式={num['format']}")
    if "max_volume_pages" not in cfg and t.get("volume", {}).get("max_pages"):
        cfg["max_volume_pages"] = t["volume"]["max_pages"]
    cat = t.get("catalog", {})
    if "catalog" not in cfg and cat.get("required") is False:
        cfg["catalog"] = False
    seal_t = t.get("seal", {})
    if seal_t.get("required") is False and "seal" not in cfg and not seal_t.get("default_on"):
        cfg["seal"] = {"enabled": False}
        notes.append("该法院未强制骑缝章, 已默认关闭(--seal 可强制开启见README)")
    if "disclaimer" not in cfg and t.get("disclaimer"):
        cfg["disclaimer"] = t["disclaimer"]
    return t, notes


def cmd_build(cfg_path, out_base=None, no_seal=False, no_catalog=False, auto_fit_on=False,
              court=None, seal_force=False):
    import inkfit
    cfg = json.load(open(cfg_path, encoding="utf-8"))
    base = os.path.dirname(os.path.abspath(cfg_path))
    out_base = out_base or os.path.join(base, "证据册")

    # 法院模板: --court 参数优先, 其次 config 里的 "court" 字段
    court_name = court or cfg.get("court")
    tmpl, tmpl_notes = (None, [])
    if court_name:
        tmpl, tmpl_notes = apply_court_template(cfg, court_name)
        if tmpl is None:
            print(f"[警告] 未找到法院模板 '{court_name}', 按配置原样构建")
        else:
            conf = tmpl.get("confidence", "?")
            print(f"[法院模板] {tmpl['court']} (置信={conf}, 核实={tmpl.get('verified_at','?')})")
            for n in tmpl_notes:
                print(f"  - {n}")
            for extra in tmpl.get("extra_requirements", []):
                print(f"  [补充要求] {extra}")

    mode = cfg.get("mode", "group")
    position = cfg.get("position", "bottom-right" if mode == "group" else "top-right")
    fmt = cfg.get("format", "第{page}页/共{total}页")
    seal_cfg = cfg.get("seal", {})
    if seal_force:
        seal_cfg = dict(seal_cfg)
        seal_cfg["enabled"] = True
    use_seal = (not no_seal) and seal_cfg.get("enabled", True)

    # 预读页数
    for g in cfg.get("groups", []):
        for f in g.get("files", []):
            doc = pymupdf.open(os.path.join(base, f["path"]))
            f["pages"] = doc.page_count
            doc.close()

    volumes = split_volumes(cfg.get("groups", []), cfg.get("max_volume_pages", 200))
    manifest = []
    outputs = []
    for vi, vol in enumerate(volumes, 1):
        # 1) 证据页先汇入独立文档, 便于 auto_fit 整册处理
        evd = pymupdf.open()
        group_sizes = []  # 每组页数
        for g in vol:
            gn = sum(f["pages"] for f in g["files"])
            group_sizes.append(gn)
            for f in g["files"]:
                src = pymupdf.open(os.path.join(base, f["path"]))
                evd.insert_pdf(src)
                src.close()
        if auto_fit_on:
            evd, report = inkfit.auto_fit(evd)
            print(f"[册{vi}] auto-fit:", inkfit.summary(report))
        # 2) 组装: 目录页占位 + 证据页
        doc = pymupdf.open()
        use_cat = (not no_catalog) and cfg.get("catalog", True)
        if use_cat:
            write_catalog(doc, cfg, [])
        doc.insert_pdf(evd)
        evd.close()
        # 3) 页码: 组内重编/连续, 遍历证据页
        offset = doc.page_count - sum(group_sizes)
        rows = []
        natural = 0
        gi = 0
        for g in vol:
            gn = group_sizes[gi]
            start_label = end_label = None
            for fi, f in enumerate(g["files"]):
                for _ in range(f["pages"]):
                    natural += 1
                    label = f.get("label") or str(fi - 0)
                    # 组内页号 = 该组内第几页(自然序), label 覆盖
                    within = natural - (sum(group_sizes[:gi]))
                    label = f.get("label") or str(within)
                    stamp_page_no(doc[offset + natural - 1],
                                  fmt.format(page=label, total=gn), position)
                    if start_label is None:
                        start_label = label
                    end_label = label
            rows.append(f"{gi+1}      {g['name']}          {g.get('source','当事人提供')}    "
                        f"{g.get('purpose','')}   第{start_label}-{end_label}页")
            gi += 1
        if use_cat:
            cat = doc[0]
            y = 142
            for row in rows:
                cat.insert_text((60, y), row, fontname="china-s", fontsize=10)
                y += 20
        # 4) 骑缝章
        if use_seal:
            seal = make_seal(seal_cfg.get("top_text", "证据骑缝章"),
                             seal_cfg.get("bottom_text", "SHA256可验封"))
            apply_seal(doc, seal, seal_cfg.get("width_pt", DEFAULT_SEAL_W))
        # 5) 输出
        suffix = "" if len(volumes) == 1 else f"_册{vi}"
        out_path = out_base + suffix + ".pdf"
        doc.save(out_path)
        outputs.append(out_path)
        # 6) 保管链
        natural = 0
        gi = 0
        for g in vol:
            for f in g["files"]:
                p = os.path.join(base, f["path"])
                sha = hashlib.sha256(open(p, "rb").read()).hexdigest()
                for _ in range(f["pages"]):
                    natural += 1
                    within = natural - sum(group_sizes[:gi])
                    manifest.append({
                        "volume": vi, "group": g["name"], "file": f["path"],
                        "page": f.get("label") or str(within), "sha256": sha})
            gi += 1
        print(f"[册{vi}] {doc.page_count}页 -> {out_path}")
        doc.close()
    # manifest
    mf = out_base + "_manifest.csv"
    with open(mf, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["册", "所属组", "源文件", "页码标签", "SHA-256"])
        for m in manifest:
            w.writerow([m["volume"], m["group"], m["file"], m["page"], m["sha256"]])
    print(f"保管链清单: {mf} ({len(manifest)} 条)")
    print("免责提示:", cfg.get("disclaimer", "(未配置)"))
    return 0


def cmd_demo(dirpath):
    os.makedirs(dirpath, exist_ok=True)
    ev = os.path.join(dirpath, "evidence")
    os.makedirs(ev, exist_ok=True)
    fill = ("本页为模拟证据内容, 用于演示。" * 10 + "\n\n") * 4
    samples = [
        ("购销合同.pdf", False, "甲方与乙方约定……" + fill),
        ("补充协议.pdf", False, "补充条款……" + fill),
        ("聊天记录-11月.pdf", False, "对话记录……" + fill),
        ("聊天记录-12月.pdf", True, "横版截图……" + fill),
        ("送货单.pdf", False, "货品明细……" + fill),
    ]
    for name, land, text in samples:
        doc = pymupdf.open()
        if land:
            page = doc.new_page(width=842, height=595)
            page.set_rotation(90)
        else:
            page = doc.new_page(width=595, height=842)
        r = page.rect
        page.insert_textbox(pymupdf.Rect(50, 80, r.width - 50, 140), name.replace(".pdf", ""),
                            fontsize=18, fontname="china-s", align=pymupdf.TEXT_ALIGN_CENTER)
        page.insert_textbox(pymupdf.Rect(50, 160, r.width - 50, r.height - 60), text,
                            fontsize=11, fontname="china-s")
        doc.save(os.path.join(ev, name))
        doc.close()
    cfg = {
        "title": "原告证据册",
        "mode": "group",
        "format": "第{page}页/共{total}页",
        "catalog": True,
        "max_volume_pages": 200,
        "disclaimer": "本册页码格式仅供参考，具体页码要求以受理法院为准。",
        "seal": {"enabled": True, "top_text": "证据骑缝章", "bottom_text": "SHA256可验封", "width_pt": 42},
        "groups": [
            {"name": "购销合同", "source": "当事人提供", "purpose": "证明合同关系",
             "files": [{"path": "evidence/购销合同.pdf"}, {"path": "evidence/补充协议.pdf"}]},
            {"name": "微信聊天记录", "source": "当事人提供", "purpose": "证明履行过程",
             "files": [{"path": "evidence/聊天记录-11月.pdf"}, {"path": "evidence/聊天记录-12月.pdf"}]},
            {"name": "送货单", "source": "当事人提供", "purpose": "证明交货事实",
             "files": [{"path": "evidence/送货单.pdf", "label": "1"}]},
        ],
    }
    with open(os.path.join(dirpath, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"demo 项目已生成: {dirpath}")
    print("下一步: ebianji check / build")
    return 0


def cmd_init(dirpath):
    os.makedirs(dirpath, exist_ok=True)
    cfg = {
        "title": "证据册",
        "mode": "group",
        "format": "第{page}页/共{total}页",
        "catalog": True,
        "max_volume_pages": 200,
        "disclaimer": "本册页码格式仅供参考，具体页码要求以受理法院为准。",
        "seal": {"enabled": True, "top_text": "证据骑缝章", "bottom_text": "SHA256可验封", "width_pt": 42},
        "groups": [
            {"name": "第一组", "source": "当事人提供", "purpose": "证明……",
             "files": [{"path": "evidence/文件1.pdf"}]},
        ],
    }
    with open(os.path.join(dirpath, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.makedirs(os.path.join(dirpath, "evidence"), exist_ok=True)
    print(f"项目已初始化: {dirpath}")
    print("把证据 PDF 放入 evidence/, 编辑 config.json 的 groups, 然后 check -> build")
    return 0


def _pause_if_double_click():
    """双击 exe 运行时 CMD 窗口会立即关闭, 打印提示并等待回车。"""
    if sys.stdin is None or not sys.stdin.isatty():
        pass
    try:
        input("\n[提示] 这是命令行工具。在 CMD/PowerShell 中运行可以完整使用。\n按 Enter 键退出...")
    except (EOFError, KeyboardInterrupt):
        pass


def main():
    # 无参数运行(典型场景: 双击 exe) -> 显示引导并暂停, 避免窗口闪退
    if len(sys.argv) == 1:
        print(f"Court-evidence-booklet (ebianji) {VERSION} — 中文证据册页码与骑缝章工具")
        print()
        print("快速上手:")
        print("  1. 生成演示项目:      ebianji demo demo_project")
        print("  2. 校验配置:          ebianji check demo_project/config.json")
        print("  3. 构建证据册:        ebianji build demo_project/config.json --auto-fit")
        print("  4. 初始化自己的项目:  ebianji init my_case")
        print()
        print("详细说明见 README.md 或 GitHub 仓库 winnerwoo/Court-evidence-booklet")
        _pause_if_double_click()
        sys.exit(0)
    ap = argparse.ArgumentParser(prog="ebianji", description="中文证据册页码与骑缝章工具")
    ap.add_argument("--version", action="version", version=f"Court-evidence-booklet (ebianji) {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="初始化项目目录")
    p.add_argument("dir")
    p = sub.add_parser("demo", help="生成演示项目(含样例证据)")
    p.add_argument("dir")
    p = sub.add_parser("check", help="校验配置与证据文件")
    p.add_argument("config", help="config.json 路径")
    p = sub.add_parser("build", help="构建证据册")
    p.add_argument("config", help="config.json 路径")
    p.add_argument("-o", "--out", help="输出基础路径(不含扩展名)")
    p.add_argument("--no-seal", action="store_true", help="不盖骑缝章")
    p.add_argument("--seal", action="store_true",
                   help="强制盖骑缝章(法院模板默认关闭时用)")
    p.add_argument("--no-catalog", action="store_true", help="不生成目录页")
    p.add_argument("--auto-fit", action="store_true",
                   help="ink 冲突检测: 内容顶到页边的页自动缩放留白, 避免盖章压字")
    p.add_argument("--court", help="法院规则模板名, 如 --court jingyang; courts 列出全部")
    p = sub.add_parser("courts", help="列出可用的法院规则模板")
    args = ap.parse_args()
    if args.cmd == "init":
        sys.exit(cmd_init(args.dir))
    if args.cmd == "demo":
        sys.exit(cmd_demo(args.dir))
    if args.cmd == "check":
        sys.exit(cmd_check(args.config))
    if args.cmd == "courts":
        d = court_rules_dir()
        if not d:
            print("未找到 court_rules 目录")
            sys.exit(1)
        print(f"模板目录: {d}")
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".json"):
                t = json.load(open(os.path.join(d, fn), encoding="utf-8"))
                print(f"  {fn[:-5]:<12} {t.get('court','')}  [置信={t.get('confidence','?')}]")
        sys.exit(0)
    if args.cmd == "build":
        sys.exit(cmd_build(args.config, args.out, args.no_seal, args.no_catalog,
                           getattr(args, "auto_fit", False),
                           court=getattr(args, "court", None),
                           seal_force=getattr(args, "seal", False)))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("\n已取消")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n[错误] {e}")
        _pause_if_double_click()
