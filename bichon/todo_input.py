# -*- coding: utf-8 -*-
"""可选的待办输入框。

tkinter 在这里是**可选增强**，不是硬依赖：它放在独立线程里跑并带超时，
任何 ImportError / TclError / 超时都会被吞掉并返回明确原因，由调用方
降级成『打开 todo.txt 用记事本编辑』。这样 PyInstaller 不必打包 tkinter，
也不会因为 tk 顶层窗抢焦点把分层窗口的消息循环卡死。
"""
from __future__ import annotations

import threading
from typing import Any

DEFAULT_TIMEOUT = 20.0


def ask_text(title: str = "记一条待办", prompt: str = "要办的事：",
             timeout: float = DEFAULT_TIMEOUT) -> tuple[str | None, str]:
    """返回 (输入内容, 结果说明)。内容为 None 表示应走降级路径。

    结果说明取值：ok / empty / unavailable / timeout / error
    """
    holder: dict[str, Any] = {"text": None, "root": None, "done": False}

    def _worker() -> None:
        try:
            import tkinter as tk
            from tkinter import simpledialog
            root = tk.Tk()
            holder["root"] = root
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            holder["text"] = simpledialog.askstring(title, prompt, parent=root)
        except Exception:
            holder["text"] = None
            holder["error"] = True
        finally:
            holder["done"] = True
            root = holder.get("root")
            if root is not None:
                try:
                    root.destroy()
                except Exception:
                    pass

    thread = threading.Thread(target=_worker, name="BichonTodoInput", daemon=True)
    try:
        thread.start()
    except RuntimeError:
        return None, "unavailable"
    thread.join(max(0.1, float(timeout)))

    if not holder["done"]:
        # 超时：尽力让 tk 窗口自己关掉；跨线程调用 Tk 仅作 best-effort
        root = holder.get("root")
        if root is not None:
            try:
                root.after(0, root.destroy)
            except Exception:
                pass
        return None, "timeout"
    if holder.get("error"):
        return None, "error"
    text = (holder.get("text") or "").strip()
    return (text, "ok") if text else (None, "empty")
