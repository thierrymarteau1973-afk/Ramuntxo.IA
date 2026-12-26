"""Serveur MCP (Model Context Protocol) — Pilotage Google Chrome via Playwright + CDP (port 9222).

Conforme aux règles absolues de sécurité Ramuntxo :
- Connexion CDP sans verrouillage du profil.
- Refus automatique des bandeaux cookies.
- Lecture épurée (résumé + détails).
- Masquage strict des champs mot de passe.
- Interdiction de cliquer automatiquement sur Envoyer/Valider/Confirmer/Payer.
- Mise en pause immédiate devant tout CAPTCHA (sans contournement ni boucle).
"""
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

from desktop.chrome_controller import ChromeCDPController
from desktop.config import RamuntxoConfig
from desktop.safety_guard import SafetyGuard

mcp = MCPServer("ramuntxo-chrome-cdp")
_cfg = RamuntxoConfig.load()
_safety = SafetyGuard()
_chrome = ChromeCDPController(_cfg, _safety)


@mcp.tool()
def chrome_status() -> str:
    """Retourne l'état actuel de Google Chrome (titre, URL, nombre de champs de formulaire, présence éventuelle d'un CAPTCHA)."""
    return json.dumps(_chrome.get_status(), ensure_ascii=False)


@mcp.tool()
def chrome_navigate(url: str) -> str:
    """Ouvre une URL dans Google Chrome (port CDP 9222), refuse automatiquement les bandeaux cookies et lit un résumé épuré."""
    return json.dumps(_chrome.navigate(url), ensure_ascii=False)


@mcp.tool()
def chrome_read_page(detailed: bool = False) -> str:
    """Lit le contenu principal épuré de la page active (sans menus, pubs ni pieds de page). detailed=True pour la lecture approfondie."""
    return json.dumps(_chrome.read_page(detailed=detailed), ensure_ascii=False)


@mcp.tool()
def chrome_inspect_form() -> str:
    """Inspecte la structure réelle du DOM (labels, champs texte, boutons). Les champs mot de passe sont toujours masqués."""
    return json.dumps(_chrome.inspect_form(), ensure_ascii=False)


@mcp.tool()
def chrome_fill_field(field_query: str, value: str) -> str:
    """Remplit un champ de formulaire par son label, placeholder ou nom, sans jamais soumettre ni toucher aux champs mot de passe."""
    return json.dumps(_chrome.fill_field(field_query, value), ensure_ascii=False)


@mcp.tool()
def chrome_click_safe(button_label: str) -> str:
    """Clique sur un élément non-final. Bloque automatiquement tout bouton Envoyer/Valider/Confirmer/Payer tant que l'utilisateur n'a pas dit 'Oui, valide'."""
    return json.dumps(_chrome.click_safe(button_label), ensure_ascii=False)


@mcp.tool()
def chrome_dismiss_cookies() -> str:
    """Refuse automatiquement les bandeaux cookies visibles sur la page active."""
    return json.dumps(_chrome.dismiss_cookies(), ensure_ascii=False)


@mcp.tool()
def chrome_detect_captcha() -> str:
    """Vérifie si une vérification humaine CAPTCHA est présente afin de mettre l'action en pause et prévenir l'utilisateur."""
    return json.dumps(_chrome.detect_captcha(), ensure_ascii=False)


if __name__ == "__main__":
    mcp.run(transport="stdio")
