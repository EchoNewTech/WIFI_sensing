"""Trening modelu baseline na nagraniu pustego pomieszczenia."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from acquisition.serial_reader import CSVReader
from models.baseline import BaselineClassifier


def train_from_empty(empty_path: str | Path) -> dict:
    """Uczy baseline z jednego pliku empty – odchyły = ruch."""
    amplitudes, rssi = CSVReader.load(Path(empty_path))

    clf = BaselineClassifier(percentile=config.BASELINE_PERCENTILE)
    metrics = clf.train(amplitudes, rssi)

    model_path = config.MODELS_DIR / config.BASELINE_MODEL_NAME
    clf.save(model_path)

    summary = {
        "source": str(Path(empty_path).resolve()),
        "frames": metrics["frames"],
        "threshold": metrics["threshold"],
        "mean_distance": metrics["mean_distance"],
        "max_distance": metrics["max_distance"],
        "percentile": config.BASELINE_PERCENTILE,
        "model": str(model_path),
    }

    summary_path = config.MODELS_DIR / "training_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return summary
