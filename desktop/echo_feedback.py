"""Mode écho : retour sonore permanent pour éviter tout silence radio lors d'une action longue."""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from desktop.audio_manager import AudioManager


class EchoFeedback:
    """Émet des repères sonores discrets périodiques tant qu'une opération longue est en cours."""

    def __init__(self, audio: AudioManager, interval_sec: float = 2.4) -> None:
        self.audio = audio
        self.interval_sec = interval_sec
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self, status_callback: Optional[Callable[[str], None]] = None, label: str = "En cours...") -> None:
        self.stop()
        if status_callback:
            status_callback(label)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        # Attendre un petit délai avant le premier tic pour ne pas polluer les actions très rapides
        if self._stop.wait(1.3):
            return
        while not self._stop.is_set():
            try:
                self.audio.play_echo_tick()
            except Exception:
                pass
            if self._stop.wait(self.interval_sec):
                break

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.3)
        self._thread = None
