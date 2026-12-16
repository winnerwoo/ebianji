# -*- coding: utf-8 -*-
"""Court-evidence-booklet (ebianji) GUI — 中文证据册生成器（Windows 图形界面版）

用法:
    ebianji_gui.py            打开图形界面
    ebianji_gui.py --selftest 无界面自检(构建链路验证)
"""
import hashlib
import io
import json
import os
import queue
import sys
import threading
import time
import traceback

import ebianji  # 同目录的 CLI 模块, 复用构建逻辑
import qc  # 同目录质检模块: 生成后自动校验页码/目录/空白页/骑缝章

SELFTEST = "--selftest" in sys.argv


def scan_groups(folder):
    """扫描证据文件夹: 每个子文件夹 = 一组(组名=文件夹名);
    没有子文件夹时, 文件夹里全部 PDF 视为一组。返回 [(组名, [绝对路径...]), ...]"""
    folder = os.path.abspath(folder)
    entries = sorted(os.listdir(folder))
    subdirs = [e for e in entries if os.path.isdir(os.path.join(folder, e)) and not e.startswith((".", "_"))]
    groups = []
    if subdirs:
        for d in subdirs:
            pdfs = [os.path.join(folder, d, f) for f in sorted(os.listdir(os.path.join(folder, d)))
                    if f.lower().endswith(".pdf")]
            if pdfs:
                groups.append((d, pdfs))
    else:
        pdfs = [os.path.join(folder, f) for f in entries if f.lower().endswith(".pdf")]
        if pdfs:
            groups.append((os.path.basename(folder) or "证据", pdfs))
    return groups


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def change_aware(out_dir, groups, title, log):
    """变更感知重编: 对比上次生成快照, 报告增/删/改, 有变更时备份上一版成品。
    返回本次证据记录列表(写入快照供下次比对)。"""
    records = []
    for name, pdfs in groups:
        for p in pdfs:
            records.append({"group": name, "path": p, "sha": _sha256(p)})
    snap_path = os.path.join(out_dir, ".snapshot.json")
    prev = None
    if os.path.exists(snap_path):
        try:
            with open(snap_path, encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:
            prev = None
    if not isinstance(prev, list):
        log("首次生成: 没有历史版本可比对")
        return records
    prev_by = {r["path"]: r for r in prev if isinstance(r, dict) and "path" in r}
    cur_by = {r["path"]: r for r in records}
    added = [r for p, r in cur_by.items() if p not in prev_by]
    removed = [r for p, r in prev_by.items() if p not in cur_by]
    changed = [r for p, r in cur_by.items()
               if p in prev_by and prev_by[p].get("sha") != r["sha"]]
    if added or removed or changed:
        log("检测到变更: 新增 %d 份 / 删除 %d 份 / 内容有变 %d 份 → 页码自动重编"
            % (len(added), len(removed), len(changed)))
        for r in added[:10]:
            log("  + 新增: [%s] %s" % (r["group"], os.path.basename(r["path"])))
        for r in removed[:10]:
            log("  - 删除: [%s] %s" % (r.get("group", "?"), os.path.basename(r["path"])))
        for r in changed[:10]:
            log("  * 内容有变: [%s] %s" % (r["group"], os.path.basename(r["path"])))
        backup_previous(out_dir, title, log)
    else:
        log("与上次生成相比证据无变化(页码不变, 直接重新生成)")
    return records


def backup_previous(out_dir, title, log):
    """把上一版成品(PDF/清单/配置/质检报告)移入 _历史版本_时间戳/ 子目录。"""
    ts = time.strftime("%Y%m%d_%H%M%S")
    bdir = os.path.join(out_dir, "_历史版本_" + ts)
    moved = 0
    for f in os.listdir(out_dir):
        src = os.path.join(out_dir, f)
        if os.path.isdir(src):
            continue
        if f.endswith(".pdf") or f.endswith("_manifest.csv") or f == "config.json" or f == "质检报告.txt":
            try:
                os.makedirs(bdir, exist_ok=True)
                os.replace(src, os.path.join(bdir, f))
                moved += 1
            except Exception:
                pass
    if moved:
        log("上一版证据册已备份到: %s (%d 个文件)" % (bdir, moved))


def build_evidence_book(src_folder, out_dir, title="证据册", seal=True, court="default", log=print):
    """核心构建管线: 扫描分组 -> 写 config -> 调 CLI cmd_build。返回输出 PDF 路径列表。"""
    groups = scan_groups(src_folder)
    if not groups:
        raise ValueError("选中的文件夹里没有找到 PDF(子文件夹里也没有)。")
    total = sum(len(p) for _, p in groups)
    log(f"扫描完成: {len(groups)} 组证据, 共 {total} 个 PDF")

    os.makedirs(out_dir, exist_ok=True)
    try:
        records = change_aware(out_dir, groups, title, log)
    except Exception as e:
        records = None
        log("[变更检测] 跳过(%s)" % e)
    cfg = {
        "title": title,
        "mode": "group",
        "format": "第{page}页/共{total}页",
        "catalog": True,
        "max_volume_pages": 200,
        "disclaimer": "本册页码格式仅供参考，具体页码要求以受理法院为准。",
        "seal": {"enabled": bool(seal), "top_text": "证据骑缝章",
                 "bottom_text": "SHA256可验封", "width_pt": 42},
        "groups": [{"name": name, "source": "当事人提供", "purpose": f"证明{name}相关事实",
                    "files": [{"path": p} for p in pdfs]} for name, pdfs in groups],
    }
    cfg_path = os.path.join(out_dir, "config.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    out_base = os.path.join(out_dir, title or "证据册")
    rc = ebianji.cmd_build(cfg_path, out_base=out_base, no_seal=not seal,
                           no_catalog=False, auto_fit_on=True,
                           court=None if court in ("default", "") else court)
    if rc != 0:
        raise RuntimeError(f"构建返回码 {rc}")
    outs = [out_base + s + ".pdf" for s in [""] ] if os.path.exists(out_base + ".pdf") else []
    if not outs:  # 多册情形
        vi = 1
        while os.path.exists(f"{out_base}_册{vi}.pdf"):
            outs.append(f"{out_base}_册{vi}.pdf")
            vi += 1
    # 写快照供下次变更比对
    if records:
        try:
            with open(os.path.join(out_dir, ".snapshot.json"), "w", encoding="utf-8") as f:
                json.dump(records, f, ensure_ascii=False)
        except Exception:
            pass
    # 生成后自动质检
    try:
        qc.run_qc(out_dir, title or "证据册", log=log)
    except Exception:
        log("[质检] 执行异常: " + traceback.format_exc(limit=2))
    return outs


# ---------------- selftest: 无界面验证构建链路 ----------------

def selftest():
    import tempfile, shutil
    base = tempfile.mkdtemp(prefix="ebianji_gui_test_")
    src = os.path.join(base, "证据")
    os.makedirs(os.path.join(src, "购销合同"), exist_ok=True)
    os.makedirs(os.path.join(src, "送货单"), exist_ok=True)
    # 生成两份最小 PDF
    import pymupdf
    p1 = os.path.join(src, "购销合同", "合同.pdf")
    d = pymupdf.open(); d.new_page(width=595, height=842)
    d[0].insert_textbox(pymupdf.Rect(50, 80, 545, 120), "购销合同", fontsize=16)
    d.save(p1); d.close()
    p2 = os.path.join(src, "送货单", "送货单.pdf")
    d = pymupdf.open(); d.new_page(width=595, height=842)
    d[0].insert_textbox(pymupdf.Rect(50, 80, 545, 120), "送货单", fontsize=16)
    d.save(p2); d.close()
    out = os.path.join(base, "out")
    logs = []
    outs = build_evidence_book(src, out, title="测试证据册", seal=True, court="default",
                               log=logs.append)
    assert outs and os.path.exists(outs[0]), f"输出缺失: {outs}"
    import pymupdf as pm
    doc = pm.open(outs[0])
    t0 = doc[0].get_text()
    assert "目录" in t0, "目录页缺失"
    page2 = doc[1].get_text().replace("\n", "")
    assert "第1页/共1页" in page2, f"页码异常: {page2!r}"
    mf = os.path.join(out, "测试证据册_manifest.csv")
    assert os.path.exists(mf), "防伪码清单缺失"
    # 生成后质检报告
    rpt_path = os.path.join(out, "质检报告.txt")
    assert os.path.exists(rpt_path), "质检报告缺失"
    rpt = open(rpt_path, encoding="utf-8").read()
    assert "质检通过" in rpt, f"首轮质检未通过:\n{rpt}"
    n_pages_1st = doc.page_count
    doc.close()  # Windows 下必须先释放文件句柄, 否则第二轮覆盖保存会被锁

    # --- 第二轮: 增加一份证据 -> 验证变更感知重编 + 备份 + 重质检 ---
    p3 = os.path.join(src, "购销合同", "补充协议.pdf")
    d = pymupdf.open(); d.new_page(width=595, height=842)
    d[0].insert_textbox(pymupdf.Rect(50, 80, 545, 120), "补充协议", fontsize=16)
    d.save(p3); d.close()
    logs2 = []
    outs2 = build_evidence_book(src, out, title="测试证据册", seal=True, court="default",
                                log=logs2.append)
    joined = "\n".join(str(x) for x in logs2)
    assert "新增 1 份" in joined, f"变更检测未生效:\n{joined[:800]}"
    assert "_历史版本_" in joined, "未备份上一版成品"
    assert outs2 and os.path.exists(outs2[0]), "第二轮构建输出缺失"
    doc2 = pm.open(outs2[0])
    assert doc2.page_count == 4, f"重编后页数异常: {doc2.page_count}"  # 目录1 + 购销合同2 + 送货单1 = 4
    rpt2 = open(rpt_path, encoding="utf-8").read()
    assert "质检通过" in rpt2, f"第二轮质检未通过:\n{rpt2}"
    print(f"[SELFTEST] 构建链路通过: {n_pages_1st} 页, 分组2组, 输出 {outs[0]}")
    print(f"[SELFTEST] 变更感知重编+自动备份+生成后质检: 通过")
    doc2.close()
    shutil.rmtree(base, ignore_errors=True)
    return 0


# ---------------- GUI ----------------

def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    root = tk.Tk()
    root.title("证据册生成器 — Court-evidence-booklet")
    root.geometry("640x560")
    root.minsize(560, 480)

    log_q = queue.Queue()

    class TkLog(io.StringIO):
        def write(self, s):
            if s.strip():
                log_q.put(s.rstrip("\n"))
        def flush(self):
            pass

    log_box = None
    gen_btn = None
    open_btn = None

    def flush_log():
        try:
            while True:
                line = log_q.get_nowait()
                log_box.insert("end", line + "\n")
                log_box.see("end")
        except queue.Empty:
            pass
        root.after(120, flush_log)

    def pick_folder():
        d = filedialog.askdirectory(title="选择证据文件夹(子文件夹 = 分组)")
        if d:
            var_folder.set(d)
            groups = scan_groups(d)
            lst.delete(0, "end")
            if not groups:
                lst.insert("end", "(未找到 PDF — 请检查文件夹)")
            for name, pdfs in groups:
                lst.insert("end", f"组[{name}] {len(pdfs)} 个文件")

    def on_generate():
        src = var_folder.get().strip()
        if not src:
            messagebox.showwarning("提示", "请先选择证据文件夹。"); return
        try:
            groups = scan_groups(src)
            if not groups:
                messagebox.showwarning("提示", "文件夹里没有找到 PDF。"); return
        except Exception as e:
            messagebox.showerror("错误", str(e)); return
        gen_btn.config(state="disabled")
        open_btn.config(state="disabled")
        out_dir = os.path.join(src, "_证据册输出")
        court = court_map.get(combo_court.get(), "default")

        def worker():
            old_stdout = sys.stdout
            tlog = TkLog()
            sys.stdout = tlog  # cmd_build 的 print 也进日志窗口
            try:
                outs = build_evidence_book(src, out_dir, title=var_title.get().strip() or "证据册",
                                           seal=var_seal.get(), court=court, log=tlog)
                log_q.put("DONE:" + outs[0])
            except Exception:
                log_q.put("ERROR:" + traceback.format_exc(limit=3))
            finally:
                sys.stdout = old_stdout

        threading.Thread(target=worker, daemon=True).start()

    def poll_worker():
        try:
            while True:
                line = log_q.get_nowait()
                if line.startswith("DONE:"):
                    log_box.insert("end", "✅ 生成完成!\n")
                    log_box.see("end")
                    gen_btn.config(state="normal")
                    open_btn.config(state="normal")
                    global last_out
                    last_out = os.path.dirname(line[5:])
                    messagebox.showinfo("完成", "证据册已生成!\n输出文件夹:\n" + last_out)
                elif line.startswith("ERROR:"):
                    log_box.insert("end", line + "\n")
                    log_box.see("end")
                    gen_btn.config(state="normal")
                    messagebox.showerror("出错了", "详见下方日志。请把日志截图反馈给作者。")
                else:
                    log_box.insert("end", line + "\n")
                    log_box.see("end")
        except queue.Empty:
            pass
        root.after(120, poll_worker)

    def open_output():
        try:
            os.startfile(last_out)  # noqa
        except Exception:
            messagebox.showinfo("提示", "请手动打开证据文件夹。")

    # ---- 布局 ----
    var_folder = tk.StringVar(value="")
    top = ttk.Frame(root, padding=10); top.pack(fill="x")
    ttk.Label(top, text="证据文件夹:").grid(row=0, column=0, sticky="w")
    ttk.Entry(top, textvariable=var_folder, state="readonly").grid(row=0, column=1, sticky="ew", padx=6)
    ttk.Button(top, text="选择文件夹…", command=pick_folder).grid(row=0, column=2)
    top.columnconfigure(1, weight=1)

    hint = ttk.Label(root, text="分组规则: 文件夹下的每个子文件夹算一组(子文件夹名=组名);\n"
                               "没有子文件夹时, 里面的全部 PDF 算一组。顺序按名称排序。",
                     foreground="#666", padding=(12, 0))
    hint.pack(fill="x")

    mid = ttk.Frame(root, padding=(12, 6)); mid.pack(fill="both", expand=True)
    ttk.Label(mid, text="识别到的分组:").pack(anchor="w")
    lst = tk.Listbox(mid, height=7)
    lst.pack(fill="both", expand=True)

    opt = ttk.Frame(root, padding=(12, 6)); opt.pack(fill="x")
    var_title = tk.StringVar(value="证据册")
    ttk.Label(opt, text="册名:").grid(row=0, column=0, sticky="w")
    ttk.Entry(opt, textvariable=var_title, width=18).grid(row=0, column=1, sticky="w", padx=4)
    var_seal = tk.BooleanVar(value=True)
    ttk.Checkbutton(opt, text="自动骑缝章", variable=var_seal).grid(row=0, column=2, sticky="w", padx=12)
    ttk.Label(opt, text="法院模板:").grid(row=0, column=3, sticky="e", padx=(12, 4))
    # 读取 court_rules/*.json: 显示中文院名, 内部映射回模板 id
    court_map = {"通用基线": "default"}          # 中文显示名 -> 模板 id(兜底)
    try:
        cr_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "court_rules")
        if hasattr(sys, "_MEIPASS"):
            cr_dir = os.path.join(sys._MEIPASS, "court_rules")  # noqa
        if os.path.isdir(cr_dir):
            for f in sorted(os.listdir(cr_dir)):
                if not f.endswith(".json"):
                    continue
                tid = os.path.splitext(f)[0]
                try:
                    with open(os.path.join(cr_dir, f), encoding="utf-8") as jf:
                        cname = json.load(jf).get("court") or tid
                except Exception:
                    cname = tid
                court_map[cname] = tid
    except Exception:
        pass
    court_names = sorted(court_map.keys())
    combo_court = ttk.Combobox(opt, values=court_names, width=16, state="readonly")
    combo_court.current(court_names.index("通用基线") if "通用基线" in court_names else 0)
    combo_court.grid(row=0, column=4, sticky="w")

    btns = ttk.Frame(root, padding=12); btns.pack(fill="x")
    gen_btn = ttk.Button(btns, text="生成证据册", command=on_generate)
    gen_btn.pack(side="left")
    open_btn = ttk.Button(btns, text="打开输出文件夹", command=open_output, state="disabled")
    open_btn.pack(side="left", padx=8)

    ttk.Label(root, text="运行日志:", padding=(12, 4)).pack(anchor="w")
    log_box = tk.Text(root, height=10, state="normal")
    log_box.pack(fill="both", expand=True, padx=12, pady=(0, 10))
    log_box.insert("end", "1. 选择证据文件夹\n2. 点\"生成证据册\"\n3. 完成后点\"打开输出文件夹\"取成品\n")

    global last_out
    last_out = ""

    flush_log()
    poll_worker()
    root.mainloop()
    return 0


if __name__ == "__main__":
    if SELFTEST:
        sys.exit(selftest())
    sys.exit(run_gui())
