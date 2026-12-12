"""Moduł akwizycji danych CSI z ESP32 przez port szeregowy."""

import csv
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Deque, List, Optional

import numpy as np

import config

try:
    import serial
except ImportError:
    serial = None  # type: ignore


@dataclass
class CSIFrame:
    """Pojedyncza ramka CSI – surowe dane bez preprocessingu."""

    timestamp_us: int
    rssi: int
    amplitudes: np.ndarray  # shape: (num_subcarriers,)


class SerialCSIReader:
    """Odczytuje ramki CSI z portu szeregowego ESP32-RX."""

    def __init__(
        self,
        port: str,
        baud: int = config.SERIAL_BAUD,
        buffer_size: int = config.SERIAL_BUFFER_SIZE,
        on_frame: Optional[Callable[[CSIFrame], None]] = None,
    ):
        if serial is None:
            raise ImportError("Zainstaluj pyserial: pip install pyserial")

        self.port = port
        self.baud = baud
        self.on_frame = on_frame
        self._buffer: Deque[CSIFrame] = deque(maxlen=buffer_size)
        self._ser: Optional[serial.Serial] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()

    def start(self) -> None:
        self._ser = serial.Serial(self.port, self.baud, timeout=1)
        self._running = True
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
        if self._ser and self._ser.is_open:
            self._ser.close()

    def _parse_line(self, line: str) -> Optional[CSIFrame]:
        line = line.strip()
        if not line or not line.startswith("CSI,"):
            return None

        parts = line.split(",")
        if len(parts) < 5:
            return None

        try:
            timestamp_us = int(parts[1])
            rssi = int(parts[2])
            csi_len = int(parts[4])

            if len(parts) < 5 + csi_len:
                return None

            raw_values = np.array(parts[5 : 5 + csi_len], dtype=int)
            if np.any(raw_values > 127) or np.any(raw_values < -128):
                return None

            imaginary = raw_values[0::2]
            real = raw_values[1::2]
            amplitudes = np.round(np.hypot(real, imaginary), 2).astype(np.float32)

        except (ValueError, IndexError):
            return None

        return CSIFrame(timestamp_us=timestamp_us, rssi=rssi, amplitudes=amplitudes)

    def _read_loop(self) -> None:
        while self._running and self._ser:
            try:
                raw = self._ser.readline()
                if not raw:
                    continue
                frame = self._parse_line(raw.decode("utf-8", errors="ignore"))
                if frame is None:
                    continue

                with self._lock:
                    self._buffer.append(frame)

                if self.on_frame:
                    self.on_frame(frame)
            except Exception:
                if self._running:
                    time.sleep(0.01)

    def get_recent(self, n: int) -> List[CSIFrame]:
        with self._lock:
            items = list(self._buffer)
        return items[-n:] if len(items) >= n else items


class CSVWriter:
    """Zapisuje ramki CSI do pliku CSV (format z config.csv_header)."""

    def __init__(self, filepath: Path, num_subcarriers: Optional[int] = None):
        self.filepath = Path(filepath)
        self.filepath.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.filepath, "w", newline="", encoding="utf-8")
        self._writer: Optional[csv.writer] = None
        self._num_subcarriers = num_subcarriers

    def write_frame(self, frame: CSIFrame) -> None:
        if self._writer is None:
            n = self._num_subcarriers or len(frame.amplitudes)
            self._num_subcarriers = n
            self._writer = csv.writer(self._file)
            self._writer.writerow(config.csv_header(n))

        row = [frame.timestamp_us, frame.rssi] + frame.amplitudes.tolist()
        self._writer.writerow(row)
        self._file.flush()

    def close(self) -> None:
        self._file.close()


class CSVReader:
    """Wczytuje nagrania CSI w ustandaryzowanym formacie CSV."""

    @staticmethod
    def load(filepath: Path) -> tuple[np.ndarray, np.ndarray]:
        """Zwraca amplitudes (N, num_subcarriers) i rssi (N,)."""
        with open(filepath, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader)
            expected = config.csv_header()
            if header != expected:
                raise ValueError(
                    f"Nieprawidłowy nagłówek CSV.\n"
                    f"Oczekiwano: {expected[:3]}...{expected[-1]}\n"
                    f"Otrzymano:   {header[:3]}...{header[-1] if header else '?'}"
                )

            amp_cols = [i for i, h in enumerate(header) if h.startswith("amp_")]
            amplitudes_list = []
            rssi_list = []

            for row in reader:
                if len(row) < len(header) or not row[1].strip():
                    continue
                try:
                    rssi_list.append(int(row[1]))
                    amplitudes_list.append([float(row[i]) for i in amp_cols])
                except (ValueError, IndexError):
                    continue

        amplitudes = np.array(amplitudes_list, dtype=np.float32)
        rssi = np.array(rssi_list, dtype=np.int32)
        return amplitudes, rssi
