"""Gestion audio intelligente anti-plantage pour PC Windows.

Priorité stricte :
1. Casque filaire (Jack 3.5 mm ou USB) s'il est branché.
2. Casque / oreillette Bluetooth connecté si aucun casque filaire n'est présent.
3. Repli automatique : haut-parleurs et microphone intégrés du PC.

Inclut réinitialisation propre de PortAudio en cas de branchement/débranchement ou coupure Bluetooth.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np
import sounddevice as sd

log = logging.getLogger("ramuntxo.audio")

BLUETOOTH_KEYWORDS = (
    "bluetooth", "bth", "hands-free", "hands free", "hfp", "a2dp",
    "airpods", "buds", "jabra", "bose", "sony wh", "sony wf", "jbl",
    "sennheiser bt", "shokz", "aftershokz", "plantronics", "poly", "oreillette"
)

WIRED_HEADSET_KEYWORDS = (
    "usb", "headset", "headphone", "casque", "ecouteur", "écouteur",
    "jack", "aux", "logitech", "hyperx", "steelseries", "razer", "corsair", "sennheiser", "périphérique audio usb", "peripherique audio usb"
)

BUILTIN_KEYWORDS = (
    "realtek", "haut-parleur", "speaker", "speakers", "microphone array",
    "reseau de microphones", "réseau de microphones", "internal", "intel", "amd", "high definition audio"
)

VIRTUAL_IGNORE_KEYWORDS = (
    "mapper", "mappeur", "primary sound", "pilote de capture", "virtual", "vb-cable", "steam streaming", "voicemeeter"
)


@dataclass
class AudioRoute:
    input_index: Optional[int]
    input_name: str
    input_priority: str
    output_index: Optional[int]
    output_name: str
    output_priority: str
    sample_rate: int = 16000


def classify_device_priority(name: str) -> tuple[int, str]:
    """Retourne (rang_priorité, libellé). Plus petit rang = plus prioritaire."""
    n = (name or "").lower()
    if any(k in n for k in VIRTUAL_IGNORE_KEYWORDS):
        return (99, "Virtuel/Système")
    if any(k in n for k in BLUETOOTH_KEYWORDS):
        return (2, "Bluetooth")
    if any(k in n for k in WIRED_HEADSET_KEYWORDS):
        return (1, "Casque filaire (USB/Jack)")
    if any(k in n for k in BUILTIN_KEYWORDS):
        return (3, "Haut-parleurs / Micro PC")
    return (3, "Périphérique PC")


class AudioManager:
    """Routeur audio prioritaire, résilient aux déconnexions à chaud, avec synthèse de bips."""

    def __init__(self, preferred_input: str = "auto", preferred_output: str = "auto") -> None:
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self.preferred_input = preferred_input
        self.preferred_output = preferred_output
        self.current_route = self.refresh_devices()

    def set_preferences(self, preferred_input: str = "auto", preferred_output: str = "auto") -> AudioRoute:
        self.preferred_input = preferred_input or "auto"
        self.preferred_output = preferred_output or "auto"
        return self.refresh_devices(reinit=True)

    def _reinit_portaudio(self) -> None:
        """Réinitialise proprement PortAudio sans faire planter l'assistant."""
        try:
            sd.stop()
        except Exception:
            pass
        try:
            sd._terminate()
            time.sleep(0.12)
            sd._initialize()
            log.info("PortAudio réinitialisé proprement.")
        except Exception as exc:
            log.warning("Erreur mineure lors de la réinitialisation PortAudio : %s", exc)

    def list_physical_devices(self) -> list[dict]:
        """Liste les périphériques audio actifs (WASAPI/DirectSound/MME en évitant les doublons virtuels)."""
        with self._lock:
            try:
                devices = sd.query_devices()
                hostapis = sd.query_hostapis()
            except Exception:
                self._reinit_portaudio()
                devices = sd.query_devices()
                hostapis = sd.query_hostapis()

            # Préférer WASAPI puis DirectSound puis MME sur Windows
            api_rank = {}
            for idx, api in enumerate(hostapis):
                aname = api.get("name", "").lower()
                if "wasapi" in aname:
                    api_rank[idx] = 0
                elif "directsound" in aname:
                    api_rank[idx] = 1
                elif "mme" in aname:
                    api_rank[idx] = 2
                else:
                    api_rank[idx] = 3

            results = []
            for idx, dev in enumerate(devices):
                name = str(dev.get("name", ""))
                prio, prio_label = classify_device_priority(name)
                results.append(
                    {
                        "index": idx,
                        "name": name,
                        "max_input_channels": int(dev.get("max_input_channels", 0)),
                        "max_output_channels": int(dev.get("max_output_channels", 0)),
                        "default_samplerate": int(dev.get("default_samplerate", 44100)),
                        "hostapi_rank": api_rank.get(dev.get("hostapi", 0), 9),
                        "priority_rank": prio,
                        "priority_label": prio_label,
                    }
                )
            return results

    def _pick_best(self, devices: list[dict], direction: str) -> tuple[Optional[int], str, str]:
        ch_key = "max_input_channels" if direction == "input" else "max_output_channels"
        candidates = [d for d in devices if d[ch_key] > 0 and d["priority_rank"] < 99]

        # Respecter un choix manuel effectué dans les Paramètres s'il est toujours branché
        pref = self.preferred_input if direction == "input" else self.preferred_output
        if pref and pref != "auto":
            matched = [d for d in candidates if d["name"] == pref]
            if matched:
                matched.sort(key=lambda d: d["hostapi_rank"])
                best = matched[0]
                return best["index"], best["name"], f"Manuel ({best['priority_label']})"

        if not candidates:
            # Repli sur périphérique par défaut système
            try:
                default_idx = sd.default.device[0 if direction == "input" else 1]
                if default_idx is not None and default_idx >= 0:
                    d = sd.query_devices(default_idx)
                    return int(default_idx), str(d["name"]), "Défaut Windows"
            except Exception:
                pass
            return None, "Aucun périphérique détecté", "Indisponible"

        # Tri strict : priorité (1: filaire, 2: Bluetooth, 3: PC) puis meilleure API Windows (WASAPI/MME)
        candidates.sort(key=lambda d: (d["priority_rank"], d["hostapi_rank"]))
        best = candidates[0]
        return best["index"], best["name"], best["priority_label"]

    def refresh_devices(self, reinit: bool = False) -> AudioRoute:
        with self._lock:
            if reinit:
                self._reinit_portaudio()
            devices = self.list_physical_devices()
            in_idx, in_name, in_prio = self._pick_best(devices, "input")
            out_idx, out_name, out_prio = self._pick_best(devices, "output")
            route = AudioRoute(
                input_index=in_idx,
                input_name=in_name,
                input_priority=in_prio,
                output_index=out_idx,
                output_name=out_name,
                output_priority=out_prio,
            )
            self.current_route = route
            log.info(
                "Routage audio : Entrée=[%s] %s | Sortie=[%s] %s",
                route.input_priority, route.input_name,
                route.output_priority, route.output_name,
            )
            return route

    def stop_playback(self) -> None:
        self._stop_event.set()
        try:
            sd.stop()
        except Exception:
            pass

    def play_pcm(self, samples: np.ndarray, sample_rate: int, interruptible: bool = True) -> bool:
        """Joue un tableau numpy float32/int16 sur la sortie prioritaire avec rééchantillonnage natif WASAPI."""
        if samples is None or len(samples) == 0:
            return False
        self._stop_event.clear()

        if samples.dtype != np.float32:
            if np.issubdtype(samples.dtype, np.integer):
                samples = samples.astype(np.float32) / float(np.iinfo(samples.dtype).max)
            else:
                samples = samples.astype(np.float32)

        for attempt in range(2):
            with self._lock:
                out_idx = self.current_route.output_index
            try:
                play_sr = int(sample_rate)
                play_samples = samples
                if out_idx is not None:
                    dev_info = sd.query_devices(out_idx)
                    native_sr = int(round(float(dev_info.get("default_samplerate", play_sr))))
                    if native_sr > 0 and native_sr != play_sr:
                        # Rééchantillonnage linéaire rapide pour compatibilité WASAPI (48000/44100 Hz)
                        new_len = max(1, int(round(len(samples) * native_sr / float(play_sr))))
                        x_old = np.linspace(0.0, 1.0, len(samples), endpoint=False, dtype=np.float64)
                        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False, dtype=np.float64)
                        play_samples = np.interp(x_new, x_old, samples).astype(np.float32)
                        play_sr = native_sr

                sd.play(play_samples, samplerate=play_sr, device=out_idx, blocking=False)
                duration = len(play_samples) / float(play_sr)
                end_t = time.monotonic() + duration + 0.05
                while time.monotonic() < end_t:
                    if interruptible and self._stop_event.is_set():
                        sd.stop()
                        return False
                    time.sleep(0.03)
                sd.wait()
                return True
            except Exception as exc:
                log.warning("Erreur lecture audio (tentative %d) : %s — réinitialisation...", attempt + 1, exc)
                self.refresh_devices(reinit=True)
                if attempt == 0:
                    try:
                        sd.play(samples, samplerate=sample_rate, blocking=True)
                        return True
                    except Exception:
                        continue
        return False

    def _synth_tones(self, freqs: list[float], duration: float = 0.11, volume: float = 0.22, sr: int = 24000) -> np.ndarray:
        chunks = []
        gap = np.zeros(int(sr * 0.035), dtype=np.float32)
        for f in freqs:
            t = np.linspace(0.0, duration, int(sr * duration), endpoint=False, dtype=np.float32)
            wave = np.sin(2.0 * np.pi * f * t) * volume
            # Enveloppe douce anti-clic
            fade = max(1, int(sr * 0.015))
            wave[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
            wave[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
            chunks.append(wave)
            chunks.append(gap)
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)

    def play_wake_beep(self) -> None:
        self.play_pcm(self._synth_tones([660.0, 880.0], duration=0.10, volume=0.25), 24000, interruptible=False)

    def play_sleep_beep(self) -> None:
        self.play_pcm(self._synth_tones([660.0, 440.0], duration=0.13, volume=0.22), 24000, interruptible=False)

    def play_echo_tick(self) -> None:
        self.play_pcm(self._synth_tones([520.0], duration=0.045, volume=0.09), 24000, interruptible=True)

    def play_confirm_chime(self) -> None:
        self.play_pcm(self._synth_tones([587.3, 739.9, 880.0], duration=0.085, volume=0.20), 24000, interruptible=False)
