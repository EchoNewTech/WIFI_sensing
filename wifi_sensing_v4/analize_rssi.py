"""
CSI Studio – jedna aplikacja:
  - odczyt na żywo z portu COM (bez pauzy / seek)
  - odtwarzanie CSV (play, pauza, stop, ±1, suwak jak w filmie)
  - analiza offline (pełny spektrogram + wariancja)
  - powrót do menu głównego (strzałka wstecz)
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
PACKET_INTERVAL_S = 0.05
VARIANCE_WINDOW = 20



# ---------------------------------------------------------------------------
# Źródła danych
# ---------------------------------------------------------------------------
class CSISource(threading.Thread):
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
                            rssi_int = int(rssi)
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
                            self.data_queue.put(
                                (np.array(amp_list, dtype=float), rssi_int)
                            )
                        except ValueError:
                            continue
            except serial.SerialException as e:
                print(f"Błąd portu szeregowego: {e}")
        print(f"Zapis sesji: {filepath}")



class CSICSVPlayer(CSISource):
    """Odtwarzanie CSV – pauza, seek, step (jak odtwarzacz wideo)."""


    def __init__(self, filepath: str, data_queue: queue.Queue):
        super().__init__(data_queue)
        self.filepath = filepath
        self._lock = threading.Lock()
        self._paused = False
        self._seek_to: int | None = None
        self._index = 0
        self._packets: list[tuple[np.ndarray, int]] = []
        self._load_packets()


    def _load_packets(self) -> None:
        self._packets = []
        try:
            with open(self.filepath, mode="r", encoding="utf-8") as csv_file:
                reader = csv.reader(csv_file)
                next(reader, None)
                for row in reader:
                    try:
                        rssi_val = int(row[1])
                        amp = np.array(
                            [float(v) for v in row[3 : 3 + NUM_SUBCARRIERS]],
                            dtype=float,
                        )
                        if amp.size == NUM_SUBCARRIERS:
                            self._packets.append((amp, rssi_val))
                    except (ValueError, IndexError):
                        continue
        except FileNotFoundError:
            print(f"Błąd: nie znaleziono pliku {self.filepath}")


    @property
    def total(self) -> int:
        return len(self._packets)


    @property
    def index(self) -> int:
        with self._lock:
            return self._index


    def get_packet(self, index: int) -> tuple[np.ndarray, int] | None:
        if 0 <= index < len(self._packets):
            amp, rssi = self._packets[index]
            return amp.copy(), rssi
        return None


    def pause(self) -> None:
        with self._lock:
            self._paused = True


    def resume(self) -> None:
        with self._lock:
            self._paused = False


    def is_paused(self) -> bool:
        with self._lock:
            return self._paused


    def seek(self, index: int) -> None:
        with self._lock:
            idx = max(0, min(int(index), max(0, self.total - 1)))
            self._seek_to = idx
            self._index = idx


    def step(self, delta: int) -> None:
        with self._lock:
            idx = max(0, min(self._index + delta, max(0, self.total - 1)))
            self._seek_to = idx
            self._index = idx


    def restart(self) -> None:
        with self._lock:
            self._seek_to = 0
            self._index = 0
            self._paused = False


    def run(self) -> None:
        if not self._packets:
            print("Brak pakietów w CSV.")
            return


        while self.running:
            with self._lock:
                if self._seek_to is not None:
                    self._index = self._seek_to
                    self._seek_to = None
                paused = self._paused
                idx = self._index


            if idx >= self.total:
                with self._lock:
                    self._paused = True
                    self._index = max(0, self.total - 1)
                time.sleep(0.05)
                continue


            if not paused:
                if self.data_queue.qsize() < 2:
                    amp, rssi = self._packets[idx]
                    self.data_queue.put((amp.copy(), rssi))
                with self._lock:
                    if self._seek_to is None:
                        self._index = idx + 1
                time.sleep(PACKET_INTERVAL_S)
            else:
                time.sleep(0.02)


        print("Odtwarzanie zakończone.")



# ---------------------------------------------------------------------------
# Pomocnicze
# ---------------------------------------------------------------------------
def make_back_button(on_back) -> QtWidgets.QToolButton:
    btn = QtWidgets.QToolButton()
    btn.setText("←")
    btn.setToolTip("Wróć do menu głównego")
    btn.setFixedSize(36, 32)
    btn.setStyleSheet(
        """
        QToolButton {
            font-size: 18px;
            font-weight: bold;
            border: 1px solid #ccc;
            border-radius: 6px;
            background: #f5f5f5;
        }
        QToolButton:hover { background: #e8e8e8; }
        QToolButton:pressed { background: #ddd; }
        """
    )
    btn.clicked.connect(on_back)
    return btn



def drain_queue(q: queue.Queue) -> None:
    while not q.empty():
        try:
            q.get_nowait()
        except queue.Empty:
            break



def variance_of_amps(history: np.ndarray, latest: np.ndarray) -> float:
    """Wariancja po podnośnych z sygnałem (bez null/DC)."""
    usable = latest > 1.0
    if np.count_nonzero(usable) < 8:
        usable = np.ones(NUM_SUBCARRIERS, dtype=bool)
    window = history[-VARIANCE_WINDOW:, usable]
    if window.shape[0] < 2:
        return 0.0
    return float(np.mean(np.var(window, axis=0)))



# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
class CSIDashboard(QtWidgets.QMainWindow):
    back_requested = QtCore.pyqtSignal()


    def __init__(
        self,
        data_queue: queue.Queue,
        window_title: str = "Dashboard CSI",
        player: CSICSVPlayer | None = None,
    ):
        super().__init__()
        self.data_queue = data_queue
        self.player = player
        self._seeking = False
        self._base_title = window_title


        self.setWindowTitle(window_title)
        self.resize(1000, 900)
        self.setStyleSheet("background-color: white; color: black;")


        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        layout = QtWidgets.QVBoxLayout(central)


        top = QtWidgets.QHBoxLayout()
        top.addWidget(make_back_button(self._request_back))
        top.addSpacing(8)
        if self.player is not None:
            top.addLayout(self._build_controls())
        else:
            top.addStretch(1)

        self.lbl_rssi = QtWidgets.QLabel("RSSI: -- dBm")
        self.lbl_rssi.setStyleSheet(
            "font-weight: bold; font-size: 14px; padding: 4px 10px;"
        )
        top.addWidget(self.lbl_rssi)
        layout.addLayout(top)


        pg.setConfigOption("background", "w")
        pg.setConfigOption("foreground", "k")
        self.setup_plots(layout)


        self.history = np.zeros((HISTORY_LEN, NUM_SUBCARRIERS))
        self.var_history = np.zeros(HISTORY_LEN)


        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_plots)
        self.timer.start(30)


        self.ui_timer = QtCore.QTimer()
        self.ui_timer.timeout.connect(self._refresh_seek_ui)
        if self.player is not None:
            self.ui_timer.start(100)


    def _request_back(self) -> None:
        self.back_requested.emit()


    def _update_rssi_label(self, rssi: int | None) -> None:
        if rssi is None:
            self.lbl_rssi.setText("RSSI: -- dBm")
            color = "#555"
        else:
            self.lbl_rssi.setText(f"RSSI: {rssi} dBm")
            if rssi >= -60:
                color = "#2e7d32"  # zielony
            elif rssi >= -75:
                color = "#ef6c00"  # pomarańczowy
            else:
                color = "#c62828"  # czerwony
        self.lbl_rssi.setStyleSheet(
            f"font-weight: bold; font-size: 14px; padding: 4px 10px; color: {color};"
        )


    def _build_controls(self) -> QtWidgets.QHBoxLayout:
        bar = QtWidgets.QHBoxLayout()


        self.btn_play = QtWidgets.QPushButton("Odtwarzaj")
        self.btn_pause = QtWidgets.QPushButton("Pauza")
        self.btn_stop = QtWidgets.QPushButton("Stop / od początku")
        self.btn_back = QtWidgets.QPushButton("« −1")
        self.btn_fwd = QtWidgets.QPushButton("+1 »")


        self.btn_play.clicked.connect(self.on_play)
        self.btn_pause.clicked.connect(self.on_pause)
        self.btn_stop.clicked.connect(self.on_stop)
        self.btn_back.clicked.connect(lambda: self.on_step(-1))
        self.btn_fwd.clicked.connect(lambda: self.on_step(1))


        for b in (
            self.btn_play,
            self.btn_pause,
            self.btn_stop,
            self.btn_back,
            self.btn_fwd,
        ):
            bar.addWidget(b)


        self.seek = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.seek.setMinimum(0)
        self.seek.setMaximum(max(0, self.player.total - 1))
        self.seek.setPageStep(max(1, self.player.total // 20))
        self.seek.setSingleStep(1)
        self.seek.sliderPressed.connect(self._on_seek_pressed)
        self.seek.sliderMoved.connect(self._on_seek_moved)
        self.seek.sliderReleased.connect(self._on_seek_released)
        bar.addWidget(self.seek, stretch=1)


        self.lbl_pos = QtWidgets.QLabel(f"0 / {self.player.total}")
        bar.addWidget(self.lbl_pos)
        return bar


    # ---- sterowanie CSV (jak film) ----
    def on_play(self) -> None:
        if self.player:
            self.player.resume()


    def on_pause(self) -> None:
        if self.player:
            self.player.pause()


    def on_stop(self) -> None:
        if not self.player:
            return
        self.player.pause()
        self.player.restart()
        self.player.pause()
        drain_queue(self.data_queue)
        self._fill_history_around(0)
        self._update_pos_label(0)


    def on_step(self, delta: int) -> None:
        if not self.player:
            return
        self.player.pause()
        self.player.step(delta)
        drain_queue(self.data_queue)
        idx = self.player.index
        self._fill_history_around(idx)
        self._update_pos_label(idx)


    def _on_seek_pressed(self) -> None:
        self._seeking = True
        if self.player:
            self.player.pause()


    def _on_seek_moved(self, value: int) -> None:
        if not self.player:
            return
        pos = int(value)
        self.player.pause()
        self.player.seek(pos)
        drain_queue(self.data_queue)
        self._fill_history_around(pos)
        self._update_pos_label(pos)


    def _on_seek_released(self) -> None:
        """Puściłeś pasek → zostajesz na tym pakiecie (pauza)."""
        if not self.player:
            self._seeking = False
            return


        pos = int(self.seek.value())
        self.player.pause()
        self.player.seek(pos)
        drain_queue(self.data_queue)
        self._fill_history_around(pos)
        self._update_pos_label(pos)
        self._seeking = False


    def _fill_history_around(self, center: int) -> None:
        """
        Wypełnij spektrogram / wariancję pakietami kończącymi się na `center`,
        żeby po seek widać było kontekst (nie pusty bufor).
        """
        if not self.player or self.player.total == 0:
            return


        center = max(0, min(center, self.player.total - 1))
        self.history.fill(0)
        self.var_history.fill(0)


        start = max(0, center - HISTORY_LEN + 1)
        amps: list[np.ndarray] = []
        last_rssi: int | None = None
        for i in range(start, center + 1):
            pkt = self.player.get_packet(i)
            if pkt is not None:
                amp, rssi = pkt
                amps.append(amp)
                last_rssi = rssi


        if not amps:
            return


        for k, amp in enumerate(amps):
            pos = HISTORY_LEN - len(amps) + k
            self.history[pos] = amp


        filled_from = HISTORY_LEN - len(amps)
        for k, amp in enumerate(amps):
            pos = filled_from + k
            window_slice = self.history[
                max(filled_from, pos - VARIANCE_WINDOW + 1) : pos + 1
            ]
            usable = amp > 1.0
            if np.count_nonzero(usable) < 8:
                usable = np.ones(NUM_SUBCARRIERS, dtype=bool)
            w = window_slice[:, usable]
            if w.shape[0] >= 2:
                self.var_history[pos] = float(np.mean(np.var(w, axis=0)))
            else:
                self.var_history[pos] = 0.0


        latest = amps[-1]
        self.curve_amp.setData(latest)
        self.image_item.setImage(self.history, autoLevels=False)
        self.curve_var.setData(self.var_history)
        y_max = max(5.0, float(np.max(self.var_history)) * 1.15)
        self.plot_var.setYRange(0, y_max, padding=0)
        self._update_rssi_label(last_rssi)


    def _update_pos_label(self, idx: int) -> None:
        if not self.player:
            return
        total = self.player.total
        idx = max(0, min(idx, max(0, total - 1)))
        self.lbl_pos.setText(f"{idx + 1} / {total}")
        self.seek.blockSignals(True)
        self.seek.setMaximum(max(0, total - 1))
        self.seek.setValue(idx)
        self.seek.blockSignals(False)


    def _refresh_seek_ui(self) -> None:
        if not self.player or self._seeking:
            return
        idx = self.player.index
        total = self.player.total
        if total <= 0:
            return
        self.seek.blockSignals(True)
        self.seek.setMaximum(total - 1)
        self.seek.setValue(min(idx, total - 1))
        self.seek.blockSignals(False)
        self.lbl_pos.setText(f"{min(idx + 1, total)} / {total}")
        state = "PAUZA" if self.player.is_paused() else "PLAY"
        self.setWindowTitle(f"{self._base_title} [{state}]")


    def setup_plots(self, layout: QtWidgets.QVBoxLayout) -> None:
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
        latest_rssi: int | None = None
        while not self.data_queue.empty():
            try:
                item = self.data_queue.get_nowait()
                latest_amp, latest_rssi = item
                self.history = np.roll(self.history, -1, axis=0)
                self.history[-1] = latest_amp
                current_var = variance_of_amps(self.history, latest_amp)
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
            self._update_rssi_label(latest_rssi)


    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.ui_timer.stop()
        event.accept()



# ---------------------------------------------------------------------------
# Analiza offline
# ---------------------------------------------------------------------------
class OfflineSpectrogramWindow(QtWidgets.QMainWindow):
    back_requested = QtCore.pyqtSignal()


    def __init__(self, file_path: str):
        super().__init__()
        self.resize(1100, 800)


        try:
            df = pd.read_csv(file_path)
        except Exception as e:
            QtWidgets.QMessageBox.critical(
                self, "Błąd", f"Nie można wczytać pliku:\n{e}"
            )
            raise


        if df.shape[1] < 3 + NUM_SUBCARRIERS:
            QtWidgets.QMessageBox.critical(
                self,
                "Błąd",
                "Plik CSV ma za mało kolumn (oczekiwano 64 podnośnych).",
            )
            raise ValueError("Nieprawidłowy format CSV")


        csi_data = df.iloc[:, 3 : 3 + NUM_SUBCARRIERS].values.astype(float)
        n_packets = int(csi_data.shape[0])


        self.setWindowTitle(
            f"Analiza offline – {Path(file_path).name}  ({n_packets} pakietów)"
        )


        med_per_sc = np.median(csi_data, axis=0)
        usable = med_per_sc > 1.0
        if not np.any(usable):
            usable = np.ones(NUM_SUBCARRIERS, dtype=bool)


        row_energy = np.mean(csi_data[:, usable], axis=1)
        valid = row_energy > 1.0


        time_s = np.arange(n_packets, dtype=float) * PACKET_INTERVAL_S
        if "Timestamp_us" in df.columns and n_packets > 1:
            ts = df["Timestamp_us"].astype(float).to_numpy()
            dts = np.diff(ts)
            if (
                np.nanmedian(dts) > 0
                and np.count_nonzero(dts < 0) < max(1, n_packets // 20)
            ):
                t = (ts - ts[0]) / 1_000_000.0
                if (
                    np.isfinite(t).all()
                    and t[-1] > 0
                    and t.max() < n_packets * PACKET_INTERVAL_S * 5
                ):
                    time_s = t


        var_series = np.zeros(n_packets, dtype=float)
        for i in range(n_packets):
            start = max(0, i - VARIANCE_WINDOW + 1)
            idx = [j for j in range(start, i + 1) if valid[j]]
            if len(idx) < 2:
                var_series[i] = 0.0
                continue
            window = csi_data[idx][:, usable]
            var_series[i] = float(np.mean(np.var(window, axis=0)))


        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)


        top = QtWidgets.QHBoxLayout()
        top.addWidget(make_back_button(lambda: self.back_requested.emit()))
        info = QtWidgets.QLabel(
            f"Pakietów: <b>{n_packets}</b> &nbsp;|&nbsp; "
            f"czas ≈ <b>{float(time_s[-1]) if n_packets else 0.0:.1f} s</b> &nbsp;|&nbsp; "
            f"okno wariancji: {VARIANCE_WINDOW}"
        )
        top.addSpacing(12)
        top.addWidget(info)
        top.addStretch(1)
        root.addLayout(top)


        t0 = float(time_s[0]) if n_packets else 0.0
        t1 = float(time_s[-1]) if n_packets else PACKET_INTERVAL_S
        if t1 <= t0:
            t1 = t0 + max(n_packets, 1) * PACKET_INTERVAL_S


        fig = Figure(figsize=(12, 8), tight_layout=True)


        ax1 = fig.add_subplot(211)
        im = ax1.imshow(
            csi_data.T,
            aspect="auto",
            cmap="turbo",
            origin="lower",
            extent=[t0, t1, 0, NUM_SUBCARRIERS],
            vmin=0,
            vmax=45,
            interpolation="nearest",
        )
        fig.colorbar(im, ax=ax1, label="Amplituda")
        ax1.set_title(f"Pełny spektrogram CSI  ({n_packets} pakietów)")
        ax1.set_ylabel("Numer podnośnej (0–63)")
        ax1.set_xlim(t0, t1)
        ax1.set_ylim(0, NUM_SUBCARRIERS)


        ax2 = fig.add_subplot(212, sharex=ax1)
        ax2.plot(time_s, var_series, color="crimson", linewidth=1.5)
        ax2.fill_between(time_s, var_series, alpha=0.25, color="crimson")
        ax2.set_title(
            f"Wariancja amplitudy – detektor ruchu "
            f"(okno {VARIANCE_WINDOW} pakietów)"
        )
        ax2.set_xlabel("Czas pomiaru (s)")
        ax2.set_ylabel("Wariancja")
        ax2.grid(True, alpha=0.3)
        y_max = max(5.0, float(np.max(var_series)) * 1.15) if n_packets else 5.0
        ax2.set_ylim(0, y_max)
        ax2.set_xlim(t0, t1)


        root.addWidget(FigureCanvas(fig))



# ---------------------------------------------------------------------------
# Dialogi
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
        btn_off = QtWidgets.QPushButton("3. Analiza offline (spektrogram + wariancja)")
        btn_off.setMinimumHeight(40)
        btn_off.clicked.connect(self.choose_offline)
        layout.addWidget(btn_off)
        btn_quit = QtWidgets.QPushButton("Zakończ")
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
# Start – pętla menu ↔ widok
# ---------------------------------------------------------------------------
def main() -> int:
    app = QtWidgets.QApplication(sys.argv)


    while True:
        mode_dlg = ModeDialog()
        if mode_dlg.exec_() != QtWidgets.QDialog.Accepted:
            return 0


        mode = mode_dlg.mode
        path = mode_dlg.path
        back_to_menu = {"flag": False}


        def go_back() -> None:
            back_to_menu["flag"] = True
            app.quit()


        if mode == ModeDialog.MODE_OFFLINE:
            try:
                win = OfflineSpectrogramWindow(path)
            except Exception:
                continue
            win.back_requested.connect(go_back)
            win.show()
            app.exec_()
            win.close()
            if back_to_menu["flag"]:
                continue
            return 0


        data_queue: queue.Queue = queue.Queue(maxsize=1000)
        player: CSICSVPlayer | None = None


        if mode == ModeDialog.MODE_LIVE:
            worker: CSISource = CSIDataReader(path, BAUD_RATE, data_queue)
            title = f"CSI Dashboard – {path}"
        else:
            player = CSICSVPlayer(path, data_queue)
            worker = player
            title = f"Symulator CSI – {Path(path).name}"


        worker.start()
        window = CSIDashboard(data_queue, title, player=player)
        window.back_requested.connect(go_back)
        window.show()


        app.exec_()


        worker.stop()
        worker.join(timeout=2.0)
        window.close()


        if back_to_menu["flag"]:
            continue
        return 0



if __name__ == "__main__":
    sys.exit(main())
