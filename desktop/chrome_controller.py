"""Pilotage de Google Chrome via Playwright + CDP (port 9222) sans blocage.

Fonctions :
- Connexion CDP à Google Chrome lancé avec le raccourci 'Chrome Ramuntxo'.
- Refus automatique des bandeaux cookies par défaut.
- Lecture épurée (contenu principal uniquement, résumé court + détails).
- Inspection DOM réelle des formulaires (masquage strict des champs mot de passe).
- Remplissage précis sans jamais cliquer automatiquement sur Envoyer/Valider/Payer.
- Détection sécurisée des CAPTCHAs : mise en pause immédiate sans contournement ni boucle.
"""
from __future__ import annotations

import logging
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import sync_playwright

from desktop.config import DEFAULT_CHROME_EXE, DEFAULT_CHROME_PROFILE, RamuntxoConfig
from desktop.safety_guard import SafetyGuard, is_password_field, is_protected_final_action

log = logging.getLogger("ramuntxo.chrome")

COOKIE_REJECT_PATTERNS = [
    r"tout refuser",
    r"refuser tout",
    r"continuer sans accepter",
    r"refuser et fermer",
    r"refuser les cookies",
    r"refuser",
    r"reject all",
    r"decline all",
    r"continue without accepting",
    r"only essential",
    r"uniquement les cookies essentiels",
]


class ChromeCDPController:
    """Pilote Chrome via CDP avec respect absolu des garde-fous de sécurité."""

    def __init__(self, cfg: RamuntxoConfig, safety: Optional[SafetyGuard] = None) -> None:
        self.cfg = cfg
        self.safety = safety or SafetyGuard()
        self.last_page_details: str = ""
        self.last_page_summary: str = ""

    def ensure_chrome_running(self) -> bool:
        """Vérifie si Chrome CDP répond sur le port 9222, sinon lance Chrome Ramuntxo."""
        import httpx

        url = f"{self.cfg.chrome_cdp_url}/json/version"
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code == 200:
                return True
        except Exception:
            pass

        chrome_exe = self._find_chrome_exe()
        if not chrome_exe:
            return False

        profile_dir = DEFAULT_CHROME_PROFILE
        profile_dir.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(
            [
                str(chrome_exe),
                f"--remote-debugging-port={self.cfg.chrome_cdp_port}",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(20):
            time.sleep(0.4)
            try:
                r = httpx.get(url, timeout=1.0)
                if r.status_code == 200:
                    return True
            except Exception:
                continue
        return False

    def _find_chrome_exe(self) -> Optional[Path]:
        candidates = [
            DEFAULT_CHROME_EXE,
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        ]
        for p in candidates:
            if p.exists():
                return p
        return None

    def _with_page(self, fn):
        if not self.ensure_chrome_running():
            raise RuntimeError(
                "Google Chrome Ramuntxo n'est pas joignable sur le port CDP 9222. "
                "Ouvrez le raccourci 'Chrome Ramuntxo' sur votre Bureau."
            )
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(self.cfg.chrome_cdp_url)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            pages = [pg for pg in context.pages if not pg.url.startswith("devtools://")]
            page = pages[-1] if pages else context.new_page()
            return fn(page, context)

    def get_status(self) -> dict[str, Any]:
        def _op(page, context):
            captcha = self._check_captcha_on_page(page)
            form_info = self._extract_form_structure(page)
            return {
                "connected": True,
                "url": page.url,
                "title": page.title() or "Onglet sans titre",
                "tabs_count": len(context.pages),
                "form_fields_count": len(form_info["fields"]),
                "buttons_count": len(form_info["buttons"]),
                "captcha_detected": captcha["captcha_detected"],
            }

        try:
            return self._with_page(_op)
        except Exception as exc:
            return {"connected": False, "error": str(exc)}

    def navigate(self, url: str) -> dict[str, Any]:
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
            url = "https://" + url

        def _op(page, _ctx):
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(500)
            cookies_dismissed = self._dismiss_cookies_on_page(page)
            captcha = self._check_captcha_on_page(page)
            if captcha["captcha_detected"]:
                return {
                    "ok": False,
                    "paused_for_captcha": True,
                    "url": page.url,
                    "title": page.title(),
                    "message": captcha["message"],
                }
            readout = self._extract_clean_text(page)
            form = self._extract_form_structure(page)
            self.last_page_summary = readout["summary"]
            self.last_page_details = readout["details"]
            return {
                "ok": True,
                "url": page.url,
                "title": page.title(),
                "cookies_dismissed": cookies_dismissed,
                "summary": readout["summary"],
                "details": readout["details"],
                "form_fields_count": len(form["fields"]),
            }

        return self._with_page(_op)

    def dismiss_cookies(self) -> dict[str, Any]:
        return self._with_page(lambda page, _ctx: {"dismissed": self._dismiss_cookies_on_page(page)})

    def _dismiss_cookies_on_page(self, page) -> bool:
        for pat in COOKIE_REJECT_PATTERNS:
            try:
                btn = page.get_by_role("button", name=re.compile(pat, re.IGNORECASE)).first
                if btn.is_visible(timeout=250):
                    btn.click(timeout=1500)
                    return True
            except Exception:
                pass
            try:
                link = page.get_by_role("link", name=re.compile(pat, re.IGNORECASE)).first
                if link.is_visible(timeout=200):
                    link.click(timeout=1500)
                    return True
            except Exception:
                pass
        return False

    def detect_captcha(self) -> dict[str, Any]:
        return self._with_page(lambda page, _ctx: self._check_captcha_on_page(page))

    def _check_captcha_on_page(self, page) -> dict[str, Any]:
        """Détecte un CAPTCHA / vérification humaine. Ne tente JAMAIS de le résoudre ni contourner."""
        try:
            detected = page.evaluate(
                """() => {
                    const selectors = [
                        'iframe[src*="recaptcha"]',
                        'iframe[src*="hcaptcha"]',
                        'iframe[src*="turnstile"]',
                        'iframe[title*="reCAPTCHA"]',
                        '.g-recaptcha',
                        '.h-captcha',
                        '.cf-turnstile',
                        '#cf-challenge-running'
                    ];
                    for (const sel of selectors) {
                        if (document.querySelector(sel)) return sel;
                    }
                    const txt = (document.body?.innerText || '').toLowerCase();
                    if (txt.includes('je ne suis pas un robot') || txt.includes("i'm not a robot") || txt.includes('verify you are human')) {
                        return 'text-challenge';
                    }
                    return null;
                }"""
            )
            if detected:
                return {
                    "captcha_detected": True,
                    "indicator": detected,
                    "message": (
                        "Une vérification de sécurité CAPTCHA est affichée sur la page. "
                        "Je mets l'action en pause sans insister pour vous laisser la main. "
                        "Vous pouvez la valider dans Chrome (ou utiliser son option audio d'accessibilité), puis me dire « Continue »."
                    ),
                }
        except Exception:
            pass
        return {"captcha_detected": False, "indicator": None, "message": ""}

    def read_page(self, detailed: bool = False) -> dict[str, Any]:
        def _op(page, _ctx):
            captcha = self._check_captcha_on_page(page)
            if captcha["captcha_detected"]:
                return {"ok": False, "paused_for_captcha": True, "message": captcha["message"]}
            data = self._extract_clean_text(page)
            self.last_page_summary = data["summary"]
            self.last_page_details = data["details"]
            return {
                "ok": True,
                "title": page.title(),
                "url": page.url,
                "text": data["details"] if detailed else data["summary"],
                "summary": data["summary"],
                "details": data["details"],
            }

        return self._with_page(_op)

    def _extract_clean_text(self, page) -> dict[str, str]:
        raw = page.evaluate(
            """() => {
                const clone = document.body ? document.body.cloneNode(true) : null;
                if (!clone) return '';
                const removeSel = 'script, style, noscript, nav, header, footer, aside, [role="navigation"], [role="banner"], [role="contentinfo"], [aria-hidden="true"], .cookie, #cookie, .ads, .advertisement';
                clone.querySelectorAll(removeSel).forEach(el => el.remove());
                const main = clone.querySelector('main, article, [role="main"]') || clone;
                return (main.innerText || '').replace(/\\s+/g, ' ').trim();
            }"""
        )
        raw = (raw or "").strip()
        title = page.title() or "Page sans titre"
        if not raw:
            summary = f"Page ouverte : {title}. Aucun texte principal détecté."
            return {"summary": summary, "details": summary}
        sentences = re.split(r"(?<=[.!?])\s+", raw)
        short = " ".join(sentences[:3])[:420].strip()
        summary = f"{title}. {short}"
        details = f"{title}. {raw[:3000]}"
        return {"summary": summary, "details": details}

    def inspect_form(self) -> dict[str, Any]:
        return self._with_page(lambda page, _ctx: self._extract_form_structure(page))

    def list_interactive_elements(self) -> dict[str, Any]:
        """Retourne une liste ordonnée des boutons, liens et champs cliquables visibles dans Chrome."""
        def _op(page, _ctx):
            raw = page.evaluate(
                """() => {
                    const isVis = (el) => {
                        const r = el.getBoundingClientRect();
                        const s = window.getComputedStyle(el);
                        return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                    };
                    const seen = new Set();
                    const out = [];
                    document.querySelectorAll('button, a[href], input[type="submit"], input[type="button"], [role="button"], [role="link"]').forEach((el) => {
                        if (!isVis(el)) return;
                        const label = (el.innerText || el.value || el.getAttribute('aria-label') || el.title || '').replace(/\\s+/g, ' ').trim();
                        if (!label || label.length > 80 || seen.has(label.toLowerCase())) return;
                        seen.add(label.toLowerCase());
                        const tag = el.tagName.toLowerCase();
                        out.push({
                            source: 'chrome',
                            kind: tag === 'a' ? 'Lien' : 'Bouton',
                            label: label
                        });
                    });
                    return out.slice(0, 25);
                }"""
            )
            return {"ok": True, "elements": raw}

        return self._with_page(_op)

    def _extract_form_structure(self, page) -> dict[str, Any]:
        data = page.evaluate(
            """() => {
                const isVis = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = window.getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                };
                const getLabel = (el) => {
                    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
                    if (el.id) {
                        const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                        if (lbl) return lbl.innerText.trim();
                    }
                    const parentLbl = el.closest('label');
                    if (parentLbl) return parentLbl.innerText.trim();
                    return el.placeholder || el.name || el.id || '';
                };
                const fields = [];
                document.querySelectorAll('input, textarea, select').forEach((el, idx) => {
                    if (!isVis(el)) return;
                    const type = (el.type || el.tagName).toLowerCase();
                    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(type)) return;
                    const label = getLabel(el);
                    const isPwd = type === 'password';
                    fields.push({
                        index: idx,
                        tag: el.tagName.toLowerCase(),
                        type: type,
                        id: el.id || '',
                        name: el.name || '',
                        label: label,
                        placeholder: el.placeholder || '',
                        value: isPwd ? '[PROTÉGÉ PAR CHROME]' : (el.value || ''),
                        is_password: isPwd
                    });
                });
                const buttons = [];
                document.querySelectorAll('button, input[type="submit"], input[type="button"], [role="button"]').forEach((el, idx) => {
                    if (!isVis(el)) return;
                    const label = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
                    if (!label) return;
                    buttons.push({
                        index: idx,
                        label: label,
                        type: (el.type || '').toLowerCase()
                    });
                });
                return { title: document.title, url: location.href, fields, buttons };
            }"""
        )
        # Double garde-fou Python pour masquer les mots de passe même si un champ est mal typé
        for f in data.get("fields", []):
            if is_password_field(f.get("type", ""), f.get("name", ""), f.get("label", ""), f.get("placeholder", "")):
                f["is_password"] = True
                f["value"] = "[PROTÉGÉ PAR CHROME]"
        return data

    def fill_field(self, field_query: str, value: str) -> dict[str, Any]:
        """Remplit un champ par label/placeholder/name/id sans JAMAIS soumettre le formulaire."""
        if is_password_field(label=field_query, name=field_query):
            raise PermissionError(
                "Sécurité Ramuntxo : impossible de saisir un mot de passe à la voix. "
                "Laissez Google Chrome remplir automatiquement votre mot de passe."
            )

        def _op(page, _ctx):
            captcha = self._check_captcha_on_page(page)
            if captcha["captcha_detected"]:
                return {"ok": False, "paused_for_captcha": True, "message": captcha["message"]}

            # Chercher par label, placeholder, name, id ou premier champ texte visible
            locators = [
                page.get_by_label(re.compile(re.escape(field_query), re.IGNORECASE)).first,
                page.get_by_placeholder(re.compile(re.escape(field_query), re.IGNORECASE)).first,
                page.locator(f'input[name="{field_query}"], textarea[name="{field_query}"], #{field_query}').first,
            ]
            target = None
            for loc in locators:
                try:
                    if loc.count() > 0 and loc.is_visible(timeout=500):
                        target = loc
                        break
                except Exception:
                    continue

            if target is None:
                # Repli : correspondance partielle sur tous les champs visibles non-mot de passe
                form = self._extract_form_structure(page)
                q = field_query.lower()
                for f in form["fields"]:
                    hay = f"{f['label']} {f['placeholder']} {f['name']} {f['id']}".lower()
                    if q in hay:
                        if f["is_password"]:
                            raise PermissionError("Champ mot de passe protégé : utilisez le gestionnaire Chrome.")
                        if f["id"]:
                            target = page.locator(f"#{f['id']}").first
                        elif f["name"]:
                            target = page.locator(f'[name="{f["name"]}"]').first
                        break

            if target is None:
                return {"ok": False, "error": f"Champ « {field_query} » introuvable sur la page."}

            input_type = (target.get_attribute("type") or "text").lower()
            input_name = target.get_attribute("name") or field_query
            if is_password_field(field_type=input_type, name=input_name, label=field_query):
                raise PermissionError("Champ mot de passe protégé : utilisez le gestionnaire Chrome.")

            target.click(timeout=2000)
            target.fill(value, timeout=3000)
            self.safety.record_filled_field(field_query, value, field_type=input_type)
            return {
                "ok": True,
                "field": field_query,
                "value": value,
                "submitted": False,
                "message": f"Champ « {field_query} » rempli avec « {value} ». Rien n'a été validé ni envoyé.",
            }

        return self._with_page(_op)

    def clear_last_field(self, field_query: str) -> dict[str, Any]:
        return self.fill_field(field_query, "")

    def click_safe(self, button_label: str) -> dict[str, Any]:
        """Clique sur un bouton non-final. Bloque toute action Envoyer/Valider/Confirmer/Payer !"""
        if is_protected_final_action(button_label):
            pending = self.safety.create_pending(
                action_type="chrome_click",
                description=f"cliquer sur le bouton « {button_label} »",
                target_label=button_label,
                callback=lambda: self.click_confirmed(button_label, pending.token),
            )
            return {
                "ok": False,
                "requires_confirmation": True,
                "confirmation_token": pending.token,
                "readback": pending.build_readback_french(),
            }

        def _op(page, _ctx):
            captcha = self._check_captcha_on_page(page)
            if captcha["captcha_detected"]:
                return {"ok": False, "paused_for_captcha": True, "message": captcha["message"]}

            btn = page.get_by_role("button", name=re.compile(re.escape(button_label), re.IGNORECASE)).first
            if btn.count() == 0:
                btn = page.get_by_role("link", name=re.compile(re.escape(button_label), re.IGNORECASE)).first
            if btn.count() == 0:
                return {"ok": False, "error": f"Élément « {button_label} » introuvable."}

            btn_type = (btn.get_attribute("type") or "").lower()
            actual_text = (btn.inner_text() or button_label).strip()
            if is_protected_final_action(actual_text, element_type=btn_type):
                pending = self.safety.create_pending(
                    action_type="chrome_click",
                    description=f"cliquer sur « {actual_text} »",
                    target_label=actual_text,
                    callback=lambda: self.click_confirmed(actual_text, pending.token),
                )
                return {
                    "ok": False,
                    "requires_confirmation": True,
                    "confirmation_token": pending.token,
                    "readback": pending.build_readback_french(),
                }

            btn.click(timeout=3000)
            return {"ok": True, "clicked": actual_text}

        return self._with_page(_op)

    def click_confirmed(self, button_label: str, confirmation_token: str) -> dict[str, Any]:
        """Exécute un clic final UNIQUEMENT avec un jeton approuvé après 'Oui, valide'."""
        if not self.safety.consume_approved_token(confirmation_token):
            return {
                "ok": False,
                "error": "Validation refusée : aucun accord vocal explicite 'Oui, valide' actif.",
            }

        def _op(page, _ctx):
            btn = page.get_by_role("button", name=re.compile(re.escape(button_label), re.IGNORECASE)).first
            if btn.count() == 0:
                btn = page.locator(f'input[type="submit"][value*="{button_label}"], button:has-text("{button_label}")').first
            btn.click(timeout=3000)
            self.safety.last_filled_fields.clear()
            return {"ok": True, "confirmed_click": button_label}

        return self._with_page(_op)
