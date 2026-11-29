# -*- coding: utf-8 -*-
"""用原生分层窗口画一个白色小突起（真正带抗锯齿的圆角胶囊）。

做法：
    窗口加 WS_EX_LAYERED，自己准备一块 32 位 DIB（自上而下），
    用 GDI 画出白色胶囊和文字，再按几何算出每个像素的覆盖率写进 alpha 通道，
    RGB 按 alpha 预乘，最后 UpdateLayeredWindow 一次性贴上去。

    这样窗口形状完全由像素决定，不存在"透明色键不生效"的问题。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

import win32 as w

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32 = w.user32

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", wt.BYTE), ("BlendFlags", wt.BYTE),
                ("SourceConstantAlpha", wt.BYTE), ("AlphaFormat", wt.BYTE)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.CreateSolidBrush.argtypes = [wt.COLORREF]
gdi32.CreateSolidBrush.restype = wt.HBRUSH
gdi32.RoundRect.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                            ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.SetBkMode.argtypes = [wt.HDC, ctypes.c_int]
gdi32.SetTextColor.argtypes = [wt.HDC, wt.COLORREF]
gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]
gdi32.CreateFontW.restype = wt.HFONT
gdi32.GetTextExtentPoint32W.argtypes = [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                        ctypes.POINTER(wt.SIZE)]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT),
                                       ctypes.POINTER(wt.SIZE), wt.HDC,
                                       ctypes.POINTER(wt.POINT), wt.COLORREF,
                                       ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
user32.DrawTextW.argtypes = [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                             ctypes.POINTER(wt.RECT), wt.UINT]
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]


def _coverage(x: float, y: float, w0: float, h0: float, r: float) -> float:
    """点到圆角矩形内部的有符号距离 → 0..1 覆盖率。"""
    cx = min(max(x, r), w0 - r)
    cy = min(max(y, r), h0 - r)
    dx = x - cx
    dy = y - cy
    d = (dx * dx + dy * dy) ** 0.5
    return max(0.0, min(1.0, r - d + 0.5))


def paint(hwnd: int, width: int, height: int, text: str,
          ink=(28, 28, 34), radius: int = 8,
          font_name: str = "Segoe UI", font_px: int = -12) -> None:
    """把窗口画成一颗白色胶囊，上面写 text。"""
    if isinstance(ink, str):
        h = ink.lstrip("#")
        ink = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    bits = ctypes.c_void_p()
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width
    bi.bmiHeader.biHeight = -height
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0
    hbm = gdi32.CreateDIBSection(hdc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not hbm or not bits.value:
        gdi32.DeleteDC(hdc)
        user32.ReleaseDC(0, hdc_screen)
        return
    old = gdi32.SelectObject(hdc, hbm)
    brush = None
    font = None
    try:
        # 整块先清成透明黑
        ctypes.memset(bits, 0, width * height * 4)
        # 先铺一圈描边，保证在白色标题栏上也能看见
        border = gdi32.CreateSolidBrush(0x00FFFFFF)      # 白边
        gdi32.SelectObject(hdc, border)
        gdi32.RoundRect(hdc, 0, 0, width, height, radius * 2, radius * 2)
        gdi32.DeleteObject(border)
        # 白色胶囊（内缩 1px 露出描边）
        brush = gdi32.CreateSolidBrush(0x00FFFFFF)
        gdi32.SelectObject(hdc, brush)
        gdi32.RoundRect(hdc, 1, 1, width - 1, height - 1,
                        (radius - 1) * 2, (radius - 1) * 2)
        # 文字
        font = gdi32.CreateFontW(font_px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0,
                                 font_name)
        gdi32.SelectObject(hdc, font)
        gdi32.SetBkMode(hdc, 1)
        gdi32.SetTextColor(hdc, ink[0] | (ink[1] << 8) | (ink[2] << 16))
        sz = wt.SIZE()
        gdi32.GetTextExtentPoint32W(hdc, text, len(text), ctypes.byref(sz))
        tx = (width - sz.cx) // 2
        ty = (height - sz.cy) // 2
        rc = wt.RECT(tx, ty, width, height)
        user32.DrawTextW(hdc, text, len(text), ctypes.byref(rc),
                         0x00000000 | 0x00000001)   # LEFT | VCENTER
        # 写 alpha：几何覆盖率 + 预乘
        raw = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        for yy in range(height):
            for xx in range(width):
                cov = _coverage(xx + 0.5, yy + 0.5, width, height, radius)
                a = int(cov * 255 + 0.5)
                i = (yy * width + xx) * 4
                if a <= 0:
                    raw[i] = raw[i + 1] = raw[i + 2] = raw[i + 3] = 0
                else:
                    raw[i + 3] = a
                    for k in range(3):
                        raw[i + k] = (raw[i + k] * a) // 255
        # 贴上去
        r = w.rect_of(hwnd)
        pt_dst = wt.POINT(r.left, r.top)
        size = wt.SIZE(width, height)
        pt_src = wt.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(pt_dst),
                                   ctypes.byref(size), hdc, ctypes.byref(pt_src),
                                   0, ctypes.byref(blend), ULW_ALPHA)
    finally:
        if font:
            gdi32.DeleteObject(font)
        if brush:
            gdi32.DeleteObject(brush)
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(hbm)
        gdi32.DeleteDC(hdc)
        user32.ReleaseDC(0, hdc_screen)


def make_layered(hwnd: int) -> None:
    """打开 WS_EX_LAYERED（UpdateLayeredWindow 的前提）。"""
    ex = w.get_exstyle(hwnd)
    w.set_exstyle(hwnd, ex | 0x00080000)


def paint_strip(hwnd: int, width: int, height: int, segments,
                radius: int = 9, font_name: str = "Segoe UI", font_px: int = -12):
    """把窗口画成一条标签栏。segments = [(x0, x1, label, is_active), ...]"""
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    bits = ctypes.c_void_p()
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width
    bi.bmiHeader.biHeight = -height
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0
    hbm = gdi32.CreateDIBSection(hdc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not hbm or not bits.value:
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen); return
    old = gdi32.SelectObject(hdc, hbm)
    br = fn = None
    try:
        ctypes.memset(bits, 0, width * height * 4)
        br = gdi32.CreateSolidBrush(0x00FFFFFF)          # 白边
        gdi32.SelectObject(hdc, br)
        gdi32.RoundRect(hdc, 0, 0, width, height, radius * 2, radius * 2)
        gdi32.DeleteObject(br); br = None
        br = gdi32.CreateSolidBrush(0x00FFFFFF)          # 底
        gdi32.SelectObject(hdc, br)
        gdi32.RoundRect(hdc, 1, 1, width - 1, height - 1,
                        (radius - 1) * 2, (radius - 1) * 2)
        gdi32.DeleteObject(br); br = None
        fn = gdi32.CreateFontW(font_px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, font_name)
        gdi32.SelectObject(hdc, fn)
        gdi32.SetBkMode(hdc, 1)
        for seg in segments:
            x0, x1, label, active, close_x = seg[0], seg[1], seg[2], seg[3], seg[4]
            is_plus = len(seg) > 5 and seg[5]
            if active:
                br = gdi32.CreateSolidBrush(0x00F0E8DE)  # 选中：浅灰蓝底
                gdi32.SelectObject(hdc, br)
                gdi32.RoundRect(hdc, int(x0) + 2, 3, int(x1) - 2, height - 3, 12, 12)
                gdi32.DeleteObject(br); br = None
            gdi32.SetTextColor(hdc, 0x00141418 if active else 0x00505058)
            rc = wt.RECT(int(x0), 0, int(x1) - (18 if close_x else 0), height)
            user32.DrawTextW(hdc, label, len(label), ctypes.byref(rc),
                             0x00000001 | 0x00000004 | 0x00000020)
            if is_plus:
                gdi32.SetTextColor(hdc, 0x00303038)
                rcp = wt.RECT(int(x0), 0, int(x1), height)
                user32.DrawTextW(hdc, "+", 1, ctypes.byref(rcp),
                                 0x00000001 | 0x00000004 | 0x00000020)
                continue
            if close_x:
                gdi32.SetTextColor(hdc, 0x00808088)
                rc2 = wt.RECT(int(close_x) - 9, 0, int(close_x) + 9, height)
                user32.DrawTextW(hdc, "\u00d7", 1, ctypes.byref(rc2),
                                 0x00000001 | 0x00000004 | 0x00000020)  # CENTER|VCENTER|SINGLELINE
        raw = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        for yy in range(height):
            for xx in range(width):
                cov = _coverage(xx + 0.5, yy + 0.5, width, height, radius)
                a = int(cov * 255 + 0.5)
                i = (yy * width + xx) * 4
                if a <= 0:
                    raw[i] = raw[i+1] = raw[i+2] = raw[i+3] = 0
                else:
                    raw[i+3] = a
                    for k in range(3):
                        raw[i+k] = (raw[i+k] * a) // 255
        r = w.rect_of(hwnd)
        pt_dst = wt.POINT(r.left, r.top); size = wt.SIZE(width, height)
        pt_src = wt.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(pt_dst),
                                   ctypes.byref(size), hdc, ctypes.byref(pt_src),
                                   0, ctypes.byref(blend), ULW_ALPHA)
    finally:
        if fn: gdi32.DeleteObject(fn)
        if br: gdi32.DeleteObject(br)
        gdi32.SelectObject(hdc, old); gdi32.DeleteObject(hbm)
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen)


def measure_text(text: str, font_name: str = "Segoe UI", font_px: int = -12) -> int:
    """用 GDI 量文字宽度，替代 Tk 的 font.measure。"""
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return len(text) * 7
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    fn = gdi32.CreateFontW(font_px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, font_name)
    old = gdi32.SelectObject(hdc, fn)
    sz = wt.SIZE()
    gdi32.GetTextExtentPoint32W(hdc, text, len(text), ctypes.byref(sz))
    gdi32.SelectObject(hdc, old)
    gdi32.DeleteObject(fn)
    gdi32.DeleteDC(hdc)
    user32.ReleaseDC(0, hdc_screen)
    return int(sz.cx)


def paint_box(hwnd: int, width: int, height: int, radius: int = 5,
              fill=(0x35, 0x35, 0x3F), border=(0x5B, 0x8C, 0xFF)) -> None:
    """画一个圆角小方块（手柄）。"""
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    bits = ctypes.c_void_p()
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width; bi.bmiHeader.biHeight = -height
    bi.bmiHeader.biPlanes = 1; bi.bmiHeader.biBitCount = 32; bi.bmiHeader.biCompression = 0
    hbm = gdi32.CreateDIBSection(hdc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not hbm or not bits.value:
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen); return
    old = gdi32.SelectObject(hdc, hbm)
    br = None
    try:
        ctypes.memset(bits, 0, width * height * 4)
        br = gdi32.CreateSolidBrush(border[2] | (border[1] << 8) | (border[0] << 16))
        gdi32.SelectObject(hdc, br)
        gdi32.RoundRect(hdc, 0, 0, width, height, radius * 2, radius * 2)
        gdi32.DeleteObject(br); br = None
        br = gdi32.CreateSolidBrush(fill[2] | (fill[1] << 8) | (fill[0] << 16))
        gdi32.SelectObject(hdc, br)
        gdi32.RoundRect(hdc, 2, 2, width - 2, height - 2, radius * 2, radius * 2)
        raw = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        for yy in range(height):
            for xx in range(width):
                cov = _coverage(xx + 0.5, yy + 0.5, width, height, radius)
                a = int(cov * 255 + 0.5)
                i = (yy * width + xx) * 4
                if a <= 0:
                    raw[i] = raw[i+1] = raw[i+2] = raw[i+3] = 0
                else:
                    raw[i+3] = a
                    for k in range(3):
                        raw[i+k] = (raw[i+k] * a) // 255
        r = w.rect_of(hwnd)
        pt_dst = wt.POINT(r.left, r.top); size = wt.SIZE(width, height); pt_src = wt.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(pt_dst),
                                   ctypes.byref(size), hdc, ctypes.byref(pt_src), 0,
                                   ctypes.byref(blend), ULW_ALPHA)
    finally:
        if br: gdi32.DeleteObject(br)
        gdi32.SelectObject(hdc, old); gdi32.DeleteObject(hbm)
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen)


def paint_list(hwnd: int, width: int, height: int, rows, radius: int = 8,
               row_h: int = 24, pad: int = 5) -> None:
    """白底下拉列表：每行一句文字。"""
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    bits = ctypes.c_void_p()
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width; bi.bmiHeader.biHeight = -height
    bi.bmiHeader.biPlanes = 1; bi.bmiHeader.biBitCount = 32; bi.bmiHeader.biCompression = 0
    hbm = gdi32.CreateDIBSection(hdc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not hbm or not bits.value:
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen); return
    old = gdi32.SelectObject(hdc, hbm)
    br = fn = None
    try:
        ctypes.memset(bits, 0, width * height * 4)
        br = gdi32.CreateSolidBrush(0x00FFFFFF)
        gdi32.SelectObject(hdc, br)
        gdi32.RoundRect(hdc, 0, 0, width, height, radius * 2, radius * 2)
        gdi32.DeleteObject(br); br = None
        br = gdi32.CreateSolidBrush(0x00FFFFFF)
        gdi32.SelectObject(hdc, br)
        gdi32.RoundRect(hdc, 1, 1, width - 1, height - 1,
                        (radius - 1) * 2, (radius - 1) * 2)
        fn = gdi32.CreateFontW(-13, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
        gdi32.SelectObject(hdc, fn)
        gdi32.SetBkMode(hdc, 1)
        for i, text in enumerate(rows):
            gdi32.SetTextColor(hdc, 0x00202028)
            rc = wt.RECT(pad + 8, pad + i * row_h, width - 8, pad + (i + 1) * row_h)
            user32.DrawTextW(hdc, text, len(text), ctypes.byref(rc),
                             0x00000000 | 0x00000004 | 0x00000020 | 0x00002000)
        raw = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        for yy in range(height):
            for xx in range(width):
                cov = _coverage(xx + 0.5, yy + 0.5, width, height, radius)
                a = int(cov * 255 + 0.5)
                i = (yy * width + xx) * 4
                if a <= 0:
                    raw[i] = raw[i+1] = raw[i+2] = raw[i+3] = 0
                else:
                    raw[i+3] = a
                    for k in range(3):
                        raw[i+k] = (raw[i+k] * a) // 255
        r = w.rect_of(hwnd)
        pt_dst = wt.POINT(r.left, r.top); size = wt.SIZE(width, height); pt_src = wt.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(pt_dst),
                                   ctypes.byref(size), hdc, ctypes.byref(pt_src), 0,
                                   ctypes.byref(blend), ULW_ALPHA)
    finally:
        if fn: gdi32.DeleteObject(fn)
        if br: gdi32.DeleteObject(br)
        gdi32.SelectObject(hdc, old); gdi32.DeleteObject(hbm)
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen)


def paint_alpha(hwnd: int, width: int, height: int, alpha: int = 1) -> None:
    """铺一层几乎全透明的白色。alpha=1 肉眼不可见，但仍能被鼠标命中。"""
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    bits = ctypes.c_void_p()
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width; bi.bmiHeader.biHeight = -height
    bi.bmiHeader.biPlanes = 1; bi.bmiHeader.biBitCount = 32; bi.bmiHeader.biCompression = 0
    hbm = gdi32.CreateDIBSection(hdc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not hbm or not bits.value:
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen); return
    old = gdi32.SelectObject(hdc, hbm)
    try:
        a = max(1, min(255, int(alpha)))
        raw = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        for i in range(0, width * height * 4, 4):
            raw[i] = a; raw[i+1] = a; raw[i+2] = a; raw[i+3] = a
        r = w.rect_of(hwnd)
        pt_dst = wt.POINT(r.left, r.top); size = wt.SIZE(width, height); pt_src = wt.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(pt_dst),
                                   ctypes.byref(size), hdc, ctypes.byref(pt_src), 0,
                                   ctypes.byref(blend), ULW_ALPHA)
    finally:
        gdi32.SelectObject(hdc, old); gdi32.DeleteObject(hbm)
        gdi32.DeleteDC(hdc); user32.ReleaseDC(0, hdc_screen)
