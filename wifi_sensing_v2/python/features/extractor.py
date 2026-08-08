"""
Ekstrakcja cech z surowych amplitud CSI.

BEZ filtracji, wygładzania, korekcji fazy ani redukcji wymiarowości.
"""

import numpy as np
from typing import Optional

from acquisition.serial_reader import CSIFrame


def amplitude_diff(current: np.ndarray, previous: Optional[np.ndarray]) -> np.ndarray:
    if previous is None:
        return np.zeros_like(current)
    return current - previous


def signal_energy(amplitudes: np.ndarray) -> float:
    return float(np.sum(amplitudes ** 2))


def extract_frame_features(
    frame: CSIFrame,
    previous_amplitudes: Optional[np.ndarray] = None,
) -> np.ndarray:
    amps = frame.amplitudes
    diffs = amplitude_diff(amps, previous_amplitudes)
    energy = signal_energy(amps)
    std = float(np.std(amps))
    var = float(np.var(amps))

    return np.concatenate([
        amps,
        diffs,
        np.array([energy, std, var, float(frame.rssi)], dtype=np.float32),
    ]).astype(np.float32)


def build_feature_matrix(amplitudes: np.ndarray, rssi: np.ndarray) -> np.ndarray:
    feature_list = []
    for i in range(len(amplitudes)):
        amps = amplitudes[i]
        prev = amplitudes[i - 1] if i > 0 else None
        diffs = amplitude_diff(amps, prev)
        feat = np.concatenate([
            amps,
            diffs,
            np.array([
                signal_energy(amps),
                float(np.std(amps)),
                float(np.var(amps)),
                float(rssi[i]),
            ], dtype=np.float32),
        ])
        feature_list.append(feat)
    return np.stack(feature_list, axis=0).astype(np.float32)
