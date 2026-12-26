"""Moteur de substitution complète du clavier et de la souris par la voix (Windows).

Permet à une personne aveugle ou malvoyante de piloter l'intégralité de son PC sans clavier ni souris :
- Navigation par touches matérielles Win32 (Tab, Flèches, Entrée, Échap, Onglets, Page Haut/Bas, Copier/Coller, Volume...)
- Lecture vocale immédiate de l'élément qui vient de recevoir le focus (façon lecteur d'écran)
- Dictée universelle Unicode dans n'importe quelle application Windows (avec ponctuation vocale)
- Liste numérotée des éléments cliquables ("1 : ...", "2 : ...") + "Clique sur 2"
- Molette souris vocale ("Descends", "Monte")
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import re
import time
from typing import Any, Optional

from desktop.chrome_controller import ChromeCDPController
from desktop.safety_guard import SafetyGuard, is_password_field, is_protected_final_action
from desktop.windows_controller import WindowsUIAController, _get_foreground_window_info

log = logging.getLogger("ramuntxo.pccontrol")

# Codes touches virtuelles Win32
VK = {
    "BACKSPACE": 0x08,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "SHIFT": 0x10,
    "CTRL": 0x11,
    "ALT": 0x12,
    "ESC": 0x1B,
    "SPACE": 0x20,
    "PGUP": 0x21,
    "PGDN": 0x22,
    "END": 0x23,
    "HOME": 0x24,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "DELETE": 0x2E,
    "LWIN": 0x5B,
    "F5": 0x74,
    "F4": 0x73,
    "VOL_MUTE": 0xAD,
    "VOL_DOWN": 0xAE,
    "VOL_UP": 0xAF,
    "A": 0x41,
    "C": 0x43,
    "D": 0x44,
    "F": 0x46,
    "S": 0x53,
    "T": 0x54,
    "V": 0x56,
    "W": 0x57,
    "X": 0x58,
    "Y": 0x59,
    "Z": 0x5A,
}

KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120


def send_hotkey(*keys: str) -> None:
    """Envoie une touche ou une combinaison de touches Win32 fiable dans la fenêtre active."""
    user32 = ctypes.windll.user32
    codes = [VK[k.upper()] for k in keys]
    for code in codes:
        user32.keybd_event(code, 0, 0, 0)
        time.sleep(0.015)
    for code in reversed(codes):
        user32.keybd_event(code, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.015)


def scroll_mouse(clicks: int) -> None:
    """Fait défiler la fenêtre active (positif = haut, négatif = bas)."""
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(clicks * WHEEL_DELTA), 0)


def format_french_dictation(text: str) -> str:
    """Convertit les indications de ponctuation dictées à l'oral en vrai texte français propre."""
    out = (text or "").strip()
    replacements = [
        (r"\bnouveau paragraphe\b", "\n\n"),
        (r"\b[àa] la ligne\b", "\n"),
        (r"\bpoint d[' ]interrogation\b", " ?"),
        (r"\bpoint d[' ]exclamation\b", " !"),
        (r"\bdeux points\b", " :"),
        (r"\bpoint virgule\b", " ;"),
        (r"\bvirgule\b", ","),
        (r"\bpoint\b", "."),
        (r"\bouvre les guillemets\b", " « "),
        (r"\bferme les guillemets\b", " » "),
    ]
    for pat, rep in replacements:
        out = re.sub(pat, rep, out, flags=re.IGNORECASE)
    out = re.sub(r"\s+([.,])", r"\1", out)
    out = re.sub(r" *\n *", "\n", out)
    out = re.sub(r" {2,}", " ", out)
    return out.strip()


def type_unicode_into_active_window(text: str) -> bool:
    """Saisit du texte français accentué dans n'importe quelle fenêtre active via le presse-papiers Unicode."""
    if not text:
        return False
    try:
        import win32clipboard
        import win32con

        previous = None
        try:
            win32clipboard.OpenClipboard()
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                previous = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        finally:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                pass

        time.sleep(0.03)
        send_hotkey("CTRL", "V")
        time.sleep(0.06)

        if previous is not None:
            try:
                win32clipboard.OpenClipboard()
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, previous)
            finally:
                try:
                    win32clipboard.CloseClipboard()
                except Exception:
                    pass
        return True
    except Exception as exc:
        log.warning("Erreur saisie Unicode : %s", exc)
        return False


def describe_focused_control() -> str:
    """Interroge Windows UI Automation pour annoncer l'élément qui a actuellement le focus."""
    try:
        from pywinauto.uia_defines import IUIA

        iuia = IUIA()
        elem = iuia.iuia.GetFocusedElement()
        if elem is None:
            return ""
        name = (elem.CurrentName or "").strip()
        ctype_id = elem.CurrentControlType
        type_map = {
            50000: "Bouton",
            50002: "Case à cocher",
            50003: "Liste déroulante",
            50004: "Champ texte",
            50005: "Lien",
            50007: "Élément",
            50011: "Menu",
            50013: "Bouton radio",
            50019: "Onglet",
            50020: "Texte",
            50024: "Élément dossier",
            50030: "Document",
        }
        kind = type_map.get(ctype_id, "Élément")
        if is_password_field(label=name):
            return "Champ mot de passe protégé par Google Chrome."
        if name:
            return f"{kind} : {name}."
    except Exception as exc:
        log.debug("Lecture focus UIA : %s", exc)
    return ""


class VoicePCController:
    """Exécuteur instantané (<100 ms) de toutes les commandes de remplacement clavier & souris."""

    def __init__(
        self,
        chrome: ChromeCDPController,
        windows: WindowsUIAController,
        safety: SafetyGuard,
    ) -> None:
        self.chrome = chrome
        self.windows = windows
        self.safety = safety
        self.dictation_mode = False
        self.dictation_buffer: list[str] = []
        self.last_elements: list[dict[str, Any]] = []
        self.last_windows: list[dict[str, str]] = []
        self.last_details: str = ""

    def _is_chrome_foreground(self) -> bool:
        info = _get_foreground_window_info()
        return "chrome" in (info.get("app") or "").lower()

    def handle_dictation_utterance(self, raw_text: str) -> dict[str, Any]:
        """Traite une phrase lorsque le Mode Dictée (clavier vocal continu) est actif."""
        low = raw_text.strip().lower()
        if any(p in low for p in ("fin de dictée", "fin de dictee", "quitte la dictée", "quitte la dictee", "arrête la dictée", "arrete la dictee", "sortir de la dictée")):
            self.dictation_mode = False
            return {"reply": "Mode dictée terminé.", "instant_ack": True, "dictation_changed": False}
        if low in ("relis", "relire", "qu'est-ce que j'ai écrit", "qu'est ce que j'ai ecrit"):
            full = " ".join(self.dictation_buffer).strip()
            return {"reply": f"Voici ce que vous avez dicté : {full}" if full else "Vous n'avez encore rien dicté."}
        if low in ("efface le mot", "supprime le mot"):
            send_hotkey("CTRL", "BACKSPACE")
            return {"reply": "Mot effacé.", "instant_ack": True}
        if low in ("annule", "annuler"):
            send_hotkey("CTRL", "Z")
            if self.dictation_buffer:
                self.dictation_buffer.pop()
            return {"reply": "Annulé.", "instant_ack": True}
        if low in ("à la ligne", "a la ligne", "entrée", "entree"):
            send_hotkey("ENTER")
            self.dictation_buffer.append("\n")
            return {"reply": "À la ligne.", "instant_ack": True}

        formatted = format_french_dictation(raw_text)
        if not formatted:
            return {"reply": ""}
        # Ajouter un espace après une phrase précédente si nécessaire
        to_insert = (" " + formatted) if (self.dictation_buffer and not self.dictation_buffer[-1].endswith("\n")) else formatted
        ok = type_unicode_into_active_window(to_insert)
        if ok:
            self.dictation_buffer.append(formatted)
            return {"reply": f"Écrit : {formatted}", "instant_ack": True}
        return {"reply": "Je n'ai pas pu écrire dans cette fenêtre. Placez le focus dans un champ texte."}

    def try_instant_command(self, text: str) -> Optional[dict[str, Any]]:
        """Tente d'exécuter instantanément (<50 ms) une commande de substitution clavier/souris."""
        raw = (text or "").strip()
        low = raw.lower().strip(" .!?,;")
        if not low:
            return None

        # ---- 1. Mode Dictée (remplacement clavier complet) ----
        if low in ("mode dictée", "mode dictee", "active la dictée", "active la dictee", "commence la dictée", "dicter", "clavier vocal"):
            self.dictation_mode = True
            self.dictation_buffer.clear()
            return {
                "reply": "Mode dictée activé. Parlez pour écrire, dites fin de dictée pour quitter.",
                "instant_ack": True,
                "dictation_changed": True,
            }

        m_type = re.match(r"^(?:tape|taper|écris|ecris|écrire|ecrire|dicte)\s+(.+)$", raw, re.IGNORECASE)
        if m_type and "mail" not in low[:18] and "champ" not in low[:22]:
            content = format_french_dictation(m_type.group(1))
            ok = type_unicode_into_active_window(content)
            if ok:
                self.dictation_buffer.append(content)
                return {"reply": f"J'ai écrit : {content}", "instant_ack": True}
            return {"reply": "Impossible d'écrire ici."}

        # ---- 2. Navigation clavier & lecteur d'écran de focus ----
        if low in ("suivant", "élément suivant", "element suivant", "champ suivant", "tab", "tabulation"):
            send_hotkey("TAB")
            time.sleep(0.08)
            focus = describe_focused_control()
            return {"reply": focus or "Élément suivant.", "instant_ack": True}

        if low in ("précédent", "precedent", "élément précédent", "element precedent", "champ précédent", "retour arrière champ"):
            send_hotkey("SHIFT", "TAB")
            time.sleep(0.08)
            focus = describe_focused_control()
            return {"reply": focus or "Élément précédent.", "instant_ack": True}

        if low in ("flèche bas", "fleche bas", "ligne suivante", "en bas"):
            send_hotkey("DOWN")
            time.sleep(0.07)
            focus = describe_focused_control()
            return {"reply": focus or "Bas.", "instant_ack": True}

        if low in ("flèche haut", "fleche haut", "ligne précédente", "ligne precedente", "en haut"):
            send_hotkey("UP")
            time.sleep(0.07)
            focus = describe_focused_control()
            return {"reply": focus or "Haut.", "instant_ack": True}

        if low in ("flèche droite", "fleche droite", "à droite", "a droite"):
            send_hotkey("RIGHT")
            time.sleep(0.07)
            return {"reply": describe_focused_control() or "Droite.", "instant_ack": True}

        if low in ("flèche gauche", "fleche gauche", "à gauche", "a gauche"):
            send_hotkey("LEFT")
            time.sleep(0.07)
            return {"reply": describe_focused_control() or "Gauche.", "instant_ack": True}

        if low in ("entrée", "entree", "appuie sur entrée", "ouvre ça", "ouvre ca", "sélectionne", "selectionne"):
            # Vérifier si l'élément focalisé est une action sensible (Envoyer/Valider/Payer) !
            focus_desc = describe_focused_control()
            if focus_desc and is_protected_final_action(focus_desc):
                pending = self.safety.create_pending(
                    action_type="enter_key",
                    description=f"valider l'élément actif ({focus_desc})",
                    target_label=focus_desc,
                    callback=lambda: (send_hotkey("ENTER"), {"ok": True})[1],
                )
                return {"reply": pending.build_readback_french(), "requires_confirmation": True}
            send_hotkey("ENTER")
            return {"reply": "Ouvert.", "instant_ack": True}

        if low in ("échappe", "echappe", "échap", "echap", "ferme le menu"):
            send_hotkey("ESC")
            return {"reply": "Fermé.", "instant_ack": True}

        # ---- 3. Édition clavier universelle ----
        if low in ("copie", "copier"):
            send_hotkey("CTRL", "C")
            return {"reply": "Copié.", "instant_ack": True}
        if low in ("colle", "coller"):
            send_hotkey("CTRL", "V")
            return {"reply": "Collé.", "instant_ack": True}
        if low in ("coupe", "couper"):
            send_hotkey("CTRL", "X")
            return {"reply": "Coupé.", "instant_ack": True}
        if low in ("tout sélectionner", "tout selectionner", "sélectionne tout", "selectionne tout"):
            send_hotkey("CTRL", "A")
            return {"reply": "Tout sélectionné.", "instant_ack": True}
        if low in ("efface le mot", "supprime le mot"):
            send_hotkey("CTRL", "BACKSPACE")
            return {"reply": "Mot effacé.", "instant_ack": True}
        if low in ("rétablis", "retablis", "refais"):
            send_hotkey("CTRL", "Y")
            return {"reply": "Rétabli.", "instant_ack": True}
        if low in ("enregistre", "sauvegarde", "enregistrer", "sauvegarder"):
            send_hotkey("CTRL", "S")
            return {"reply": "Enregistré.", "instant_ack": True}

        # ---- 4. Défilement (remplace la molette souris) ----
        if low in ("descends", "descendre", "plus bas", "page suivante vers le bas", "défile vers le bas", "defile vers le bas"):
            scroll_mouse(-6)
            return {"reply": "Je descends.", "instant_ack": True}
        if low in ("monte", "monter", "plus haut", "défile vers le haut", "defile vers le haut"):
            scroll_mouse(6)
            return {"reply": "Je monte.", "instant_ack": True}
        if low in ("tout en haut", "début de page", "debut de page"):
            send_hotkey("CTRL", "HOME")
            return {"reply": "En haut de la page.", "instant_ack": True}
        if low in ("tout en bas", "fin de page"):
            send_hotkey("CTRL", "END")
            return {"reply": "En bas de la page.", "instant_ack": True}

        # ---- 5. Navigation navigateur (onglets & historique) ----
        if low in ("onglet suivant", "prochain onglet"):
            send_hotkey("CTRL", "TAB")
            time.sleep(0.12)
            st = self.chrome.get_status()
            title = st.get("title", "") if st.get("connected") else ""
            return {"reply": f"Onglet suivant : {title}." if title else "Onglet suivant.", "instant_ack": True}
        if low in ("onglet précédent", "onglet precedent"):
            send_hotkey("CTRL", "SHIFT", "TAB")
            time.sleep(0.12)
            st = self.chrome.get_status()
            title = st.get("title", "") if st.get("connected") else ""
            return {"reply": f"Onglet précédent : {title}." if title else "Onglet précédent.", "instant_ack": True}
        if low in ("nouvel onglet", "ouvre un onglet"):
            send_hotkey("CTRL", "T")
            return {"reply": "Nouvel onglet ouvert.", "instant_ack": True}
        if low in ("ferme l'onglet", "fermer l'onglet", "ferme onglet"):
            send_hotkey("CTRL", "W")
            return {"reply": "Onglet fermé.", "instant_ack": True}
        if low in ("page précédente", "page precedente", "retour", "revenir en arrière", "revenir en arriere"):
            send_hotkey("ALT", "LEFT")
            return {"reply": "Page précédente.", "instant_ack": True}
        if low in ("page suivante", "avance"):
            send_hotkey("ALT", "RIGHT")
            return {"reply": "Page suivante.", "instant_ack": True}
        if low in ("actualise", "rafraîchis", "rafraichis", "recharge la page"):
            send_hotkey("F5")
            return {"reply": "Page actualisée.", "instant_ack": True}

        # ---- 6. Lecture d'écran & Liste numérotée des éléments cliquables ----
        if low in ("lis l'écran", "lis l'ecran", "lis la page", "lire la page", "lire l'écran", "lire l'ecran", "que dit la page"):
            return self._read_current_screen()

        if any(p in low for p in ("quels sont les boutons", "liste les boutons", "liste les liens", "quels sont les liens", "liste les champs", "que puis-je cliquer", "que puis je cliquer", "éléments cliquables", "elements cliquables")):
            return self._list_interactive_elements()

        # Clic par numéro ("Clique sur 2", "Numéro 2") ou par nom ("Clique sur Nouveau message")
        m_num = re.match(r"^(?:clique\s+sur\s+(?:le\s+)?(?:num[eé]ro\s+)?|num[eé]ro\s+|ouvre\s+le\s+)(\d+)$", low)
        if m_num:
            return self._click_numbered_element(int(m_num.group(1)))

        # ---- 7. Fenêtres Windows & Bureau ----
        if any(p in low for p in ("liste les fenêtres", "liste les fenetres", "quelles fenêtres", "quelles fenetres", "fenêtres ouvertes", "fenetres ouvertes")):
            wins = self.windows.list_windows()
            self.last_windows = wins
            if not wins:
                return {"reply": "Aucune fenêtre ouverte détectée."}
            top = wins[:6]
            spoken = " ".join(f"{i+1} : {w['title'][:45]}." for i, w in enumerate(top))
            self.last_details = "\n".join(f"{i+1}. {w['title']}" for i, w in enumerate(wins))
            return {"reply": f"Fenêtres ouvertes. {spoken} Dites passe sur suivi du numéro ou du nom.", "details": self.last_details}

        if low in ("fenêtre suivante", "fenetre suivante", "change de fenêtre", "change de fenetre"):
            send_hotkey("ALT", "TAB")
            time.sleep(0.15)
            info = _get_foreground_window_info()
            return {"reply": f"Fenêtre active : {info.get('title', 'Windows')}.", "instant_ack": True}

        if low in ("montre le bureau", "affiche le bureau", "va sur le bureau"):
            send_hotkey("LWIN", "D")
            return {"reply": "Voici le Bureau Windows.", "instant_ack": True}

        m_focus = re.match(r"^(?:passe\s+sur|va\s+sur\s+la\s+fen[eê]tre|affiche\s+la\s+fen[eê]tre|focus)\s+(.+)$", low)
        if m_focus:
            target = m_focus.group(1).strip()
            if target.isdigit() and self.last_windows:
                idx = int(target) - 1
                if 0 <= idx < len(self.last_windows):
                    target = self.last_windows[idx]["title"]
            res = self.windows.focus_window(target)
            if res.get("ok"):
                return {"reply": f"Je passe sur {res['focused']}.", "instant_ack": True}
            return {"reply": res.get("error", f"Fenêtre {target} introuvable.")}

        # ---- 8. Son système, Heure, Date, Paramètres, Aide ----
        if any(p in low for p in ("monte le son", "augmente le son", "volume plus", "plus fort")):
            for _ in range(4):
                send_hotkey("VOL_UP")
            return {"reply": "Volume augmenté.", "instant_ack": True}
        if any(p in low for p in ("baisse le son", "diminue le son", "volume moins", "moins fort")):
            for _ in range(4):
                send_hotkey("VOL_DOWN")
            return {"reply": "Volume baissé.", "instant_ack": True}
        if any(p in low for p in ("coupe le son", "muet", "silence système")):
            send_hotkey("VOL_MUTE")
            return {"reply": "Son basculé.", "instant_ack": True}

        if "quelle heure" in low:
            from datetime import datetime

            now = datetime.now()
            return {"reply": f"Il est {now.hour} heures {now.minute:02d}.", "instant_ack": True}

        if "quel jour" in low or "quelle date" in low:
            from datetime import datetime

            jours = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
            mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
            now = datetime.now()
            return {"reply": f"Nous sommes le {jours[now.weekday()]} {now.day} {mois[now.month - 1]} {now.year}.", "instant_ack": True}

        if any(p in low for p in ("ouvre les paramètres", "ouvre les parametres", "paramètres", "parametres", "réglages", "reglages")):
            return {"reply": "J'ouvre les paramètres de Ramuntxo.", "open_settings": True, "instant_ack": True}

        if low in ("aide", "commandes", "que peux-tu faire", "que peux tu faire", "comment ça marche", "comment ca marche"):
            short = (
                "Je remplace votre clavier et votre souris à la voix. "
                "Dites Mode dictée pour écrire partout, Quels sont les boutons puis Clique sur 1 pour cliquer, "
                "Lis l'écran, Suivant, Descends, Onglet suivant, Ouvre Gmail, Ouvre les paramètres, ou Détails pour la liste complète."
            )
            full = (
                "Commandes clavier : Mode dictée, Tape suivi de votre texte, Efface le mot, Annule, Copie, Colle, Tout sélectionner, Enregistre, Suivant, Précédent, Entrée. "
                "Commandes souris et navigation : Quels sont les boutons, Clique sur 1, Lis l'écran, Où suis-je, Descends, Monte, Onglet suivant, Ferme l'onglet, Page précédente, Liste les fenêtres, Passe sur Chrome. "
                "Commandes système et voix : Ouvre Gmail, Ouvre Drive, Ouvre mes documents, Cherche sur Google, Monte le son, Baisse le son, Plus vite, Moins vite, Épelle, Stop, Ouvre les paramètres, Dodo Ramuntxo."
            )
            self.last_details = full
            return {"reply": short, "details": full}

        return None

    def _read_current_screen(self) -> dict[str, Any]:
        if self._is_chrome_foreground():
            res = self.chrome.read_page(detailed=False)
            if res.get("paused_for_captcha"):
                return {"reply": res["message"]}
            if res.get("ok"):
                self.last_details = res.get("details", res.get("summary", ""))
                return {"reply": res["summary"], "details": self.last_details}

        ctx = self.windows.get_active_context()
        ctrls = [c["name"] for c in ctx.get("controls_preview", [])[:6]]
        ctrls_txt = (", ".join(ctrls)) if ctrls else "aucun texte détaillé"
        summary = f"Fenêtre {ctx.get('title', 'Windows')} dans {ctx.get('app', 'Windows')}. Éléments principaux : {ctrls_txt}."
        self.last_details = summary
        return {"reply": summary, "details": summary}

    def _list_interactive_elements(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        if self._is_chrome_foreground():
            try:
                data = self.chrome.list_interactive_elements()
                items = data.get("elements", [])
            except Exception:
                items = []

        if not items:
            res = self.windows.list_controls(limit=20)
            for c in res.get("controls", []):
                if c.get("name") and c["name"] != "[CHAMP MOT DE PASSE PROTÉGÉ]":
                    items.append({"source": "windows", "kind": c["type"], "label": c["name"]})

        self.last_elements = items
        if not items:
            return {"reply": "Je ne vois aucun bouton ni lien cliquable sur cet écran."}

        top = items[:7]
        spoken = " ".join(f"{i+1} : {it['label'][:40]}." for i, it in enumerate(top))
        self.last_details = "\n".join(f"{i+1}. [{it['kind']}] {it['label']}" for i, it in enumerate(items[:20]))
        return {
            "reply": f"Voici les éléments cliquables. {spoken} Dites « Clique sur » suivi du numéro.",
            "details": self.last_details,
        }

    def _click_numbered_element(self, num: int) -> dict[str, Any]:
        if not self.last_elements:
            self._list_interactive_elements()
        idx = num - 1
        if idx < 0 or idx >= len(self.last_elements):
            return {"reply": f"Le numéro {num} n'existe pas dans la liste actuelle."}

        target = self.last_elements[idx]
        label = target["label"]
        if target.get("source") == "chrome":
            res = self.chrome.click_safe(label)
        else:
            res = self.windows.invoke_control(label)

        if res.get("requires_confirmation"):
            return {"reply": res["readback"], "requires_confirmation": True}
        if res.get("paused_for_captcha"):
            return {"reply": res["message"]}
        if res.get("ok"):
            return {"reply": f"J'ai cliqué sur {label}.", "instant_ack": True}
        return {"reply": res.get("error", f"Impossible de cliquer sur {label}.")}
