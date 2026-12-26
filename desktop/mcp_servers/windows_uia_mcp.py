"""Serveur MCP (Model Context Protocol) — Pilotage Windows via Windows UI Automation."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from desktop.safety_guard import SafetyGuard
from desktop.windows_controller import WindowsUIAController

mcp = MCPServer("ramuntxo-windows-uia")
_safety = SafetyGuard()
_win = WindowsUIAController(_safety)


@mcp.tool()
def windows_active_context() -> str:
    """Retourne l'application Windows active, le titre de sa fenêtre et les contrôles principaux visibles."""
    return json.dumps(_win.get_active_context(), ensure_ascii=False)


@mcp.tool()
def windows_list_windows() -> str:
    """Liste les fenêtres Windows ouvertes et visibles."""
    return json.dumps(_win.list_windows(), ensure_ascii=False)


@mcp.tool()
def windows_focus_window(title_substring: str) -> str:
    """Met au premier plan une fenêtre Windows dont le titre contient title_substring."""
    return json.dumps(_win.focus_window(title_substring), ensure_ascii=False)


@mcp.tool()
def windows_list_controls(window_title: str = "") -> str:
    """Liste les boutons, champs texte et onglets d'une fenêtre via Windows UI Automation (mots de passe masqués)."""
    return json.dumps(_win.list_controls(window_title or None), ensure_ascii=False)


@mcp.tool()
def windows_invoke_control(control_name: str, window_title: str = "") -> str:
    """Actionne un bouton ou élément Windows (avec blocage de sécurité sur les actions de validation/suppression finale)."""
    return json.dumps(_win.invoke_control(control_name, window_title or None), ensure_ascii=False)


@mcp.tool()
def windows_open_folder_or_app(target: str) -> str:
    """Ouvre un dossier courant (Bureau, Documents, Téléchargements...) ou une application Windows (Explorateur, Bloc-notes, Calculatrice)."""
    return json.dumps(_win.open_folder_or_app(target), ensure_ascii=False)


if __name__ == "__main__":
    mcp.run(transport="stdio")
