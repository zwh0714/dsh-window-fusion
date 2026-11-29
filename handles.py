# -*- coding: utf-8 -*-
"""拖拽手柄：每个已接入的窗口左上角浮一个方块，拖到标签栏上就合并。

纯 Win32 版：不再用 Tk，窗口由 w32ui 创建，刷新由宿主（dsh_host）的定时器驱动。
"""
from __future__ import annotations

import os
import tempfile
from typing import Dict, Optional

import layered
import w32ui
import win32 as w

SIZE = 22
OFFSET = 5
DRAG_GAP = SIZE + 4

_DEBUG = bool(os.environ.get("AIWF_DEBUG"))


def _dbg(msg: str) -> None:
    if not _DEBUG:
        return
    try:
        with open(os.path.join(tempfile.gettempdir(), "aiwf_handles.log"), "a",
                  encoding="utf-8") as f:
            f.write(msg + "\n")
    except OSError:
        pass


class _Handle:
    def __init__(self, mgr: "HandleManager", hwnd: int):
        self.hwnd = hwnd
        self.dragging = False
        self.wnd = w32ui.Wnd(topmost=True, layered=True,
                             on_press=lambda x, y: mgr._on_press(self, x, y),
                             on_drag=lambda x, y: mgr._on_motion(self, x, y),
                             on_release=lambda x, y: mgr._on_release(self, x, y))
        layered.paint_box(self.wnd.hwnd, SIZE, SIZE)

    def move_to(self, x: int, y: int):
        self.wnd.move(x, y, SIZE, SIZE)

    def destroy(self):
        try:
            self.wnd.destroy()
        except Exception:
            pass


class HandleManager:
    def __init__(self, app):
        self.app = app
        self.handles: Dict[int, _Handle] = {}
        self.enabled = True
        self._drag: Optional[_Handle] = None
        self._drag_from = None
        self._moved = False
        cfg = w.load_config()
        self.registry = {str(x).lower() for x in (cfg.get("clients") or [])}

    # ---------------------------------------------------------- 生命周期
    def start(self):
        """由宿主定时器驱动，这里不再自己起循环。"""
        return

    def stop(self):
        for h in list(self.handles.values()):
            h.destroy()
        self.handles.clear()

    def set_enabled(self, on: bool):
        self.enabled = bool(on)
        if not self.enabled:
            self.stop()

    # ---------------------------------------------------------- 刷新
    def tick(self):
        if not self.enabled:
            return
        try:
            self._refresh()
        except Exception:
            pass

    def _eligible(self, wi) -> bool:
        if wi.pid == os.getpid():
            return False
        host = getattr(self.app, "dsh", 0)
        if host and not w.user32.IsWindow(host):
            host = 0
        if host:
            if wi.hwnd == host or wi.pid == w.get_pid(host):
                return False
        if w.is_system_window(wi.hwnd):
            return False
        if wi.proc.lower() in self.registry:
            return True
        blob = f"{wi.proc} {wi.title}".lower()
        return any(h in blob for h in _AI_HINTS)

    def _refresh(self):
        adopted = {m.hwnd for m in self.app.members}
        live = {}
        for wi in w.enumerate_windows():
            if wi.hwnd in adopted:
                continue
            if not self._eligible(wi):
                continue
            if w.user32.IsIconic(wi.hwnd):
                continue
            live[wi.hwnd] = wi

        for hwnd in live:
            if hwnd not in self.handles:
                self.handles[hwnd] = _Handle(self, hwnd)
                self.handles[hwnd].move_to(live[hwnd].rect.left + OFFSET,
                                           live[hwnd].rect.top + OFFSET)

        for hwnd in list(self.handles):
            if hwnd not in live:
                self.handles.pop(hwnd).destroy()

        if self._drag is None:
            for hwnd, wi in live.items():
                h = self.handles.get(hwnd)
                if h:
                    h.move_to(wi.rect.left + OFFSET, wi.rect.top + OFFSET)

    # ---------------------------------------------------------- 拖拽
    def _on_press(self, h: _Handle, x: int, y: int):
        self._drag = h
        self._drag_from = (x, y)
        self._moved = False
        _dbg(f"press {hex(h.hwnd)}")

    def _on_motion(self, h: _Handle, x: int, y: int):
        if self._drag is not h:
            return
        pt = w.POINT()
        w.user32.GetCursorPos(pt)
        cx, cy = pt.x, pt.y
        h.move_to(cx - DRAG_GAP, cy - DRAG_GAP)
        dx = abs(cx - (self._drag_from[0] if self._drag_from else cx))
        dy = abs(cy - (self._drag_from[1] if self._drag_from else cy))
        if dx > 8 or dy > 8:
            self._moved = True

    def _on_release(self, h: _Handle, x: int, y: int):
        pt = w.POINT()
        w.user32.GetCursorPos(pt)
        moved = self._moved
        src = h.hwnd
        self._drag = None
        self._drag_from = None
        self._moved = False
        _dbg(f"release {hex(src)} moved={moved} at {pt.x},{pt.y}")
        if not moved:
            return
        tgt = self._hit(pt.x, pt.y)
        if tgt:
            self._merge(src, tgt)

    def _hit(self, x: int, y: int) -> Optional[int]:
        pt = w.POINT(int(x), int(y))
        hw = w.user32.WindowFromPoint(pt)
        if not hw:
            return None
        root = int(w.user32.GetAncestor(hw, w.GA_ROOT) or 0)
        if not root:
            return None
        checker = getattr(self.app, "hit_target", None)
        if checker is not None:
            return checker(root)
        if w.get_pid(root) == os.getpid():
            return None
        if w.is_system_window(root):
            return None
        return root

    def _merge(self, src: int, tgt: int):
        app = self.app
        ok_src = app.adopt_window(src)
        is_self = tgt in (getattr(app, "top_hwnd", 0), getattr(app, "host_hwnd", 0))
        ok_tgt = False if is_self else app.adopt_window(tgt)
        if ok_src or ok_tgt:
            app.activate(len(app.members))
        self._refresh()


_AI_HINTS = (
    "chatgpt", "claude", "gemini", "grok", "copilot", "perplexity", "doubao",
    "豆包", "workbuddy", "zcode", "cherry", "chatbox", "chatwise", "lmstudio",
    "cursor", "windsurf", "antigravity", "deepseek", "kimi", "tongyi", "qwen",
    "monica", "sider", "poe", "you.com", "character", "notion",
)
