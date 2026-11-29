# -*- coding: utf-8 -*-
"""窗口选择器：独立进程，用 Tk 画一个列表，选完把 hwnd 写进文件。

单独起进程是为了不把 Tk 塞回 dsh_host —— 之前所有崩溃都出在
「Tk 主循环」和「Win32 消息回调」互相重入。
"""
from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import ttk

import win32 as w

BG = "#17171b"
FG = "#e8e8ee"
DIM = "#8b8b99"
ACCENT = "#5b8cff"


def main() -> int:
    args = sys.argv[1:]
    out = args[args.index("--out") + 1] if "--out" in args else ""
    skip = set()
    if "--exclude" in args:
        for s in args[args.index("--exclude") + 1].split(","):
            try:
                skip.add(int(s, 16))
            except ValueError:
                pass

    rows = []
    for x in w.enumerate_windows():
        if x.hwnd in skip:
            continue
        if w.is_system_window(x.hwnd):
            continue
        if not x.title.strip():
            continue
        rows.append(x)
    rows.sort(key=lambda x: x.proc.lower())

    root = tk.Tk()
    root.title("添加到融合窗口")
    root.configure(bg=BG)
    root.geometry("620x420+320+200")
    root.attributes("-topmost", True)

    head = tk.Label(root, text="选择要收进标签栏的窗口（双击或回车）",
                    bg=BG, fg=DIM, anchor="w")
    head.pack(fill="x", padx=10, pady=(10, 4))

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TListbox", background="#26262f", foreground=FG,
                    selectbackground=ACCENT, borderwidth=0)

    lb = tk.Listbox(root, bg="#26262f", fg=FG, selectbackground=ACCENT,
                    selectforeground="#ffffff", bd=0, highlightthickness=0,
                    font=("Segoe UI", 10), activestyle="none")
    lb.pack(fill="both", expand=True, padx=10, pady=4)
    for r in rows:
        lb.insert("end", f"{r.proc:<26}  {r.title[:52]}")

    def commit(_e=None):
        sel = lb.curselection()
        if not sel:
            return
        if out:
            try:
                with open(out, "w", encoding="utf-8") as f:
                    f.write(hex(rows[sel[0]].hwnd))
            except OSError:
                pass
        root.destroy()

    lb.bind("<Double-Button-1>", commit)
    lb.bind("<Return>", commit)
    root.bind("<Escape>", lambda e: root.destroy())

    foot = tk.Frame(root, bg=BG)
    foot.pack(fill="x", padx=10, pady=(4, 10))
    tk.Button(foot, text="取消", command=root.destroy, bg="#26262f", fg=FG,
              relief="flat", font=("Segoe UI", 9)).pack(side="right")
    tk.Button(foot, text="添加", command=commit, bg=ACCENT, fg="#ffffff",
              relief="flat", font=("Segoe UI", 9), width=10).pack(side="right", padx=6)

    if rows:
        lb.selection_set(0)
    lb.focus_set()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
