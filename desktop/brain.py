"""Cerveau local Ramuntxo : pilotage instantané clavier/souris (<100 ms) + OpenJarvis/Ollama en streaming."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Iterator, Optional

import httpx

from desktop.chrome_controller import ChromeCDPController
from desktop.config import RamuntxoConfig
from desktop.pc_control import VoicePCController
from desktop.safety_guard import SafetyGuard
from desktop.windows_controller import WindowsUIAController

log = logging.getLogger("ramuntxo.brain")

SYSTEM_PROMPT = (
    "Tu es Ramuntxo, assistant vocal français courtois, naturel et concis pour une personne aveugle sur Windows. "
    "Réponds en 1 ou 2 phrases claires sans markdown ni listes. "
    "Ne valide jamais un envoi/paiement sans accord 'Oui, valide' et ne demande jamais de mot de passe."
)


class RamuntxoBrain:
    """Orchestrateur rapide : substitution clavier/souris directe + streaming Ollama phrase par phrase."""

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
        self.pc = VoicePCController(chrome, windows, safety)
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.available_models: list[str] = []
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
                self.available_models = names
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

    def set_model(self, model_name: str) -> None:
        self.cfg.ollama_model = model_name
        self.active_model = model_name
        self.warmup_ollama_background()

    def warmup_ollama_background(self) -> None:
        """Précharge le modèle Ollama en mémoire au démarrage pour éliminer la latence à froid."""
        def _warm():
            try:
                httpx.post(
                    f"{self.cfg.ollama_url}/api/generate",
                    json={"model": self.active_model, "prompt": "", "keep_alive": "30m"},
                    timeout=30.0,
                )
            except Exception:
                pass

        import threading

        threading.Thread(target=_warm, daemon=True).start()

    def describe_where_am_i(self) -> tuple[str, str]:
        """Commande prioritaire 'Où suis-je ?' : fenêtre active, élément focalisé, page Chrome et formulaires."""
        from desktop.pc_control import describe_focused_control

        win_ctx = self.windows.get_active_context()
        app = win_ctx.get("app", "Windows")
        title = win_ctx.get("title", "Bureau")
        focused = describe_focused_control()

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
                chrome_part = f" Dans Chrome, la page est « {ctitle} »{form_phrase}."
                chrome_details = f"URL : {chrome_st.get('url', '')}. Boutons visibles : {chrome_st.get('buttons_count', 0)}."

        mode_part = " Mode dictée actif." if self.pc.dictation_mode else ""
        pending_part = ""
        if self.safety.has_pending and self.safety.pending:
            pending_part = f" Une confirmation est en attente pour {self.safety.pending.description}."

        focus_part = f" Focus actuel : {focused}" if focused else ""
        summary = f"Vous êtes dans {app}, fenêtre « {title} ».{focus_part}{chrome_part}{mode_part}{pending_part}"
        details = f"{summary} {chrome_details}"
        self.last_details = details
        return summary.strip(), details.strip()

    def _fast_local_intent(
        self,
        text: str,
        announce: Optional[Callable[[str], None]] = None,
    ) -> Optional[dict[str, Any]]:
        # 1. Si Mode Dictée actif -> taper directement dans la fenêtre active !
        if self.pc.dictation_mode:
            return self.pc.handle_dictation_utterance(text)

        # 2. Substitution clavier / souris instantanée (<50 ms)
        pc_res = self.pc.try_instant_command(text)
        if pc_res is not None:
            if pc_res.get("details"):
                self.last_details = pc_res["details"]
            return pc_res

        low = text.lower().strip()

        # 3. Ouverture rapide de sites / services Google / dossiers Windows
        quick_urls = {
            "gmail": "https://mail.google.com/",
            "mes mails": "https://mail.google.com/",
            "mes emails": "https://mail.google.com/",
            "google drive": "https://drive.google.com/",
            "mon drive": "https://drive.google.com/",
            "drive": "https://drive.google.com/",
            "google agenda": "https://calendar.google.com/",
            "mon agenda": "https://calendar.google.com/",
            "agenda": "https://calendar.google.com/",
            "google": "https://www.google.fr/",
            "chrome": "https://www.google.fr/",
        }
        if low.startswith(("ouvre ", "ouvrir ", "va sur ", "aller sur ", "lance ", "lancer ")):
            target = re.sub(r"^(ouvre|ouvrir|va sur|aller sur|lance|lancer)\s+(?:mes\s+|mon\s+|le\s+|la\s+)?", "", low).strip(" .!?")
            full_target = re.sub(r"^(ouvre|ouvrir|va sur|aller sur|lance|lancer)\s+", "", low).strip(" .!?")
            if full_target in quick_urls or target in quick_urls:
                url = quick_urls.get(full_target) or quick_urls[target]
                if announce:
                    announce(f"J'ouvre {target}...")
                res = self.chrome.navigate(url)
                return self._format_chrome_nav_result(res)
            if target in ("bureau", "documents", "téléchargements", "telechargements", "images", "musique", "explorateur", "bloc-notes", "bloc notes", "notepad", "calculatrice"):
                res = self.windows.open_folder_or_app(target)
                return {"reply": f"J'ai ouvert {target}." if res.get("ok") else res.get("error", "Impossible d'ouvrir."), "instant_ack": True}
            if "." in target and " " not in target:
                if announce:
                    announce("J'ouvre la page...")
                res = self.chrome.navigate(target)
                return self._format_chrome_nav_result(res)

        # 4. Recherche Google directe
        m_search = re.match(r"^(?:re)?cherche(?:\s+sur\s+(?:google|internet))?\s+(.+)$", text, re.IGNORECASE)
        if m_search:
            q = m_search.group(1).strip()
            if announce:
                announce("Je cherche sur Google...")
            from urllib.parse import quote_plus

            res = self.chrome.navigate(f"https://www.google.fr/search?q={quote_plus(q)}")
            return self._format_chrome_nav_result(res)

        # 5. Remplir un champ dans Chrome
        m_fill = re.match(
            r"^(?:remplis?|saisis?|ecris|écris)\s+(?:le\s+champ\s+)?(.+?)\s+(?:avec|par)\s+(.+)$",
            text,
            re.IGNORECASE,
        )
        if m_fill:
            field_q = m_fill.group(1).strip(" «»\"'")
            val = m_fill.group(2).strip(" «»\"'")
            if announce:
                announce(f"Je remplis {field_q}...")
            try:
                res = self.chrome.fill_field(field_q, val)
            except PermissionError as exc:
                return {"reply": str(exc)}
            if res.get("paused_for_captcha"):
                return {"reply": res["message"]}
            if res.get("ok"):
                self.last_field_filled = field_q
                return {
                    "reply": f"Champ {field_q} rempli avec {val}. Rien n'est validé.",
                    "details": f"Champ {field_q} rempli avec la valeur exacte : {val}.",
                }
            return {"reply": res.get("error", "Champ introuvable.")}

        # 6. Clic sur un élément par nom dans Chrome ou Windows
        m_click = re.match(r"^(?:clique\s+sur|appuie\s+sur|valide|envoie|envoyer)\s*(.*)$", text, re.IGNORECASE)
        if m_click:
            btn = m_click.group(1).strip(" «»\"'") or text.split()[0]
            if self.pc._is_chrome_foreground():
                res = self.chrome.click_safe(btn)
            else:
                res = self.windows.invoke_control(btn)
            if res.get("requires_confirmation"):
                return {"reply": res["readback"], "requires_confirmation": True}
            if res.get("paused_for_captcha"):
                return {"reply": res["message"]}
            if res.get("ok"):
                return {"reply": f"Cliqué sur {res.get('clicked') or res.get('invoked') or btn}.", "instant_ack": True}
            return {"reply": res.get("error", f"Bouton {btn} introuvable.")}

        return None

    def _format_chrome_nav_result(self, res: dict[str, Any]) -> dict[str, Any]:
        if res.get("paused_for_captcha"):
            return {"reply": res["message"]}
        if not res.get("ok"):
            return {"reply": res.get("error", "Impossible d'ouvrir la page.")}
        n_fields = res.get("form_fields_count", 0)
        form_msg = f" Formulaire trouvé, {n_fields} champ{'s' if n_fields > 1 else ''}." if n_fields > 0 else ""
        self.last_details = res.get("details", res.get("summary", ""))
        return {
            "reply": f"{res.get('summary', 'Page ouverte.')}{form_msg}",
            "details": self.last_details,
        }

    def stream_ollama_sentences(self, user_text: str) -> Iterator[str]:
        """Interroge Ollama en STREAMING et émet chaque phrase dès qu'elle est prête (latence minimale !)."""
        self.messages.append({"role": "user", "content": user_text})
        if len(self.messages) > 12:
            self.messages = [self.messages[0]] + self.messages[-10:]

        payload = {
            "model": self.active_model,
            "messages": self.messages,
            "stream": True,
            "keep_alive": "25m",
            "options": {"temperature": 0.35, "num_ctx": 4096, "num_predict": 200},
        }
        full_reply = []
        buf = ""
        try:
            with httpx.stream("POST", f"{self.cfg.ollama_url}/api/chat", json=payload, timeout=90.0) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    token = (data.get("message") or {}).get("content", "")
                    if token:
                        buf += token
                        full_reply.append(token)
                        # Dès qu'une fin de phrase arrive, l'émettre immédiatement au TTS !
                        if re.search(r"[.!?…]\s*$", buf) and len(buf.strip()) >= 14:
                            cleaned = self._clean_for_speech(buf)
                            if cleaned:
                                yield cleaned
                            buf = ""
                    if data.get("done"):
                        break
            if buf.strip():
                cleaned = self._clean_for_speech(buf)
                if cleaned:
                    yield cleaned
            final_text = self._clean_for_speech("".join(full_reply))
            if final_text:
                self.messages.append({"role": "assistant", "content": final_text})
                self.last_details = final_text
        except Exception as exc:
            log.error("Erreur Ollama streaming : %s", exc)
            yield "Je n'arrive pas à joindre Ollama en local pour le moment."

    def ask(
        self,
        user_text: str,
        announce: Optional[Callable[[str], None]] = None,
    ) -> dict[str, Any]:
        """Point d'entrée synchrone (pour tests et requêtes directes)."""
        fast = self._fast_local_intent(user_text, announce=announce)
        if fast is not None:
            return fast
        chunks = list(self.stream_ollama_sentences(user_text))
        reply = " ".join(chunks).strip() or "C'est fait."
        return {"reply": reply, "details": reply}

    @staticmethod
    def _clean_for_speech(text: str) -> str:
        text = re.sub(r"[*#`_]+", "", text or "")
        text = re.sub(r"\s+", " ", text).strip()
        return text
