# -*- coding: utf-8 -*-
"""Win32 符号绑定的回归测试。

背景：用户实机报 `AttributeError: function 'GetSystemPowerStatus' not found`。
根因是把 kernel32 导出的符号误挂到 user32，且模块顶层直接访问 DLL 属性；
Linux 空桩对任何属性都返回可调用对象，把这个真实 Windows 错误完全掩盖了。

这里用 AST 静态检查 + 子进程模拟「真实 WinDLL 惰性抛错」两条线防回归。
"""
from __future__ import annotations

import ast
import pathlib
import subprocess
import sys
import textwrap

import pytest

from bichon import win32_api as W

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "bichon" / "win32_api.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)


def _decl_calls():
    """返回所有 `_decl(...)` 调用的 (dll 名, 符号名, 首参节点类型)。"""
    out = []
    for node in ast.walk(TREE):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "_decl" and len(node.args) >= 2):
            dll = node.args[0]
            sym = node.args[1]
            dll_name = dll.id if isinstance(dll, ast.Name) else None
            sym_name = sym.value if isinstance(sym, ast.Constant) else None
            out.append((dll_name, sym_name, type(node.args[0]).__name__, node.lineno))
    return out


def test_decl_never_touches_dll_attribute_directly():
    """所有绑定都必须走 `_decl(dll, "Name")`，不能在顶层写 `dll.Name`。"""
    bad = [c for c in _decl_calls() if c[2] != "Name" or c[1] is None]
    assert not bad, f"发现不受保护的 DLL 属性访问: {bad}"


def test_power_status_is_bound_to_kernel32():
    calls = [c for c in _decl_calls() if c[1] == "GetSystemPowerStatus"]
    assert len(calls) == 1, "GetSystemPowerStatus 应且只应绑定一次"
    assert calls[0][0] == "kernel32", "GetSystemPowerStatus 由 kernel32 导出，不在 user32"
    assert '_decl(user32, "GetSystemPowerStatus"' not in SRC


# 按 Windows API 真实导出位置整理的核对表（含运行时直接调用但未声明签名的符号）。
DLL_SYMBOLS = {
    "user32": frozenset("""
        AppendMenuW CreatePopupMenu CreateWindowExW DefWindowProcW DestroyMenu
        DestroyWindow DispatchMessageW EnumWindows FindWindowW GetAsyncKeyState
        GetClassNameW GetCursorPos GetDpiForWindow GetForegroundWindow
        GetMessageW GetMonitorInfoW GetSystemMetrics GetSystemMetricsForDpi
        GetWindowRect GetWindowTextLengthW IsIconic IsWindowVisible IsZoomed
        LoadCursorW MessageBoxW MonitorFromPoint MonitorFromWindow
        PostMessageW PostQuitMessage
        RegisterClassExW ReleaseCapture ScreenToClient SendMessageTimeoutW
        SetCapture SetForegroundWindow SetProcessDPIAware
        SetProcessDpiAwarenessContext SetWindowPos ShowWindow TrackPopupMenu
        TranslateMessage UpdateLayeredWindow
    """.split()),
    "gdi32": frozenset("""
        CreateCompatibleDC CreateDIBSection DeleteObject SelectObject
    """.split()),
    "kernel32": frozenset("""
        CreateMutexW GetModuleHandleW GetSystemPowerStatus
    """.split()),
    "shell32": frozenset("SHAppBarMessage".split()),
    "shcore": frozenset("GetDpiForMonitor".split()),
}


def test_every_declared_symbol_is_on_the_right_dll():
    """全量核对：46 个绑定里任何一个挂错 DLL 都会在这里失败。"""
    for dll, name, _kind, line in _decl_calls():
        assert dll in DLL_SYMBOLS, f"L{line}: 未知 DLL {dll}"
        assert name in DLL_SYMBOLS[dll], (
            f"L{line}: {name} 不属于 {dll}，请核对该 API 的真实导出位置")


def test_runtime_dll_access_in_pet_is_on_the_right_dll():
    """pet.py 里运行时直接调用的 dll.Name 也要核对归属。"""
    import re
    pet_src = (ROOT / "pet.py").read_text(encoding="utf-8")
    pat = re.compile(r"\b(user32|gdi32|shell32|kernel32|shcore)\.([A-Za-z_][A-Za-z0-9_]*)")
    bad = []
    for dll, name in pat.findall(pet_src):
        if name not in DLL_SYMBOLS.get(dll, ()):
            bad.append(f"{dll}.{name}")
    assert not bad, f"pet.py 里疑似挂错 DLL 的符号: {sorted(set(bad))}"
    assert "user32.GetSystemPowerStatus" not in pet_src


def test_all_top_level_bindings_use_safe_bind():
    """_bind 内部必须捕获 AttributeError，否则老系统缺符号仍会 import 崩。"""
    fn = next(n for n in TREE.body
              if isinstance(n, ast.FunctionDef) and n.name == "_bind")
    caught: set[str] = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.ExceptHandler):
            continue
        t = node.type
        if isinstance(t, ast.Name):
            caught.add(t.id)
        elif isinstance(t, ast.Tuple):
            caught.update(x.id for x in t.elts if isinstance(x, ast.Name))
    assert "AttributeError" in caught
    assert "OSError" in caught


def test_strict_fake_dll_missing_symbol_does_not_raise():
    """直接复现用户场景：DLL 属性访问抛 AttributeError，_decl 必须兜住。"""
    class Strict:
        def __getattr__(self, name):
            raise AttributeError(f"function '{name}' not found")

    fn = W._decl(Strict(), "NoSuchSymbol", W.wintypes.BOOL)
    assert callable(fn)
    assert fn() == 0                      # 空桩可安全调用
    assert any("NoSuchSymbol" in item for item in W.MISSING_SYMBOLS)


def test_get_power_status_outside_windows():
    if not W.IS_WINDOWS:
        assert W.get_power_status() is None


def test_exports_contain_diagnostics_and_power_status():
    assert "get_power_status" in W.__all__
    assert "MISSING_SYMBOLS" in W.__all__


@pytest.mark.skipif(W.IS_WINDOWS, reason="Windows 上无需模拟")
def test_import_module_with_a_symbol_missing_from_user32():
    """在子进程里伪造 Windows + 严格 WinDLL：即便 user32 缺某个符号，
    模块也必须能完整 import，且 GetSystemPowerStatus 不应出现在缺失列表里。"""
    script = textwrap.dedent('''
        import ctypes, sys, importlib.util
        # 先把需要的标准库载进来，再改 sys.platform，避免 shutil 去 import _winapi
        sys.platform = "win32"                      # 强制走 Windows 分支
        ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE       # Linux 上没有 WINFUNCTYPE

        class FakeFunc:
            def __init__(self, name): self.name = name
            def __call__(self, *a, **k):
                return 1 if self.name == "GetSystemPowerStatus" else 0

        class StrictDLL:
            def __init__(self, name, **kw): self.name = name
            def __getattr__(self, n):
                # 精确复现用户那台机器：user32 里没有 GetSystemPowerStatus
                if self.name == "user32" and n == "GetSystemPowerStatus":
                    raise AttributeError("function 'GetSystemPowerStatus' not found")
                return FakeFunc(n)

        ctypes.WinDLL = lambda name, **kw: StrictDLL(name, **kw)
        # 直接按文件加载，绕过 bichon/__init__.py（它会在伪 Windows 下拖入 shutil）
        spec = importlib.util.spec_from_file_location("win32_sim", r"{path}")
        W = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(W)
        assert W.IS_WINDOWS
        missing = "; ".join(W.MISSING_SYMBOLS)
        assert "GetSystemPowerStatus" not in missing, \\
            "该符号被绑到了错误的 DLL: " + missing
        assert callable(W._bind(W.kernel32, "GetSystemPowerStatus"))
        assert W.get_power_status() == (0, 0, 0)   # 假 API 成功但结构体全 0
        print("SIMULATED_WINDOWS_IMPORT_OK")
    ''').format(path=str(ROOT / "bichon" / "win32_api.py").replace("\\", "\\\\"))

    proc = subprocess.run([sys.executable, "-c", script],
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, (
        "模拟 Windows import 失败:\\n" + proc.stdout + "\\n" + proc.stderr)
    assert "SIMULATED_WINDOWS_IMPORT_OK" in proc.stdout
