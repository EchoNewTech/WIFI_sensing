#!/usr/bin/env python3
"""
CSI Studio – jedna aplikacja:
  - odczyt na żywo z portu COM
  - odtwarzanie CSV
  - analiza offline (pełny spektrogram)
"""

from __future__ import annotations

import csv
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import serial
import serial.tools.list_ports
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets

# ---------------------------------------------------------------------------
# Konfiguracja
# ---------------------------------------------------------------------------
BAUD_RATE = 921600
NUM_SUBCARRIERS = 64
HISTORY_LEN = 100
PACKET_INTERVAL_S = 0.05  # jak w tx.cpp / odtwarzaczu CSV


# ---------------------------------------------------------------------------
# Źródła danych
# ---------------------------------------------------------------------------
class CSISource(threading.Thread):
    """Wspólna baza dla źródła pakietów CSI."""

    def __init__(self, data_queue: queue.Queue):
        super().__init__(daemon=True)
        self.data_queue = data_queue
        self.running = True

    def stop(self) -> None:
        self.running = False


class CSIDataReader(CSISource):
    """Odczyt z portu szeregowego + zapis do CSV."""

    def __init__(self, port: str, baud_rate: int, data_queue: queue.Queue):
        super().__init__(data_queue)
        self.port = port
        self.baud_rate = baud_rate

    def run(self) -> None:
        base_dir = Path(__file__).resolve().parent
        output_dir = base_dir / "data"
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = output_dir / f"csi_{stamp}.csv"

        with open(filepath, mode="w", newline="", encoding="utf-8") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(
                ["Timestamp_us", "RSSI", "MAC"]
                + [f"Subcarrier_{i}" for i in range(NUM_SUBCARRIERS)]
            )

            try:
                with serial.Serial(self.port, self.baud_rate, timeout=0.1) as ser:
                    while self.running:
                        line = ser.readline()
                        if not line:
                            continue

                        raw = line.decode("utf-8", errors="ignore").strip()
                        if not raw.startswith("CSI,"):
                            continue

                        parts = raw.split(",")
                        if len(parts) < 5:
                            continue

                        try:
                            timestamp_val, rssi, mac, csi_len_s = parts[1:5]
                            csi_len = int(csi_len_s)
                            if len(parts) < 5 + csi_len:
                                continue

                            raw_values = np.array(parts[5 : 5 + csi_len], dtype=int)
                            if np.any(raw_values > 127) or np.any(raw_values < -128):
                                continue

                            imaginary = raw_values[0::2]
                            real = raw_values[1::2]
                            amplitude = np.round(np.hypot(real, imaginary), 2)

                            amp_list = amplitude[:NUM_SUBCARRIERS].tolist()
                            if len(amp_list) < NUM_SUBCARRIERS:
                                amp_list.extend(
                                    [0.0] * (NUM_SUBCARRIERS - len(amp_list))
                                )

                            writer.writerow([timestamp_val, rssi, mac] + amp_list)
                            self.data_queue.put(np.array(amp_list, dtype=float))
                        except ValueError:
                            continue
            except serial.SerialException as e:
                print(f"Błąd portu szeregowego: {e}")

        print(f"Zapis sesji: {filepath}")


class CSICSVPlayer(CSISource):
    """Odtwarzanie wcześniej zapisanego pliku CSV."""

    def __init__(self, filepath: str, data_queue: queue.Queue):
        super().__init__(data_queue)
        self.filepath = filepath

    def run(self) -> None:
        try:
            with open(self.filepath, mode="r", encoding="utf-8") as csv_file:
                reader = csv.reader(csv_file)
                next(reader, None)  # nagłówek

                for row in reader:
                    if not self.running:
                        break
                    try:
                        amp_list = [
                            float(v) for v in row[3 : 3 + NUM_SUBCARRIERS]
                        ]
                        self.data_queue.put(np.array(amp_list, dtype=float))
                        time.sleep(PACKET_INTERVAL_S)
                    except (ValueError, IndexError):
                        continue

            print("Odtwarzanie zakończone.")
        except FileNotFoundError:
            print(f"Błąd: nie znaleziono pliku {self.filepath}")


# ---------------------------------------------------------------------------
# Dashboard na żywo (PyQtGraph)
# ---------------------------------------------------------------------------
class CSIDashboard(QtWidgets.QMainWindow):
    def __init__(self, data_queue: queue.Queue, window_title: str = "Dashboard CSI"):
        super().__init__()
        self.data_queue = data_queue

        self.setWindowTitle(window_title)
        self.resize(1000, 850)
        self.setStyleSheet("background-color: white; color: black;")

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        layout = QtWidgets.QVBoxLayout(central)

        pg.setConfigOption("background", "w")
        pg.setConfigOption("foreground", "k")
        self.setup_plots(layout)

        self.history = np.zeros((HISTORY_LEN, NUM_SUBCARRIERS))
        self.var_history = np.zeros(HISTORY_LEN)

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_plots)
        self.timer.start(30)

    def setup_plots(self, layout: QtWidgets.QVBoxLayout) -> None:
        # Amplituda
        self.plot_amp = pg.PlotWidget(title="Amplituda sygnału (aktualny pakiet)")
        self.plot_amp.setYRange(0, 45, padding=0)
        self.plot_amp.setXRange(0, NUM_SUBCARRIERS, padding=0)
        self.plot_amp.setMouseEnabled(x=False, y=False)
        self.plot_amp.hideButtons()
        self.plot_amp.setLabel("left", "Amplituda")
        self.plot_amp.setLabel("bottom", "Numer podnośnej")
        self.plot_amp.showGrid(x=True, y=True, alpha=0.3)
        self.curve_amp = self.plot_amp.plot(pen=pg.mkPen("b", width=2))
        layout.addWidget(self.plot_amp)

        # Spektrogram
        self.plot_waterfall = pg.PlotWidget(title="Spektrogram (historia kanału)")
        self.image_item = pg.ImageItem()
        self.plot_waterfall.addItem(self.image_item)

        pos = np.array([0.0, 0.15, 0.3, 0.5, 0.7, 0.85, 1.0])
        colors = np.array(
            [
                [60, 60, 60, 255],
                [138, 43, 226, 255],
                [0, 150, 255, 255],
                [0, 255, 255, 255],
                [0, 255, 0, 255],
                [255, 255, 0, 255],
                [255, 0, 0, 255],
            ],
            dtype=np.ubyte,
        )
        cmap = pg.ColorMap(pos, colors)
        self.image_item.setLookupTable(cmap.getLookupTable())
        self.image_item.setLevels([0, 45])

        self.plot_waterfall.setYRange(0, NUM_SUBCARRIERS, padding=0)
        self.plot_waterfall.setXRange(0, HISTORY_LEN, padding=0)
        self.plot_waterfall.setMouseEnabled(x=False, y=False)
        self.plot_waterfall.hideButtons()
        self.plot_waterfall.setLabel("left", "Numer podnośnej")
        self.plot_waterfall.setLabel("bottom", "Czas (pakiety)")
        layout.addWidget(self.plot_waterfall)

        # Wariancja
        self.plot_var = pg.PlotWidget(title="Wariancja amplitudy (detektor ruchu)")
        self.plot_var.setYRange(0, 5.0, padding=0)
        self.plot_var.setXRange(0, HISTORY_LEN, padding=0)
        self.plot_var.setMouseEnabled(x=False, y=False)
        self.plot_var.hideButtons()
        self.plot_var.setLabel("left", "Wariancja")
        self.plot_var.setLabel("bottom", "Czas (pakiety)")
        self.plot_var.showGrid(x=True, y=True, alpha=0.3)
        self.curve_var = self.plot_var.plot(pen=pg.mkPen("r", width=2))
        layout.addWidget(self.plot_var)

    def update_plots(self) -> None:
        new_data = False
        latest_amp = None

        while not self.data_queue.empty():
            try:
                latest_amp = self.data_queue.get_nowait()
                self.history = np.roll(self.history, -1, axis=0)
                self.history[-1] = latest_amp

                current_var = float(np.mean(np.var(self.history[-10:, :], axis=0)))
                self.var_history = np.roll(self.var_history, -1)
                self.var_history[-1] = current_var
                new_data = True
            except queue.Empty:
                break

        if new_data and latest_amp is not None:
            self.curve_amp.setData(latest_amp)
            self.image_item.setImage(self.history, autoLevels=False)
            self.curve_var.setData(self.var_history)
            y_max = max(5.0, float(np.max(self.var_history)) * 1.15)
            self.plot_var.setYRange(0, y_max, padding=0)

    def closeEvent(self, event) -> None:
        print("Zamykanie aplikacji...")
        self.timer.stop()
        event.accept()


# ---------------------------------------------------------------------------
# Analiza offline (matplotlib w oknie Qt)
# ---------------------------------------------------------------------------
class OfflineSpectrogramWindow(QtWidgets.QMainWindow):
    def __init__(self, file_path: str):
        super().__init__()
        self.setWindowTitle(f"Analiza offline – {Path(file_path).name}")
        self.resize(1100, 600)

        try:
            df = pd.read_csv(file_path)
        except Exception as e:
            QtWidgets.QMessageBox.critical(
                self, "Błąd", f"Nie można wczytać pliku:\n{e}"
            )
            raise

        if df.shape[1] < 3 + NUM_SUBCARRIERS:
            QtWidgets.QMessageBox.critical(
                self, "Błąd", "Plik CSV ma za mało kolumn (oczekiwano 64 podnośnych)."
            )
            raise ValueError("Nieprawidłowy format CSV")

        csi_data = df.iloc[:, 3 : 3 + NUM_SUBCARRIERS].values.astype(float)

        if "Timestamp_us" in df.columns:
            t0 = df["Timestamp_us"].iloc[0]
            time_s = (df["Timestamp_us"] - t0) / 1_000_000.0
        else:
            time_s = np.arange(len(df)) * PACKET_INTERVAL_S

        fig = Figure(figsize=(12, 5), tight_layout=True)
        ax = fig.add_subplot(111)
        im = ax.imshow(
            csi_data.T,
            aspect="auto",
            cmap="turbo",
            origin="lower",
            extent=[float(time_s.iloc[0]), float(time_s.iloc[-1]), 0, NUM_SUBCARRIERS],
            vmin=0,
            vmax=45,
        )
        fig.colorbar(im, ax=ax, label="Amplituda")
        ax.set_title("Pełny spektrogram CSI (analiza offline)")
        ax.set_xlabel("Czas pomiaru (s)")
        ax.set_ylabel("Numer podnośnej (0–63)")

        canvas = FigureCanvas(fig)
        self.setCentralWidget(canvas)


# ---------------------------------------------------------------------------
# Dialogi startowe
# ---------------------------------------------------------------------------
class PortSelectionDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Wybór portu COM")
        self.resize(360, 180)
        self.selected_port = None

        layout = QtWidgets.QVBoxLayout(self)

        layout.addWidget(QtWidgets.QLabel("Wybierz port szeregowy odbiornika:"))

        self.combo = QtWidgets.QComboBox()
        self.populate_ports()
        layout.addWidget(self.combo)

        btn_refresh = QtWidgets.QPushButton("Odśwież listę")
        btn_refresh.clicked.connect(self.populate_ports)
        layout.addWidget(btn_refresh)

        btn_connect = QtWidgets.QPushButton("Połącz")
        btn_connect.clicked.connect(self.on_connect)
        layout.addWidget(btn_connect)

    def populate_ports(self) -> None:
        self.combo.clear()
        for port in serial.tools.list_ports.comports():
            self.combo.addItem(f"{port.device} – {port.description}", port.device)

    def on_connect(self) -> None:
        if self.combo.count() > 0:
            self.selected_port = self.combo.currentData()
            self.accept()
        else:
            QtWidgets.QMessageBox.warning(
                self, "Błąd", "Nie znaleziono żadnych portów COM!"
            )


class ModeDialog(QtWidgets.QDialog):
    """Wybór trybu: COM / CSV / offline."""

    MODE_LIVE = "live"
    MODE_CSV = "csv"
    MODE_OFFLINE = "offline"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("CSI Studio – wybór trybu")
        self.resize(420, 260)
        self.mode = None
        self.path = None

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(
            QtWidgets.QLabel(
                "<b>CSI Studio</b><br/>Wybierz źródło danych lub analizę offline:"
            )
        )

        btn_live = QtWidgets.QPushButton("1. Port COM (na żywo + zapis CSV)")
        btn_live.setMinimumHeight(40)
        btn_live.clicked.connect(self.choose_live)
        layout.addWidget(btn_live)

        btn_csv = QtWidgets.QPushButton("2. Odtwarzanie pliku CSV")
        btn_csv.setMinimumHeight(40)
        btn_csv.clicked.connect(self.choose_csv)
        layout.addWidget(btn_csv)

        btn_off = QtWidgets.QPushButton("3. Analiza offline (pełny spektrogram)")
        btn_off.setMinimumHeight(40)
        btn_off.clicked.connect(self.choose_offline)
        layout.addWidget(btn_off)

        btn_quit = QtWidgets.QPushButton("Anuluj")
        btn_quit.clicked.connect(self.reject)
        layout.addWidget(btn_quit)

    def choose_live(self) -> None:
        dlg = PortSelectionDialog(self)
        if dlg.exec_() == QtWidgets.QDialog.Accepted and dlg.selected_port:
            self.mode = self.MODE_LIVE
            self.path = dlg.selected_port
            self.accept()

    def choose_csv(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Wybierz plik CSI CSV",
            str(Path(__file__).resolve().parent / "data"),
            "CSV (*.csv);;Wszystkie (*.*)",
        )
        if path:
            self.mode = self.MODE_CSV
            self.path = path
            self.accept()

    def choose_offline(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Wybierz plik CSI CSV do analizy",
            str(Path(__file__).resolve().parent / "data"),
            "CSV (*.csv);;Wszystkie (*.*)",
        )
        if path:
            self.mode = self.MODE_OFFLINE
            self.path = path
            self.accept()


# ---------------------------------------------------------------------------
# Start
# ---------------------------------------------------------------------------
def main() -> int:
    app = QtWidgets.QApplication(sys.argv)

    mode_dlg = ModeDialog()
    if mode_dlg.exec_() != QtWidgets.QDialog.Accepted:
        return 0

    mode = mode_dlg.mode
    path = mode_dlg.path

    # --- Offline: osobne okno, bez wątku ---
    if mode == ModeDialog.MODE_OFFLINE:
        try:
            win = OfflineSpectrogramWindow(path)
        except Exception:
            return 1
        win.show()
        return app.exec_()

    # --- Live / CSV: dashboard + wątek źródła ---
    data_queue: queue.Queue = queue.Queue(maxsize=1000)

    if mode == ModeDialog.MODE_LIVE:
        worker: CSISource = CSIDataReader(path, BAUD_RATE, data_queue)
        title = f"CSI Dashboard – {path}"
    else:
        worker = CSICSVPlayer(path, data_queue)
        title = f"Symulator CSI – {Path(path).name}"

    worker.start()
    window = CSIDashboard(data_queue, title)
    window.show()

    exit_code = app.exec_()
    worker.stop()
    worker.join(timeout=2.0)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
