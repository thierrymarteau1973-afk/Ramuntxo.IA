"""Cerveau local Ramuntxo basé sur OpenJarvis + Ollama existant (qwen2.5:7b) + outils Chrome CDP & Windows UIA."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Optional

import httpx

from desktop.chrome_controller import ChromeCDPController
from desktop.config import RamuntxoConfig
from desktop.safety_guard import SafetyGuard
from desktop.windows_controller import WindowsUIAController

log = logging.getLogger("ramuntxo.brain")

SYSTEM_PROMPT = """Tu es Ramuntxo, l'assistant vocal personnel local de Thierry sur son PC Windows.
Règles de style absolues :
- Parle en français naturel, courtois, concis et direct, comme un collègue de travail bienveillant.
- Pas de formules robotiques, pas de longues listes lues mot à mot, pas de markdown (pas d'astérisques, pas de puces).
- Donne d'abord un résumé court en 1 à 3 phrases claires ; Thierry dira "Détails" s'il veut en entendre plus.

Règles de sécurité absolues (Skill confirmation-obligatoire) :
1. Pour remplir un formulaire ou un message : remplis d'abord les champs dictés, mais NE CLIQUE JAMAIS automatiquement sur Envoyer, Valider, Confirmer, Payer ou Supprimer.
2. Avant toute validation finale, relis l'intégralité du contenu rempli et attends l'accord vocal explicite "Oui, valide".
3. Ne demande et ne lis JAMAIS un mot de passe ; indique d'utiliser le gestionnaire de mots de passe intégré de Google Chrome.
4. Si un CAPTCHA ("Je ne suis pas un robot") apparaît, mets immédiatement l'action en pause sans boucler et préviens Thierry à voix haute.
"""

OLLAMA_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "chrome_navigate",
            "description": "Ouvre une page web ou un service Google (Gmail, Drive, Google) dans Google Chrome Ramuntxo et lit un résumé épuré.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "URL complète ou nom de domaine à ouvrir"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "chrome_read_page",
            "description": "Lit le contenu principal épuré de la page ouverte dans Google Chrome.",
            "parameters": {
                "type": "object",
                "properties": {"detailed": {"type": "boolean", "description": "True pour lire en détail"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "chrome_inspect_form",
            "description": "Analyse les champs de formulaire et boutons de la page Chrome active.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "chrome_fill_field",
            "description": "Remplit un champ de formulaire dans Chrome par son label ou son nom, sans valider ni soumettre.",
            "parameters": {
                "type": "object",
                "properties": {
                    "field_query": {"type": "string", "description": "Nom, label ou placeholder du champ"},
                    "value": {"type": "string", "description": "Texte à saisir dans le champ"},
                },
                "required": ["field_query", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "chrome_click_safe",
            "description": "Clique sur un bouton ou lien dans Chrome. Bloque automatiquement toute validation/envoi/paiement final pour demander confirmation.",
            "parameters": {
                "type": "object",
                "properties": {"button_label": {"type": "string", "description": "Texte visible du bouton ou lien"}},
                "required": ["button_label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "windows_open_folder_or_app",
            "description": "Ouvre un dossier Windows (Bureau, Documents, Téléchargements) ou une application (Explorateur, Bloc-notes, Calculatrice).",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string", "description": "Nom du dossier ou de l'application"}},
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "windows_list_windows",
            "description": "Liste les fenêtres Windows actuellement ouvertes.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "windows_focus_window",
            "description": "Met une fenêtre Windows au premier plan.",
            "parameters": {
                "type": "object",
                "properties": {"title_substring": {"type": "string", "description": "Partie du titre de la fenêtre"}},
                "required": ["title_substring"],
            },
        },
    },
]


class RamuntxoBrain:
    """Orchestrateur local connecté à OpenJarvis / Ollama + outils Chrome CDP & Windows UIA."""

    def __init__(
        self,
        cfg: RamuntxoConfig,
        chrome: ChromeCDPController,
        windows: WindowsUIAController,
        safety: SafetyGuard,
    ) -> None:
        self.cfg = cfg
        self.chrome = chrome
        self.windows = windows
        self.safety = safety
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.active_model = self._detect_ollama_model()
        self.openjarvis_available = self._check_openjarvis()
        self.last_details: str = ""
        self.last_field_filled: Optional[str] = None

    def _check_openjarvis(self) -> bool:
        try:
            import openjarvis  # noqa: F401

            return True
        except Exception:
            return False

    def _detect_ollama_model(self) -> str:
        try:
            r = httpx.get(f"{self.cfg.ollama_url}/api/tags", timeout=3.0)
            if r.status_code == 200:
                names = [m["name"] for m in r.json().get("models", [])]
                if self.cfg.ollama_model in names:
                    return self.cfg.ollama_model
                for fb in self.cfg.fallback_models:
                    if fb in names:
                        return fb
                if names:
                    return names[0]
        except Exception as exc:
            log.warning("Ollama injoignable lors de la détection initiale : %s", exc)
        return self.cfg.ollama_model

    def describe_where_am_i(self) -> tuple[str, str]:
        """Commande prioritaire 'Où suis-je ?' / 'État' en une phrase claire + version détaillée."""
        win_ctx = self.windows.get_active_context()
        app = win_ctx.get("app", "Windows")
        title = win_ctx.get("title", "Bureau")

        chrome_part = ""
        chrome_details = ""
        chrome_st = self.chrome.get_status()
        if chrome_st.get("connected"):
            ctitle = chrome_st.get("title", "")
            n_fields = chrome_st.get("form_fields_count", 0)
            if "chrome" in app.lower() or ctitle:
                form_phrase = (
                    f", avec {n_fields} champ{'s' if n_fields > 1 else ''} de formulaire"
                    if n_fields > 0
                    else ", sans formulaire actif"
                )
                chrome_part = f" Dans Chrome, la page ouverte est « {ctitle} »{form_phrase}."
                chrome_details = f"URL Chrome : {chrome_st.get('url', '')}. Boutons visibles : {chrome_st.get('buttons_count', 0)}."

        pending_part = ""
        if self.safety.has_pending and self.safety.pending:
            pending_part = f" Une confirmation est en attente pour {self.safety.pending.description}."

        summary = f"Vous êtes dans {app}, fenêtre « {title} ».{chrome_part}{pending_part} Vous pouvez dicter une action, dire Détails, ou Dodo Ramuntxo."
        details = (
            f"{summary} {chrome_details} "
            f"Contrôles visibles : {', '.join(c['name'] for c in win_ctx.get('controls_preview', [])[:5]) or 'aucun détecté'}."
        )
        self.last_details = details
        return summary.strip(), details.strip()

    def _fast_local_intent(
        self,
        text: str,
        announce: Optional[Callable[[str], None]] = None,
    ) -> Optional[dict[str, Any]]:
        """Traite instantanément les intentions web/Windows très directes (pour une réactivité optimale)."""
        low = text.lower().strip()

        # 1. Ouverture rapide de sites / services Google
        quick_urls = {
            "gmail": "https://mail.google.com/",
            "google drive": "https://drive.google.com/",
            "drive": "https://drive.google.com/",
            "google agenda": "https://calendar.google.com/",
            "agenda": "https://calendar.google.com/",
            "google": "https://www.google.fr/",
        }
        if low.startswith(("ouvre ", "ouvrir ", "va sur ", "aller sur ")):
            target = re.sub(r"^(ouvre|ouvrir|va sur|aller sur)\s+", "", low).strip(" .!?")
            if target in quick_urls:
                if announce:
                    announce(f"J'ouvre {target} dans Chrome...")
                res = self.chrome.navigate(quick_urls[target])
                return self._format_chrome_nav_result(res)
            if target in ("bureau", "documents", "téléchargements", "telechargements", "explorateur", "bloc-notes", "bloc notes", "calculatrice"):
                res = self.windows.open_folder_or_app(target)
                return {"reply": f"J'ai ouvert {target}." if res.get("ok") else res.get("error", "Impossible d'ouvrir.")}
            if "." in target and " " not in target:
                if announce:
                    announce("Je cherche la page...")
                res = self.chrome.navigate(target)
                return self._format_chrome_nav_result(res)

        # 2. Recherche Google directe
        m_search = re.match(r"^(?:re)?cherche(?:\s+sur\s+google)?\s+(.+)$", text, re.IGNORECASE)
        if m_search:
            q = m_search.group(1).strip()
            if announce:
                announce("Je lance la recherche sur Google...")
            from urllib.parse import quote_plus

            res = self.chrome.navigate(f"https://www.google.fr/search?q={quote_plus(q)}")
            return self._format_chrome_nav_result(res)

        # 3. Remplir un champ dans Chrome
        m_fill = re.match(
            r"^(?:remplis?|saisis?|ecris|écris)\s+(?:le\s+champ\s+)?(.+?)\s+(?:avec|par)\s+(.+)$",
            text,
            re.IGNORECASE,
        )
        if m_fill:
            field_q = m_fill.group(1).strip(" «»\"'")
            val = m_fill.group(2).strip(" «»\"'")
            if announce:
                announce(f"Je remplis le champ {field_q}...")
            try:
                res = self.chrome.fill_field(field_q, val)
            except PermissionError as exc:
                return {"reply": str(exc)}
            if res.get("paused_for_captcha"):
                return {"reply": res["message"]}
            if res.get("ok"):
                self.last_field_filled = field_q
                return {
                    "reply": f"C'est rempli dans le champ {field_q} : {val}. Je n'ai rien validé. Dites-moi la suite ou demandez une relecture avant validation.",
                    "details": f"Champ {field_q} rempli avec la valeur exacte : {val}.",
                }
            return {"reply": res.get("error", "Je n'ai pas trouvé ce champ.")}

        # 4. Clic / validation dans Chrome
        m_click = re.match(r"^(?:clique\s+sur|appuie\s+sur|valide|envoie|envoyer)\s*(.*)$", text, re.IGNORECASE)
        if m_click:
            btn = m_click.group(1).strip(" «»\"'") or text.split()[0]
            res = self.chrome.click_safe(btn)
            if res.get("requires_confirmation"):
                return {
                    "reply": res["readback"],
                    "requires_confirmation": True,
                }
            if res.get("paused_for_captcha"):
                return {"reply": res["message"]}
            if res.get("ok"):
                return {"reply": f"J'ai cliqué sur {res.get('clicked', btn)}."}
            return {"reply": res.get("error", f"Impossible de trouver le bouton {btn}.")}

        return None

    def _format_chrome_nav_result(self, res: dict[str, Any]) -> dict[str, Any]:
        if res.get("paused_for_captcha"):
            return {"reply": res["message"]}
        if not res.get("ok"):
            return {"reply": res.get("error", "Impossible d'ouvrir la page.")}
        n_fields = res.get("form_fields_count", 0)
        form_msg = f" Formulaire trouvé, {n_fields} champ{'s' if n_fields > 1 else ''} à remplir." if n_fields > 0 else ""
        self.last_details = res.get("details", res.get("summary", ""))
        return {
            "reply": f"{res.get('summary', 'Page ouverte.')}{form_msg}",
            "details": self.last_details,
        }

    def _dispatch_tool(self, name: str, args: dict[str, Any], announce: Optional[Callable[[str], None]]) -> dict[str, Any]:
        try:
            if name == "chrome_navigate":
                if announce:
                    announce("Je cherche la page...")
                return self.chrome.navigate(args.get("url", ""))
            if name == "chrome_read_page":
                if announce:
                    announce("Je lis la page...")
                return self.chrome.read_page(detailed=bool(args.get("detailed", False)))
            if name == "chrome_inspect_form":
                if announce:
                    announce("J'analyse le formulaire...")
                return self.chrome.inspect_form()
            if name == "chrome_fill_field":
                if announce:
                    announce("Je remplis le champ...")
                fq = args.get("field_query", "")
                res = self.chrome.fill_field(fq, args.get("value", ""))
                if res.get("ok"):
                    self.last_field_filled = fq
                return res
            if name == "chrome_click_safe":
                return self.chrome.click_safe(args.get("button_label", ""))
            if name == "windows_open_folder_or_app":
                return self.windows.open_folder_or_app(args.get("target", ""))
            if name == "windows_list_windows":
                return {"windows": self.windows.list_windows()}
            if name == "windows_focus_window":
                return self.windows.focus_window(args.get("title_substring", ""))
            return {"error": f"Outil inconnu : {name}"}
        except PermissionError as exc:
            return {"error": str(exc)}
        except Exception as exc:
            return {"error": str(exc)}

    def ask(
        self,
        user_text: str,
        announce: Optional[Callable[[str], None]] = None,
    ) -> dict[str, Any]:
        """Traite une demande en français via raccourci rapide puis Ollama local (qwen2.5:7b) + outils."""
        fast = self._fast_local_intent(user_text, announce=announce)
        if fast is not None:
            return fast

        self.messages.append({"role": "user", "content": user_text})
        # Conserver un historique compact pour des réponses rapides
        if len(self.messages) > 12:
            self.messages = [self.messages[0]] + self.messages[-10:]

        # N'attacher les schémas d'outils que lorsqu'une action Chrome/Windows/Web est probable (divise la latence par 10 !)
        action_hints = (
            "chrome", "page", "site", "web", "internet", "google", "gmail", "drive",
            "formulaire", "champ", "rempli", "clique", "bouton", "fenetre", "fenêtre",
            "dossier", "bureau", "document", "ouvre", "ouvrir", "lis", "lire", "mail", "message"
        )
        low_u = user_text.lower()
        attach_tools = any(h in low_u for h in action_hints)

        try:
            for _step in range(3):
                payload: dict[str, Any] = {
                    "model": self.active_model,
                    "messages": self.messages,
                    "stream": False,
                    "keep_alive": "20m",
                    "options": {"temperature": 0.35, "num_ctx": 4096, "num_predict": 220},
                }
                if attach_tools:
                    payload["tools"] = OLLAMA_TOOLS
                r = httpx.post(f"{self.cfg.ollama_url}/api/chat", json=payload, timeout=120.0)
                r.raise_for_status()
                msg = r.json().get("message", {})
                tool_calls = msg.get("tool_calls") or []

                if not tool_calls:
                    reply = self._clean_for_speech(msg.get("content", ""))
                    self.messages.append({"role": "assistant", "content": reply})
                    self.last_details = reply
                    return {"reply": reply, "details": reply}

                self.messages.append(msg)
                for tc in tool_calls:
                    fn = tc.get("function", {})
                    fname = fn.get("name", "")
                    fargs = fn.get("arguments", {})
                    if isinstance(fargs, str):
                        try:
                            fargs = json.loads(fargs)
                        except Exception:
                            fargs = {}
                    result = self._dispatch_tool(fname, fargs, announce)

                    # Si confirmation obligatoire ou CAPTCHA déclenché, retourner immédiatement sans laisser le LLM contourner !
                    if isinstance(result, dict) and result.get("requires_confirmation"):
                        return {
                            "reply": result["readback"],
                            "requires_confirmation": True,
                        }
                    if isinstance(result, dict) and result.get("paused_for_captcha"):
                        return {"reply": result["message"]}

                    self.messages.append(
                        {"role": "tool", "content": json.dumps(result, ensure_ascii=False)}
                    )

            return {"reply": "Action terminée."}
        except Exception as exc:
            log.error("Erreur Ollama : %s", exc)
            return {
                "reply": "Je n'arrive pas à joindre Ollama en local pour le moment. Vérifiez qu'Ollama est bien démarré."
            }

    @staticmethod
    def _clean_for_speech(text: str) -> str:
        text = re.sub(r"[*#`_]+", "", text or "")
        text = re.sub(r"\s+", " ", text).strip()
        return text or "C'est fait."
