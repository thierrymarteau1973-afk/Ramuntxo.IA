"""Pilotage de Windows hors navigateur via Windows UI Automation (pywinauto + Win32)."""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
from pathlib import Path
from typing import Any, Optional

from desktop.safety_guard import SafetyGuard, is_password_field, is_protected_final_action

log = logging.getLogger("ramuntxo.windows")


def _get_foreground_window_info() -> dict[str, str]:
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    title = buf.value or "Bureau Windows"

    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc_name = ""
    try:
        import win32api
        import win32con
        import win32process

        hproc = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid.value)
        try:
            exe = win32process.GetModuleFileNameEx(hproc, 0)
            proc_name = Path(exe).stem
        finally:
            win32api.CloseHandle(hproc)
    except Exception:
        proc_name = "Windows"

    return {"hwnd": str(hwnd), "title": title, "app": proc_name}


class WindowsUIAController:
    """Contrôleur Windows UI Automation avec garde-fous de confirmation et protection mots de passe."""

    def __init__(self, safety: Optional[SafetyGuard] = None) -> None:
        self.safety = safety or SafetyGuard()

    def get_active_context(self) -> dict[str, Any]:
        info = _get_foreground_window_info()
        controls_preview = []
        try:
            from pywinauto import Desktop

            win = Desktop(backend="uia").window(handle=int(info["hwnd"]))
            for ctrl in win.descendants()[:25]:
                try:
                    ctype = ctrl.element_info.control_type or ""
                    cname = (ctrl.element_info.name or "").strip()
                    if ctype in ("Button", "Edit", "TabItem", "MenuItem") and cname:
                        if is_password_field(label=cname):
                            continue
                        controls_preview.append({"type": ctype, "name": cname})
                        if len(controls_preview) >= 8:
                            break
                except Exception:
                    continue
        except Exception as exc:
            log.debug("Inspection UIA partielle : %s", exc)

        return {
            "app": info["app"],
            "title": info["title"],
            "controls_preview": controls_preview,
        }

    def list_windows(self) -> list[dict[str, str]]:
        results = []
        try:
            from pywinauto import Desktop

            for w in Desktop(backend="uia").windows():
                try:
                    title = (w.window_text() or "").strip()
                    if title and w.is_visible():
                        results.append({"title": title, "class": w.class_name()})
                except Exception:
                    continue
        except Exception as exc:
            log.warning("list_windows erreur : %s", exc)
        return results[:25]

    def focus_window(self, title_substring: str) -> dict[str, Any]:
        try:
            from pywinauto import Desktop

            q = title_substring.lower()
            for w in Desktop(backend="uia").windows():
                title = (w.window_text() or "").strip()
                if q in title.lower():
                    w.set_focus()
                    return {"ok": True, "focused": title}
            return {"ok": False, "error": f"Aucune fenêtre contenant « {title_substring} »."}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def list_controls(self, window_title: Optional[str] = None, limit: int = 30) -> dict[str, Any]:
        try:
            from pywinauto import Desktop

            if window_title:
                target = None
                q = window_title.lower()
                for w in Desktop(backend="uia").windows():
                    if q in (w.window_text() or "").lower():
                        target = w
                        break
                if target is None:
                    return {"ok": False, "error": f"Fenêtre « {window_title} » introuvable."}
            else:
                info = _get_foreground_window_info()
                target = Desktop(backend="uia").window(handle=int(info["hwnd"]))

            controls = []
            for ctrl in target.descendants():
                try:
                    ctype = ctrl.element_info.control_type or ""
                    cname = (ctrl.element_info.name or "").strip()
                    if ctype in ("Button", "Edit", "Document", "ListItem", "TreeItem", "MenuItem", "TabItem") and cname:
                        if is_password_field(label=cname):
                            controls.append({"type": ctype, "name": "[CHAMP MOT DE PASSE PROTÉGÉ]"})
                        else:
                            controls.append({"type": ctype, "name": cname})
                        if len(controls) >= limit:
                            break
                except Exception:
                    continue
            return {"ok": True, "window": target.window_text(), "controls": controls}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def invoke_control(self, control_name: str, window_title: Optional[str] = None, confirmation_token: str = "") -> dict[str, Any]:
        if is_protected_final_action(control_name):
            if not confirmation_token or not self.safety.consume_approved_token(confirmation_token):
                pending = self.safety.create_pending(
                    action_type="windows_invoke",
                    description=f"actionner le bouton Windows « {control_name} »",
                    target_label=control_name,
                    callback=lambda: self.invoke_control(control_name, window_title, pending.token),
                )
                return {
                    "ok": False,
                    "requires_confirmation": True,
                    "confirmation_token": pending.token,
                    "readback": pending.build_readback_french(),
                }
        try:
            from pywinauto import Desktop

            if window_title:
                target = None
                for w in Desktop(backend="uia").windows():
                    if window_title.lower() in (w.window_text() or "").lower():
                        target = w
                        break
                if target is None:
                    return {"ok": False, "error": f"Fenêtre « {window_title} » introuvable."}
            else:
                info = _get_foreground_window_info()
                target = Desktop(backend="uia").window(handle=int(info["hwnd"]))

            q = control_name.lower()
            for ctrl in target.descendants():
                try:
                    cname = (ctrl.element_info.name or "").strip()
                    if q in cname.lower():
                        ctrl.click_input()
                        return {"ok": True, "invoked": cname, "window": target.window_text()}
                except Exception:
                    continue
            return {"ok": False, "error": f"Contrôle « {control_name} » introuvable."}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_folder_or_app(self, target: str) -> dict[str, Any]:
        """Ouvre un dossier courant ou une application Windows simple."""
        norm = target.strip().lower()
        home = Path.home()
        shortcuts = {
            "bureau": home / "Desktop",
            "desktop": home / "Desktop",
            "documents": home / "Documents",
            "telechargements": home / "Downloads",
            "téléchargements": home / "Downloads",
            "images": home / "Pictures",
            "musique": home / "Music",
            "explorateur": "explorer.exe",
            "bloc-notes": "notepad.exe",
            "bloc notes": "notepad.exe",
            "notepad": "notepad.exe",
            "calculatrice": "calc.exe",
        }
        resolved = shortcuts.get(norm)
        try:
            if isinstance(resolved, Path):
                os.startfile(str(resolved))
                return {"ok": True, "opened": str(resolved)}
            elif isinstance(resolved, str):
                subprocess.Popen([resolved])
                return {"ok": True, "opened": resolved}
            elif Path(target).exists():
                os.startfile(target)
                return {"ok": True, "opened": target}
            return {"ok": False, "error": f"Cible Windows inconnue : {target}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
