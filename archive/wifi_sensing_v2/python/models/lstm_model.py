"""Klasyfikator LSTM na sekwencjach surowych amplitud CSI."""

from collections import deque
from pathlib import Path
from typing import Deque, Optional

import numpy as np

try:
    import torch
    import torch.nn as nn
    from torch.utils.data import DataLoader, TensorDataset
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False

from features.extractor import build_lstm_sequences
from acquisition.serial_reader import CSIFrame


class CSILSTM(nn.Module):
    """LSTM przyjmujący sekwencje surowych amplitud (bez preprocessingu)."""

    def __init__(
        self,
        input_size: int,
        hidden_size: int = 64,
        num_layers: int = 2,
        num_classes: int = 2,
    ):
        super().__init__()
        self.lstm = nn.LSTM(
            input_size=input_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=0.2 if num_layers > 1 else 0.0,
        )
        self.fc = nn.Linear(hidden_size, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (batch, seq_len, input_size)
        lstm_out, (h_n, _) = self.lstm(x)
        last_hidden = h_n[-1]  # (batch, hidden_size)
        return self.fc(last_hidden)


class LSTMPresenceClassifier:
    """
    LSTM klasyfikujący obecność na podstawie sekwencji
    kolejnych ramek surowych amplitud CSI.
    """

    def __init__(
        self,
        num_subcarriers: int = 64,
        seq_len: int = 50,
        hidden_size: int = 64,
        num_layers: int = 2,
        learning_rate: float = 1e-3,
        device: Optional[str] = None,
    ):
        if not TORCH_AVAILABLE:
            raise ImportError("Zainstaluj PyTorch: pip install torch")

        self.num_subcarriers = num_subcarriers
        self.seq_len = seq_len
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")

        self.model = CSILSTM(
            input_size=num_subcarriers,
            hidden_size=hidden_size,
            num_layers=num_layers,
        ).to(self.device)

        self.optimizer = torch.optim.Adam(self.model.parameters(), lr=learning_rate)
        self.criterion = nn.CrossEntropyLoss()
        self._is_fitted = False

        # Bufor do inferencji online
        self._buffer: Deque[np.ndarray] = deque(maxlen=seq_len)

    def train(
        self,
        amplitudes: np.ndarray,
        labels: np.ndarray,
        epochs: int = 30,
        batch_size: int = 32,
        test_size: float = 0.2,
    ) -> dict:
        """Trenuje LSTM na surowych sekwencjach amplitud."""
        X, y = build_lstm_sequences(amplitudes, self.seq_len, labels)
        if len(X) == 0:
            raise ValueError("Za mało danych do utworzenia sekwencji LSTM.")

        # Podział train/test (bez shuffle całego zbioru – zachowujemy kolejność czasową)
        split_idx = int(len(X) * (1 - test_size))
        X_train, X_test = X[:split_idx], X[split_idx:]
        y_train, y_test = y[:split_idx], y[split_idx:]

        train_ds = TensorDataset(
            torch.tensor(X_train, dtype=torch.float32),
            torch.tensor(y_train, dtype=torch.long),
        )
        train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True)

        self.model.train()
        history = {"loss": []}

        for epoch in range(epochs):
            epoch_loss = 0.0
            for batch_x, batch_y in train_loader:
                batch_x = batch_x.to(self.device)
                batch_y = batch_y.to(self.device)

                self.optimizer.zero_grad()
                outputs = self.model(batch_x)
                loss = self.criterion(outputs, batch_y)
                loss.backward()
                self.optimizer.step()
                epoch_loss += loss.item()

            avg_loss = epoch_loss / len(train_loader)
            history["loss"].append(avg_loss)

        self.model.eval()
        self._is_fitted = True

        # Ewaluacja
        with torch.no_grad():
            X_test_t = torch.tensor(X_test, dtype=torch.float32).to(self.device)
            outputs = self.model(X_test_t)
            preds = outputs.argmax(dim=1).cpu().numpy()

        from sklearn.metrics import accuracy_score, classification_report
        metrics = {
            "accuracy": accuracy_score(y_test, preds),
            "classification_report": classification_report(y_test, preds),
            "history": history,
        }
        return metrics

    def update(self, frame: CSIFrame) -> Optional[int]:
        """
        Dodaje ramkę do bufora. Zwraca predykcję gdy bufor pełny, inaczej None.
        """
        if not self._is_fitted:
            raise RuntimeError("Model nie jest wytrenowany.")

        self._buffer.append(frame.amplitudes.copy())

        if len(self._buffer) < self.seq_len:
            return None

        seq = np.stack(list(self._buffer), axis=0)  # (seq_len, N)
        return self._predict_sequence(seq)

    def _predict_sequence(self, seq: np.ndarray) -> int:
        self.model.eval()
        with torch.no_grad():
            x = torch.tensor(seq, dtype=torch.float32).unsqueeze(0).to(self.device)
            output = self.model(x)
            return int(output.argmax(dim=1).item())

    def predict_proba_sequence(self, seq: np.ndarray) -> float:
        self.model.eval()
        with torch.no_grad():
            x = torch.tensor(seq, dtype=torch.float32).unsqueeze(0).to(self.device)
            output = self.model(x)
            proba = torch.softmax(output, dim=1)[0, 1].item()
        return proba

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        torch.save({
            "model_state": self.model.state_dict(),
            "num_subcarriers": self.num_subcarriers,
            "seq_len": self.seq_len,
        }, path)

    def load(self, path: Path) -> None:
        checkpoint = torch.load(path, map_location=self.device, weights_only=False)
        self.model.load_state_dict(checkpoint["model_state"])
        self.num_subcarriers = checkpoint["num_subcarriers"]
        self.seq_len = checkpoint["seq_len"]
        self._buffer = deque(maxlen=self.seq_len)
        self._is_fitted = True

    def reset_state(self) -> None:
        self._buffer.clear()
