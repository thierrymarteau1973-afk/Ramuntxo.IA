"""Synthèse vocale française naturelle pour Ramuntxo (PC Windows).

Priorité 1 : edge-tts en arrière-plan (voix neuronale française chaleureuse, sans toucher au navigateur).
Priorité 2 : Piper TTS 100 % local hors-ligne (modèle français ONNX) si Internet est coupé.
Priorité 3 : Secours Windows SAPI5 (pyttsx3) si aucun modèle n'est disponible.
"""
from __future__ import annotations

import asyncio
import io
import logging
import threading
from pathlib import Path
from typing import Optional

import av
import edge_tts
import numpy as np

from desktop.audio_manager import AudioManager
from desktop.config import MODELS_CACHE_DIR, RamuntxoConfig

log = logging.getLogger("ramuntxo.tts")


def _decode_mp3_bytes_to_pcm(mp3_bytes: bytes) -> tuple[np.ndarray, int]:
    """Décode des octets MP3 en float32 PCM en mémoire via PyAV (aucun ffmpeg externe requis)."""
    container = av.open(io.BytesIO(mp3_bytes), format="mp3")
    sample_rate = 24000
    frames = []
    for frame in container.decode(audio=0):
        sample_rate = frame.sample_rate
        arr = frame.to_ndarray()
        if arr.ndim == 2:
            # Convertir (channels, samples) -> mono float32
            if arr.shape[0] <= 2:
                arr = arr.mean(axis=0)
            else:
                arr = arr.mean(axis=1)
        if np.issubdtype(arr.dtype, np.integer):
            arr = arr.astype(np.float32) / float(np.iinfo(arr.dtype).max)
        else:
            arr = arr.astype(np.float32)
        frames.append(arr)
    container.close()
    if not frames:
        return np.zeros(0, dtype=np.float32), sample_rate
    return np.concatenate(frames), sample_rate


def _rate_to_edge_str(rate: float) -> str:
    pct = int(round((rate - 1.0) * 100))
    pct = max(-40, min(80, pct))
    return f"{pct:+d}%"


class TTSEngine:
    """Moteur TTS hybride (edge-tts en priorité, Piper 100 % hors-ligne en secours, SAPI5 en repli ultime)."""

    def __init__(self, cfg: RamuntxoConfig, audio: AudioManager) -> None:
        self.cfg = cfg
        self.audio = audio
        self._lock = threading.Lock()
        self._speaking = False
        self._piper_voice = None
        self._piper_checked = False
        self.last_engine_used = "non initialisé"

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def stop(self) -> None:
        """Coupe instantanément la voix en cours."""
        self.audio.stop_playback()
        self._speaking = False

    def _find_piper_model(self) -> Optional[Path]:
        piper_dir = MODELS_CACHE_DIR / "piper"
        if not piper_dir.exists():
            return None
        for p in piper_dir.glob("*.onnx"):
            if Path(f"{p}.json").exists():
                return p
        return None

    def _ensure_piper(self):
        if self._piper_checked:
            return self._piper_voice
        self._piper_checked = True
        model_path = self._find_piper_model()
        if not model_path:
            log.info("Modèle Piper hors-ligne absent dans %s", MODELS_CACHE_DIR / "piper")
            return None
        try:
            from piper.voice import PiperVoice

            self._piper_voice = PiperVoice.load(str(model_path))
            log.info("Moteur hors-ligne Piper chargé : %s", model_path.name)
        except Exception as exc:
            log.warning("Impossible de charger Piper hors-ligne : %s", exc)
            self._piper_voice = None
        return self._piper_voice

    async def _synth_edge_async(self, text: str, voice: str, rate: float) -> bytes:
        comm = edge_tts.Communicate(text=text, voice=voice, rate=_rate_to_edge_str(rate))
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)

    def synthesize_edge(self, text: str, rate: Optional[float] = None) -> tuple[np.ndarray, int]:
        eff_rate = rate if rate is not None else self.cfg.speech_rate
        mp3_bytes = asyncio.run(self._synth_edge_async(text, self.cfg.edge_voice, eff_rate))
        if not mp3_bytes:
            raise RuntimeError("Flux audio edge-tts vide")
        return _decode_mp3_bytes_to_pcm(mp3_bytes)

    def synthesize_piper(self, text: str, rate: Optional[float] = None) -> tuple[np.ndarray, int]:
        voice = self._ensure_piper()
        if voice is None:
            raise RuntimeError("Voix locale Piper non disponible")
        eff_rate = max(0.6, min(1.8, rate if rate is not None else self.cfg.speech_rate))
        # Compatibilité avec piper-tts 1.x (synthesize retourne des AudioChunk ou synthesize_raw)
        chunks = []
        sr = int(getattr(voice.config, "sample_rate", 22050))
        try:
            from piper.config import SynthesisConfig

            scfg = SynthesisConfig(length_scale=1.0 / eff_rate)
            for audio_chunk in voice.synthesize(text, syn_config=scfg):
                if hasattr(audio_chunk, "audio_float_array"):
                    chunks.append(np.asarray(audio_chunk.audio_float_array, dtype=np.float32))
                    sr = getattr(audio_chunk, "sample_rate", sr)
                elif hasattr(audio_chunk, "audio_int16_bytes"):
                    arr = np.frombuffer(audio_chunk.audio_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                    chunks.append(arr)
                    sr = getattr(audio_chunk, "sample_rate", sr)
        except TypeError:
            # Ancienne API piper-tts
            for raw in voice.synthesize_stream_raw(text, length_scale=1.0 / eff_rate):
                chunks.append(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0)

        if not chunks:
            raise RuntimeError("Piper n'a produit aucun échantillon audio")
        return np.concatenate(chunks), sr

    def _speak_sapi5(self, text: str, rate: float) -> bool:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            for v in engine.getProperty("voices") or []:
                if "fr" in (v.id or "").lower() or "french" in (v.name or "").lower() or "hortense" in (v.name or "").lower():
                    engine.setProperty("voice", v.id)
                    break
            engine.setProperty("rate", int(185 * rate))
            engine.say(text)
            engine.runAndWait()
            self.last_engine_used = "Windows SAPI5 (secours local)"
            return True
        except Exception as exc:
            log.error("Échec secours SAPI5 : %s", exc)
            return False

    def speak(self, text: str, rate: Optional[float] = None, force_offline: bool = False) -> str:
        """Prononce un texte en français via la sortie audio prioritaire. Retourne le moteur utilisé."""
        clean = (text or "").strip()
        if not clean:
            return "aucun"

        eff_rate = rate if rate is not None else self.cfg.speech_rate
        with self._lock:
            self._speaking = True
            try:
                # 1. Priorité : edge-tts (voix neuronale chaleureuse)
                if not force_offline:
                    try:
                        pcm, sr = self.synthesize_edge(clean, rate=eff_rate)
                        self.last_engine_used = f"edge-tts ({self.cfg.edge_voice})"
                        self.audio.play_pcm(pcm, sr, interruptible=True)
                        return self.last_engine_used
                    except Exception as exc:
                        log.warning("edge-tts indisponible (%s) — bascule sur Piper hors-ligne.", exc)

                # 2. Secours 100 % local : Piper ONNX français
                try:
                    pcm, sr = self.synthesize_piper(clean, rate=eff_rate)
                    self.last_engine_used = f"Piper hors-ligne ({self.cfg.piper_voice_name})"
                    self.audio.play_pcm(pcm, sr, interruptible=True)
                    return self.last_engine_used
                except Exception as exc:
                    log.warning("Piper indisponible (%s) — bascule sur Windows SAPI5.", exc)

                # 3. Secours ultime local : Windows SAPI5
                self._speak_sapi5(clean, eff_rate)
                return self.last_engine_used
            finally:
                self._speaking = False
