"""Interface PC Windows repensée pour un utilisateur aveugle / malvoyant (substitution clavier & souris par la voix).

Principes clés :
- Interface épurée, très contrastée (Bleu nuit OU Noir pur & Jaune vif), police ajustable jusqu'à Très Grand.
- Bouton ⚙ Paramètres bien visible (ou Ctrl+, ou "Ouvre les paramètres") pour tout personnaliser.
- 2 boutons géants (Écouter / Stop) + 4 boutons d'usage réel (Mode Dictée clavier vocal, Où suis-je / Lire l'écran, Lister les boutons cliquables, Piloter Chrome & Google).
- Mode lecteur d'écran intégré : annonce à voix haute le bouton sélectionné au clavier (Tab).
- Latence minimale : exécution <100 ms des commandes clavier/souris + cache RAM 0 ms + streaming Ollama -> TTS phrase par phrase.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import threading
import tkinter as tk
from datetime import datetime
from typing import Optional

from PIL import Image, ImageTk

from desktop.audio_manager import AudioManager
from desktop.brain import RamuntxoBrain
from desktop.chrome_controller import ChromeCDPController
from desktop.config import (
    APP_TITLE,
    FONT_SCALES,
    LOGO_ICO,
    LOGO_PNG,
    RamuntxoConfig,
    THEMES,
    VOICE_CATALOG,
    ensure_openjarvis_config,
)
from desktop.echo_feedback import EchoFeedback
from desktop.safety_guard import SafetyGuard
from desktop.settings_dialog import SettingsDialog
from desktop.stt_engine import STTEngine
from desktop.tts_engine import TTSEngine
from desktop.wake_commands import extract_spellable_token, parse_voice_input, spell_out_french
from desktop.windows_controller import WindowsUIAController

log = logging.getLogger("ramuntxo.gui")


class GlobalHotkeyListener(threading.Thread):
    """Raccourcis globaux Windows sans droits admin : Ctrl+Espace (Écouter/Stop) et Ctrl+Maj+D (Mode Dictée)."""

    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    VK_SPACE = 0x20
    VK_D = 0x44
    WM_HOTKEY = 0x0312
    ID_LISTEN = 0x5241
    ID_DICTATION = 0x5242

    def __init__(self, on_listen, on_dictation) -> None:
        super().__init__(daemon=True)
        self.on_listen = on_listen
        self.on_dictation = on_dictation
        self._stop_flag = False
        self._tid = None

    def run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        user32.RegisterHotKey(None, self.ID_LISTEN, self.MOD_CONTROL, self.VK_SPACE)
        user32.RegisterHotKey(None, self.ID_DICTATION, self.MOD_CONTROL | self.MOD_SHIFT, self.VK_D)
        try:
            msg = ctypes.wintypes.MSG()
            while not self._stop_flag:
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == self.WM_HOTKEY:
                    if msg.wParam == self.ID_LISTEN:
                        self.on_listen()
                    elif msg.wParam == self.ID_DICTATION:
                        self.on_dictation()
        finally:
            user32.UnregisterHotKey(None, self.ID_LISTEN)
            user32.UnregisterHotKey(None, self.ID_DICTATION)

    def stop(self) -> None:
        self._stop_flag = True
        if self._tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)
            except Exception:
                pass


class RamuntxoDesktopApp:
    """Application PC Windows complète centrée sur la substitution vocale du clavier et de la souris."""

    def __init__(self, headless_announce_ready: bool = True, start_stt: bool = True) -> None:
        self.cfg = RamuntxoConfig.load()
        ensure_openjarvis_config(self.cfg)

        self.audio = AudioManager(
            preferred_input=self.cfg.audio_input_device,
            preferred_output=self.cfg.audio_output_device,
        )
        self.tts = TTSEngine(self.cfg, self.audio)
        self.stt = STTEngine(self.cfg, self.audio)
        self.echo = EchoFeedback(self.audio, interval_sec=self.cfg.echo_interval_sec)
        self.safety = SafetyGuard()
        self.chrome = ChromeCDPController(self.cfg, self.safety)
        self.windows = WindowsUIAController(self.safety)
        self.brain = RamuntxoBrain(self.cfg, self.chrome, self.windows, self.safety)

        self.is_awake = bool(self.cfg.handsfree_on_start)
        self.last_spoken = "Ramuntxo prêt."
        self.last_details = ""
        self.last_spellable = ""
        self._busy_lock = threading.Lock()
        self._announce_ready = headless_announce_ready
        self._start_stt = start_stt
        self._logo_photo: Optional[ImageTk.PhotoImage] = None

        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.geometry("980x740")
        self.root.minsize(760, 600)
        self._apply_window_icon()

        self._main_container: Optional[tk.Frame] = None
        self._build_ui()

        # Raccourcis clavier locaux & globaux
        self.root.bind_all("<Control-space>", lambda _e: self.toggle_listen_shortcut())
        self.root.bind_all("<Escape>", lambda _e: self.stop_all_action())
        self.root.bind_all("<Control-comma>", lambda _e: self.open_settings())

        self.hotkey = GlobalHotkeyListener(
            on_listen=lambda: self.root.after(0, self.toggle_listen_shortcut),
            on_dictation=lambda: self.root.after(0, self.toggle_dictation_mode),
        )
        self.hotkey.start()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(250, self._on_startup)

    def _apply_window_icon(self) -> None:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Ramuntxo.AssistantVocal.2")
        except Exception:
            pass
        if LOGO_ICO.exists():
            try:
                self.root.iconbitmap(default=str(LOGO_ICO))
            except Exception:
                pass

    def _fs(self, base_pt: int) -> int:
        scale = FONT_SCALES.get(self.cfg.font_scale, ("Grand", 1.2))[1]
        return max(9, int(round(base_pt * scale)))

    def _voice_short_label(self) -> str:
        for vid, lbl in VOICE_CATALOG:
            if vid == self.cfg.voice_id:
                return lbl.split("(")[0].strip()
        return self.cfg.edge_voice

    def _make_btn(
        self,
        parent,
        text: str,
        command,
        border_color: str,
        bg: str,
        font_pt: int = 12,
        pady: int = 12,
        speak_hint: Optional[str] = None,
    ) -> tk.Frame:
        t = THEMES.get(self.cfg.theme, THEMES["navy"])
        frame = tk.Frame(parent, bg=border_color, padx=3, pady=3)
        btn = tk.Button(
            frame,
            text=text,
            command=command,
            bg=bg,
            fg=t["fg_main"],
            activebackground=t["bg_btn_active"],
            activeforeground=t["fg_main"],
            relief=tk.FLAT,
            font=("Segoe UI", self._fs(font_pt), "bold"),
            cursor="hand2",
            padx=12,
            pady=pady,
            highlightthickness=3,
            highlightbackground=border_color,
            highlightcolor="#FDE047",
            wraplength=420,
        )
        btn.pack(fill=tk.BOTH, expand=True)

        # Lecteur d'écran intégré : annonce le bouton au focus clavier (Tab) si activé
        hint = speak_hint or text
        btn.bind("<FocusIn>", lambda _e, h=hint: self._announce_ui_focus(h))
        frame._button = btn  # type: ignore[attr-defined]
        return frame

    def _announce_ui_focus(self, label: str) -> None:
        if not self.cfg.announce_focused_controls or self.tts.is_speaking:
            return
        clean = label.replace("🎙", "").replace("⏹", "").replace("⚙", "").replace("✍", "").replace("🧭", "").replace("🔘", "").replace("🌐", "").replace("❓", "").strip()
        if clean:
            threading.Thread(
                target=lambda: self.tts.speak(clean, instant_ack=True),
                daemon=True,
            ).start()

    def _build_ui(self) -> None:
        if self._main_container is not None:
            self._main_container.destroy()

        t = THEMES.get(self.cfg.theme, THEMES["navy"])
        self.root.configure(bg=t["bg_main"])

        outer = tk.Frame(self.root, bg=t["bg_main"], padx=18, pady=14)
        outer.pack(fill=tk.BOTH, expand=True)
        self._main_container = outer

        # ---- 1. En-tête : Logo + Titre + État géant + Bouton ⚙ Paramètres ----
        hdr_border = tk.Frame(outer, bg=t["border"], padx=3, pady=3)
        hdr_border.pack(fill=tk.X, pady=(0, 14))
        hdr = tk.Frame(hdr_border, bg=t["bg_panel"], padx=14, pady=12)
        hdr.pack(fill=tk.X)

        if LOGO_PNG.exists():
            img = Image.open(LOGO_PNG).resize((68, 68), Image.Resampling.LANCZOS)
            self._logo_photo = ImageTk.PhotoImage(img)
            tk.Label(hdr, image=self._logo_photo, bg=t["bg_panel"], bd=0).pack(side=tk.LEFT, padx=(0, 14))

        title_col = tk.Frame(hdr, bg=t["bg_panel"])
        title_col.pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(
            title_col,
            text="RAMUNTXO",
            font=("Segoe UI", self._fs(18), "bold"),
            fg=t["accent"],
            bg=t["bg_panel"],
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text=f"Clavier & Souris Vocaux • Voix : {self._voice_short_label()} • {int(round(self.cfg.speech_rate * 100))} %",
            font=("Segoe UI", self._fs(9)),
            fg=t["fg_muted"],
            bg=t["bg_panel"],
            anchor="w",
        ).pack(anchor="w")

        # Bouton Paramètres bien visible à droite
        self._make_btn(
            hdr,
            "⚙ Paramètres",
            self.open_settings,
            border_color=t["accent"],
            bg=t["bg_btn"],
            font_pt=11,
            pady=8,
            speak_hint="Bouton Paramètres. Personnaliser la voix, la latence, le micro et l'affichage.",
        ).pack(side=tk.RIGHT, padx=(10, 0))

        self.status_border = tk.Frame(hdr, bg=t["green"] if self.is_awake else "#94A3B8", padx=3, pady=3)
        self.status_border.pack(side=tk.RIGHT)
        self.status_lbl = tk.Label(
            self.status_border,
            text="● À L'ÉCOUTE" if self.is_awake else "● EN VEILLE",
            font=("Segoe UI", self._fs(12), "bold"),
            fg=t["fg_main"],
            bg="#0F2E1D" if self.is_awake else t["bg_btn"],
            padx=14,
            pady=8,
        )
        self.status_lbl.pack()

        # ---- 2. Bandeau Confirmation Obligatoire (masqué sauf si action sensible) ----
        self.confirm_outer = tk.Frame(outer, bg=t["amber"], padx=4, pady=4)
        self.confirm_inner = tk.Frame(self.confirm_outer, bg="#261B07", padx=14, pady=10)
        self.confirm_inner.pack(fill=tk.X)
        tk.Label(
            self.confirm_inner,
            text="⚠ CONFIRMATION VOCALE OBLIGATOIRE — Dites « Oui, valide » ou « Annule »",
            font=("Segoe UI", self._fs(11), "bold"),
            fg=t["accent"],
            bg="#261B07",
            anchor="w",
        ).pack(fill=tk.X)
        self.confirm_text_lbl = tk.Label(
            self.confirm_inner,
            text="",
            font=("Segoe UI", self._fs(11)),
            fg="#FFFFFF",
            bg="#261B07",
            justify=tk.LEFT,
            wraplength=880,
            anchor="w",
        )
        self.confirm_text_lbl.pack(fill=tk.X, pady=(4, 8))
        cbtns = tk.Frame(self.confirm_inner, bg="#261B07")
        cbtns.pack(fill=tk.X)
        self._make_btn(cbtns, "✅ Oui, valide", self.confirm_yes_action, border_color=t["green"], bg="#14532D", font_pt=12, pady=10).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8)
        )
        self._make_btn(cbtns, "✖ Annule", self.cancel_action, border_color=t["red"], bg="#450A0A", font_pt=12, pady=10).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        # ---- 3. Deux Boutons Géants Principaux (Écouter / Stop) ----
        hero = tk.Frame(outer, bg=t["bg_main"])
        hero.pack(fill=tk.X, pady=(0, 12))
        self.hero_frame = hero

        self.listen_btn_frame = self._make_btn(
            hero,
            "🎙 À L'ÉCOUTE — Appuyez ou Ctrl+Espace" if self.is_awake else "🎙 ACTIVER L'ÉCOUTE (Ctrl+Espace)",
            self.toggle_listen_shortcut,
            border_color=t["green"],
            bg="#0F2E1D",
            font_pt=13,
            pady=16,
            speak_hint="Bouton principal Écouter ou mettre en veille. Raccourci Contrôle Espace.",
        )
        self.listen_btn_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))

        self._make_btn(
            hero,
            "⏹ STOP — COUPER LA VOIX (Échap)",
            self.stop_all_action,
            border_color=t["red"],
            bg="#3B1217",
            font_pt=13,
            pady=16,
            speak_hint="Bouton Stop. Coupe immédiatement la voix. Touche Échap.",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # ---- 4. Quatre Gros Boutons Utiles (Remplacement Clavier / Souris / Google) ----
        grid = tk.Frame(outer, bg=t["bg_main"])
        grid.pack(fill=tk.X, pady=(0, 12))
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        self.dictation_btn_frame = self._make_btn(
            grid,
            "✍ Mode Dictée (Clavier vocal partout)",
            self.toggle_dictation_mode,
            border_color=t["accent"],
            bg=t["bg_btn"],
            font_pt=11,
            pady=12,
            speak_hint="Mode Dictée. Écrit tout ce que vous dites dans la fenêtre active.",
        )
        self.dictation_btn_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 8))

        self._make_btn(
            grid,
            "🧭 Où suis-je ? / Lire l'écran",
            lambda: self.submit_text("où suis-je", force_awake=True),
            border_color=t["border"],
            bg=t["bg_btn"],
            font_pt=11,
            pady=12,
            speak_hint="Où suis-je. Annonce l'application, la page et le formulaire actifs.",
        ).grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=(0, 8))

        self._make_btn(
            grid,
            "🔘 Lister les boutons cliquables (1, 2, 3...)",
            lambda: self.submit_text("quels sont les boutons", force_awake=True),
            border_color=t["border"],
            bg=t["bg_btn"],
            font_pt=11,
            pady=12,
            speak_hint="Lister les boutons et liens cliquables avec leurs numéros.",
        ).grid(row=1, column=0, sticky="nsew", padx=(0, 6))

        self._make_btn(
            grid,
            "🌐 Piloter Chrome & Google (Gmail / Drive)",
            self.launch_chrome_cdp,
            border_color=t["cyan"],
            bg="#102A42",
            font_pt=11,
            pady=12,
            speak_hint="Ouvrir et connecter Google Chrome Ramuntxo pour naviguer à la voix.",
        ).grid(row=1, column=1, sticky="nsew", padx=(6, 0))

        # ---- 5. Zone Live : Ce que vous dites & Ce que Ramuntxo répond ----
        live_border = tk.Frame(outer, bg=t["border"], padx=2, pady=2)
        live_border.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        live_panel = tk.Frame(live_border, bg=t["bg_panel"], padx=14, pady=10)
        live_panel.pack(fill=tk.BOTH, expand=True)

        top_bar = tk.Frame(live_panel, bg=t["bg_panel"])
        top_bar.pack(fill=tk.X)
        tk.Label(
            top_bar,
            text="Ce que Ramuntxo entend et fait en direct",
            font=("Segoe UI", self._fs(11), "bold"),
            fg=t["accent"],
            bg=t["bg_panel"],
        ).pack(side=tk.LEFT)
        self._make_btn(
            top_bar,
            "❓ Aide vocale",
            lambda: self.submit_text("aide", force_awake=True),
            border_color=t["border"],
            bg=t["bg_btn"],
            font_pt=9,
            pady=4,
            speak_hint="Aide vocale. Lire les commandes pour remplacer le clavier et la souris.",
        ).pack(side=tk.RIGHT)

        self.transcript_box = tk.Text(
            live_panel,
            height=2,
            bg=t["bg_box"],
            fg=t["fg_muted"],
            font=("Segoe UI", self._fs(11)),
            wrap=tk.WORD,
            relief=tk.SOLID,
            bd=2,
            padx=10,
            pady=6,
        )
        self.transcript_box.pack(fill=tk.X, pady=(6, 6))
        self.transcript_box.insert("1.0", "Parlez librement : « Ouvre Gmail », « Mode dictée », « Lis l'écran », « Quels sont les boutons ? », « Descends »...")
        self.transcript_box.configure(state=tk.DISABLED)

        self.reply_box = tk.Text(
            live_panel,
            height=4,
            bg=t["bg_box"],
            fg=t["fg_main"],
            font=("Segoe UI", self._fs(12), "bold"),
            wrap=tk.WORD,
            relief=tk.SOLID,
            bd=2,
            padx=10,
            pady=8,
        )
        self.reply_box.pack(fill=tk.BOTH, expand=True, pady=(0, 6))
        self.reply_box.insert("1.0", "Initialisation de votre voix française...")
        self.reply_box.configure(state=tk.DISABLED)

        # Barre audio discrète
        r = self.audio.current_route
        self.audio_lbl = tk.Label(
            live_panel,
            text=f"🎧 Audio actif : {r.output_priority} ({r.output_name})  •  Micro : {r.input_name}  •  Whisper : {self.cfg.whisper_model}",
            font=("Segoe UI", 9),
            fg=t["fg_muted"],
            bg=t["bg_panel"],
            anchor="w",
        )
        self.audio_lbl.pack(fill=tk.X)

        # ---- 6. Saisie texte de secours (pour un accompagnant voyant ou milieu bruyant) ----
        cmd_row = tk.Frame(outer, bg=t["bg_main"])
        cmd_row.pack(fill=tk.X)
        eb = tk.Frame(cmd_row, bg=t["border"], padx=2, pady=2)
        eb.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.text_entry = tk.Entry(
            eb,
            bg=t["bg_box"],
            fg=t["fg_main"],
            insertbackground=t["fg_main"],
            font=("Segoe UI", self._fs(11)),
            relief=tk.FLAT,
        )
        self.text_entry.pack(fill=tk.BOTH, expand=True, ipady=8, padx=8)
        self.text_entry.bind("<Return>", lambda _e: self._on_text_submit())

        self._make_btn(cmd_row, "Exécuter", self._on_text_submit, border_color=t["accent"], bg=t["bg_btn"], font_pt=11, pady=8).pack(side=tk.RIGHT)

    def _set_text(self, widget: tk.Text, value: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", value)
        widget.configure(state=tk.DISABLED)

    def set_status(self, mode: str, custom_text: Optional[str] = None) -> None:
        t = THEMES.get(self.cfg.theme, THEMES["navy"])
        styles = {
            "veille": ("#94A3B8", t["bg_btn"], "● EN VEILLE"),
            "ecoute": (t["green"], "#0F2E1D", "● À L'ÉCOUTE"),
            "dictee": (t["accent"], "#362506", "● DICTÉE ACTIVE"),
            "encours": (t["cyan"], "#0D293E", "● EN COURS"),
            "validation": (t["amber"], "#362208", "● CONFIRMATION"),
        }
        border, bg, default_txt = styles.get(mode, styles["veille"])
        label_txt = f"● {custom_text}" if custom_text else default_txt

        def _do():
            self.status_border.configure(bg=border)
            self.status_lbl.configure(text=label_txt, bg=bg)
            btn_txt = (
                "🎙 À L'ÉCOUTE — Appuyez ou Ctrl+Espace"
                if self.is_awake
                else "🎙 ACTIVER L'ÉCOUTE (Ctrl+Espace)"
            )
            self.listen_btn_frame._button.configure(text=btn_txt)  # type: ignore[attr-defined]
            d_txt = (
                "✍ DICTÉE ACTIVE (cliquer ou dire « Fin de dictée »)"
                if self.brain.pc.dictation_mode
                else "✍ Mode Dictée (Clavier vocal partout)"
            )
            self.dictation_btn_frame._button.configure(text=d_txt)  # type: ignore[attr-defined]

        self.root.after(0, _do)

    def _show_confirmation_banner(self, text: str) -> None:
        def _do():
            self.confirm_text_lbl.configure(text=text)
            if not self.confirm_outer.winfo_ismapped():
                self.confirm_outer.pack(fill=tk.X, pady=(0, 12), before=self.hero_frame)

        self.root.after(0, _do)

    def _hide_confirmation_banner(self) -> None:
        def _do():
            if self.confirm_outer.winfo_ismapped():
                self.confirm_outer.pack_forget()

        self.root.after(0, _do)

    def _speak_async(self, text: str, remember: bool = True, rate_override: Optional[float] = None, instant_ack: bool = False) -> None:
        if remember:
            self.last_spoken = text
            tok = extract_spellable_token(text)
            if tok:
                self.last_spellable = tok
        self.root.after(0, lambda: self._set_text(self.reply_box, text))

        def _run():
            self.tts.speak(text, rate=rate_override, instant_ack=instant_ack)

        threading.Thread(target=_run, daemon=True).start()

    def _on_startup(self) -> None:
        # Précharger Piper, pré-cache vocal et Ollama en arrière-plan pour latence minimale
        self.tts.warmup_background()
        self.brain.warmup_ollama_background()

        if self._start_stt:
            self.stt.start_background_loop(
                on_transcript=lambda txt: self.submit_text(txt, force_awake=False),
                on_error=lambda msg: log.warning("STT: %s", msg),
                is_tts_playing=lambda: self.tts.is_speaking,
            )

        if self._announce_ready:
            def _ready():
                self.audio.play_wake_beep()
                greeting = "Ramuntxo prêt. Je vous écoute." if self.is_awake else "Ramuntxo prêt."
                self.tts.speak(greeting)
                self.root.after(
                    0,
                    lambda: self._set_text(
                        self.reply_box,
                        f"{greeting} Dites « Aide » pour connaître les commandes clavier et souris, ou « Ouvre les paramètres ».",
                    ),
                )

            threading.Thread(target=_ready, daemon=True).start()

    def open_settings(self) -> None:
        SettingsDialog(
            parent=self.root,
            cfg=self.cfg,
            audio=self.audio,
            tts=self.tts,
            available_ollama_models=self.brain.available_models,
            on_save=self._apply_new_settings,
        )

    def _apply_new_settings(self) -> None:
        ensure_openjarvis_config(self.cfg)
        self.audio.set_preferences(self.cfg.audio_input_device, self.cfg.audio_output_device)
        self.brain.set_model(self.cfg.ollama_model)
        self.tts.clear_cache()
        self.tts.warmup_background()
        self._build_ui()
        self.set_status("dictee" if self.brain.pc.dictation_mode else ("ecoute" if self.is_awake else "veille"))
        self._speak_async("Paramètres enregistrés.", remember=False, instant_ack=True)

    def stop_all_action(self) -> None:
        self.tts.stop()
        self.echo.stop()
        self.set_status("dictee" if self.brain.pc.dictation_mode else ("ecoute" if self.is_awake else "veille"))

    def toggle_listen_shortcut(self) -> None:
        self.tts.stop()
        self.echo.stop()
        if not self.is_awake:
            self.is_awake = True
            self.set_status("ecoute")
            threading.Thread(target=self.audio.play_wake_beep, daemon=True).start()
            self._speak_async("Oui, je vous écoute.", remember=False, instant_ack=True)
        else:
            self.is_awake = False
            self.brain.pc.dictation_mode = False
            self.set_status("veille")
            threading.Thread(target=self.audio.play_sleep_beep, daemon=True).start()

    def toggle_dictation_mode(self) -> None:
        if not self.brain.pc.dictation_mode:
            self.is_awake = True
            self.submit_text("mode dictée", force_awake=True)
        else:
            self.submit_text("fin de dictée", force_awake=True)

    def launch_chrome_cdp(self) -> None:
        def _go():
            ok = self.chrome.ensure_chrome_running()
            if ok:
                self._speak_async("Google Chrome Ramuntxo est prêt. Dites Ouvre Gmail, Lis l'écran, ou Quels sont les boutons.", instant_ack=False)
            else:
                self._speak_async("Impossible de démarrer Chrome Ramuntxo.")

        threading.Thread(target=_go, daemon=True).start()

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
        # En mode dictée, laisser passer le texte directement sauf Stop / Dodo Ramuntxo
        cmd = parse_voice_input(
            raw_text,
            is_awake=(self.is_awake or force_awake),
            awaiting_confirmation=self.safety.has_pending,
            sensitivity=self.cfg.wake_sensitivity,
        )

        if cmd.kind in ("empty", "ignored_sleeping"):
            return

        self.root.after(0, lambda: self._set_text(self.transcript_box, f"Vous avez dit : « {raw_text} »"))

        # 1. STOP prioritaire absolu
        if cmd.kind == "stop":
            self.stop_all_action()
            return

        with self._busy_lock:
            # 2. Mise en veille : Dodo Ramuntxo
            if cmd.kind == "sleep":
                self.tts.stop()
                self.echo.stop()
                self.is_awake = False
                self.brain.pc.dictation_mode = False
                self.safety.cancel_pending()
                self._hide_confirmation_banner()
                self.set_status("veille")
                self.audio.play_sleep_beep()
                self.tts.speak("Je passe en veille.", instant_ack=True)
                return

            # 3. Réveil seul : Ramuntxo
            if cmd.kind == "wake":
                self.is_awake = True
                self.set_status("ecoute")
                self.audio.play_wake_beep()
                self._speak_async("Oui, je vous écoute.", remember=False, instant_ack=True)
                return

            if cmd.matched_variant and not self.is_awake:
                self.is_awake = True
                self.audio.play_wake_beep()

            # 4. Protection mots de passe
            if cmd.kind == "password_block":
                self._speak_async(
                    "Pour votre sécurité, je ne dicte et ne lis jamais de mot de passe. "
                    "Laissez le gestionnaire de Google Chrome le remplir."
                )
                return

            # 5. Confirmation vocale "Oui, valide"
            if cmd.kind == "confirm_yes":
                approved = self.safety.approve_pending()
                self._hide_confirmation_banner()
                if not approved:
                    self._speak_async("Aucune validation en attente.", instant_ack=True)
                    return
                self.set_status("encours", "Validation...")
                try:
                    res = approved.callback() if approved.callback else {"ok": True}
                    msg = "C'est validé." if isinstance(res, dict) and res.get("ok") else "Action effectuée."
                except Exception as exc:
                    msg = f"Erreur lors de la validation : {exc}"
                self.set_status("ecoute")
                self._speak_async(msg, instant_ack=True)
                return

            # 6. Commandes prioritaires (hors dictée)
            if not self.brain.pc.dictation_mode:
                if cmd.kind == "cancel":
                    if self.safety.has_pending:
                        self.safety.cancel_pending()
                        self._hide_confirmation_banner()
                        self.set_status("ecoute")
                        self._speak_async("Annulé.", instant_ack=True)
                        return
                    from desktop.pc_control import send_hotkey

                    send_hotkey("CTRL", "Z")
                    self._speak_async("Annulé.", instant_ack=True)
                    return

                if cmd.kind == "repeat":
                    self._speak_async(self.last_spoken, remember=False)
                    return

                if cmd.kind == "where":
                    summary, details = self.brain.describe_where_am_i()
                    self.last_details = details
                    self._speak_async(summary)
                    return

                if cmd.kind == "faster":
                    self.cfg.speech_rate = min(1.8, round(self.cfg.speech_rate + 0.15, 2))
                    self.cfg.save()
                    pct = int(round(self.cfg.speech_rate * 100))
                    self._speak_async(f"Vitesse portée à {pct} pour cent.", instant_ack=True)
                    return

                if cmd.kind == "slower":
                    self.cfg.speech_rate = max(0.7, round(self.cfg.speech_rate - 0.15, 2))
                    self.cfg.save()
                    pct = int(round(self.cfg.speech_rate * 100))
                    self._speak_async(f"Vitesse réduite à {pct} pour cent.", instant_ack=True)
                    return

                if cmd.kind == "spell":
                    target = cmd.payload or self.last_spellable or extract_spellable_token(self.last_spoken)
                    if not target:
                        self._speak_async("Aucun e-mail, code ou numéro récent à épeler.", instant_ack=True)
                        return
                    spelled = spell_out_french(target)
                    self._speak_async(f"J'épelle {target} : {spelled}.", remember=False, rate_override=max(0.75, self.cfg.speech_rate - 0.18))
                    return

                if cmd.kind == "details":
                    self._speak_async(self.last_details or self.brain.last_details or self.last_spoken, remember=False)
                    return

            # 7. Dispatch rapide clavier/souris/Chrome/Windows (<50 ms !)
            tok = extract_spellable_token(cmd.payload or raw_text)
            if tok:
                self.last_spellable = tok

            def _announce_step(step_msg: str) -> None:
                self.set_status("encours", step_msg)
                self.tts.speak(step_msg, instant_ack=True)

            fast = self.brain._fast_local_intent(cmd.payload or raw_text, announce=_announce_step)
            if fast is not None:
                if fast.get("open_settings"):
                    self.root.after(0, self.open_settings)
                if fast.get("details"):
                    self.last_details = fast["details"]
                reply = fast.get("reply", "")
                if fast.get("requires_confirmation") or self.safety.has_pending:
                    self.set_status("validation")
                    self._show_confirmation_banner(reply)
                    self.audio.play_confirm_chime()
                    self._speak_async(reply)
                else:
                    self.set_status("dictee" if self.brain.pc.dictation_mode else "ecoute")
                    if reply:
                        self._speak_async(reply, instant_ack=bool(fast.get("instant_ack")))
                return

            # 8. Question ouverte -> Ollama en STREAMING phrase par phrase directement vers le TTS !
            self.set_status("encours", "Je réfléchis...")
            if self.cfg.echo_beeps_enabled:
                self.echo.start(label="Je réfléchis...")

            collected: list[str] = []

            def _sentence_stream():
                first = True
                for sentence in self.brain.stream_ollama_sentences(cmd.payload or raw_text):
                    if first:
                        self.echo.stop()
                        first = False
                    collected.append(sentence)
                    full_so_far = " ".join(collected)
                    self.root.after(0, lambda txt=full_so_far: self._set_text(self.reply_box, txt))
                    yield sentence
                self.echo.stop()

            try:
                self.tts.speak_sentences(_sentence_stream())
                final = " ".join(collected).strip()
                if final:
                    self.last_spoken = final
                    self.last_details = final
            finally:
                self.echo.stop()
                self.set_status("dictee" if self.brain.pc.dictation_mode else "ecoute")

    def on_close(self) -> None:
        self.tts.stop()
        self.echo.stop()
        self.stt.stop_background_loop()
        self.hotkey.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
