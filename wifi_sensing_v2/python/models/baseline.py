"""Klasyfikator uczony wyłącznie z pustego pomieszczenia – odchył od bazy = ruch."""

import pickle
from pathlib import Path
from typing import Optional

import numpy as np

import config
from features.extractor import build_feature_matrix, extract_frame_features
from acquisition.serial_reader import CSIFrame


class BaselineClassifier:
    """
    Uczy się profilu pustego pokoju (etykieta 0).
    Każda ramka, której cechy odbiegają od nauki, jest traktowana jako ruch (1).
    Bez filtracji – surowe cechy CSI.
    """

    def __init__(self, percentile: float = config.BASELINE_PERCENTILE):
        self.percentile = percentile
        self.mean: Optional[np.ndarray] = None
        self.std: Optional[np.ndarray] = None
        self.threshold: float = 0.0
        self._previous_amps: Optional[np.ndarray] = None
        self._is_fitted = False

    def _distances(self, features: np.ndarray) -> np.ndarray:
        z = (features - self.mean) / self.std
        return np.linalg.norm(z, axis=1)

    def train(self, amplitudes: np.ndarray, rssi: np.ndarray) -> dict:
        features = build_feature_matrix(amplitudes, rssi)
        self.mean = features.mean(axis=0)
        self.std = features.std(axis=0)
        self.std[self.std < 1e-6] = 1e-6

        distances = self._distances(features)
        self.threshold = float(np.percentile(distances, self.percentile))
        self._is_fitted = True

        return {
            "frames": len(amplitudes),
            "threshold": self.threshold,
            "mean_distance": float(distances.mean()),
            "max_distance": float(distances.max()),
        }

    def _raw_prediction(self, features: np.ndarray) -> int:
        dist = float(np.linalg.norm((features - self.mean) / self.std))
        return 1 if dist > self.threshold else 0

    def predict_frame(self, frame: CSIFrame) -> int:
        if not self._is_fitted:
            raise RuntimeError("Model nie jest wytrenowany. Wywołaj train() lub load().")

        feat = extract_frame_features(frame, self._previous_amps)
        self._previous_amps = frame.amplitudes.copy()
        return self._raw_prediction(feat)

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump(
                {
                    "mean": self.mean,
                    "std": self.std,
                    "threshold": self.threshold,
                    "percentile": self.percentile,
                },
                f,
            )

    def load(self, path: Path) -> None:
        with open(path, "rb") as f:
            data = pickle.load(f)
        self.mean = data["mean"]
        self.std = data["std"]
        self.threshold = data["threshold"]
        self.percentile = data.get("percentile", config.BASELINE_PERCENTILE)
        self._is_fitted = True

    def reset_state(self) -> None:
        self._previous_amps = None
