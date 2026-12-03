# -*- coding: utf-8 -*-
"""Win32 常量、结构体与函数签名。

Windows 上加载真实 DLL；其它平台提供同名的空桩，使 pet.py 与所有纯逻辑
模块可以在 Linux CI 里被 import、被单测。所有 `* ` 名字与旧版逐字一致，
pet.py 只需一句 `from bichon.win32_api import *` 即可保持原有引用不变。
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

# ---------------------------------------------------------------- 常量
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST_FLAGS = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE

try:
    HWND_TOPMOST = wintypes.HWND(-1)
    HWND_NOTOPMOST = wintypes.HWND(-2)
    HWND_BOTTOM = wintypes.HWND(1)
except (TypeError, ValueError, OverflowError):
    HWND_TOPMOST = wintypes.HWND(0)
    HWND_NOTOPMOST = wintypes.HWND(0)
    HWND_BOTTOM = wintypes.HWND(0)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0x00000000
DIB_RGB_COLORS = 0
SRCCOPY = 0x00CC0020

HTTRANSPARENT = -1
HTCLIENT = 1

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_NCHITTEST = 0x0084
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_RBUTTONUP = 0x0205
WM_NULL = 0x0000
WM_APP = 0x8000
WM_APP_SHOW = WM_APP + 1        # 单实例：唤起已有窗口

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_POPUP = 0x00000010
TPM_LEFTBUTTON = 0x0000
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02

SM_CXSCREEN = 0
SM_CYSCREEN = 1
MONITOR_DEFAULTTONEAREST = 2
ERROR_ALREADY_EXISTS = 183
SW_HIDE = 0
SW_SHOW = 5
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

LRESULT = ctypes.c_longlong
if IS_WINDOWS:
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                                 wintypes.WPARAM, wintypes.LPARAM)
else:
    WNDPROC = ctypes.CFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                               wintypes.WPARAM, wintypes.LPARAM)


# ---------------------------------------------------------------- 结构体
class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class AppBarData(ctypes.Structure):
    """APPBARDATA，只用它问任务栏在屏幕哪一边占了多少（SHAppBarMessage）。"""
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uCallbackMessage", wintypes.UINT),
        ("uEdge", wintypes.UINT),
        ("rc", wintypes.RECT),
        ("lParam", wintypes.LPARAM),
    ]


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


# ---------------------------------------------------------------- DLL 与桩
class _NullFunc:
    """非 Windows 平台上的无害可调用桩：任何调用返回 0，允许设置签名属性。"""

    def __call__(self, *args, **kwargs):
        return 0

    def __getattr__(self, name):
        return _NullFunc()


class _NullAPI:
    def __getattr__(self, name):
        return _NullFunc()


if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
    except OSError:
        shcore = _NullAPI()
else:
    user32 = gdi32 = shell32 = kernel32 = shcore = _NullAPI()


# 记录系统里实际缺失的符号，供启动日志诊断；绝不因缺符号让 import 崩掉。
MISSING_SYMBOLS: list[str] = []


def _bind(dll, name: str):
    """安全取得 DLL 符号。

    ctypes.WinDLL 的 __getattr__ 是惰性的：访问一个不存在的导出会直接抛
    AttributeError。若把这种访问写在模块顶层，整个程序就起不来（v3.0.1
    踩过：把 kernel32 的 GetSystemPowerStatus 误挂到 user32 上）。
    这里统一兜底，缺符号只记录并返回一个空桩。
    """
    try:
        return getattr(dll, name)
    except (AttributeError, OSError) as exc:
        entry = f"{name}: {type(exc).__name__}: {exc}"
        if entry not in MISSING_SYMBOLS:
            MISSING_SYMBOLS.append(entry)
        return _NullFunc()


def _decl(dll, name: str, restype=None, argtypes=None):
    """按名字绑定并声明签名；任何系统缺该符号都不影响模块导入。"""
    fn = _bind(dll, name)
    try:
        if restype is not None:
            fn.restype = restype
        if argtypes is not None:
            fn.argtypes = argtypes
    except (AttributeError, TypeError, ValueError):
        pass
    return fn


# --- 原版签名，逐字保留 ---
_decl(user32, "MonitorFromPoint", wintypes.HMONITOR, [wintypes.POINT, wintypes.DWORD])
_decl(user32, "MonitorFromWindow", wintypes.HMONITOR, [wintypes.HWND, wintypes.DWORD])
_decl(user32, "GetMonitorInfoW", wintypes.BOOL, [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)])
_decl(user32, "CreateWindowExW", wintypes.HWND, [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
])
_decl(user32, "DefWindowProcW", LRESULT, [wintypes.HWND, wintypes.UINT,
                                       wintypes.WPARAM, wintypes.LPARAM])
_decl(user32, "UpdateLayeredWindow", wintypes.BOOL, [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
    wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
    ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
])
_decl(gdi32, "CreateDIBSection", wintypes.HBITMAP, [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
])
_decl(gdi32, "CreateCompatibleDC", wintypes.HDC, [wintypes.HDC])
_decl(gdi32, "SelectObject", wintypes.HANDLE, [wintypes.HDC, wintypes.HANDLE])
_decl(gdi32, "DeleteObject", None, [wintypes.HANDLE])
_decl(user32, "CreatePopupMenu", wintypes.HMENU)
_decl(user32, "LoadCursorW", wintypes.HANDLE, [wintypes.HINSTANCE, ctypes.c_void_p])
_decl(user32, "TrackPopupMenu", ctypes.c_int, [wintypes.HMENU, wintypes.UINT,
                                            ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                            wintypes.HWND, ctypes.c_void_p])
_decl(user32, "AppendMenuW", wintypes.BOOL, [wintypes.HMENU, wintypes.UINT,
                                          ctypes.c_size_t, wintypes.LPCWSTR])
_decl(user32, "SetWindowPos", wintypes.BOOL, [wintypes.HWND, wintypes.HWND,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, wintypes.UINT])
_decl(user32, "PostMessageW", wintypes.BOOL, [wintypes.HWND, wintypes.UINT,
                                           wintypes.WPARAM, wintypes.LPARAM])
_decl(user32, "GetClassNameW", None, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int])
_decl(user32, "GetWindowTextLengthW", None, [wintypes.HWND])
_decl(user32, "IsWindowVisible", None, [wintypes.HWND])
_decl(user32, "IsIconic", None, [wintypes.HWND])
_decl(user32, "GetWindowRect", None, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)])
_decl(user32, "SetForegroundWindow", None, [wintypes.HWND])
_decl(user32, "SetCapture", None, [wintypes.HWND])
_decl(user32, "ScreenToClient", None, [wintypes.HWND, ctypes.POINTER(wintypes.POINT)])
_decl(user32, "GetCursorPos", None, [ctypes.POINTER(wintypes.POINT)])
_decl(user32, "GetAsyncKeyState", None, [ctypes.c_int])
_decl(user32, "EnumWindows", wintypes.BOOL, [ctypes.c_void_p, wintypes.LPARAM])
_decl(user32, "GetSystemMetrics", ctypes.c_int)
_decl(kernel32, "GetModuleHandleW", wintypes.HMODULE, [wintypes.LPCWSTR])

# --- v3 新增签名（全部可选，老系统缺符号也不影响启动） ---
_decl(user32, "SetProcessDpiAwarenessContext", wintypes.BOOL, [ctypes.c_void_p])
_decl(user32, "SetProcessDPIAware", wintypes.BOOL)
_decl(user32, "GetDpiForWindow", wintypes.UINT, [wintypes.HWND])
_decl(user32, "GetSystemMetricsForDpi", ctypes.c_int, [ctypes.c_int, wintypes.UINT])
_decl(shcore, "GetDpiForMonitor", ctypes.c_long,
      [wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT),
       ctypes.POINTER(wintypes.UINT)])
_decl(user32, "FindWindowW", wintypes.HWND, [wintypes.LPCWSTR, wintypes.LPCWSTR])
_decl(user32, "SendMessageTimeoutW", wintypes.LPARAM,
      [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
       wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)])
_decl(user32, "ShowWindow", wintypes.BOOL, [wintypes.HWND, ctypes.c_int])
_decl(user32, "GetForegroundWindow", wintypes.HWND)
_decl(user32, "DestroyWindow", wintypes.BOOL, [wintypes.HWND])
_decl(user32, "DestroyMenu", wintypes.BOOL, [wintypes.HMENU])
_decl(user32, "RegisterClassExW", getattr(wintypes, "ATOM", wintypes.WORD),
      [ctypes.POINTER(WNDCLASSEXW)])
_decl(user32, "GetMessageW", wintypes.BOOL,
      [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT])
_decl(user32, "TranslateMessage", wintypes.BOOL, [ctypes.POINTER(wintypes.MSG)])
_decl(user32, "DispatchMessageW", LRESULT, [ctypes.POINTER(wintypes.MSG)])
_decl(user32, "PostQuitMessage", None, [ctypes.c_int])
_decl(user32, "ReleaseCapture", wintypes.BOOL)
_decl(kernel32, "GetSystemPowerStatus", wintypes.BOOL,
      [ctypes.POINTER(SYSTEM_POWER_STATUS)])

HINST = _bind(kernel32, "GetModuleHandleW")(None)


# ---------------------------------------------------------------- 高层辅助
def set_dpi_awareness() -> str:
    """按系统能力逐级开启 Per-Monitor V2，返回实际生效的方式。

    旧版直接把 Python int -4 传给期望指针的 API，在 x64 下会被零扩展成
    0x00000000FFFFFFFC 而失效；这里显式转成 c_void_p。
    """
    if not IS_WINDOWS:
        return "non-windows"
    try:
        if user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)):
            return "PerMonitorV2"
    except (AttributeError, OSError, ctypes.ArgumentError):
        pass
    try:
        if user32.SetProcessDPIAware():
            return "SystemDPIAware"
    except (AttributeError, OSError, ctypes.ArgumentError):
        pass
    return "none"


def wake_existing_window(class_name: str = "BichonPetWnd",
                         title: str = "比熊桌宠") -> bool:
    """第二次启动时向已有窗口发一条 WM_APP_SHOW，让它置前并叫一声。"""
    if not IS_WINDOWS:
        return False
    try:
        hwnd = user32.FindWindowW(class_name, title)
        if not hwnd:
            return False
        res = ctypes.c_size_t(0)
        user32.SendMessageTimeoutW(hwnd, WM_APP_SHOW, 0, 0, 0x0002, 1000,
                                   ctypes.byref(res))
        user32.SetForegroundWindow(hwnd)
        return True
    except (AttributeError, OSError, ctypes.ArgumentError):
        return False


def get_dpi_for_monitor(point: wintypes.POINT) -> int:
    """光标所在显示器的 DPI；取不到时回退 96。"""
    if not IS_WINDOWS:
        return 96
    try:
        hmon = user32.MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST)
        dx, dy = wintypes.UINT(0), wintypes.UINT(0)
        if hmon and shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dx),
                                            ctypes.byref(dy)) == 0:
            return int(dx.value or 96)
    except (AttributeError, OSError, ctypes.ArgumentError, ValueError):
        pass
    return 96


def screen_metrics(dpi: int = 96) -> tuple[int, int]:
    """优先按 DPI 取屏幕尺寸，老系统回退 GetSystemMetrics。"""
    if not IS_WINDOWS:
        return 0, 0
    if dpi and dpi != 96:
        try:
            w = user32.GetSystemMetricsForDpi(SM_CXSCREEN, dpi)
            h = user32.GetSystemMetricsForDpi(SM_CYSCREEN, dpi)
            if w > 0 and h > 0:
                return int(w), int(h)
        except (AttributeError, OSError, ctypes.ArgumentError):
            pass
    return int(user32.GetSystemMetrics(SM_CXSCREEN)), int(user32.GetSystemMetrics(SM_CYSCREEN))


def get_power_status():
    """返回 (ACLineStatus, BatteryFlag, BatteryLifePercent)，不支持/失败返回 None。

    GetSystemPowerStatus 由 **kernel32.dll** 导出，user32.dll 里没有这个符号。
    v3.0.1 误挂在 user32 上，导致模块 import 阶段抛 AttributeError、程序起不来；
    而更早的原版虽然也挂在 user32，但因为在运行时 try/except 里被吞掉，
    电量检测一直是静默失效的。这里统一收口，两个问题一起修掉。
    """
    if not IS_WINDOWS:
        return None
    try:
        st = SYSTEM_POWER_STATUS()
        fn = _bind(kernel32, "GetSystemPowerStatus")
        if not fn(ctypes.byref(st)):
            return None
        return int(st.ACLineStatus), int(st.BatteryFlag), int(st.BatteryLifePercent)
    except Exception:
        return None


# 显式导出表：方便审计本模块向外暴露了哪些名字，也便于静态检查与单测。
__all__ = [
    "IS_WINDOWS", "HWND_TOPMOST", "HWND_NOTOPMOST", "HWND_BOTTOM",
    "WNDPROC", "LRESULT",
    "user32", "gdi32", "shell32", "kernel32", "shcore", "HINST",
    "WS_POPUP", "WS_EX_LAYERED", "WS_EX_TOOLWINDOW", "WS_EX_TOPMOST",
    "WS_EX_TRANSPARENT", "WS_EX_NOACTIVATE", "WS_EX_TOPMOST_FLAGS",
    "SWP_NOSIZE", "SWP_NOMOVE", "SWP_NOZORDER", "SWP_NOACTIVATE",
    "ULW_ALPHA", "AC_SRC_OVER", "AC_SRC_ALPHA", "BI_RGB", "DIB_RGB_COLORS",
    "SRCCOPY", "HTTRANSPARENT", "HTCLIENT",
    "WM_DESTROY", "WM_CLOSE", "WM_NCHITTEST", "WM_LBUTTONDOWN",
    "WM_LBUTTONUP", "WM_MOUSEMOVE", "WM_RBUTTONUP", "WM_NULL", "WM_APP",
    "WM_APP_SHOW", "MF_STRING", "MF_SEPARATOR", "MF_POPUP",
    "TPM_LEFTBUTTON", "TPM_RIGHTBUTTON", "TPM_RETURNCMD", "TPM_NONOTIFY",
    "VK_LBUTTON", "VK_RBUTTON", "SM_CXSCREEN", "SM_CYSCREEN",
    "MONITOR_DEFAULTTONEAREST", "ERROR_ALREADY_EXISTS", "SW_HIDE", "SW_SHOW",
    "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2",
    "WNDCLASSEXW", "BITMAPINFOHEADER", "BITMAPINFO", "BLENDFUNCTION",
    "AppBarData", "SYSTEM_POWER_STATUS", "MONITORINFO",
    "set_dpi_awareness", "wake_existing_window", "get_dpi_for_monitor",
    "screen_metrics", "get_power_status", "MISSING_SYMBOLS",
]
