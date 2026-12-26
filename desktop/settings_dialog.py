"""Fenêtre de Paramètres complète et accessible de Ramuntxo (PC Windows)."""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable

from desktop.audio_manager import AudioManager
from desktop.config import (
    FONT_SCALES,
    RamuntxoConfig,
    THEMES,
    TTS_LATENCY_MODES,
    VOICE_CATALOG,
    WHISPER_PROFILES,
)
from desktop.tts_engine import TTSEngine


class SettingsDialog(tk.Toplevel):
    """Fenêtre de personnalisation complète : Voix & Latence, Micro/Écoute, Accessibilité, Ollama."""

    def __init__(
        self,
        parent: tk.Tk,
        cfg: RamuntxoConfig,
        audio: AudioManager,
        tts: TTSEngine,
        available_ollama_models: list[str],
        on_save: Callable[[], None],
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.audio = audio
        self.tts = tts
        self.available_models = available_ollama_models or [cfg.ollama_model]
        self.on_save = on_save

        theme = THEMES.get(cfg.theme, THEMES["navy"])
        self.theme = theme

        self.title("Paramètres — Ramuntxo")
        self.configure(bg=theme["bg_main"])
        self.geometry("780x680")
        self.minsize(680, 560)
        self.transient(parent)
        self.grab_set()
        self.bind("<Escape>", lambda _e: self.destroy())

        self._init_vars()
        self._build_ui()

    def _init_vars(self) -> None:
        self.voice_map_label_to_id = {label: vid for vid, label in VOICE_CATALOG}
        self.voice_map_id_to_label = {vid: label for vid, label in VOICE_CATALOG}
        cur_voice_label = self.voice_map_id_to_label.get(self.cfg.voice_id, VOICE_CATALOG[0][1])
        self.var_voice = tk.StringVar(value=cur_voice_label)

        self.latency_label_to_id = {label: lid for lid, label in TTS_LATENCY_MODES}
        self.latency_id_to_label = {lid: label for lid, label in TTS_LATENCY_MODES}
        self.var_latency = tk.StringVar(value=self.latency_id_to_label.get(self.cfg.tts_latency_mode, TTS_LATENCY_MODES[0][1]))

        self.var_rate = tk.DoubleVar(value=round(self.cfg.speech_rate * 100))

        self.whisper_label_to_id = {label: wid for wid, label in WHISPER_PROFILES}
        self.whisper_id_to_label = {wid: label for wid, label in WHISPER_PROFILES}
        self.var_whisper = tk.StringVar(value=self.whisper_id_to_label.get(self.cfg.whisper_model, WHISPER_PROFILES[0][1]))

        self.var_pause = tk.DoubleVar(value=self.cfg.vad_pause_tolerance_sec)
        self.var_handsfree = tk.BooleanVar(value=self.cfg.handsfree_on_start)
        self.var_wake = tk.StringVar(value=self.cfg.custom_wake_word)
        self.var_echo = tk.BooleanVar(value=self.cfg.echo_beeps_enabled)

        self.var_in_dev = tk.StringVar(value=self.cfg.audio_input_device)
        self.var_out_dev = tk.StringVar(value=self.cfg.audio_output_device)

        self.theme_label_to_id = {v["label"]: k for k, v in THEMES.items()}
        self.var_theme = tk.StringVar(value=THEMES.get(self.cfg.theme, THEMES["navy"])["label"])

        self.font_label_to_id = {lbl: k for k, (lbl, _) in FONT_SCALES.items()}
        self.var_font = tk.StringVar(value=FONT_SCALES.get(self.cfg.font_scale, FONT_SCALES["large"])[0])

        self.var_announce_focus = tk.BooleanVar(value=self.cfg.announce_focused_controls)
        self.var_ollama = tk.StringVar(value=self.cfg.ollama_model)

    def _section_label(self, parent, text: str) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            font=("Segoe UI", 12, "bold"),
            fg=self.theme["accent"],
            bg=self.theme["bg_panel"],
            anchor="w",
        )
        lbl.pack(fill=tk.X, pady=(12, 4))
        return lbl

    def _build_ui(self) -> None:
        t = self.theme
        outer = tk.Frame(self, bg=t["bg_main"], padx=18, pady=14)
        outer.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            outer,
            text="⚙ Paramètres de Ramuntxo",
            font=("Segoe UI", 18, "bold"),
            fg=t["accent"],
            bg=t["bg_main"],
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 10))

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Ram.TNotebook", background=t["bg_main"], borderwidth=0)
        style.configure(
            "Ram.TNotebook.Tab",
            background=t["bg_btn"],
            foreground=t["fg_main"],
            padding=[14, 10],
            font=("Segoe UI", 11, "bold"),
        )
        style.map(
            "Ram.TNotebook.Tab",
            background=[("selected", t["accent"])],
            foreground=[("selected", "#000000")],
        )

        nb = ttk.Notebook(outer, style="Ram.TNotebook")
        nb.pack(fill=tk.BOTH, expand=True)

        # ---- Onglet 1 : Voix & Latence ----
        tab_voice = tk.Frame(nb, bg=t["bg_panel"], padx=18, pady=12)
        nb.add(tab_voice, text="🎙 Voix & Latence")

        self._section_label(tab_voice, "Choisir la voix française :")
        voice_cb = ttk.Combobox(
            tab_voice,
            textvariable=self.var_voice,
            values=[lbl for _, lbl in VOICE_CATALOG],
            state="readonly",
            font=("Segoe UI", 11),
        )
        voice_cb.pack(fill=tk.X, pady=(0, 8))

        test_frame = tk.Frame(tab_voice, bg=t["green"], padx=2, pady=2)
        test_frame.pack(anchor="w", pady=(0, 10))
        tk.Button(
            test_frame,
            text="▶ Écouter un aperçu de cette voix",
            command=self._preview_voice,
            bg="#103320",
            fg="#FFFFFF",
            font=("Segoe UI", 11, "bold"),
            relief=tk.FLAT,
            padx=14,
            pady=8,
            cursor="hand2",
        ).pack()

        self._section_label(tab_voice, "Mode de réactivité / latence vocale :")
        ttk.Combobox(
            tab_voice,
            textvariable=self.var_latency,
            values=[lbl for _, lbl in TTS_LATENCY_MODES],
            state="readonly",
            font=("Segoe UI", 11),
        ).pack(fill=tk.X, pady=(0, 8))

        self._section_label(tab_voice, "Vitesse de parole (%) :")
        rate_row = tk.Frame(tab_voice, bg=t["bg_panel"])
        rate_row.pack(fill=tk.X)
        self.rate_val_lbl = tk.Label(rate_row, text=f"{int(self.var_rate.get())} %", font=("Segoe UI", 12, "bold"), fg=t["fg_main"], bg=t["bg_panel"], width=7)
        self.rate_val_lbl.pack(side=tk.RIGHT)
        tk.Scale(
            rate_row,
            from_=70,
            to=180,
            resolution=5,
            orient=tk.HORIZONTAL,
            variable=self.var_rate,
            command=lambda v: self.rate_val_lbl.configure(text=f"{int(float(v))} %"),
            bg=t["bg_panel"],
            fg=t["fg_main"],
            troughcolor=t["bg_box"],
            highlightthickness=0,
            showvalue=False,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # ---- Onglet 2 : Micro, Écoute & Clavier vocal ----
        tab_audio = tk.Frame(nb, bg=t["bg_panel"], padx=18, pady=12)
        nb.add(tab_audio, text="🎧 Micro & Écoute")

        devices = self.audio.list_physical_devices()
        in_names = ["auto"] + sorted({d["name"] for d in devices if d["max_input_channels"] > 0 and d["priority_rank"] < 99})
        out_names = ["auto"] + sorted({d["name"] for d in devices if d["max_output_channels"] > 0 and d["priority_rank"] < 99})

        self._section_label(tab_audio, "Microphone (auto = priorité Casque filaire → Bluetooth → PC) :")
        ttk.Combobox(tab_audio, textvariable=self.var_in_dev, values=in_names, state="readonly", font=("Segoe UI", 11)).pack(fill=tk.X)

        self._section_label(tab_audio, "Sortie audio / Casque :")
        ttk.Combobox(tab_audio, textvariable=self.var_out_dev, values=out_names, state="readonly", font=("Segoe UI", 11)).pack(fill=tk.X)

        self._section_label(tab_audio, "Reconnaissance vocale locale (Whisper) :")
        ttk.Combobox(
            tab_audio,
            textvariable=self.var_whisper,
            values=[lbl for _, lbl in WHISPER_PROFILES],
            state="readonly",
            font=("Segoe UI", 11),
        ).pack(fill=tk.X)

        self._section_label(tab_audio, "Pause tolérée avant fin de phrase (secondes) :")
        pause_row = tk.Frame(tab_audio, bg=t["bg_panel"])
        pause_row.pack(fill=tk.X)
        self.pause_val_lbl = tk.Label(pause_row, text=f"{self.var_pause.get():.2f} s", font=("Segoe UI", 11, "bold"), fg=t["fg_main"], bg=t["bg_panel"], width=7)
        self.pause_val_lbl.pack(side=tk.RIGHT)
        tk.Scale(
            pause_row,
            from_=0.6,
            to=2.5,
            resolution=0.1,
            orient=tk.HORIZONTAL,
            variable=self.var_pause,
            command=lambda v: self.pause_val_lbl.configure(text=f"{float(v):.2f} s"),
            bg=t["bg_panel"],
            fg=t["fg_main"],
            troughcolor=t["bg_box"],
            highlightthickness=0,
            showvalue=False,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        tk.Checkbutton(
            tab_audio,
            text="Activer l'écoute mains libres dès le démarrage (recommandé sans souris)",
            variable=self.var_handsfree,
            bg=t["bg_panel"],
            fg=t["fg_main"],
            selectcolor=t["bg_box"],
            activebackground=t["bg_panel"],
            activeforeground=t["fg_main"],
            font=("Segoe UI", 11),
            anchor="w",
        ).pack(fill=tk.X, pady=(10, 4))

        tk.Checkbutton(
            tab_audio,
            text="Émettre des bips discrets d'écho pendant les actions longues",
            variable=self.var_echo,
            bg=t["bg_panel"],
            fg=t["fg_main"],
            selectcolor=t["bg_box"],
            activebackground=t["bg_panel"],
            activeforeground=t["fg_main"],
            font=("Segoe UI", 11),
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 8))

        wake_row = tk.Frame(tab_audio, bg=t["bg_panel"])
        wake_row.pack(fill=tk.X)
        tk.Label(wake_row, text="Mot de réveil :", font=("Segoe UI", 11, "bold"), fg=t["accent"], bg=t["bg_panel"]).pack(side=tk.LEFT, padx=(0, 8))
        tk.Entry(wake_row, textvariable=self.var_wake, bg=t["bg_box"], fg=t["fg_main"], insertbackground=t["fg_main"], font=("Segoe UI", 11)).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # ---- Onglet 3 : Accessibilité & IA Locale ----
        tab_acc = tk.Frame(nb, bg=t["bg_panel"], padx=18, pady=12)
        nb.add(tab_acc, text="👁 Accessibilité & IA")

        self._section_label(tab_acc, "Thème de contraste :")
        ttk.Combobox(tab_acc, textvariable=self.var_theme, values=list(self.theme_label_to_id.keys()), state="readonly", font=("Segoe UI", 11)).pack(fill=tk.X)

        self._section_label(tab_acc, "Taille du texte :")
        ttk.Combobox(tab_acc, textvariable=self.var_font, values=list(self.font_label_to_id.keys()), state="readonly", font=("Segoe UI", 11)).pack(fill=tk.X)

        tk.Checkbutton(
            tab_acc,
            text="Lire à voix haute chaque bouton sélectionné au clavier (mode lecteur d'écran)",
            variable=self.var_announce_focus,
            bg=t["bg_panel"],
            fg=t["fg_main"],
            selectcolor=t["bg_box"],
            activebackground=t["bg_panel"],
            activeforeground=t["fg_main"],
            font=("Segoe UI", 11),
            anchor="w",
        ).pack(fill=tk.X, pady=(12, 8))

        self._section_label(tab_acc, "Modèle IA local Ollama (déjà installé sur votre PC) :")
        ttk.Combobox(tab_acc, textvariable=self.var_ollama, values=self.available_models, state="readonly", font=("Segoe UI", 11)).pack(fill=tk.X)

        tk.Label(
            tab_acc,
            text=(
                "Sécurité permanente activée :\n"
                "• Aucune validation (Envoyer, Payer, Supprimer) sans votre accord vocal « Oui, valide ».\n"
                "• Aucun mot de passe dicté ni lu : gestionnaire intégré de Google Chrome uniquement."
            ),
            font=("Segoe UI", 10),
            fg=t["fg_muted"],
            bg=t["bg_box"],
            justify=tk.LEFT,
            padx=12,
            pady=10,
            relief=tk.SOLID,
            bd=1,
        ).pack(fill=tk.X, pady=(16, 0))

        # ---- Boutons Enregistrer / Annuler ----
        bottom = tk.Frame(outer, bg=t["bg_main"])
        bottom.pack(fill=tk.X, pady=(14, 0))

        save_border = tk.Frame(bottom, bg=t["green"], padx=3, pady=3)
        save_border.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        tk.Button(
            save_border,
            text="✅ Enregistrer et appliquer",
            command=self._save_and_close,
            bg="#14532D",
            fg="#FFFFFF",
            font=("Segoe UI", 13, "bold"),
            relief=tk.FLAT,
            pady=10,
            cursor="hand2",
        ).pack(fill=tk.BOTH, expand=True)

        cancel_border = tk.Frame(bottom, bg=t["red"], padx=3, pady=3)
        cancel_border.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Button(
            cancel_border,
            text="✖ Annuler",
            command=self.destroy,
            bg="#450A0A",
            fg="#FFFFFF",
            font=("Segoe UI", 13, "bold"),
            relief=tk.FLAT,
            pady=10,
            cursor="hand2",
        ).pack(fill=tk.BOTH, expand=True)

    def _preview_voice(self) -> None:
        vid = self.voice_map_label_to_id.get(self.var_voice.get(), self.cfg.voice_id)
        rate = round(self.var_rate.get() / 100.0, 2)
        sample = "Bonjour Thierry, voici ma voix française fluide pour piloter votre ordinateur sans clavier ni souris."

        def _play():
            self.tts.stop()
            self.tts.speak(sample, rate=rate, voice_id_override=vid)

        threading.Thread(target=_play, daemon=True).start()

    def _save_and_close(self) -> None:
        self.cfg.voice_id = self.voice_map_label_to_id.get(self.var_voice.get(), self.cfg.voice_id)
        self.cfg.tts_latency_mode = self.latency_label_to_id.get(self.var_latency.get(), self.cfg.tts_latency_mode)
        self.cfg.speech_rate = round(self.var_rate.get() / 100.0, 2)
        self.cfg.whisper_model = self.whisper_label_to_id.get(self.var_whisper.get(), self.cfg.whisper_model)
        self.cfg.vad_pause_tolerance_sec = round(float(self.var_pause.get()), 2)
        self.cfg.handsfree_on_start = bool(self.var_handsfree.get())
        self.cfg.custom_wake_word = self.var_wake.get().strip() or "Ramuntxo"
        self.cfg.echo_beeps_enabled = bool(self.var_echo.get())
        self.cfg.audio_input_device = self.var_in_dev.get() or "auto"
        self.cfg.audio_output_device = self.var_out_dev.get() or "auto"
        self.cfg.theme = self.theme_label_to_id.get(self.var_theme.get(), "navy")
        self.cfg.font_scale = self.font_label_to_id.get(self.var_font.get(), "large")
        self.cfg.announce_focused_controls = bool(self.var_announce_focus.get())
        self.cfg.ollama_model = self.var_ollama.get() or self.cfg.ollama_model
        self.cfg.save()
        self.destroy()
        self.on_save()
