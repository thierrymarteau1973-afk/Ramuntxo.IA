"""Configuration centrale de Ramuntxo — Assistant Vocal Personnel (PC Windows)."""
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

# Voix neuronales françaises naturelles (edge-tts en priorité)
FRENCH_EDGE_VOICES = [
    ("fr-FR-RemyMultilingualNeural", "Rémy (chaleureux, naturel — recommandé)"),
    ("fr-FR-HenriNeural", "Henri (posé, collègue)"),
    ("fr-FR-VivienneMultilingualNeural", "Vivienne (claire, fluide)"),
]

DEFAULT_CHROME_EXE = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"
DEFAULT_CHROME_PROFILE = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "RamuntxoProfile"


@dataclass
class RamuntxoConfig:
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    fallback_models: list[str] = field(default_factory=lambda: ["qwen2.5:7b", "llama3:latest", "qwen2.5:0.5b"])
    edge_voice: str = "fr-FR-RemyMultilingualNeural"
    speech_rate: float = 1.0  # 0.70 à 1.80
    whisper_model: str = "small"  # base ou small (int8 CPU)
    whisper_language: str = "fr"
    vad_pause_tolerance_sec: float = 2.0  # Tolérant pour ne pas couper quand l'utilisateur réfléchit
    vad_max_utterance_sec: float = 22.0
    chrome_cdp_port: int = 9222
    chrome_cdp_url: str = "http://127.0.0.1:9222"
    piper_voice_name: str = "fr_FR-siwis-medium"
    echo_interval_sec: float = 2.4
    wake_sensitivity: float = 0.78  # Sensibilité équilibrée (similarité phonétique)

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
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
                return cls(**valid)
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
wake_word = "Ramuntxo"
sleep_word = "Dodo Ramuntxo"
tts_primary = "edge-tts"
tts_voice = "{cfg.edge_voice}"
tts_offline = "piper"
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
