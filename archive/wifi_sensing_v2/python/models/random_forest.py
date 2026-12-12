"""Klasyfikator Random Forest na surowych cechach CSI."""

import pickle
from pathlib import Path
from typing import Optional

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import train_test_split

from features.extractor import build_feature_matrix, extract_frame_features
from acquisition.serial_reader import CSIFrame


class RandomForestPresenceClassifier:
    """
    Random Forest klasyfikujący obecność człowieka na podstawie
    surowych cech CSI (amplitudy, różnice, energia, std, wariancja, RSSI).
    """

    def __init__(
        self,
        n_estimators: int = 100,
        max_depth: int = 15,
        random_state: int = 42,
    ):
        self.model = RandomForestClassifier(
            n_estimators=n_estimators,
            max_depth=max_depth,
            random_state=random_state,
            n_jobs=-1,
        )
        self._previous_amps: Optional[np.ndarray] = None
        self._is_fitted = False

    def train(
        self,
        amplitudes: np.ndarray,
        rssi: np.ndarray,
        labels: np.ndarray,
        test_size: float = 0.2,
    ) -> dict:
        """
        Trenuje model na danych z CSV.

        Args:
            amplitudes: (N, num_subcarriers)
            rssi: (N,)
            labels: (N,) wartości 0 lub 1
        """
        X = build_feature_matrix(amplitudes, rssi)
        y = labels

        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=test_size, random_state=42, stratify=y
        )

        self.model.fit(X_train, y_train)
        self._is_fitted = True

        y_pred = self.model.predict(X_test)
        metrics = {
            "accuracy": accuracy_score(y_test, y_pred),
            "confusion_matrix": confusion_matrix(y_test, y_pred).tolist(),
            "classification_report": classification_report(y_test, y_pred),
            "feature_importances": self.model.feature_importances_.tolist(),
        }
        return metrics

    def predict_frame(self, frame: CSIFrame) -> int:
        """Predykcja dla pojedynczej ramki (online)."""
        if not self._is_fitted:
            raise RuntimeError("Model nie jest wytrenowany. Wywołaj train() lub load().")

        feat = extract_frame_features(frame, self._previous_amps)
        self._previous_amps = frame.amplitudes.copy()
        return int(self.model.predict(feat.reshape(1, -1))[0])

    def predict_proba_frame(self, frame: CSIFrame) -> float:
        """Prawdopodobieństwo obecności człowieka."""
        if not self._is_fitted:
            raise RuntimeError("Model nie jest wytrenowany.")

        feat = extract_frame_features(frame, self._previous_amps)
        self._previous_amps = frame.amplitudes.copy()
        proba = self.model.predict_proba(feat.reshape(1, -1))[0]
        return float(proba[1]) if len(proba) > 1 else float(proba[0])

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump(self.model, f)

    def load(self, path: Path) -> None:
        with open(path, "rb") as f:
            self.model = pickle.load(f)
        self._is_fitted = True

    def reset_state(self) -> None:
        """Resetuje stan poprzedniej ramki (np. przy nowej sesji)."""
        self._previous_amps = None
