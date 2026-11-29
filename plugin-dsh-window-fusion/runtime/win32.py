# -*- coding: utf-8 -*-
"""Win32 绑定层：枚举窗口、接管外部窗口、还原、图标提取。

设计要点（决定成败的一条）：
    融合靠的是"接管 + 重排"，不是"注入"。所有对目标进程的操作只走公开的
    User32 API —— SetParent / SetWindowLongPtr / SetWindowPos / ShowWindow。
    不注入 DLL、不改目标进程内存、不 hook 消息。
"""
from __future__ import annotations

import ctypes
import json
import os
from ctypes import wintypes as wt
from dataclasses import dataclass, field
from typing import List, Optional

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shell32.ExtractIconExW.argtypes = [wt.LPCWSTR, ctypes.c_int,
                                   ctypes.POINTER(wt.HICON), ctypes.POINTER(wt.HICON),
                                   wt.UINT]
shell32.ExtractIconExW.restype = wt.UINT

# ---------------------------------------------------------------- 常量
GWL_STYLE = -16
GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8

WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
WS_VISIBLE = 0x10000000
WS_CLIPCHILDREN = 0x02000000
WS_CLIPSIBLINGS = 0x04000000
WS_CHILDWINDOW = 0x40000000

WS_EX_DLGMODALFRAME = 0x00000001
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_WINDOWEDGE = 0x00000100
WS_EX_CLIENTEDGE = 0x00000200
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOREDRAW = 0x0008
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080
SWP_ASYNCWINDOWPOS = 0x4000
SWP_NOCOPYBITS = 0x0100

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_RESTORE = 9
SW_SHOW = 5

HWND_TOP = 0
GA_ROOT = 2
GA_ROOTOWNER = 3

WM_GETICON = 0x007F
ICON_SMALL = 0
ICON_BIG = 1
ICON_SMALL2 = 2
GCLP_HICON = -14
GCLP_HICONSM = -34
SMTO_ABORTIFHUNG = 0x0002

DWMWA_CLOAKED = 14
DWMWA_USE_IMMERSIVE_DARK_MODE = 20

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DI_NORMAL = 3
DIB_RGB_COLORS = 0

# 不参与融合的系统窗口类名
SYSTEM_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "DV2ControlHost", "MsgrIMEWindowClass", "SysShadow", "Button",
    "Windows.UI.Core.CoreWindow", "ApplicationFrameWindow",
    "MultitaskingViewFrame", "XamlExplorerHostIslandWindow",
    "ForegroundStaging", "TaskListThumbnailWnd", "NVIDIA Overlay",
    "SendMessageWindow", "IME", "MSCTFIME UI", "Default IME",
    "tooltips_class32", "#32768", "GDI+ Hook Window Class",
}

# ---------------------------------------------------------------- 结构体
class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wt.UINT),
        ("flags", wt.UINT),
        ("showCmd", wt.UINT),
        ("ptMinPosition", POINT),
        ("ptMaxPosition", POINT),
        ("rcNormalPosition", RECT),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("flags", wt.DWORD),
        ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND), ("hwndCapture", wt.HWND),
        ("hwndMenuOwner", wt.HWND), ("hwndMoveSize", wt.HWND), ("hwndCaret", wt.HWND),
        ("rcCaret", RECT),
    ]


# ---------------------------------------------------------------- 函数签名
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

_GetWindowLongPtr = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
_GetWindowLongPtr.restype = ctypes.c_ssize_t
_GetWindowLongPtr.argtypes = [wt.HWND, ctypes.c_int]

_SetWindowLongPtr = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
_SetWindowLongPtr.restype = ctypes.c_ssize_t
_SetWindowLongPtr.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]

_GetClassLongPtr = getattr(user32, "GetClassLongPtrW", user32.GetClassLongW)
_GetClassLongPtr.restype = ctypes.c_ssize_t
_GetClassLongPtr.argtypes = [wt.HWND, ctypes.c_int]

user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumWindows.restype = wt.BOOL
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.IsZoomed.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetParent.argtypes = [wt.HWND, wt.HWND]
user32.SetParent.restype = wt.HWND
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.GetParent.argtypes = [wt.HWND]
user32.GetParent.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetDesktopWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.SetFocus.argtypes = [wt.HWND]
user32.SetFocus.restype = wt.HWND
user32.SetActiveWindow.argtypes = [wt.HWND]
user32.GetForegroundWindow.restype = wt.HWND
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                                       wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_ssize_t)]
user32.GetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.SetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.GetDpiForWindow.argtypes = [wt.HWND]
user32.GetDpiForWindow.restype = wt.UINT
dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
dwmapi.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR,
                                                ctypes.POINTER(wt.DWORD)]
kernel32.GetCurrentThreadId.restype = wt.DWORD
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
user32.DrawIconEx.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, wt.HICON,
                              ctypes.c_int, ctypes.c_int, wt.UINT, wt.HBRUSH, wt.UINT]
user32.DestroyIcon.argtypes = [wt.HICON]
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(POINT)]
gdi32.CreateRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.CreateRectRgn.restype = ctypes.c_void_p
user32.SetWindowRgn.argtypes = [wt.HWND, ctypes.c_void_p, wt.BOOL]


# ---------------------------------------------------------------- 基础封装
def get_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def get_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def get_pid(hwnd: int) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def get_tid(hwnd: int) -> int:
    return user32.GetWindowThreadProcessId(hwnd, None) or 0


def get_process_path(pid: int) -> str:
    if not pid:
        return ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def proc_name(hwnd: int) -> str:
    path = get_process_path(get_pid(hwnd))
    return os.path.basename(path) if path else ""


def get_style(hwnd: int) -> int:
    return _GetWindowLongPtr(hwnd, GWL_STYLE)


def get_exstyle(hwnd: int) -> int:
    return _GetWindowLongPtr(hwnd, GWL_EXSTYLE)


def set_style(hwnd: int, style: int) -> None:
    ctypes.set_last_error(0)
    _SetWindowLongPtr(hwnd, GWL_STYLE, style)


def set_exstyle(hwnd: int, style: int) -> None:
    ctypes.set_last_error(0)
    _SetWindowLongPtr(hwnd, GWL_EXSTYLE, style)


_JUNK_CLASSES = {"CEF-OSC-WIDGET", "CallBackWindowThread", "NVIDIA RLA Utility",
                 "ConsoleWindowClass", "MS_WebcheckMonitor", "UxdService"}


def is_system_window(hwnd: int) -> bool:
    """桌面、任务栏、托盘这类东西绝对不能收编。

    拖拽松手落在空白处时 WindowFromPoint 会返回 Progman / WorkerW，
    如果不管，桌面就会被 SetParent 到宿主窗口下面 —— 看起来就是"整个桌面被吞了"。
    """
    if not hwnd:
        return True
    if hwnd in (user32.GetDesktopWindow(), user32.GetShellWindow()):
        return True
    cls = get_class(hwnd)
    if cls in SYSTEM_CLASSES or cls in _JUNK_CLASSES:
        return True
    title = get_title(hwnd).lower()
    if title in ("no_active_wnd", "default ime", "msctfime ui"):
        return True
    if cls in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
               "SysListView32", "SHELLDLL_DefView", "Windows.UI.Core.CoreWindow",
               "ApplicationFrameWindow", "MultitaskingViewFrame", "TaskListThumbnailWnd",
               "ForegroundStaging"):
        return True
    if proc_name(hwnd).lower() in ("explorer.exe", "searchhost.exe",
                                   "startmenuexperiencehost.exe"):
        return True
    return False


def top_level(hwnd: int) -> int:
    """往上找到真正带标题栏的顶层窗口。

    注意：对顶层窗口 GetParent 返回的是 owner，不是 parent，必须用 GA_PARENT。
    Tk 的 toplevel 在 Windows 上有一层 wrapper，winfo_id() 拿到的是里面的那个。
    """
    cur = hwnd
    desktop = user32.GetDesktopWindow()
    for _ in range(8):
        p = user32.GetAncestor(cur, 1)     # GA_PARENT
        if not p or p == cur or p == desktop:
            break
        cur = p
    return cur


def rect_of(hwnd: int) -> RECT:
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r


def client_size(hwnd: int):
    r = RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def client_origin(hwnd: int):
    """客户区左上角在屏幕上的坐标（窗口有标题栏时和 GetWindowRect 不是一个点）。"""
    p = POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y


def is_cloaked(hwnd: int) -> bool:
    val = ctypes.c_int(0)
    try:
        hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED,
                                          ctypes.byref(val), ctypes.sizeof(val))
        return hr == 0 and val.value != 0
    except OSError:
        return False


def set_dark_titlebar(hwnd: int, on: bool = True) -> None:
    val = ctypes.c_int(1 if on else 0)
    for attr in (DWMWA_USE_IMMERSIVE_DARK_MODE, 19):
        try:
            if dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val),
                                            ctypes.sizeof(val)) == 0:
                break
        except OSError:
            pass
    # 异步应用框架变更：对方线程忙时不会把我们的主线程一起卡死
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
                        | SWP_NOACTIVATE | SWP_FRAMECHANGED
                        | SWP_ASYNCWINDOWPOS)


# ---------------------------------------------------------------- 窗口枚举
@dataclass
class WindowInfo:
    hwnd: int
    title: str
    cls: str
    pid: int
    proc: str          # 可执行文件名，如 ChatGPT.exe
    path: str
    rect: RECT = field(default_factory=RECT)


def enumerate_windows(own_pid: Optional[int] = None) -> List[WindowInfo]:
    """枚举可被融合的顶层窗口。"""
    if own_pid is None:
        own_pid = os.getpid()
    out: List[WindowInfo] = []

    @WNDENUMPROC
    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetAncestor(hwnd, GA_ROOT) != hwnd:
            return True
        cls = get_class(hwnd)
        if cls in SYSTEM_CLASSES:
            return True
        title = get_title(hwnd)
        if not title:
            return True
        if is_cloaked(hwnd):
            return True
        pid = get_pid(hwnd)
        if pid == own_pid:
            return True
        path = get_process_path(pid)
        out.append(WindowInfo(
            hwnd=hwnd, title=title, cls=cls, pid=pid,
            proc=os.path.basename(path) if path else f"pid{pid}",
            path=path, rect=rect_of(hwnd),
        ))
        return True

    user32.EnumWindows(_cb, 0)
    return out


# ---------------------------------------------------------------- 图标
def _window_hicon(hwnd: int):
    res = ctypes.c_ssize_t(0)
    for which in (ICON_SMALL2, ICON_BIG, ICON_SMALL):
        ok = user32.SendMessageTimeoutW(hwnd, WM_GETICON, which, 0,
                                        SMTO_ABORTIFHUNG, 120, ctypes.byref(res))
        if ok and res.value:
            return res.value
    for idx in (GCLP_HICONSM, GCLP_HICON):
        v = _GetClassLongPtr(hwnd, idx)
        if v:
            return v
    return 0


def _exe_hicon(exe_path: str):
    """窗口自己没设图标时（Chromium app 窗口常见），退回取 exe 的图标。"""
    if not exe_path or not os.path.exists(exe_path):
        return 0, False
    small = wt.HICON()
    n = shell32.ExtractIconExW(exe_path, 0, None, ctypes.byref(small), 1)
    if n and small.value:
        return small.value, True
    return 0, False


def icon_ppm_b64(hwnd: int, size: int = 18, bg=(0x26, 0x26, 0x2C),
                 exe_path: str = "") -> Optional[str]:
    """把窗口图标合成到背景色上，输出 base64 PPM。失败返回 None。"""
    owned = False
    hicon = _window_hicon(hwnd)
    if not hicon:
        hicon, owned = _exe_hicon(exe_path)
    if not hicon:
        return None
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        if owned:
            user32.DestroyIcon(hicon)
        return None
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    user32.ReleaseDC(0, hdc_screen)
    if not hdc:
        return None
    bits = ctypes.c_void_p()
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = size
    bi.bmiHeader.biHeight = -size          # 负数 = 自上而下
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0         # BI_RGB
    hbm = gdi32.CreateDIBSection(hdc, ctypes.byref(bi), DIB_RGB_COLORS,
                                 ctypes.byref(bits), None, 0)
    if not hbm or not bits:
        gdi32.DeleteDC(hdc)
        if owned:
            user32.DestroyIcon(hicon)
        return None
    old = gdi32.SelectObject(hdc, hbm)
    try:
        # 先用背景色填满
        raw = (ctypes.c_ubyte * (size * size * 4)).from_address(bits.value)
        for i in range(0, len(raw), 4):
            raw[i + 0] = bg[2]
            raw[i + 1] = bg[1]
            raw[i + 2] = bg[0]
            raw[i + 3] = 255
        if not user32.DrawIconEx(hdc, 0, 0, hicon, size, size, 0, None, DI_NORMAL):
            return None
        # BGRA -> 叠加到背景 -> RGB
        import base64
        px = bytearray(size * size * 3)
        for i in range(size * size):
            b = raw[i * 4 + 0]
            g = raw[i * 4 + 1]
            r = raw[i * 4 + 2]
            a = raw[i * 4 + 3]
            if a == 0:
                r, g, b = bg[0], bg[1], bg[2]
            elif a < 255:
                r = (r * a + bg[0] * (255 - a)) // 255
                g = (g * a + bg[1] * (255 - a)) // 255
                b = (b * a + bg[2] * (255 - a)) // 255
            px[i * 3 + 0] = r
            px[i * 3 + 1] = g
            px[i * 3 + 2] = b
        header = f"P6\n{size} {size}\n255\n".encode()
        return base64.b64encode(header + bytes(px)).decode()
    finally:
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(hbm)
        gdi32.DeleteDC(hdc)
        if owned:
            user32.DestroyIcon(hicon)


# ---------------------------------------------------------------- 接管 / 还原
@dataclass
class AdoptionState:
    """接管前的原始状态，还原时逐项写回。"""
    hwnd: int
    style: int
    exstyle: int
    parent: int
    left: int
    top: int
    right: int
    bottom: int
    show_cmd: int
    wp_flags: int
    wp_min_x: int
    wp_min_y: int
    wp_max_x: int
    wp_max_y: int
    wp_norm_left: int
    wp_norm_top: int
    wp_norm_right: int
    wp_norm_bottom: int
    title: str = ""
    proc: str = ""
    was_visible: bool = True

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "AdoptionState":
        fields = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in fields})


def capture_state(hwnd: int) -> AdoptionState:
    wp = WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(WINDOWPLACEMENT)
    user32.GetWindowPlacement(hwnd, ctypes.byref(wp))
    r = rect_of(hwnd)
    pid = get_pid(hwnd)
    path = get_process_path(pid)
    return AdoptionState(
        hwnd=hwnd,
        style=get_style(hwnd),
        exstyle=get_exstyle(hwnd),
        parent=user32.GetParent(hwnd) or 0,
        left=r.left, top=r.top, right=r.right, bottom=r.bottom,
        show_cmd=wp.showCmd, wp_flags=wp.flags,
        wp_min_x=wp.ptMinPosition.x, wp_min_y=wp.ptMinPosition.y,
        wp_max_x=wp.ptMaxPosition.x, wp_max_y=wp.ptMaxPosition.y,
        wp_norm_left=wp.rcNormalPosition.left, wp_norm_top=wp.rcNormalPosition.top,
        wp_norm_right=wp.rcNormalPosition.right, wp_norm_bottom=wp.rcNormalPosition.bottom,
        title=get_title(hwnd),
        proc=os.path.basename(path) if path else "",
        was_visible=bool(user32.IsWindowVisible(hwnd)),
    )


_SETPARENT_ERRORS = {
    5: "拒绝访问。该程序很可能以管理员身份运行，请用管理员身份重新启动本工具。",
    1400: "窗口已经不存在了（可能刚被关闭）。",
    87: "参数无效，这个窗口可能是特殊类型的窗口。",
}


def adopt(hwnd: int, host: int) -> None:
    """把 hwnd 变成 host 的子窗口。失败抛 OSError。"""
    if not user32.IsWindow(hwnd):
        raise OSError(1400, _SETPARENT_ERRORS[1400])
    if not user32.IsWindow(host):
        raise OSError(1400, "宿主窗口无效，请重启本工具。")
    if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)

    style = get_style(hwnd)
    style &= ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX
               | WS_MAXIMIZEBOX | WS_SYSMENU)
    style |= WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN | WS_CLIPSIBLINGS
    set_style(hwnd, style)

    ex = get_exstyle(hwnd)
    ex &= ~(WS_EX_APPWINDOW | WS_EX_TOPMOST | WS_EX_WINDOWEDGE
            | WS_EX_CLIENTEDGE | WS_EX_DLGMODALFRAME)
    ex |= WS_EX_TOOLWINDOW      # 从任务栏和 Alt-Tab 里拿掉
    set_exstyle(hwnd, ex)

    ctypes.set_last_error(0)
    user32.SetParent(hwnd, host)
    err = ctypes.get_last_error()
    if user32.GetParent(hwnd) != host:
        raise OSError(err or 87, _SETPARENT_ERRORS.get(err, f"SetParent 失败，错误码 {err}"))

    user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 10, 10,
                        SWP_FRAMECHANGED | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def restore(st: AdoptionState, show: bool = True) -> bool:
    """还原成接管前的样子。窗口已不存在时返回 False。"""
    hwnd = st.hwnd
    if not user32.IsWindow(hwnd):
        return False

    clear_window_region(hwnd)
    # 忠实还原：直接写回接管前的样式。
    # （旧版会顺手清掉 WS_CLIPCHILDREN/WS_CLIPSIBLINGS，那是 SetParent 时代留下的习惯，
    #   切换器模式从不改样式，清了反而让窗口和原状不一样。）
    style = st.style
    exstyle = st.exstyle
    if not (style & (WS_CAPTION | WS_THICKFRAME)):
        # 自愈：这个"原样"本身就没有标题栏边框，说明它是在已经收编的状态下被记下来的
        # （上一轮没还原干净，又被当成原样打包了一次）。照写回去窗口会变成一块
        # 没有边框、还点不着的隐形窗 —— 宁可补一套标准框架，也不能把人窗口弄丢。
        style |= (WS_CAPTION | WS_THICKFRAME | WS_SYSMENU
                  | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        exstyle &= ~WS_EX_TOOLWINDOW
        exstyle |= WS_EX_WINDOWEDGE
    style |= WS_VISIBLE
    set_style(hwnd, style)
    set_exstyle(hwnd, exstyle)
    user32.SetParent(hwnd, st.parent or None)
    # 关键：把 owner 也清掉。
    # owner 不为空 = 从属窗口，没有任务栏按钮，最小化会被系统停在左下角；
    # 而且从属窗口永远压在宿主上面，行为也不再是"独立窗口"。
    try:
        _SetWindowLongPtr(hwnd, GWLP_HWNDPARENT, st.parent or 0)
    except Exception:
        pass

    w = max(st.right - st.left, 200)
    h = max(st.bottom - st.top, 120)
    user32.SetWindowPos(hwnd, HWND_TOP, st.left, st.top, w, h,
                        SWP_FRAMECHANGED | SWP_NOACTIVATE
                        | (SWP_SHOWWINDOW if show else SWP_HIDEWINDOW))

    wp = WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(WINDOWPLACEMENT)
    wp.flags = st.wp_flags
    wp.showCmd = st.show_cmd if st.show_cmd in (SW_SHOWNORMAL, 2, 3) else SW_SHOWNORMAL
    wp.ptMinPosition.x, wp.ptMinPosition.y = st.wp_min_x, st.wp_min_y
    wp.ptMaxPosition.x, wp.ptMaxPosition.y = st.wp_max_x, st.wp_max_y
    wp.rcNormalPosition.left = st.wp_norm_left
    wp.rcNormalPosition.top = st.wp_norm_top
    wp.rcNormalPosition.right = st.wp_norm_right
    wp.rcNormalPosition.bottom = st.wp_norm_bottom
    user32.SetWindowPlacement(hwnd, ctypes.byref(wp))

    if not show:
        # 调用方要求"还原但别露面"：直接隐藏，不经过 SW_SHOW，
        # 否则窗口会闪一下再消失 —— 那一下就是肉眼看到的"关闭过程"。
        user32.ShowWindow(hwnd, SW_HIDE)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
                            | SWP_NOACTIVATE | SWP_NOREDRAW | SWP_HIDEWINDOW)
        return True
    if not getattr(st, "was_visible", True):
        # 原本是隐藏的辅助窗口，还原后必须继续隐藏，否则会散一桌面
        user32.ShowWindow(hwnd, SW_HIDE)
    elif wp.showCmd == 2:          # 原本是最小化，就还它最小化
        user32.ShowWindow(hwnd, 6)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)
    if getattr(st, "was_visible", True) and not user32.IsWindowVisible(hwnd):
        # 有些客户端（Electron 系）被隐藏过之后不认 SW_SHOW，会赖在隐藏状态里。
        # 对用户来说那就是窗口"没了"，所以再补一次 SW_RESTORE。
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    return True


def place_child(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    user32.SetWindowPos(hwnd, HWND_TOP, x, y, w, h,
                        SWP_NOACTIVATE | SWP_SHOWWINDOW)


def set_window_region(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    """把窗口裁剪成指定矩形（相对窗口左上角）。

    用来吃掉客户端自己画的标题栏 —— 那部分是画在客户区里的，
    改 WS_CAPTION 对它无效，只能靠区域裁剪。
    """
    rgn = gdi32.CreateRectRgn(int(x), int(y), int(x + w), int(y + h))
    if rgn:
        user32.SetWindowRgn(hwnd, rgn, True)


def set_child_window(hwnd: int, parent: int) -> bool:
    """把（我们自己的）窗口挂成 parent 的子窗口，用来做贴在宿主体内的突起。"""
    if not user32.IsWindow(hwnd) or not user32.IsWindow(parent):
        return False
    style = get_style(hwnd)
    style &= ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX
               | WS_MAXIMIZEBOX)
    style |= WS_CHILD | WS_VISIBLE
    set_style(hwnd, style)
    user32.SetParent(hwnd, parent)
    ok = user32.GetParent(hwnd) == parent
    if ok:
        user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 10, 10,
                            SWP_FRAMECHANGED | SWP_NOACTIVATE | SWP_SHOWWINDOW)
    return ok


def strip_frame(hwnd: int) -> None:
    """去掉标题栏和边框，让窗口内容正好铺满给定矩形（C 方案用）。

    只改样式 + 关掉 DWM 的非客户区渲染，不改变窗口的顶层身份，
    所以它依然能接收鼠标、能显示在最前。
    """
    style = get_style(hwnd)
    # 只去掉标题栏；保留 WS_THICKFRAME / WS_MAXIMIZEBOX，
    # 这样窗口四边仍能拖拉改大小，"最大化"也还能用。
    style &= ~(WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_DLGFRAME)
    style |= WS_VISIBLE | WS_THICKFRAME | WS_MAXIMIZEBOX
    set_style(hwnd, style)

    ex = get_exstyle(hwnd)
    ex &= ~(WS_EX_DLGMODALFRAME | WS_EX_CLIENTEDGE | WS_EX_WINDOWEDGE)
    ex |= WS_EX_TOOLWINDOW          # 不占任务栏 / Alt-Tab，避免"多出一个窗口"
    set_exstyle(hwnd, ex)

    # 关掉 DWM 给顶层窗口画的边框和阴影，否则会留一圈黑边
    val = ctypes.c_int(2)           # DWMNCRP_DISABLED
    try:
        dwmapi.DwmSetWindowAttribute(hwnd, 2, ctypes.byref(val), ctypes.sizeof(val))
    except OSError:
        pass

    # 异步应用框架变更：对方线程忙时不会把我们的主线程一起卡死
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
                        | SWP_NOACTIVATE | SWP_FRAMECHANGED
                        | SWP_ASYNCWINDOWPOS)


GW_HWNDPREV = 3
GW_HWNDNEXT = 2


def raise_above(hwnd: int, target: int) -> None:
    """把 hwnd 放到 target 的正上方（z 序紧邻）。

    注意 SetWindowPos 的 hWndInsertAfter 语义是"放在这个窗口**后面**"，
    所以要让 hwnd 覆盖 target，得插到 target 上面那个窗口的后面。
    """
    above = user32.GetWindow(target, GW_HWNDPREV)
    user32.SetWindowPos(hwnd, above or 0, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def is_above(hwnd: int, other: int, depth: int = 200) -> bool:
    """在 z 序里 hwnd 是否位于 other 之上。

    z 序表是从上到下的：从 hwnd 往下（GW_HWNDNEXT）找，
    先遇到 other 就说明 hwnd 在它上面。
    以前写成往上找（GW_HWNDPREV），而 other 通常就在下面，
    于是永远返回 False —— 导致"层级守护"误判、反复重摆。
    """
    cur = hwnd
    for _ in range(depth):
        nxt = user32.GetWindow(cur, GW_HWNDNEXT)
        if not nxt:
            return False
        if nxt == other:
            return True
        cur = nxt
    return False

def set_owner(hwnd: int, owner: int) -> bool:
    """把 hwnd 设成 owner 的从属窗口。

    从属窗口永远压在宿主上面、但压不住宿主上方的其它窗口 —— 正好是手柄需要的层级。
    """
    try:
        _SetWindowLongPtr(hwnd, GWLP_HWNDPARENT, owner)
        return bool(user32.GetParent(hwnd))
    except Exception:
        return False


def clear_owner(hwnd: int) -> None:
    """解除从属关系，恢复任务栏按钮。"""
    try:
        _SetWindowLongPtr(hwnd, GWLP_HWNDPARENT, 0)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
                            | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    except Exception:
        pass


def clear_window_region(hwnd: int) -> None:
    user32.SetWindowRgn(hwnd, None, True)


def place_async(hwnd: int, x: int, y: int, wpx: int, hpx: int,
                ztop: bool = False) -> None:
    """异步摆放外部窗口。

    SWP_ASYNCWINDOWPOS 会让系统把请求投递到目标线程队列，
    而不是同步 SendMessage 等它处理完 —— 对方 UI 线程忙的时候
    不会把我们的标签栏一起卡死。
    """
    flags = (SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS | SWP_NOCOPYBITS
             | SWP_SHOWWINDOW)
    hz = HWND_TOP if ztop else None
    if not ztop:
        flags |= SWP_NOZORDER
    user32.SetWindowPos(hwnd, hz, int(x), int(y), int(wpx), int(hpx), flags)


def place_sync(hwnd: int, x: int, y: int, wpx: int, hpx: int,
               ztop: bool = False) -> None:
    """同步摆放外部窗口。

    拖拽跟随时必须用同步：异步会把请求排队，对方渲染一忙就跟不上，
    看起来就是一帧一帧地追。同步调用在对方空闲时是亚毫秒级。
    """
    flags = SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOCOPYBITS
    hz = HWND_TOP if ztop else None
    if not ztop:
        flags |= SWP_NOZORDER
    user32.SetWindowPos(hwnd, hz, int(x), int(y), int(wpx), int(hpx), flags)


def show_async(hwnd: int, cmd: int = SW_SHOW) -> None:
    """异步显示/隐藏外部窗口，避免阻塞调用线程。"""
    user32.ShowWindowAsync(hwnd, cmd)


def is_hung(hwnd: int) -> bool:
    """对方窗口是否已无响应。无响应的窗口一律不碰。"""
    try:
        return bool(user32.IsHungAppWindow(hwnd))
    except Exception:
        return False


def show(hwnd: int) -> None:
    user32.ShowWindow(hwnd, SW_SHOW)
    user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def hide(hwnd: int) -> None:
    user32.ShowWindow(hwnd, SW_HIDE)


def focus_child(host: int, hwnd: int) -> bool:
    """把键盘焦点交给子窗口（跨进程，需要 AttachThreadInput）。"""
    user32.SetForegroundWindow(host)
    tid = get_tid(hwnd)
    if not tid:
        return False
    mine = kernel32.GetCurrentThreadId()
    if tid == mine:
        user32.SetFocus(hwnd)
        return True
    attached = bool(user32.AttachThreadInput(mine, tid, True))
    if not attached:
        return False
    try:
        user32.SetFocus(hwnd)
        user32.SetActiveWindow(hwnd)
    finally:
        user32.AttachThreadInput(mine, tid, False)
    # 校验
    gti = GUITHREADINFO()
    gti.cbSize = ctypes.sizeof(GUITHREADINFO)
    if user32.GetGUIThreadInfo(tid, ctypes.byref(gti)):
        return gti.hwndFocus not in (0, None)
    return False


# ---------------------------------------------------------------- 崩溃恢复日志
def journal_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "AIWindowFusion")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "journal.json")


def journal_write(states: List[AdoptionState]) -> None:
    try:
        with open(journal_path(), "w", encoding="utf-8") as f:
            json.dump([s.to_dict() for s in states], f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def journal_read() -> List[AdoptionState]:
    try:
        with open(journal_path(), "r", encoding="utf-8") as f:
            return [AdoptionState.from_dict(d) for d in json.load(f)]
    except (OSError, ValueError, TypeError):
        return []


# ---------------------------------------------------------------- 偏好
def config_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "AIWindowFusion")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "config.json")


def load_config() -> dict:
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data: dict) -> None:
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
