"""Configuration centrale et personnalisable de Ramuntxo — Assistant Vocal Personnel."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DESKTOP_DIR = ROOT_DIR / "desktop"
ASSETS_DIR = ROOT_DIR / "assets"
PWA_DIR = ROOT_DIR / "pwa"
SKILLS_DIR = ROOT_DIR / "skills"
DATA_DIR = DESKTOP_DIR / "data"
LOGS_DIR = DESKTOP_DIR / "logs"
MODELS_CACHE_DIR = DESKTOP_DIR / "models_cache"
CONFIG_FILE = DATA_DIR / "settings.json"
OPENJARVIS_DIR = Path.home() / ".openjarvis"
OPENJARVIS_CONFIG = OPENJARVIS_DIR / "config.toml"

APP_TITLE = "Ramuntxo — Assistant Vocal Personnel"
LOGO_JPG = ASSETS_DIR / "ramuntxo.jpg"
LOGO_PNG = ASSETS_DIR / "ramuntxo.png"
LOGO_ICO = ASSETS_DIR / "ramuntxo.ico"

# Variantes phonétiques du mot de réveil (prononciation basque "Ramountcho")
WAKE_VARIANTS = [
    "ramuntxo",
    "ramuncho",
    "ramountcho",
    "ramoncho",
    "ramontcho",
    "ramountxo",
    "ramuntcho",
    "ramonxo",
    "ramouncho",
    "ramuntxu",
    "ramon txo",
    "ramun txo",
]

# Catalogue complet des voix françaises fluides et naturelles (vérifiées)
VOICE_CATALOG = [
    ("edge:fr-FR-VivienneMultilingualNeural", "Vivienne HD (femme, très naturelle et chaleureuse — recommandée)"),
    ("edge:fr-FR-RemyMultilingualNeural", "Rémy HD (homme, fluide et humain — recommandé)"),
    ("edge:fr-FR-DeniseNeural", "Denise (femme, diction très claire)"),
    ("edge:fr-FR-HenriNeural", "Henri (homme, posé et rassurant)"),
    ("edge:fr-FR-YvetteNeural", "Yvette (femme, posée)"),
    ("edge:fr-FR-YvesNeural", "Yves (homme, grave et clair)"),
    ("edge:fr-BE-CharlineNeural", "Charline (femme, naturelle Belgique)"),
    ("edge:fr-CA-ThierryNeural", "Thierry (homme, chaleureux Canada)"),
    ("piper:fr_FR-siwis-medium", "Siwis — 100 % Local ultra-rapide (<0,2s, femme, hors-ligne)"),
    ("piper:fr_FR-tom-medium", "Tom — 100 % Local ultra-rapide (<0,2s, homme, hors-ligne)"),
]

# Rétrocompatibilité
FRENCH_EDGE_VOICES = [
    (vid.replace("edge:", ""), label) for vid, label in VOICE_CATALOG if vid.startswith("edge:")
]

WHISPER_PROFILES = [
    ("base", "Rapide — Latence minimale (~0,35 s, recommandé)"),
    ("small", "Précis — Meilleure diction française (~1,2 s)"),
    ("tiny", "Instantané — Ultra-léger (~0,2 s)"),
]

TTS_LATENCY_MODES = [
    ("hybrid_fast", "Hybride fluide (Voix HD + réponses courtes instantanées en cache)"),
    ("local_instant", "Ultra-rapide 100 % local (Piper ONNX, latence <0,2 s)"),
    ("hd_always", "Voix neuronale HD permanente (edge-tts en streaming)"),
]

THEMES = {
    "navy": {
        "label": "Bleu nuit contrasté (confort visuel)",
        "bg_main": "#0B1220",
        "bg_panel": "#131E33",
        "bg_box": "#090F1B",
        "bg_btn": "#1A2942",
        "bg_btn_active": "#263F66",
        "fg_main": "#FFFFFF",
        "fg_muted": "#CBD5E1",
        "border": "#60A5FA",
        "accent": "#F5B841",
        "green": "#22C55E",
        "red": "#EF4444",
        "amber": "#F59E0B",
        "cyan": "#38BDF8",
    },
    "high_contrast": {
        "label": "Noir pur & Jaune vif (Malvoyant haute visibilité)",
        "bg_main": "#000000",
        "bg_panel": "#0A0A0A",
        "bg_box": "#000000",
        "bg_btn": "#141414",
        "bg_btn_active": "#262600",
        "fg_main": "#FFFFFF",
        "fg_muted": "#FEF08A",
        "border": "#FACC15",
        "accent": "#FACC15",
        "green": "#4ADE80",
        "red": "#FF4D4D",
        "amber": "#FBBF24",
        "cyan": "#38BDF8",
    },
}

FONT_SCALES = {
    "standard": ("Standard", 1.0),
    "large": ("Grand (recommandé)", 1.2),
    "xlarge": ("Très grand (malvoyant)", 1.42),
}

DEFAULT_CHROME_EXE = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"
DEFAULT_CHROME_PROFILE = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "RamuntxoProfile"


@dataclass
class RamuntxoConfig:
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:0.5b"
    fallback_models: list[str] = field(default_factory=lambda: ["qwen2.5:0.5b", "qwen2.5:7b", "llama3:latest"])

    # Voix & Latence
    voice_id: str = "edge:fr-FR-VivienneMultilingualNeural"
    edge_voice: str = "fr-FR-VivienneMultilingualNeural"
    piper_voice_name: str = "fr_FR-siwis-medium"
    tts_latency_mode: str = "hybrid_fast"  # hybrid_fast | local_instant | hd_always
    speech_rate: float = 1.05  # 0.70 à 1.80 (1.05 est fluide et naturel)

    # Écoute & STT (remplacement clavier/souris)
    whisper_model: str = "base"  # base = latence réduite ~0.35s
    whisper_language: str = "fr"
    vad_pause_tolerance_sec: float = 1.25  # Équilibre entre réactivité et pause de réflexion
    vad_max_utterance_sec: float = 20.0
    handsfree_on_start: bool = True  # Écoute active dès le démarrage pour un usage sans souris/clavier
    custom_wake_word: str = "Ramuntxo"
    wake_sensitivity: float = 0.78

    # Audio & Écho
    audio_input_device: str = "auto"   # "auto" = Filaire -> Bluetooth -> PC, ou nom exact
    audio_output_device: str = "auto"  # "auto" = Filaire -> Bluetooth -> PC, ou nom exact
    echo_beeps_enabled: bool = True
    echo_interval_sec: float = 2.2

    # Accessibilité visuelle & lecteur d'écran intégré
    theme: str = "navy"            # navy | high_contrast
    font_scale: str = "large"      # standard | large | xlarge
    announce_focused_controls: bool = True  # Annonce vocale lors de la navigation au clavier/Tab

    # Chrome CDP
    chrome_cdp_port: int = 9222
    chrome_cdp_url: str = "http://127.0.0.1:9222"

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        # Garder edge_voice / piper_voice_name cohérents avec voice_id
        if self.voice_id.startswith("edge:"):
            self.edge_voice = self.voice_id.split(":", 1)[1]
        elif self.voice_id.startswith("piper:"):
            self.piper_voice_name = self.voice_id.split(":", 1)[1]
        CONFIG_FILE.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls) -> "RamuntxoConfig":
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        MODELS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.exists():
            try:
                raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                valid = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
                cfg = cls(**valid)
                # Migration douce depuis la v1
                if "voice_id" not in raw and cfg.edge_voice:
                    cfg.voice_id = f"edge:{cfg.edge_voice}"
                return cfg
            except Exception:
                pass
        cfg = cls()
        cfg.save()
        return cfg


def ensure_openjarvis_config(cfg: RamuntxoConfig) -> Path:
    """Crée ou met à jour ~/.openjarvis/config.toml pour réutiliser l'Ollama local existant."""
    OPENJARVIS_DIR.mkdir(parents=True, exist_ok=True)
    mcp_chrome = (DESKTOP_DIR / "mcp_servers" / "chrome_cdp_mcp.py").as_posix()
    mcp_win = (DESKTOP_DIR / "mcp_servers" / "windows_uia_mcp.py").as_posix()
    python_exe = (ROOT_DIR / ".venv" / "Scripts" / "python.exe").as_posix()

    toml_content = f'''# Configuration OpenJarvis générée par Ramuntxo — Assistant Vocal Personnel
[engine]
default = "ollama"
ollama_url = "{cfg.ollama_url}"

[intelligence]
default_model = "{cfg.ollama_model}"
preferred_engine = "ollama"
language = "fr"

[voice]
wake_word = "{cfg.custom_wake_word}"
sleep_word = "Dodo {cfg.custom_wake_word}"
tts_voice_id = "{cfg.voice_id}"
tts_latency_mode = "{cfg.tts_latency_mode}"
tts_offline = "{cfg.piper_voice_name}"
stt_engine = "faster-whisper"
stt_model = "{cfg.whisper_model}"

[mcp.servers.chrome_cdp]
command = "{python_exe}"
args = ["{mcp_chrome}"]

[mcp.servers.windows_uia]
command = "{python_exe}"
args = ["{mcp_win}"]
'''
    OPENJARVIS_CONFIG.write_text(toml_content, encoding="utf-8")
    return OPENJARVIS_CONFIG
