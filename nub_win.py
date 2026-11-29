# -*- coding: utf-8 -*-
"""一个纯 Win32 的分层小窗口 —— 用来当"白色小突起"。

为什么不用 Tk：
    Tk 的 Toplevel 自带一层 wrapper，geometry 会被 Tk 自己改回去，
    SetWindowLong/UpdateLayeredWindow 打在错的 HWND 上，所以之前怎么都不显示。
    这里直接 RegisterClass + CreateWindowEx 建窗口，尺寸和像素完全自己说了算。

    窗口是 DSH 的从属窗口（owner = DSH），所以永远压在宿主上面，
    但压不住宿主上方别的程序。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

import win32 as w
import layered

user32 = w.user32
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MOUSEMOVE = 0x0200
WM_MOUSELEAVE = 0x02A3
WM_SETCURSOR = 0x0020
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001
CS_DBLCLKS = 0x0008
IDC_HAND = 32649

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("dwFlags", wt.DWORD),
                ("hwndTrack", wt.HWND), ("dwHoverTime", wt.DWORD)]


user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.LoadCursorW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
user32.LoadCursorW.restype = wt.HANDLE
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
user32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wt.BOOL]

_CLASS_READY = False
_HANDLERS = {}       # hwnd -> Nub
_WNDPROC_REF = None  # 防止回调被 GC


def _ensure_class() -> None:
    global _CLASS_READY, _WNDPROC_REF
    if _CLASS_READY:
        return
    hinst = kernel32.GetModuleHandleW(None)

    @WNDPROC
    def _proc(hwnd, msg, wparam, lparam):
        nub = _HANDLERS.get(int(hwnd))
        if nub is not None:
            if msg == WM_LBUTTONDOWN:
                nub._fire("click", int(lparam) & 0xFFFF)
                return 0
            if msg == WM_RBUTTONDOWN:
                nub._fire("right")
                return 0
            if msg == WM_MOUSEMOVE:
                nub._fire("enter")
                tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 0x00000002,
                                      hwnd, 0)
                user32.TrackMouseEvent(ctypes.byref(tme))
                return 0
            if msg == WM_MOUSELEAVE:
                nub._fire("leave")
                return 0
            if msg in (WM_PAINT, WM_ERASEBKGND):
                return 1
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    _WNDPROC_REF = _proc
    wc = WNDCLASSW()
    wc.style = CS_HREDRAW | CS_VREDRAW | CS_DBLCLKS
    wc.lpfnWndProc = _proc
    wc.hInstance = hinst
    wc.hCursor = user32.LoadCursorW(None, ctypes.cast(IDC_HAND, wt.LPCWSTR))
    wc.lpszClassName = "AIWF_Nub"
    user32.RegisterClassW(ctypes.byref(wc))
    _CLASS_READY = True


class Nub:
    """一个常驻的分层小窗口。"""

    def __init__(self, owner_hwnd: int, on_click=None, on_right=None,
                 on_enter=None, on_leave=None, child=True, topmost=False):
        _ensure_class()
        self.hwnd = 0
        self._cb = {"click": on_click, "right": on_right,
                    "enter": on_enter, "leave": on_leave}
        hinst = kernel32.GetModuleHandleW(None)
        style = WS_CHILD if child else WS_POPUP
        ex = WS_EX_LAYERED | WS_EX_NOACTIVATE
        if topmost and not child:
            ex |= WS_EX_TOPMOST
        hwnd = user32.CreateWindowExW(
            ex,
            "AIWF_Nub", "", style,
            8, 8, 120, 18,
            owner_hwnd, None, hinst, None)
        if not hwnd:
            raise OSError(ctypes.get_last_error(), "CreateWindowExW 失败")
        self.hwnd = int(hwnd)
        _HANDLERS[self.hwnd] = self
        user32.ShowWindow(self.hwnd, 5)

    def _fire(self, kind, *args):
        fn = self._cb.get(kind)
        if fn:
            try:
                fn(*args)
            except Exception:
                pass

    def place(self, x: int, y: int, w_: int, h_: int):
        user32.MoveWindow(self.hwnd, int(x), int(y), int(w_), int(h_), True)

    def paint(self, text: str, ink=(28, 28, 34)):
        r = w.rect_of(self.hwnd)
        layered.paint(self.hwnd, max(r.right - r.left, 1), max(r.bottom - r.top, 1),
                      text, ink=ink)

    def destroy(self):
        _HANDLERS.pop(self.hwnd, None)
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = 0
