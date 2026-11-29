# -*- coding: utf-8 -*-
"""极简 Win32 窗口层：一个消息循环、一个窗口类，不再依赖 Tk。

之前的崩溃都来自「Tk 主循环」和「Win32 消息回调」互相重入（在 WNDPROC 里调 Tk
会重入 Tcl）。这里只保留 Win32 自己的 GetMessage/DispatchMessage，回调里做的事
都在同一条消息循环上，顺序执行，没有重入。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

import win32 as w

user32 = w.user32
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_MOUSEMOVE = 0x0200
WM_MOUSELEAVE = 0x02A3
WM_TIMER = 0x0113
WM_SETCURSOR = 0x0020
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001
CS_DBLCLKS = 0x0008
IDC_HAND = 32649
PM_REMOVE = 0x0001

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.SetCapture.argtypes = [wt.HWND]
user32.ReleaseCapture.argtypes = []
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HINSTANCE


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
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wt.HWND, wt.HMENU,
                                   wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.LoadCursorW.restype = wt.HANDLE
user32.LoadCursorW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
user32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wt.BOOL]

_CLASS = "AIWF_Wnd"
_ready = False
_REF = None
_registry = {}          # hwnd -> Wnd


def _ensure() -> None:
    global _ready, _REF
    if _ready:
        return
    hinst = kernel32.GetModuleHandleW(None)

    @WNDPROC
    def _proc(hwnd, msg, wp, lp):
        obj = _registry.get(int(hwnd))
        if obj is not None:
            x = ctypes.c_short(int(lp) & 0xFFFF).value
            y = ctypes.c_short((int(lp) >> 16) & 0xFFFF).value
            if msg == WM_LBUTTONDOWN:
                obj._pressed = True
                user32.SetCapture(hwnd)
                obj._call("press", x, y)
                return 0
            if msg == WM_MOUSEMOVE:
                if obj._pressed:
                    obj._call("drag", x, y)
                else:
                    obj._call("enter", x, y)
                tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 0x00000002, hwnd, 0)
                user32.TrackMouseEvent(ctypes.byref(tme))
                return 0
            if msg == WM_LBUTTONUP:
                if obj._pressed:
                    obj._pressed = False
                    user32.ReleaseCapture()
                    obj._call("release", x, y)
                return 0
            if msg == WM_RBUTTONDOWN:
                obj._call("right", x, y)
                return 0
            if msg == WM_MOUSELEAVE:
                obj._call("leave", x, y)
                return 0
            if msg == WM_TIMER:
                obj._call("timer")
                return 0
            if msg in (WM_PAINT, WM_ERASEBKGND):
                return 1
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    _REF = _proc
    wc = WNDCLASSW()
    wc.style = CS_HREDRAW | CS_VREDRAW | CS_DBLCLKS
    wc.lpfnWndProc = _proc
    wc.hInstance = hinst
    wc.hCursor = user32.LoadCursorW(None, ctypes.cast(IDC_HAND, wt.LPCWSTR))
    wc.lpszClassName = _CLASS
    user32.RegisterClassW(ctypes.byref(wc))
    _ready = True


class Wnd:
    """一个最简窗口：位置、可见性、几个鼠标回调。"""

    def __init__(self, parent=0, x=0, y=0, width=120, height=20, *,
                 child=False, topmost=False, layered=False, noactivate=True,
                 on_press=None, on_drag=None, on_release=None,
                 on_right=None, on_enter=None, on_leave=None, on_timer=None):
        _ensure()
        self.hwnd = 0
        self._pressed = False
        self._cb = {"press": on_press, "drag": on_drag, "release": on_release,
                    "right": on_right, "enter": on_enter, "leave": on_leave,
                    "timer": on_timer}
        style = WS_CHILD if child else WS_POPUP
        ex = WS_EX_TOOLWINDOW
        if layered:
            ex |= WS_EX_LAYERED
        if noactivate:
            ex |= WS_EX_NOACTIVATE
        if topmost and not child:
            ex |= WS_EX_TOPMOST
        hinst = kernel32.GetModuleHandleW(None)
        hwnd = user32.CreateWindowExW(ex, _CLASS, "", style, x, y, width, height,
                                      parent or None, None, hinst, None)
        if not hwnd:
            raise OSError(ctypes.get_last_error(), "CreateWindowExW 失败")
        self.hwnd = int(hwnd)
        _registry[self.hwnd] = self
        user32.ShowWindow(self.hwnd, 5)

    def _call(self, kind, *args):
        fn = self._cb.get(kind)
        if fn:
            try:
                fn(*args)
            except Exception:
                pass

    def move(self, x, y, width, height, show=True):
        user32.MoveWindow(self.hwnd, int(x), int(y), int(width), int(height), bool(show))

    def raise_top(self):
        user32.SetWindowPos(self.hwnd, 0, 0, 0, 0, 0,
                            w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE)

    def show(self, on=True):
        user32.ShowWindow(self.hwnd, 5 if on else 0)

    def destroy(self):
        _registry.pop(self.hwnd, None)
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = 0


def run_loop() -> None:
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


# ---------------------------------------------------------------- 全局鼠标钩子
WH_MOUSE_LL = 14
WM_LBUTTONDOWN_ = 0x0201
WM_LBUTTONUP_ = 0x0202
HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]

_hook_ref = None


def install_mouse_hook(on_down, on_up):
    """装一个 WH_MOUSE_LL。返回值是 hook 句柄，回调由系统在输入线程上派发，
    不受我们自己消息循环是否繁忙的影响 —— 这正是拖窗口时还能收到事件的原因。"""
    global _hook_ref
    hinst = kernel32.GetModuleHandleW(None)

    @HOOKPROC
    def _proc(ncode, wparam, lparam):
        try:
            if ncode >= 0:
                info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if wparam == WM_LBUTTONDOWN_:
                    on_down(info.pt.x, info.pt.y)
                elif wparam == WM_LBUTTONUP_:
                    on_up(info.pt.x, info.pt.y)
        except Exception:
            pass
        return user32.CallNextHookEx(None, ncode, wparam, lparam)

    _hook_ref = _proc
    return user32.SetWindowsHookExW(WH_MOUSE_LL, _proc, hinst, 0)


def uninstall_mouse_hook(h):
    global _hook_ref
    try:
        user32.UnhookWindowsHookEx(h)
    except Exception:
        pass
    _hook_ref = None
