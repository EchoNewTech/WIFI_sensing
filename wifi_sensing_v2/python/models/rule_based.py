"""Klasyfikator rule-based: wariancja w oknie 3 s vs próg."""

import time
from collections import deque
from typing import Deque, List, Optional

import numpy as np

from acquisition.serial_reader import CSIFrame


class RuleBasedClassifier:
    """
    Prosty detektor obecności oparty na wariancji amplitud CSI.

    Algorytm:
      1. Zbieraj amplitudy w oknie czasowym (domyślnie 3 s)
      2. Oblicz wariancję globalną amplitud w oknie
      3. Jeśli wariancja > próg -> obecność człowieka (1), inaczej (0)
    """

    def __init__(
        self,
        window_sec: float = 3.0,
        variance_threshold: float = 0.5,
        sample_rate_hz: float = 20.0,
    ):
        self.window_sec = window_sec
        self.variance_threshold = variance_threshold
        self.max_frames = int(window_sec * sample_rate_hz) + 10
        self._frames: Deque[CSIFrame] = deque(maxlen=self.max_frames)
        self._last_prediction: int = 0
        self._last_variance: float = 0.0

    def update(self, frame: CSIFrame) -> int:
        """Dodaj ramkę i zwróć predykcję (0 lub 1)."""
        self._frames.append(frame)

        # Usuń ramki starsze niż window_sec
        now = frame.host_timestamp
        while self._frames and (now - self._frames[0].host_timestamp) > self.window_sec:
            self._frames.popleft()

        if len(self._frames) < 2:
            return 0

        amp_matrix = np.stack([f.amplitudes for f in self._frames], axis=0)
        self._last_variance = float(np.var(amp_matrix))
        self._last_prediction = int(self._last_variance > self.variance_threshold)
        return self._last_prediction

    def predict_from_amplitudes(self, amplitudes_window: np.ndarray) -> int:
        """
        Predykcja z gotowej macierzy amplitud (T, N) – do ewaluacji offline.
        """
        if amplitudes_window.shape[0] < 2:
            return 0
        variance = float(np.var(amplitudes_window))
        return int(variance > self.variance_threshold)

    @property
    def last_variance(self) -> float:
        return self._last_variance

    @property
    def last_prediction(self) -> int:
        return self._last_prediction

    def calibrate_threshold(
        self,
        empty_windows: List[np.ndarray],
        presence_windows: List[np.ndarray],
    ) -> float:
        """
        Kalibruje próg na podstawie okien z pustego pomieszczenia i z obecnością.
        Używa punktu środkowego między średnimi wariancjami.
        """
        empty_vars = [float(np.var(w)) for w in empty_windows if w.shape[0] >= 2]
        presence_vars = [float(np.var(w)) for w in presence_windows if w.shape[0] >= 2]

        if not empty_vars or not presence_vars:
            return self.variance_threshold

        mean_empty = np.mean(empty_vars)
        mean_presence = np.mean(presence_vars)
        self.variance_threshold = (mean_empty + mean_presence) / 2.0
        return self.variance_threshold
