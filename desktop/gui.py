"""Interface graphique PC Windows de Ramuntxo — Assistant Vocal Personnel.

Design accessible à haut contraste (utilisable par une personne malvoyante comme voyante) :
- Fond sombre bleu nuit (#0B1220), texte blanc lisible (#FFFFFF), contours nets autour de chaque élément cliquable.
- Logo officiel Ramuntxo (fenêtre .ico + en-tête PNG).
- État en temps réel (En veille / À l'écoute / En cours / Confirmation requise).
- Transcription en direct + historique des actions.
- Raccourci clavier global Ctrl + Espace (fonctionne depuis n'importe quelle application Windows).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import os
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk
from typing import Optional

from PIL import Image, ImageTk

from desktop.audio_manager import AudioManager
from desktop.brain import RamuntxoBrain
from desktop.chrome_controller import ChromeCDPController
from desktop.config import (
    APP_TITLE,
    DEFAULT_CHROME_EXE,
    DEFAULT_CHROME_PROFILE,
    FRENCH_EDGE_VOICES,
    LOGO_ICO,
    LOGO_PNG,
    RamuntxoConfig,
    ensure_openjarvis_config,
)
from desktop.echo_feedback import EchoFeedback
from desktop.safety_guard import SafetyGuard
from desktop.stt_engine import STTEngine
from desktop.tts_engine import TTSEngine
from desktop.wake_commands import extract_spellable_token, parse_voice_input, spell_out_french
from desktop.windows_controller import WindowsUIAController

log = logging.getLogger("ramuntxo.gui")

# Palette bleu nuit haut contraste
BG_MAIN = "#0B1220"
BG_PANEL = "#131E33"
BG_BOX = "#090F1B"
BG_BTN = "#1A2942"
BG_BTN_ACTIVE = "#253C61"
FG_WHITE = "#FFFFFF"
FG_MUTED = "#CBD5E1"
BORDER_CYAN = "#60A5FA"
ACCENT_GOLD = "#F5B841"
ACCENT_GREEN = "#22C55E"
ACCENT_RED = "#EF4444"
ACCENT_AMBER = "#F59E0B"
ACCENT_BLUE = "#38BDF8"


class GlobalHotkeyListener(threading.Thread):
    """Écoute Ctrl + Espace globalement sous Windows via RegisterHotKey (aucun droit admin requis)."""

    MOD_CONTROL = 0x0002
    VK_SPACE = 0x20
    WM_HOTKEY = 0x0312
    HOTKEY_ID = 0x5241  # 'RA'

    def __init__(self, on_trigger) -> None:
        super().__init__(daemon=True)
        self.on_trigger = on_trigger
        self._stop_flag = False
        self._tid = None

    def run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        registered = user32.RegisterHotKey(None, self.HOTKEY_ID, self.MOD_CONTROL, self.VK_SPACE)
        if not registered:
            log.warning("Ctrl+Espace global déjà utilisé par une autre app (raccourci local actif).")
            return
        try:
            msg = ctypes.wintypes.MSG()
            while not self._stop_flag:
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == self.WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    self.on_trigger()
        finally:
            user32.UnregisterHotKey(None, self.HOTKEY_ID)

    def stop(self) -> None:
        self._stop_flag = True
        if self._tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass


class RamuntxoDesktopApp:
    """Application complète PC Windows Ramuntxo."""

    def __init__(self, headless_announce_ready: bool = True, start_stt: bool = True) -> None:
        self.cfg = RamuntxoConfig.load()
        ensure_openjarvis_config(self.cfg)

        self.audio = AudioManager()
        self.tts = TTSEngine(self.cfg, self.audio)
        self.stt = STTEngine(self.cfg, self.audio)
        self.echo = EchoFeedback(self.audio, interval_sec=self.cfg.echo_interval_sec)
        self.safety = SafetyGuard()
        self.chrome = ChromeCDPController(self.cfg, self.safety)
        self.windows = WindowsUIAController(self.safety)
        self.brain = RamuntxoBrain(self.cfg, self.chrome, self.windows, self.safety)

        self.is_awake = False
        self.last_spoken = "Ramuntxo prêt."
        self.last_details = (
            "Ramuntxo fonctionne en local avec Ollama et Whisper. "
            "Commandes prioritaires : Stop, Annule, Répète, Où suis-je, Plus vite, Moins vite, Épelle, Détails, Dodo Ramuntxo."
        )
        self.last_spellable = ""
        self._busy_lock = threading.Lock()
        self._announce_ready = headless_announce_ready
        self._start_stt = start_stt

        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG_MAIN)
        self.root.geometry("1040x760")
        self.root.minsize(780, 620)
        self._apply_window_icon()

        self._logo_photo: Optional[ImageTk.PhotoImage] = None
        self._build_ui()

        # Raccourci local + global Ctrl+Espace
        self.root.bind_all("<Control-space>", lambda _e: self.toggle_listen_shortcut())
        self.hotkey = GlobalHotkeyListener(lambda: self.root.after(0, self.toggle_listen_shortcut))
        self.hotkey.start()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(350, self._on_startup)

    def _apply_window_icon(self) -> None:
        try:
            # Identifiant d'application Windows pour afficher l'icône Ramuntxo dans la barre des tâches
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Ramuntxo.AssistantVocal.1")
        except Exception:
            pass
        if LOGO_ICO.exists():
            try:
                self.root.iconbitmap(default=str(LOGO_ICO))
            except Exception as exc:
                log.warning("Impossible d'appliquer l'icône .ico : %s", exc)

    def _make_btn(
        self,
        parent,
        text: str,
        command,
        border_color: str = BORDER_CYAN,
        bg: str = BG_BTN,
        font_size: int = 12,
        padx: int = 12,
        pady: int = 10,
    ) -> tk.Frame:
        """Crée un bouton entouré d'un contour net très visible (accessibilité malvoyant)."""
        frame = tk.Frame(parent, bg=border_color, padx=2, pady=2)
        btn = tk.Button(
            frame,
            text=text,
            command=command,
            bg=bg,
            fg=FG_WHITE,
            activebackground=BG_BTN_ACTIVE,
            activeforeground=FG_WHITE,
            relief=tk.FLAT,
            font=("Segoe UI", font_size, "bold"),
            cursor="hand2",
            padx=padx,
            pady=pady,
            highlightthickness=2,
            highlightbackground=border_color,
            highlightcolor="#FDE047",
        )
        btn.pack(fill=tk.BOTH, expand=True)
        frame._button = btn  # type: ignore[attr-defined]
        return frame

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_MAIN, padx=16, pady=14)
        outer.pack(fill=tk.BOTH, expand=True)

        # ---- En-tête : Logo + Titre + Badge d'état ----
        header_border = tk.Frame(outer, bg=BORDER_CYAN, padx=2, pady=2)
        header_border.pack(fill=tk.X, pady=(0, 12))
        header = tk.Frame(header_border, bg=BG_PANEL, padx=16, pady=12)
        header.pack(fill=tk.X)

        if LOGO_PNG.exists():
            img = Image.open(LOGO_PNG).resize((72, 72), Image.Resampling.LANCZOS)
            self._logo_photo = ImageTk.PhotoImage(img)
            logo_lbl = tk.Label(header, image=self._logo_photo, bg=ACCENT_GOLD, bd=2, relief=tk.SOLID)
            logo_lbl.pack(side=tk.LEFT, padx=(0, 14))

        title_box = tk.Frame(header, bg=BG_PANEL)
        title_box.pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(
            title_box,
            text=APP_TITLE,
            font=("Segoe UI", 18, "bold"),
            fg=ACCENT_GOLD,
            bg=BG_PANEL,
            anchor="w",
        ).pack(anchor="w")
        self.subtitle_lbl = tk.Label(
            title_box,
            text=f"Local PC • Ollama ({self.brain.active_model}) • Raccourci secours : Ctrl + Espace",
            font=("Segoe UI", 10),
            fg=FG_MUTED,
            bg=BG_PANEL,
            anchor="w",
        )
        self.subtitle_lbl.pack(anchor="w", pady=(2, 0))

        self.status_border = tk.Frame(header, bg="#94A3B8", padx=3, pady=3)
        self.status_border.pack(side=tk.RIGHT, padx=(10, 0))
        self.status_lbl = tk.Label(
            self.status_border,
            text="● En veille",
            font=("Segoe UI", 13, "bold"),
            fg=FG_WHITE,
            bg=BG_BTN,
            padx=16,
            pady=8,
        )
        self.status_lbl.pack()

        # ---- Bandeau de confirmation obligatoire (masqué par défaut) ----
        self.confirm_outer = tk.Frame(outer, bg=ACCENT_AMBER, padx=3, pady=3)
        self.confirm_inner = tk.Frame(self.confirm_outer, bg="#261B07", padx=14, pady=10)
        self.confirm_inner.pack(fill=tk.X)
        tk.Label(
            self.confirm_inner,
            text="CONFIRMATION OBLIGATOIRE AVANT VALIDATION FINALE",
            font=("Segoe UI", 11, "bold"),
            fg=ACCENT_GOLD,
            bg="#261B07",
            anchor="w",
        ).pack(fill=tk.X)
        self.confirm_text_lbl = tk.Label(
            self.confirm_inner,
            text="",
            font=("Segoe UI", 11),
            fg=FG_WHITE,
            bg="#261B07",
            justify=tk.LEFT,
            wraplength=920,
            anchor="w",
        )
        self.confirm_text_lbl.pack(fill=tk.X, pady=(4, 8))
        cbtns = tk.Frame(self.confirm_inner, bg="#261B07")
        cbtns.pack(fill=tk.X)
        self._make_btn(cbtns, "Oui, valide", self.confirm_yes_action, border_color=ACCENT_GREEN, bg="#14532D").pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8)
        )
        self._make_btn(cbtns, "Annule", self.cancel_action, border_color=ACCENT_RED, bg="#450A0A").pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        # ---- Boutons principaux (Écouter / Stop) ----
        main_controls = tk.Frame(outer, bg=BG_MAIN)
        main_controls.pack(fill=tk.X, pady=(0, 10))
        self.listen_btn_frame = self._make_btn(
            main_controls,
            "Activer l'écoute (« Ramuntxo » / Ctrl+Espace)",
            self.toggle_listen_shortcut,
            border_color=ACCENT_GREEN,
            bg="#0F2E1D",
            font_size=13,
            pady=12,
        )
        self.listen_btn_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))

        self._make_btn(
            main_controls,
            "STOP (couper la voix)",
            lambda: self.submit_text("stop", force_awake=True),
            border_color=ACCENT_RED,
            bg="#3B1217",
            font_size=13,
            pady=12,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # ---- Barre des commandes prioritaires ----
        quick_row = tk.Frame(outer, bg=BG_MAIN)
        quick_row.pack(fill=tk.X, pady=(0, 10))
        for label, cmd in [
            ("Où suis-je ?", "où suis-je"),
            ("Répète", "répète"),
            ("Épelle", "épelle"),
            ("Détails", "détails"),
            ("Moins vite", "moins vite"),
            ("Plus vite", "plus vite"),
            ("Annule", "annule"),
            ("Dodo Ramuntxo", "dodo ramuntxo"),
        ]:
            self._make_btn(
                quick_row,
                label,
                lambda c=cmd: self.submit_text(c, force_awake=True),
                font_size=10,
                padx=8,
                pady=7,
            ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)

        # ---- Zone centrale : Transcription en direct + Réponse + Audio/Voix ----
        mid = tk.Frame(outer, bg=BG_MAIN)
        mid.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)
        mid.rowconfigure(0, weight=1)

        # Colonne gauche : Transcription en direct & Réponse
        left_border = tk.Frame(mid, bg=BORDER_CYAN, padx=2, pady=2)
        left_border.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left_panel = tk.Frame(left_border, bg=BG_PANEL, padx=12, pady=10)
        left_panel.pack(fill=tk.BOTH, expand=True)

        tk.Label(left_panel, text="Transcription en direct", font=("Segoe UI", 12, "bold"), fg=ACCENT_GOLD, bg=BG_PANEL, anchor="w").pack(fill=tk.X)
        self.transcript_box = tk.Text(
            left_panel,
            height=4,
            bg=BG_BOX,
            fg=FG_WHITE,
            font=("Segoe UI", 12),
            wrap=tk.WORD,
            relief=tk.SOLID,
            bd=2,
            padx=10,
            pady=8,
        )
        self.transcript_box.pack(fill=tk.X, pady=(4, 10))
        self.transcript_box.insert("1.0", "En attente. Dites « Ramuntxo » (Ramountcho) ou appuyez sur Ctrl + Espace.")
        self.transcript_box.configure(state=tk.DISABLED)

        tk.Label(left_panel, text="Réponse de Ramuntxo", font=("Segoe UI", 12, "bold"), fg=ACCENT_GOLD, bg=BG_PANEL, anchor="w").pack(fill=tk.X)
        self.reply_box = tk.Text(
            left_panel,
            height=5,
            bg=BG_BOX,
            fg=FG_WHITE,
            font=("Segoe UI", 12),
            wrap=tk.WORD,
            relief=tk.SOLID,
            bd=2,
            padx=10,
            pady=8,
        )
        self.reply_box.pack(fill=tk.BOTH, expand=True, pady=(4, 8))
        self.reply_box.insert("1.0", "Initialisation en cours...")
        self.reply_box.configure(state=tk.DISABLED)

        # Barre audio & voix
        audio_bar = tk.Frame(left_panel, bg=BG_PANEL)
        audio_bar.pack(fill=tk.X, pady=(4, 0))
        self.audio_info_lbl = tk.Label(
            audio_bar,
            text=self._format_audio_route_label(),
            font=("Segoe UI", 9),
            fg=FG_MUTED,
            bg=BG_PANEL,
            anchor="w",
            wraplength=430,
            justify=tk.LEFT,
        )
        self.audio_info_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(
            audio_bar,
            "Actualiser audio",
            self.refresh_audio_action,
            border_color=ACCENT_BLUE,
            font_size=9,
            padx=8,
            pady=5,
        ).pack(side=tk.RIGHT)

        voice_bar = tk.Frame(left_panel, bg=BG_PANEL)
        voice_bar.pack(fill=tk.X, pady=(8, 0))
        tk.Label(voice_bar, text="Voix :", font=("Segoe UI", 10, "bold"), fg=FG_WHITE, bg=BG_PANEL).pack(side=tk.LEFT, padx=(0, 6))
        self.voice_var = tk.StringVar(value=self.cfg.edge_voice)
        voice_combo = ttk.Combobox(
            voice_bar,
            textvariable=self.voice_var,
            values=[v[0] for v in FRENCH_EDGE_VOICES],
            state="readonly",
            width=30,
        )
        voice_combo.pack(side=tk.LEFT, padx=(0, 10))
        voice_combo.bind("<<ComboboxSelected>>", self._on_voice_change)

        self.rate_lbl = tk.Label(
            voice_bar,
            text=f"Vitesse : {int(round(self.cfg.speech_rate * 100))} %",
            font=("Segoe UI", 10, "bold"),
            fg=ACCENT_GOLD,
            bg=BG_PANEL,
        )
        self.rate_lbl.pack(side=tk.RIGHT)

        # Colonne droite : Historique des actions + Raccourcis Google Chrome CDP
        right_border = tk.Frame(mid, bg=BORDER_CYAN, padx=2, pady=2)
        right_border.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right_panel = tk.Frame(right_border, bg=BG_PANEL, padx=12, pady=10)
        right_panel.pack(fill=tk.BOTH, expand=True)

        tk.Label(right_panel, text="Historique des actions", font=("Segoe UI", 12, "bold"), fg=ACCENT_GOLD, bg=BG_PANEL, anchor="w").pack(fill=tk.X)
        self.history_box = tk.Text(
            right_panel,
            bg=BG_BOX,
            fg=FG_WHITE,
            font=("Segoe UI", 10),
            wrap=tk.WORD,
            relief=tk.SOLID,
            bd=2,
            padx=10,
            pady=8,
        )
        self.history_box.pack(fill=tk.BOTH, expand=True, pady=(4, 10))
        self.history_box.configure(state=tk.DISABLED)

        google_row = tk.Frame(right_panel, bg=BG_PANEL)
        google_row.pack(fill=tk.X)
        self._make_btn(google_row, "Chrome Ramuntxo", self.launch_chrome_cdp, border_color=ACCENT_BLUE, bg="#102A42", font_size=10, pady=7).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        self._make_btn(google_row, "Gmail", lambda: self.submit_text("ouvre gmail", force_awake=True), border_color=ACCENT_BLUE, bg="#102A42", font_size=10, pady=7).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        self._make_btn(google_row, "Drive", lambda: self.submit_text("ouvre drive", force_awake=True), border_color=ACCENT_BLUE, bg="#102A42", font_size=10, pady=7).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)

        # ---- Saisie texte de secours ----
        input_row = tk.Frame(outer, bg=BG_MAIN)
        input_row.pack(fill=tk.X)
        entry_border = tk.Frame(input_row, bg=BORDER_CYAN, padx=2, pady=2)
        entry_border.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.text_entry = tk.Entry(
            entry_border,
            bg=BG_BOX,
            fg=FG_WHITE,
            insertbackground=FG_WHITE,
            font=("Segoe UI", 12),
            relief=tk.FLAT,
        )
        self.text_entry.pack(fill=tk.BOTH, expand=True, ipady=8, padx=8)
        self.text_entry.bind("<Return>", lambda _e: self._on_text_submit())

        self._make_btn(input_row, "Envoyer la commande", self._on_text_submit, border_color=ACCENT_GOLD, font_size=11, pady=8).pack(side=tk.RIGHT)

    def _format_audio_route_label(self) -> str:
        r = self.audio.current_route
        return f"Micro ({r.input_priority}) : {r.input_name}\nSortie ({r.output_priority}) : {r.output_name}"

    def _set_text_widget(self, widget: tk.Text, value: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", value)
        widget.configure(state=tk.DISABLED)

    def _append_history(self, role: str, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {role} : {text}\n"

        def _do():
            self.history_box.configure(state=tk.NORMAL)
            self.history_box.insert("1.0", line)
            self.history_box.configure(state=tk.DISABLED)

        self.root.after(0, _do)

    def set_status(self, mode: str, custom_text: Optional[str] = None) -> None:
        styles = {
            "veille": ("#94A3B8", BG_BTN, "● En veille"),
            "ecoute": (ACCENT_GREEN, "#0F2E1D", "● À l'écoute"),
            "encours": (ACCENT_BLUE, "#0D293E", "● En cours"),
            "validation": (ACCENT_AMBER, "#362208", "● Confirmation requise"),
        }
        border, bg, default_txt = styles.get(mode, styles["veille"])
        label_txt = f"● {custom_text}" if custom_text else default_txt

        def _do():
            self.status_border.configure(bg=border)
            self.status_lbl.configure(text=label_txt, bg=bg)
            btn_txt = (
                "Ramuntxo est à l'écoute (Ctrl+Espace pour mettre en veille)"
                if self.is_awake
                else "Activer l'écoute (« Ramuntxo » / Ctrl+Espace)"
            )
            self.listen_btn_frame._button.configure(text=btn_txt)  # type: ignore[attr-defined]

        self.root.after(0, _do)

    def _show_confirmation_banner(self, text: str) -> None:
        def _do():
            self.confirm_text_lbl.configure(text=text)
            if not self.confirm_outer.winfo_ismapped():
                self.confirm_outer.pack(fill=tk.X, pady=(0, 10), before=self.listen_btn_frame.master)

        self.root.after(0, _do)

    def _hide_confirmation_banner(self) -> None:
        def _do():
            if self.confirm_outer.winfo_ismapped():
                self.confirm_outer.pack_forget()

        self.root.after(0, _do)

    def _speak_async(self, text: str, remember: bool = True, rate_override: Optional[float] = None) -> None:
        if remember:
            self.last_spoken = text
            tok = extract_spellable_token(text)
            if tok:
                self.last_spellable = tok
        self.root.after(0, lambda: self._set_text_widget(self.reply_box, text))

        def _run():
            self.tts.speak(text, rate=rate_override)

        threading.Thread(target=_run, daemon=True).start()

    def _on_startup(self) -> None:
        self._append_history("Système", f"Démarré avec Ollama ({self.brain.active_model})")
        self.set_status("veille")

        if self._start_stt:
            self.stt.start_background_loop(
                on_transcript=lambda txt: self.submit_text(txt, force_awake=False),
                on_error=lambda msg: self._append_history("Audio", msg),
                is_tts_playing=lambda: self.tts.is_speaking,
            )

        if self._announce_ready:
            def _ready():
                self.audio.play_wake_beep()
                engine_used = self.tts.speak("Ramuntxo prêt.")
                self._append_history("Voix", f"Signal de démarrage joué ({engine_used})")
                self.root.after(0, lambda: self._set_text_widget(self.reply_box, "Ramuntxo prêt. Dites « Ramuntxo » ou appuyez sur Ctrl + Espace."))

            threading.Thread(target=_ready, daemon=True).start()

    def _on_voice_change(self, _event=None) -> None:
        self.cfg.edge_voice = self.voice_var.get()
        self.cfg.save()
        self._append_history("Voix", f"Voix sélectionnée : {self.cfg.edge_voice}")
        self._speak_async("Voici ma nouvelle voix française.", remember=False)

    def refresh_audio_action(self) -> None:
        self.audio.refresh_devices(reinit=True)
        self.audio_info_lbl.configure(text=self._format_audio_route_label())
        self._append_history("Audio", f"Routage mis à jour : {self.audio.current_route.output_priority}")
        self._speak_async("Périphériques audio réinitialisés.", remember=False)

    def launch_chrome_cdp(self) -> None:
        def _go():
            ok = self.chrome.ensure_chrome_running()
            if ok:
                self._append_history("Chrome", "Google Chrome Ramuntxo connecté sur le port CDP 9222")
                self._speak_async("Google Chrome Ramuntxo est prêt.")
            else:
                self._append_history("Chrome", "Impossible de lancer Chrome CDP")
                self._speak_async("Je n'ai pas pu démarrer Google Chrome Ramuntxo.")

        threading.Thread(target=_go, daemon=True).start()

    def toggle_listen_shortcut(self) -> None:
        """Déclenche ou coupe l'écoute instantanément (Ctrl + Espace ou bouton principal)."""
        self.tts.stop()
        self.echo.stop()
        if not self.is_awake:
            self.is_awake = True
            self.set_status("ecoute")
            self._append_history("Activation", "Écoute activée (Ctrl+Espace)")
            threading.Thread(target=self.audio.play_wake_beep, daemon=True).start()
            self._speak_async("Oui, je vous écoute.", remember=False)
        else:
            self.is_awake = False
            self.set_status("veille")
            self._append_history("Veille", "Écoute mise en veille")
            threading.Thread(target=self.audio.play_sleep_beep, daemon=True).start()

    def _on_text_submit(self) -> None:
        txt = self.text_entry.get().strip()
        if not txt:
            return
        self.text_entry.delete(0, tk.END)
        self.submit_text(txt, force_awake=True)

    def confirm_yes_action(self) -> None:
        self.submit_text("Oui, valide", force_awake=True)

    def cancel_action(self) -> None:
        self.submit_text("Annule", force_awake=True)

    def submit_text(self, raw_text: str, force_awake: bool = False) -> None:
        threading.Thread(target=self._process_input, args=(raw_text, force_awake), daemon=True).start()

    def _process_input(self, raw_text: str, force_awake: bool) -> None:
        cmd = parse_voice_input(
            raw_text,
            is_awake=(self.is_awake or force_awake),
            awaiting_confirmation=self.safety.has_pending,
            sensitivity=self.cfg.wake_sensitivity,
        )

        if cmd.kind in ("empty", "ignored_sleeping"):
            return

        self.root.after(0, lambda: self._set_text_widget(self.transcript_box, raw_text))

        # 1. STOP prioritaire immédiat (hors verrou)
        if cmd.kind == "stop":
            self.tts.stop()
            self.echo.stop()
            self._append_history("Commande", "Stop")
            self.set_status("ecoute" if self.is_awake else "veille")
            return

        with self._busy_lock:
            # 2. Mise en veille : Dodo Ramuntxo
            if cmd.kind == "sleep":
                self.tts.stop()
                self.echo.stop()
                self.is_awake = False
                self.safety.cancel_pending()
                self._hide_confirmation_banner()
                self.set_status("veille")
                self._append_history("Veille", f"Dodo Ramuntxo ({cmd.matched_variant})")
                self.audio.play_sleep_beep()
                self.tts.speak("Je passe en veille. Appelez-moi quand vous aurez besoin.")
                return

            # 3. Réveil seul : Ramuntxo (Ramountcho...)
            if cmd.kind == "wake":
                self.is_awake = True
                self.set_status("ecoute")
                self._append_history("Réveil", f"Mot détecté : {cmd.matched_variant}")
                self.audio.play_wake_beep()
                self._speak_async("Oui, je vous écoute.", remember=False)
                return

            # Si déclenché avec mot de réveil + commande directe
            if cmd.matched_variant and not self.is_awake:
                self.is_awake = True
                self.audio.play_wake_beep()

            # 4. Protection mots de passe
            if cmd.kind == "password_block":
                self._append_history("Sécurité", "Protection mot de passe")
                self._speak_async(
                    "Pour votre sécurité, je ne dicte et ne lis jamais de mot de passe. "
                    "Appuyez-vous sur le gestionnaire de mots de passe intégré de Google Chrome."
                )
                return

            # 5. Confirmation vocale "Oui, valide"
            if cmd.kind == "confirm_yes":
                approved = self.safety.approve_pending()
                self._hide_confirmation_banner()
                if not approved:
                    self._speak_async("Aucune validation n'est en attente.")
                    return
                self.set_status("encours", "Validation en cours")
                self._append_history("Validé", approved.description)
                try:
                    if approved.callback:
                        res = approved.callback()
                        msg = "C'est validé et exécuté." if isinstance(res, dict) and res.get("ok") else "Action validée."
                    else:
                        msg = "C'est validé."
                except Exception as exc:
                    msg = f"Je n'ai pas pu finaliser l'action : {exc}"
                self.set_status("ecoute")
                self._speak_async(msg)
                return

            # 6. Annule
            if cmd.kind == "cancel":
                if self.safety.has_pending:
                    cancelled = self.safety.cancel_pending()
                    self._hide_confirmation_banner()
                    self.set_status("ecoute")
                    self._append_history("Annulé", cancelled.description if cancelled else "Action en attente")
                    self._speak_async("D'accord, j'ai annulé avant validation.")
                    return
                if self.brain.last_field_filled:
                    fq = self.brain.last_field_filled
                    self.brain.last_field_filled = None
                    try:
                        self.chrome.clear_last_field(fq)
                        self._append_history("Annulé", f"Champ vidé : {fq}")
                        self._speak_async(f"J'ai effacé le champ {fq}.")
                        return
                    except Exception:
                        pass
                self._append_history("Commande", "Annule")
                self._speak_async("Dernière saisie annulée.")
                return

            # 7. Répète
            if cmd.kind == "repeat":
                self._append_history("Commande", "Répète")
                self._speak_async(self.last_spoken, remember=False)
                return

            # 8. Où suis-je ? / État
            if cmd.kind == "where":
                self.set_status("encours", "Analyse du contexte")
                summary, details = self.brain.describe_where_am_i()
                self.last_details = details
                self.set_status("ecoute" if self.is_awake else "veille")
                self._append_history("Où suis-je", summary)
                self._speak_async(summary)
                return

            # 9. Plus vite / Moins vite
            if cmd.kind == "faster":
                self.cfg.speech_rate = min(1.8, round(self.cfg.speech_rate + 0.15, 2))
                self.cfg.save()
                pct = int(round(self.cfg.speech_rate * 100))
                self.root.after(0, lambda: self.rate_lbl.configure(text=f"Vitesse : {pct} %"))
                self._append_history("Vitesse", f"Augmentée à {pct} %")
                self._speak_async(f"C'est noté, j'accélère à {pct} pour cent.")
                return

            if cmd.kind == "slower":
                self.cfg.speech_rate = max(0.7, round(self.cfg.speech_rate - 0.15, 2))
                self.cfg.save()
                pct = int(round(self.cfg.speech_rate * 100))
                self.root.after(0, lambda: self.rate_lbl.configure(text=f"Vitesse : {pct} %"))
                self._append_history("Vitesse", f"Réduite à {pct} %")
                self._speak_async(f"D'accord, je ralentis à {pct} pour cent.")
                return

            # 10. Épelle
            if cmd.kind == "spell":
                target = cmd.payload or self.last_spellable or extract_spellable_token(self.last_spoken)
                if not target:
                    self._speak_async("Je n'ai pas d'adresse e-mail, de code ou de numéro récent à épeler.")
                    return
                spelled = spell_out_french(target)
                self._append_history("Épelle", f"{target} → {spelled}")
                slow_rate = max(0.72, self.cfg.speech_rate - 0.18)
                self._speak_async(f"J'épelle {target} : {spelled}.", remember=False, rate_override=slow_rate)
                return

            # 11. Détails
            if cmd.kind == "details":
                self._append_history("Détails", "Lecture approfondie")
                self._speak_async(self.last_details or self.last_spoken, remember=False)
                return

            # 12. Requête générale -> Brain (OpenJarvis / Ollama + Chrome CDP + Windows UIA) avec Mode Écho permanent
            self._append_history("Vous", cmd.payload)
            tok = extract_spellable_token(cmd.payload)
            if tok:
                self.last_spellable = tok

            self.set_status("encours", "Je réfléchis...")
            self.echo.start(status_callback=lambda lbl: self.set_status("encours", lbl), label="En cours...")

            def _announce_step(step_msg: str) -> None:
                self.set_status("encours", step_msg)
                self._append_history("Écho", step_msg)
                self.tts.speak(step_msg)

            try:
                result = self.brain.ask(cmd.payload, announce=_announce_step)
            finally:
                self.echo.stop()

            reply = result.get("reply", "C'est fait.")
            if result.get("details"):
                self.last_details = result["details"]

            if result.get("requires_confirmation") or self.safety.has_pending:
                self.set_status("validation", "Confirmation requise")
                self._show_confirmation_banner(reply)
                self.audio.play_confirm_chime()
                self._append_history("Confirmation", reply)
                self._speak_async(reply)
            else:
                self.set_status("ecoute" if self.is_awake else "veille")
                self._append_history("Ramuntxo", reply)
                self._speak_async(reply)

    def on_close(self) -> None:
        self.tts.stop()
        self.echo.stop()
        self.stt.stop_background_loop()
        self.hotkey.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
