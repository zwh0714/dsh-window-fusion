# -*- coding: utf-8 -*-
"""AI 融合窗口 —— 把多个 AI 桌面客户端收进一个窗口，用标签切换。

用法：
    pythonw fusion.py                 直接启动，点 + 添加窗口
    python fusion.py --adopt 豆包,ChatGPT
    python fusion.py --restore        只还原上次异常退出时被接管的窗口
"""
from __future__ import annotations

import ctypes
import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from tkinter import messagebox, ttk
from typing import List, Optional

# 必须先于任何窗口创建：Per-Monitor V2，否则和被接管的 Chromium 窗口 DPI 模式不一致，
# 会出现缩放模糊和尺寸错位。
def _enable_dpi() -> float:
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            pass
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
    try:
        return float(ctypes.windll.user32.GetDpiForSystem()) / 96.0
    except Exception:
        return 1.0


SCALE = _enable_dpi()

import win32 as w  # noqa: E402  （必须在 DPI 设置之后）
import handles as handles_mod  # noqa: E402

# ---------------------------------------------------------------- 外观
TAB_H = int(46 * SCALE)
BG = "#15151a"
STRIP_BG = "#1e1e25"
TAB_BG = "#26262f"
TAB_HOVER = "#2f2f3a"
TAB_ACTIVE = "#35353f"
FG = "#e8e8ee"
FG_DIM = "#8b8b99"
ACCENT = "#5b8cff"
ICON = int(16 * SCALE)
PAD = int(8 * SCALE)

# 名字里带这些的进程，认作 AI 客户端（用于"自动收编"和默认过滤）
AI_HINTS = (
    "chatgpt", "claude", "gemini", "grok", "copilot", "perplexity", "doubao",
    "豆包", "workbuddy", "zcode", "cherry", "chatbox", "chatwise", "lmstudio",
    "cursor", "windsurf", "antigravity", "deepseek", "kimi", "tongyi", "qwen",
    "monica", "sider", "poe", "you.com", "character", "notion", "perplexity",
)


@dataclass
class Member:
    hwnd: int
    title: str
    proc: str
    exe: str = ""
    icon: Optional[tk.PhotoImage] = None
    state: Optional[w.AdoptionState] = None
    alive: bool = True
    crop: int = 0            # 裁掉客户端自己画的标题栏高度
    region_on: bool = False


class FusionApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.members: List[Member] = []
        self.active: int = -1
        self._tab_boxes = []      # (x1, x2, index)
        self._close_boxes = []    # (cx1, cx2, index)
        self._plus_box = None
        self._gear_box = None
        self._closing = False
        self.handles_on = tk.BooleanVar(master=root, value=True)
        self._icon_files = []
        self.crop_prefs = dict(w.load_config().get("crop") or {})

        root.title("AI 融合窗口")
        root.geometry(f"{int(1200*SCALE)}x{int(820*SCALE)}+{int(80*SCALE)}+{int(60*SCALE)}")
        root.minsize(int(640 * SCALE), int(420 * SCALE))
        root.configure(bg=BG)
        self.host_hwnd = int(root.winfo_id())
        self.top_hwnd = w.top_level(self.host_hwnd)
        w.set_dark_titlebar(self.top_hwnd)
        root.protocol("WM_DELETE_WINDOW", self.shutdown)

        self.ui_font = tkfont.Font(family="Segoe UI", size=9)
        self.ui_font_small = tkfont.Font(family="Segoe UI", size=8)
        self.plus_font = tkfont.Font(family="Segoe UI", size=12)

        self.canvas = tk.Canvas(root, height=TAB_H, bg=STRIP_BG,
                                highlightthickness=0, bd=0)
        self.canvas.pack(side="top", fill="x")
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Button-3>", self._on_right_click)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", lambda e: self._set_hover(None))
        self._hover = None

        self.hint = tk.Label(root, text="点 + 添加窗口，或把窗口左上角的方块拖到另一个窗口上",
                             bg=BG, fg=FG_DIM, font=self.ui_font)
        self.hint.pack(side="top", pady=int(40 * SCALE))

        self.handles = handles_mod.HandleManager(self)

        root.bind("<Configure>", lambda e: self._relayout())
        root.bind("<Control-Tab>", lambda e: self._cycle(1))
        root.bind("<Control-Shift-Tab>", lambda e: self._cycle(-1))
        root.bind("<Control-t>", lambda e: self.open_picker())
        root.bind("<Control-w>", lambda e: self.detach(self.active))
        root.bind("<Control-r>", lambda e: self.restore_all(exit_after=False))

        root.after(120, self._after_shown)
        root.after(600, self._tick)

    # ------------------------------------------------------------ 生命周期
    def _after_shown(self):
        # 窗口真正映射之后再调整，避免首次布局拿到错误尺寸
        w.set_dark_titlebar(self.top_hwnd)
        self._relayout()
        self._draw()
        self.handles.start()

    def _tick(self):
        if self._closing:
            return
        changed = False
        for m in list(self.members):
            if not w.user32.IsWindow(m.hwnd):
                m.alive = False
                self.members.remove(m)
                changed = True
                continue
            t = w.get_title(m.hwnd)
            if t and t != m.title:
                m.title = t
                changed = True
        if changed:
            if self.active >= len(self.members):
                self.active = len(self.members) - 1
            self._draw()
            self._relayout()
        elif self.members:
            # 纠偏：有些应用会自己改尺寸，轻推回去
            self._enforce_size()
        self.root.after(700, self._tick)

    # ------------------------------------------------------------ 布局
    def _content_rect(self):
        cw, ch = w.client_size(self.host_hwnd)
        return 0, TAB_H, cw, max(ch - TAB_H, 1)

    def _expected_rect(self, m: "Member"):
        """成员窗口应该占的矩形。裁剪模式下要往上顶 cap 像素，把它的标题栏顶到标签条下面。"""
        x, y, cw, ch = self._content_rect()
        if m.crop > 0:
            cap = min(m.crop, max(ch - 60, 0))
            return x, y - cap, cw, ch + cap, cap
        return x, y, cw, ch, 0

    def _apply_geometry(self, m: "Member"):
        x, y, cw, ch, cap = self._expected_rect(m)
        w.place_child(m.hwnd, x, y, cw, ch)
        if cap > 0:
            w.set_window_region(m.hwnd, 0, cap, cw, ch)
            m.region_on = True
        elif m.region_on:
            w.clear_window_region(m.hwnd)
            m.region_on = False

    def _relayout(self):
        if 0 <= self.active < len(self.members):
            m = self.members[self.active]
            if m.alive and w.user32.IsWindow(m.hwnd):
                self._apply_geometry(m)
        self._draw()

    def _enforce_size(self):
        if not (0 <= self.active < len(self.members)):
            return
        m = self.members[self.active]
        if not m.alive:
            return
        x, y, cw, ch, _cap = self._expected_rect(m)
        r = w.rect_of(m.hwnd)
        if abs((r.right - r.left) - cw) > 2 or abs((r.bottom - r.top) - ch) > 2:
            self._apply_geometry(m)

    # ------------------------------------------------------------ 标签绘制
    def _tab_width(self, m: Member) -> int:
        tw = self.ui_font.measure(m.title or m.proc) + ICON + 46 * SCALE
        return int(max(110 * SCALE, min(tw, 300 * SCALE)))

    def _ellipsis(self, text: str, maxw: int) -> str:
        if self.ui_font.measure(text) <= maxw:
            return text
        while text and self.ui_font.measure(text + "…") > maxw:
            text = text[:-1]
        return text + "…"

    def _round_rect(self, x1, y1, x2, y2, r, fill):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, fill=fill, outline="")

    def _draw(self):
        c = self.canvas
        c.delete("all")
        self._tab_boxes.clear()
        self._close_boxes.clear()
        self.hint.configure(text="" if self.members else
                            "点右上角 + 添加一个正在运行的窗口 · 标签右键可隐藏应用自带的标题栏")
        W = c.winfo_width() or int(1200 * SCALE)
        x = PAD
        top = int(7 * SCALE)
        bot = TAB_H - int(5 * SCALE)

        for i, m in enumerate(self.members):
            tw = self._tab_width(m)
            if x + tw > W - int(78 * SCALE):
                break
            is_active = (i == self.active)
            bg = TAB_ACTIVE if is_active else (TAB_HOVER if self._hover == i else TAB_BG)
            self._round_rect(x, top, x + tw, bot, int(8 * SCALE), bg)
            if is_active:
                c.create_rectangle(x + int(10 * SCALE), bot - int(2 * SCALE),
                                   x + tw - int(10 * SCALE), bot, fill=ACCENT, outline="")
            ix = x + int(10 * SCALE)
            if m.icon:
                c.create_image(ix, (top + bot) // 2, image=m.icon, anchor="w")
            else:
                c.create_rectangle(ix, (top + bot) // 2 - ICON // 2,
                                   ix + ICON, (top + bot) // 2 + ICON // 2,
                                   fill=ACCENT, outline="")
            tx = ix + ICON + int(8 * SCALE)
            avail = x + tw - int(28 * SCALE) - tx
            c.create_text(tx, (top + bot) // 2, text=self._ellipsis(m.title or m.proc, avail),
                          anchor="w", fill=FG if is_active else FG_DIM, font=self.ui_font)
            cx = x + tw - int(15 * SCALE)
            c.create_text(cx, (top + bot) // 2, text="×", fill=FG_DIM, font=self.ui_font_small)
            self._tab_boxes.append((x, x + tw, i))
            self._close_boxes.append((cx - int(9 * SCALE), cx + int(9 * SCALE), i))
            x += tw + int(4 * SCALE)

        # + 按钮
        px = x if x + int(34 * SCALE) < W - int(46 * SCALE) else W - int(76 * SCALE)
        self._round_rect(px, top, px + int(32 * SCALE), bot, int(8 * SCALE),
                         TAB_HOVER if self._hover == -1 else TAB_BG)
        c.create_text(px + int(16 * SCALE), (top + bot) // 2, text="+", fill=FG,
                      font=self.plus_font)
        self._plus_box = (px, px + int(32 * SCALE))

        # 右上角：设置菜单（画三个点，避免字体缺字）
        gx = W - int(34 * SCALE)
        self._round_rect(gx, top, gx + int(28 * SCALE), bot, int(8 * SCALE),
                         TAB_HOVER if self._hover == -2 else TAB_BG)
        cy = (top + bot) // 2
        for k in (-1, 0, 1):
            c.create_oval(gx + int(11 * SCALE), cy + k * int(5 * SCALE) - int(1.5 * SCALE),
                          gx + int(14 * SCALE), cy + k * int(5 * SCALE) + int(1.5 * SCALE),
                          fill=FG_DIM, outline="")
        self._gear_box = (gx, gx + int(30 * SCALE))

    # ------------------------------------------------------------ 交互
    def _on_motion(self, e):
        hit = None
        for x1, x2, i in self._tab_boxes:
            if x1 <= e.x <= x2:
                hit = i
                break
        if hit is None and self._plus_box and self._plus_box[0] <= e.x <= self._plus_box[1]:
            hit = -1
        if hit is None and self._gear_box and self._gear_box[0] <= e.x <= self._gear_box[1]:
            hit = -2
        self._set_hover(hit)

    def _set_hover(self, hit):
        if hit != self._hover:
            self._hover = hit
            self._draw()

    def _on_click(self, e):
        for x1, x2, i in self._close_boxes:
            if x1 <= e.x <= x2:
                self.detach(i)
                return
        for x1, x2, i in self._tab_boxes:
            if x1 <= e.x <= x2:
                self.activate(i)
                return
        if self._plus_box and self._plus_box[0] <= e.x <= self._plus_box[1]:
            self.open_picker()
            return
        if self._gear_box and self._gear_box[0] <= e.x <= self._gear_box[1]:
            self.open_menu(e)

    def open_menu(self, e):
        menu = tk.Menu(self.root, tearoff=0, bg=TAB_BG, fg=FG,
                       activebackground=ACCENT, activeforeground="#ffffff",
                       bd=0, font=self.ui_font)
        menu.add_checkbutton(label="显示拖拽手柄", variable=self.handles_on,
                             command=self._toggle_handles)
        menu.add_command(label="添加窗口…", command=self.open_picker)
        menu.add_command(label="全部移出", command=lambda: self.restore_all(exit_after=False))
        menu.add_separator()
        menu.add_command(label="拖手柄到另一个窗口上，就能合并成一个窗口")
        menu.tk_popup(e.x_root, e.y_root)

    def _toggle_handles(self):
        self.handles.set_enabled(bool(self.handles_on.get()))

    def _cycle(self, step: int):
        if len(self.members) < 2:
            return "break"
        self.activate((self.active + step) % len(self.members))
        return "break"

    def activate(self, index: int):
        if not (0 <= index < len(self.members)):
            return
        self.active = index
        for j, m in enumerate(self.members):
            if j == index:
                continue
            if m.alive and w.user32.IsWindow(m.hwnd):
                w.hide(m.hwnd)
        m = self.members[index]
        if m.alive and w.user32.IsWindow(m.hwnd):
            self._apply_geometry(m)
            w.focus_child(self.host_hwnd, m.hwnd)
        self._draw()

    # ------------------------------------------------------------ 标签右键菜单
    def _on_right_click(self, e):
        hit = None
        for x1, x2, i in self._tab_boxes:
            if x1 <= e.x <= x2:
                hit = i
                break
        if hit is None:
            return
        m = self.members[hit]
        self.activate(hit)
        menu = tk.Menu(self.root, tearoff=0, bg=TAB_BG, fg=FG,
                       activebackground=ACCENT, activeforeground="#ffffff",
                       bd=0, font=self.ui_font)
        if m.crop > 0:
            menu.add_command(label="显示应用自带标题栏", command=lambda: self.set_crop(hit, 0))
        else:
            menu.add_command(label="隐藏应用自带标题栏", command=lambda: self.set_crop(hit, 32))
        menu.add_command(label="裁剪高度 +4", command=lambda: self.set_crop(hit, m.crop + 4))
        menu.add_command(label="裁剪高度 −4", command=lambda: self.set_crop(hit, max(m.crop - 4, 0)))
        menu.add_separator()
        menu.add_command(label="从融合窗口移出", command=lambda: self.detach(hit))
        menu.add_command(label="关闭这个应用", command=lambda: self.close_member(hit))
        menu.tk_popup(e.x_root, e.y_root)

    def set_crop(self, index: int, px: int):
        if not (0 <= index < len(self.members)):
            return
        m = self.members[index]
        m.crop = max(int(px), 0)
        if m.crop == 0:
            w.clear_window_region(m.hwnd)
            m.region_on = False
        if m.proc:
            self.crop_prefs[m.proc.lower()] = m.crop
            cfg = w.load_config()
            cfg["crop"] = self.crop_prefs
            w.save_config(cfg)
        self._apply_geometry(m)
        self._draw()

    def close_member(self, index: int):
        if not (0 <= index < len(self.members)):
            return
        m = self.members[index]
        w.user32.PostMessageW(m.hwnd, 0x0010, 0, 0)   # WM_CLOSE，交给应用自己处理

    # ------------------------------------------------------------ 收编 / 还原
    def adopt_window(self, hwnd: int) -> bool:
        if any(m.hwnd == hwnd for m in self.members):
            return False
        if w.get_pid(hwnd) == os.getpid():
            return False
        if w.is_system_window(hwnd):      # 桌面/任务栏不能收编
            return False
        state = w.capture_state(hwnd)
        w.journal_write(self._journal_states() + [state])   # 先落盘再动手
        try:
            w.adopt(hwnd, self.host_hwnd)
        except OSError as exc:
            w.journal_write(self._journal_states())
            messagebox.showerror(
                "无法收编这个窗口",
                f"{w.get_title(hwnd) or '该窗口'}\n\n{exc}\n\n"
                "常见原因：该程序以管理员身份运行。请用管理员身份重新启动本工具。",
                parent=self.root)
            return False
        exe = w.get_process_path(w.get_pid(hwnd))
        proc = w.proc_name(hwnd)
        m = Member(hwnd=hwnd, title=w.get_title(hwnd), proc=proc, exe=exe, state=state)
        m.crop = int(self.crop_prefs.get(proc.lower(), 0) or 0)
        b64 = w.icon_ppm_b64(hwnd, int(16 * SCALE), bg=(0x26, 0x26, 0x2F), exe_path=exe)
        if b64:
            m.icon = self._make_icon(b64)
        self.members.append(m)
        self.activate(len(self.members) - 1)
        return True

    def _make_icon(self, b64: str) -> Optional[tk.PhotoImage]:
        """Tk 不认 base64 的 PPM，落到临时文件再加载。"""
        try:
            import base64
            import tempfile
            fd, path = tempfile.mkstemp(suffix=".ppm", prefix="aiwf_icon_")
            with os.fdopen(fd, "wb") as f:
                f.write(base64.b64decode(b64))
            img = tk.PhotoImage(file=path)
            self._icon_files.append(path)
            return img
        except Exception:
            return None

    def detach(self, index: int):
        if not (0 <= index < len(self.members)):
            return
        m = self.members[index]
        if m.state:
            w.restore(m.state)
        self.members.pop(index)
        w.journal_write(self._journal_states())
        if not self.members:
            self.active = -1
        else:
            self.active = min(index, len(self.members) - 1)
            self.activate(self.active)
        self._draw()

    def restore_all(self, exit_after: bool = True):
        for m in self.members:
            if m.state:
                w.restore(m.state)
        self.members.clear()
        self.active = -1
        w.journal_write([])
        if not exit_after:
            self._draw()
            self._relayout()
        else:
            self.shutdown()

    def _journal_states(self):
        return [m.state for m in self.members if m.state]

    def _add_to_journal(self):
        w.journal_write(self._journal_states())

    def shutdown(self):
        if self._closing:
            return
        self._closing = True
        try:
            self.handles.stop()
        except Exception:
            pass
        try:
            self.restore_all(exit_after=False)
        finally:
            try:
                self.root.destroy()
            except tk.TclError:
                pass

    # ------------------------------------------------------------ 选择器
    def open_picker(self):
        Picker(self)


class Picker:
    """列出当前所有可收编的窗口。"""

    def __init__(self, app: FusionApp):
        self.app = app
        top = tk.Toplevel(app.root)
        self.top = top
        top.title("添加窗口")
        top.configure(bg=BG)
        top.geometry(f"{int(640*SCALE)}x{int(460*SCALE)}")
        top.transient(app.root)
        w.set_dark_titlebar(int(top.winfo_id()))

        bar = tk.Frame(top, bg=BG)
        bar.pack(fill="x", padx=10, pady=(10, 4))
        self.only_ai = tk.BooleanVar(value=True)
        tk.Checkbutton(bar, text="只看 AI 客户端", variable=self.only_ai,
                       command=self.refresh, bg=BG, fg=FG, selectcolor=TAB_BG,
                       activebackground=BG, activeforeground=FG,
                       font=app.ui_font, bd=0, highlightthickness=0).pack(side="left")
        tk.Button(bar, text="刷新", command=self.refresh, bg=TAB_BG, fg=FG,
                  relief="flat", font=app.ui_font).pack(side="right", padx=4)

        wrap = tk.Frame(top, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=4)
        style = ttk.Style(top)
        style.theme_use("clam")
        style.configure("Treeview", background=TAB_BG, fieldbackground=TAB_BG,
                        foreground=FG, rowheight=int(24 * SCALE), borderwidth=0)
        style.configure("Treeview.Heading", background=STRIP_BG, foreground=FG_DIM,
                        relief="flat")
        self.tree = ttk.Treeview(wrap, columns=("proc", "title"), show="headings",
                                 selectmode="extended")
        self.tree.heading("proc", text="程序")
        self.tree.heading("title", text="窗口标题")
        self.tree.column("proc", width=int(180 * SCALE), stretch=False)
        self.tree.column("title", width=int(400 * SCALE))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.commit())

        foot = tk.Frame(top, bg=BG)
        foot.pack(fill="x", padx=10, pady=(4, 10))
        tk.Label(foot, text="双击或按 添加；窗口会从任务栏移到这里的标签。",
                 bg=BG, fg=FG_DIM, font=app.ui_font_small).pack(side="left")
        tk.Button(foot, text="添加", command=self.commit, bg=ACCENT, fg="#ffffff",
                  relief="flat", font=app.ui_font, width=10).pack(side="right")
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        taken = {m.hwnd for m in self.app.members}
        for wi in w.enumerate_windows():
            if wi.hwnd in taken:
                continue
            if self.only_ai.get() and not _looks_ai(wi):
                continue
            iid = self.tree.insert("", "end", values=(wi.proc, wi.title))
            self.items[iid] = wi.hwnd

    def commit(self):
        hwnds = [self.items[i] for i in self.tree.selection() if i in self.items]
        for h in hwnds:
            self.app.adopt_window(h)
        self.top.destroy()


def _looks_ai(wi) -> bool:
    blob = f"{wi.proc} {wi.title}".lower()
    return any(h in blob for h in AI_HINTS)


def _resolve_targets(specs: List[str]) -> List[int]:
    """把 --adopt 的参数（十六进制 hwnd 或进程名片段）解析成 hwnd 列表。"""
    wins = w.enumerate_windows()
    out: List[int] = []
    for s in specs:
        s = s.strip()
        if not s:
            continue
        if s.lower().startswith("0x"):
            try:
                out.append(int(s, 16))
                continue
            except ValueError:
                pass
        low = s.lower()
        for wi in wins:
            if low in wi.proc.lower() or low in wi.title.lower():
                if wi.hwnd not in out:
                    out.append(wi.hwnd)
    return out


def recover_leftovers() -> None:
    """上次异常退出留下的接管记录：静默还原，不弹窗（弹窗会挡住启动）。"""
    left = w.journal_read()
    if not left:
        return
    alive = [s for s in left if w.user32.IsWindow(s.hwnd)]
    for s in alive:
        w.restore(s)
    w.journal_write([])
    if alive:
        print(f"[恢复] 上次异常退出时有 {len(alive)} 个窗口被接管，已自动还原", flush=True)


def main() -> int:
    args = sys.argv[1:]
    if "--restore" in args:
        states = w.journal_read()
        n = sum(1 for s in states if w.restore(s))
        w.journal_write([])
        print(f"已还原 {n} 个窗口")
        return 0

    targets: List[int] = []
    if "--adopt" in args:
        i = args.index("--adopt")
        if i + 1 < len(args):
            targets = _resolve_targets(args[i + 1].split(","))

    recover_leftovers()

    root = tk.Tk()
    root.tk.call("tk", "scaling", 96.0 * SCALE / 72.0)
    app = FusionApp(root)

    def _startup_adopt():
        for h in targets:
            app.adopt_window(h)

    # 主循环结束后（包括异常退出路径）再做一次兜底还原
    try:
        root.after(400, _startup_adopt)
        root.mainloop()
    finally:
        if not app._closing:
            for m in app.members:
                if m.state:
                    w.restore(m.state)
            w.journal_write([])
    return 0


if __name__ == "__main__":
    sys.exit(main())
