"""Synthèse vocale française naturelle à faible latence (streaming phrase par phrase + cache RAM).

Conçue pour une personne aveugle/malvoyante pilotant son PC à la voix :
- Voix humaines neuronales HD (Vivienne, Rémy, Denise, Henri, Yves, Yvette, Charline, Thierry)
- Cache RAM instantané (0 ms) pour les retours fréquents de pilotage clavier/souris
- Synthèse pipelinée phrase par phrase (la phrase N+1 est générée pendant que la phrase N parle)
- Mode ultra-rapide 100 % local (Piper ONNX préchargé en RAM, ~120 ms)
- Interruption immédiate ('Stop' / Échap / Ctrl+Espace) à la milliseconde près
"""
from __future__ import annotations

import asyncio
import io
import logging
import queue
import re
import threading
from pathlib import Path
from typing import Iterable, Optional

import av
import edge_tts
import numpy as np

from desktop.audio_manager import AudioManager
from desktop.config import MODELS_CACHE_DIR, RamuntxoConfig

log = logging.getLogger("ramuntxo.tts")

# Phrases fréquentes pré-cachées en RAM pour un retour vocal quasi-instantané (0 ms)
COMMON_PHRASES = [
    "Oui, je vous écoute.",
    "Ramuntxo prêt.",
    "Je passe en veille.",
    "C'est fait.",
    "Je descends.",
    "Je monte.",
    "Onglet suivant.",
    "Onglet précédent.",
    "Nouvel onglet ouvert.",
    "Onglet fermé.",
    "Page précédente.",
    "Page suivante.",
    "Page actualisée.",
    "Copié.",
    "Collé.",
    "Coupé.",
    "Annulé.",
    "Tout sélectionné.",
    "Enregistré.",
    "Mode dictée activé. Parlez pour écrire, dites fin de dictée pour quitter.",
    "Mode dictée terminé.",
    "Paramètres enregistrés.",
]


def _decode_mp3_bytes_to_pcm(mp3_bytes: bytes) -> tuple[np.ndarray, int]:
    container = av.open(io.BytesIO(mp3_bytes), format="mp3")
    sample_rate = 24000
    frames = []
    for frame in container.decode(audio=0):
        sample_rate = frame.sample_rate
        arr = frame.to_ndarray()
        if arr.ndim == 2:
            arr = arr.mean(axis=0) if arr.shape[0] <= 2 else arr.mean(axis=1)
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


def split_sentences(text: str) -> list[str]:
    """Découpe proprement un texte français en phrases courtes pour démarrer la lecture sans attendre."""
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?…:])\s+", clean)
    merged: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if merged and len(merged[-1]) < 24:
            merged[-1] = f"{merged[-1]} {p}"
        else:
            merged.append(p)
    return merged


class TTSEngine:
    """Moteur vocal fluide à faible latence avec cache RAM et pipelining par phrase."""

    def __init__(self, cfg: RamuntxoConfig, audio: AudioManager) -> None:
        self.cfg = cfg
        self.audio = audio
        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._speaking = False
        self._piper_voices: dict[str, object] = {}
        self._cache: dict[tuple[str, str, int], tuple[np.ndarray, int]] = {}
        self.last_engine_used = "non initialisé"

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def stop(self) -> None:
        """Coupe instantanément la voix et vide la file de lecture."""
        self._cancel_event.set()
        self.audio.stop_playback()
        self._speaking = False

    def clear_cache(self) -> None:
        self._cache.clear()

    def warmup_background(self) -> None:
        """Précharge Piper local en RAM et pré-cache les phrases fréquentes en arrière-plan."""
        def _warm():
            try:
                self._ensure_piper(self.cfg.piper_voice_name)
            except Exception:
                pass
            # Pré-cacher quelques phrases très fréquentes dans la voix active
            for phrase in COMMON_PHRASES[:8]:
                try:
                    self._synthesize_cached(phrase, self.cfg.voice_id, self.cfg.speech_rate)
                except Exception:
                    break

        threading.Thread(target=_warm, daemon=True).start()

    def _find_piper_model(self, voice_name: str) -> Optional[Path]:
        piper_dir = MODELS_CACHE_DIR / "piper"
        if not piper_dir.exists():
            return None
        exact = piper_dir / f"{voice_name}.onnx"
        if exact.exists() and Path(f"{exact}.json").exists():
            return exact
        for p in piper_dir.glob("*.onnx"):
            if Path(f"{p}.json").exists():
                return p
        return None

    def _ensure_piper(self, voice_name: Optional[str] = None):
        target = voice_name or self.cfg.piper_voice_name
        if target in self._piper_voices:
            return self._piper_voices[target]
        model_path = self._find_piper_model(target)
        if not model_path:
            return None
        try:
            from piper.voice import PiperVoice

            v = PiperVoice.load(str(model_path))
            self._piper_voices[target] = v
            log.info("Voix locale Piper préchargée : %s", model_path.name)
            return v
        except Exception as exc:
            log.warning("Chargement Piper échoué (%s) : %s", target, exc)
            return None

    async def _synth_edge_async(self, text: str, voice: str, rate: float) -> bytes:
        comm = edge_tts.Communicate(text=text, voice=voice, rate=_rate_to_edge_str(rate))
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)

    def synthesize_edge(self, text: str, rate: Optional[float] = None, voice: Optional[str] = None) -> tuple[np.ndarray, int]:
        eff_rate = rate if rate is not None else self.cfg.speech_rate
        eff_voice = voice or self.cfg.edge_voice
        mp3_bytes = asyncio.run(self._synth_edge_async(text, eff_voice, eff_rate))
        if not mp3_bytes:
            raise RuntimeError("Flux audio edge-tts vide")
        return _decode_mp3_bytes_to_pcm(mp3_bytes)

    def synthesize_piper(self, text: str, rate: Optional[float] = None, voice_name: Optional[str] = None) -> tuple[np.ndarray, int]:
        voice = self._ensure_piper(voice_name)
        if voice is None:
            raise RuntimeError("Voix locale Piper non disponible")
        eff_rate = max(0.65, min(1.8, rate if rate is not None else self.cfg.speech_rate))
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
            for raw in voice.synthesize_stream_raw(text, length_scale=1.0 / eff_rate):
                chunks.append(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0)

        if not chunks:
            raise RuntimeError("Piper n'a produit aucun échantillon audio")
        return np.concatenate(chunks), sr

    def _synthesize_cached(
        self,
        text: str,
        voice_id: str,
        rate: float,
        force_offline: bool = False,
        prefer_instant_local: bool = False,
    ) -> tuple[np.ndarray, int, str]:
        rate_bucket = int(round(rate * 20))
        key = (text, voice_id, rate_bucket)
        if key in self._cache and not force_offline:
            pcm, sr = self._cache[key]
            return pcm, sr, f"cache instantané ({voice_id})"

        use_piper_first = (
            force_offline
            or voice_id.startswith("piper:")
            or self.cfg.tts_latency_mode == "local_instant"
            or (prefer_instant_local and self.cfg.tts_latency_mode == "hybrid_fast")
        )

        if not use_piper_first:
            edge_v = voice_id.split(":", 1)[1] if voice_id.startswith("edge:") else self.cfg.edge_voice
            try:
                pcm, sr = self.synthesize_edge(text, rate=rate, voice=edge_v)
                if len(text) <= 90 and len(self._cache) < 120:
                    self._cache[key] = (pcm, sr)
                return pcm, sr, f"edge-tts ({edge_v})"
            except Exception as exc:
                log.warning("edge-tts indisponible (%s) — bascule instantanée Piper local.", exc)

        piper_v = voice_id.split(":", 1)[1] if voice_id.startswith("piper:") else self.cfg.piper_voice_name
        pcm, sr = self.synthesize_piper(text, rate=rate, voice_name=piper_v)
        if len(text) <= 90 and len(self._cache) < 120:
            self._cache[key] = (pcm, sr)
        return pcm, sr, f"Piper local ({piper_v})"

    def _speak_sapi5(self, text: str, rate: float) -> bool:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            for v in engine.getProperty("voices") or []:
                if "fr" in (v.id or "").lower() or "french" in (v.name or "").lower() or "hortense" in (v.name or "").lower():
                    engine.setProperty("voice", v.id)
                    break
            engine.setProperty("rate", int(190 * rate))
            engine.say(text)
            engine.runAndWait()
            self.last_engine_used = "Windows SAPI5 (secours)"
            return True
        except Exception:
            return False

    def speak(
        self,
        text: str,
        rate: Optional[float] = None,
        force_offline: bool = False,
        voice_id_override: Optional[str] = None,
        instant_ack: bool = False,
    ) -> str:
        """Prononce un texte en français avec pipelining phrase par phrase et latence minimale."""
        sentences = split_sentences(text)
        if not sentences:
            return "aucun"
        return self.speak_sentences(
            sentences,
            rate=rate,
            force_offline=force_offline,
            voice_id_override=voice_id_override,
            instant_ack=instant_ack,
        )

    def speak_sentences(
        self,
        sentences: Iterable[str],
        rate: Optional[float] = None,
        force_offline: bool = False,
        voice_id_override: Optional[str] = None,
        instant_ack: bool = False,
    ) -> str:
        """Joue un flux de phrases en parallèle (pré-synthèse de N+1 pendant la lecture de N)."""
        eff_rate = rate if rate is not None else self.cfg.speech_rate
        eff_voice = voice_id_override or self.cfg.voice_id

        with self._lock:
            self._cancel_event.clear()
            self._speaking = True
            audio_q: queue.Queue = queue.Queue(maxsize=3)

            def _producer():
                try:
                    for idx, sentence in enumerate(sentences):
                        if self._cancel_event.is_set():
                            break
                        clean = sentence.strip()
                        if not clean:
                            continue
                        # Pour les micro-confirmations de pilotage (<28 caractères) en mode hybride,
                        # utiliser cache ou Piper local (<120ms) si non encore en cache HD !
                        prefer_local = bool(instant_ack and len(clean) <= 32 and idx == 0)
                        try:
                            pcm, sr, eng = self._synthesize_cached(
                                clean,
                                eff_voice,
                                eff_rate,
                                force_offline=force_offline,
                                prefer_instant_local=prefer_local,
                            )
                            audio_q.put((pcm, sr, eng, clean))
                        except Exception as exc:
                            log.warning("Synthèse échouée sur '%s' : %s", clean[:40], exc)
                            audio_q.put((None, 0, "sapi5", clean))
                finally:
                    audio_q.put(None)

            prod = threading.Thread(target=_producer, daemon=True)
            prod.start()

            try:
                while True:
                    item = audio_q.get()
                    if item is None or self._cancel_event.is_set():
                        break
                    pcm, sr, eng, clean = item
                    if pcm is None:
                        self._speak_sapi5(clean, eff_rate)
                    else:
                        self.last_engine_used = eng
                        played = self.audio.play_pcm(pcm, sr, interruptible=True)
                        if not played and self._cancel_event.is_set():
                            break
                return self.last_engine_used
            finally:
                self._speaking = False
