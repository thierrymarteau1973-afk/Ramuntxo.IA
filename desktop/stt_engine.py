"""Reconnaissance vocale 100 % locale avec faster-whisper + filtrage ambiant + VAD tolérant."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

from desktop.audio_manager import AudioManager
from desktop.config import MODELS_CACHE_DIR, RamuntxoConfig

log = logging.getLogger("ramuntxo.stt")

SAMPLE_RATE = 16000
BLOCK_MS = 100
BLOCK_SAMPLES = int(SAMPLE_RATE * BLOCK_MS / 1000)


def _highpass_denoise(samples: np.ndarray) -> np.ndarray:
    """Filtre passe-haut simple (supprime le ronflement grave / composante DC sans dépendance lourde)."""
    if len(samples) < 2:
        return samples
    # Suppression DC + filtre premier ordre alpha=0.95
    x = samples - np.mean(samples)
    y = np.empty_like(x)
    y[0] = x[0]
    alpha = 0.95
    for i in range(1, len(x)):
        y[i] = alpha * (y[i - 1] + x[i] - x[i - 1])
    return y


class STTEngine:
    """Capture micro anti-plantage + VAD tolérant aux pauses de réflexion + Whisper local."""

    def __init__(self, cfg: RamuntxoConfig, audio: AudioManager) -> None:
        self.cfg = cfg
        self.audio = audio
        self._model = None
        self._loaded_model_name = ""
        self._model_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._paused = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ambient_rms = 0.012

    def ensure_model(self):
        with self._model_lock:
            if self._model is not None and self._loaded_model_name == self.cfg.whisper_model:
                return self._model
            from faster_whisper import WhisperModel

            cache_dir = MODELS_CACHE_DIR / "whisper"
            cache_dir.mkdir(parents=True, exist_ok=True)
            log.info("Chargement du modèle Whisper local (%s, CPU int8)...", self.cfg.whisper_model)
            self._model = WhisperModel(
                self.cfg.whisper_model,
                device="cpu",
                compute_type="int8",
                download_root=str(cache_dir),
            )
            self._loaded_model_name = self.cfg.whisper_model
            log.info("Modèle Whisper prêt (%s).", self._loaded_model_name)
            return self._model

    def transcribe_array(self, audio_f32: np.ndarray) -> str:
        if audio_f32 is None or len(audio_f32) < int(SAMPLE_RATE * 0.25):
            return ""
        cleaned = _highpass_denoise(audio_f32.astype(np.float32))
        peak = float(np.max(np.abs(cleaned))) if len(cleaned) else 0.0
        if peak < 0.005:
            return ""
        if peak > 0.0:
            cleaned = cleaned / max(peak, 1.0)

        model = self.ensure_model()
        segments, _ = model.transcribe(
            cleaned,
            language=self.cfg.whisper_language,
            beam_size=2,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 600},
            initial_prompt="Ramuntxo, Ramountcho, Dodo Ramuntxo, Oui valide, Stop, Annule, Répète, Où suis-je, Épelle, Détails.",
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        return text

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def start_background_loop(
        self,
        on_transcript: Callable[[str], None],
        on_error: Optional[Callable[[str], None]] = None,
        is_tts_playing: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.stop_background_loop()
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._listen_loop,
            args=(on_transcript, on_error, is_tts_playing),
            daemon=True,
        )
        self._thread.start()

    def stop_background_loop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def _listen_loop(
        self,
        on_transcript: Callable[[str], None],
        on_error: Optional[Callable[[str], None]],
        is_tts_playing: Optional[Callable[[], bool]],
    ) -> None:
        """Boucle d'écoute continue résiliente aux déconnexions USB/Bluetooth."""
        while not self._stop_event.is_set():
            route = self.audio.current_route
            if route.input_index is None:
                route = self.audio.refresh_devices(reinit=True)
                if route.input_index is None:
                    time.sleep(2.0)
                    continue

            try:
                self._capture_session(route.input_index, on_transcript, is_tts_playing)
            except Exception as exc:
                log.warning("Interruption flux microphone (%s) — reconnexion automatique...", exc)
                if on_error:
                    on_error("Périphérique audio modifié, réinitialisation en cours...")
                self.audio.refresh_devices(reinit=True)
                time.sleep(1.0)

    def _capture_session(
        self,
        device_index: int,
        on_transcript: Callable[[str], None],
        is_tts_playing: Optional[Callable[[], bool]],
    ) -> None:
        speech_chunks: list[np.ndarray] = []
        in_speech = False
        last_voice_ts = 0.0
        speech_start_ts = 0.0
        noise_samples: list[float] = []

        dev_info = sd.query_devices(device_index)
        cap_sr = int(round(float(dev_info.get("default_samplerate", SAMPLE_RATE)))) or SAMPLE_RATE
        cap_block = int(cap_sr * BLOCK_MS / 1000)

        with sd.InputStream(
            samplerate=cap_sr,
            channels=1,
            dtype="float32",
            blocksize=cap_block,
            device=device_index,
        ) as stream:
            while not self._stop_event.is_set():
                data, overflowed = stream.read(cap_block)
                if self._paused.is_set():
                    speech_chunks.clear()
                    in_speech = False
                    continue

                # Éviter de s'auto-écouter pendant que Ramuntxo parle (sauf arrêt manuel / Ctrl+Espace)
                if is_tts_playing and is_tts_playing():
                    speech_chunks.clear()
                    in_speech = False
                    continue

                chunk = data[:, 0].copy()
                rms = float(np.sqrt(np.mean(chunk * chunk)))
                now = time.monotonic()

                # Calibration adaptative du bruit ambiant
                if not in_speech:
                    noise_samples.append(rms)
                    if len(noise_samples) > 30:
                        noise_samples.pop(0)
                    median_noise = float(np.median(noise_samples))
                    self._ambient_rms = max(0.008, min(0.06, median_noise * 2.4))

                threshold = max(0.015, self._ambient_rms)

                if rms >= threshold:
                    if not in_speech:
                        in_speech = True
                        speech_start_ts = now
                        speech_chunks = []
                    speech_chunks.append(chunk)
                    last_voice_ts = now
                elif in_speech:
                    speech_chunks.append(chunk)
                    silence_duration = now - last_voice_ts
                    total_duration = now - speech_start_ts

                    # Fin de parole tolérante (2.0 s par défaut) pour ne pas couper si Thierry réfléchit
                    if silence_duration >= self.cfg.vad_pause_tolerance_sec or total_duration >= self.cfg.vad_max_utterance_sec:
                        utterance = np.concatenate(speech_chunks)
                        speech_chunks = []
                        in_speech = False
                        if cap_sr != SAMPLE_RATE and len(utterance) > 1:
                            new_len = max(1, int(round(len(utterance) * SAMPLE_RATE / float(cap_sr))))
                            x_old = np.linspace(0.0, 1.0, len(utterance), endpoint=False, dtype=np.float64)
                            x_new = np.linspace(0.0, 1.0, new_len, endpoint=False, dtype=np.float64)
                            utterance = np.interp(x_new, x_old, utterance).astype(np.float32)
                        text = self.transcribe_array(utterance)
                        if text:
                            on_transcript(text)
