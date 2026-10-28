#!/usr/bin/env python3
"""
CSI Studio – odczyt COM, odtwarzanie CSV, analiza offline.
"""

from __future__ import annotations

import csv
import queue
import sys
import threading
import time
from datetime import datetime
from functools import partial
from pathlib import Path

import numpy as np
import serial
import serial.tools.list_ports
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas, NavigationToolbar2QT
import matplotlib.patches as patches
from matplotlib.figure import Figure
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets

BAUD_RATE = 921600
NUM_SUBCARRIERS = 64
HISTORY_LEN = 100
PACKET_INTERVAL_S = 0.05
VARIANCE_WINDOW = 20
if getattr(sys, 'frozen', False):
    base_path = Path(sys.executable).parent
else:
    # Działa jako zwykły skrypt .py
    base_path = Path(__file__).resolve().parent

DATA_DIR = base_path / "data"
CSV_HEADER = ["Timestamp_us", "RSSI", "MAC"] + [
    f"Subcarrier_{i}" for i in range(NUM_SUBCARRIERS)
]

# ---------------------------------------------------------------------------
# Dane
# ---------------------------------------------------------------------------
def variance_of(window: np.ndarray) -> float:
    if len(window) < 2:
        return 0.0
    return float(np.mean(np.var(window, axis=0)))

def variance_series(amps: np.ndarray) -> np.ndarray:
    if len(amps) == 0:
        return np.array([])
    if len(amps) < VARIANCE_WINDOW:
        return np.array([float(np.mean(np.var(amps[: i + 1], axis=0))) for i in range(len(amps))])
        
    # Bezpętlowa wariancja okna przesuwnego 
    padded = np.pad(amps, ((VARIANCE_WINDOW - 1, 0), (0, 0)), mode='edge')
    windows = np.lib.stride_tricks.sliding_window_view(padded, window_shape=VARIANCE_WINDOW, axis=0)
    return np.mean(np.var(windows, axis=2), axis=1)

def load_csi_csv(path: str) -> tuple[np.ndarray, np.ndarray]:
    try:
        # Ominięcie nagłówka i pobranie kolumn: RSSI(1), i podnośnych (3 do 66)
        cols = (1,) + tuple(range(3, 3 + NUM_SUBCARRIERS))
        data = np.genfromtxt(path, delimiter=',', skip_header=1, usecols=cols, invalid_raise=False)
        
        if data.size == 0 or data.ndim < 2:
            return np.zeros((0, NUM_SUBCARRIERS)), np.zeros(0, dtype=int)
            
        rssi = data[:, 0].astype(int)
        amps = data[:, 1:]
        return amps, rssi
    except Exception:
        return np.zeros((0, NUM_SUBCARRIERS)), np.zeros(0, dtype=int)

def parse_csi_line(raw: str) -> tuple[str, int, str, np.ndarray] | None:
    if not raw.startswith("CSI,"):
        return None
    parts = raw.split(",")
    if len(parts) < 5:
        return None
    try:
        timestamp, rssi, mac, length = parts[1:5]
        n = int(length)
        if n <= 0 or len(parts) < 5 + n:
            return None
        iq = np.array(parts[5 : 5 + n], dtype=int)
        amp = np.zeros(NUM_SUBCARRIERS, dtype=float)
        hypot = np.round(np.hypot(iq[1::2], iq[0::2]), 2)
        amp[: min(NUM_SUBCARRIERS, hypot.size)] = hypot[:NUM_SUBCARRIERS]
        return timestamp, int(rssi), mac, amp
    except ValueError:
        return None

def drain_queue(q: queue.Queue) -> None:
    while True:
        try:
            q.get_nowait()
        except queue.Empty:
            return

# ---------------------------------------------------------------------------
# UI – drobne klocki
# ---------------------------------------------------------------------------
def add_button(layout, text: str, slot, min_height: int | None = None) -> None:
    btn = QtWidgets.QPushButton(text)
    if min_height is not None:
        btn.setMinimumHeight(min_height)
    btn.clicked.connect(slot)
    layout.addWidget(btn)

def make_back_button(on_back) -> QtWidgets.QToolButton:
    btn = QtWidgets.QToolButton()
    btn.setText("←")
    btn.setToolTip("Wróć do menu głównego")
    btn.setFixedSize(36, 32)
    btn.setStyleSheet(
        "QToolButton { font-size: 18px; font-weight: bold; border: 1px solid #ccc;"
        " border-radius: 6px; background: #f5f5f5; }"
        "QToolButton:hover { background: #e8e8e8; }"
        "QToolButton:pressed { background: #ddd; }"
    )
    btn.clicked.connect(on_back)
    return btn

def make_plot(
    title: str,
    y_max: float,
    x_max: int,
    y_label: str,
    x_label: str,
    *,
    grid: bool = False,
) -> pg.PlotWidget:
    plot = pg.PlotWidget(title=title)
    plot.setYRange(0, y_max, padding=0)
    plot.setXRange(0, x_max, padding=0)
    plot.setMouseEnabled(x=False, y=False)
    plot.hideButtons()
    plot.setLabel("left", y_label)
    plot.setLabel("bottom", x_label)
    if grid:
        plot.showGrid(x=True, y=True, alpha=0.3)
    return plot

def pick_csv(parent, title: str) -> str:
    path, _ = QtWidgets.QFileDialog.getOpenFileName(
        parent, title, str(DATA_DIR), "CSV (*.csv);;Wszystkie (*.*)"
    )
    return path

def show_error(parent, message: str) -> None:
    QtWidgets.QMessageBox.critical(parent, "Błąd", message)

class StudioWindow(QtWidgets.QMainWindow):
    """Wspólny szkielet: strzałka wstecz + layout."""

    back_requested = QtCore.pyqtSignal()

    def __init__(self, title: str, width: int, height: int):
        super().__init__()
        self.setWindowTitle(title)
        self.resize(width, height)
        self.setStyleSheet("background-color: white; color: black;")
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        self.root = QtWidgets.QVBoxLayout(central)
        self.top = QtWidgets.QHBoxLayout()
        self.top.addWidget(make_back_button(self.back_requested.emit))
        self.top.addSpacing(8)
        self.root.addLayout(self.top)

# ---------------------------------------------------------------------------
# Źródła
# ---------------------------------------------------------------------------
class CSISource(threading.Thread):
    def __init__(self, data_queue: queue.Queue):
        super().__init__(daemon=True)
        self.data_queue = data_queue
        self.running = True

    def stop(self) -> None:
        self.running = False

class CSIDataReader(CSISource):
    def __init__(self, port: str, baud_rate: int, data_queue: queue.Queue):
        super().__init__(data_queue)
        self.port = port
        self.baud_rate = baud_rate

    def run(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        filepath = DATA_DIR / f"csi_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

        with open(filepath, "w", newline="", encoding="utf-8") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(CSV_HEADER)
            try:
                with serial.Serial(self.port, self.baud_rate, timeout=0.1) as ser:
                    try:
                        ser.set_buffer_size(rx_size=256 * 1024)
                    except Exception:
                        pass
                    while self.running:
                        line = ser.readline()
                        if not line:
                            continue
                        parsed = parse_csi_line(line.decode("utf-8", errors="ignore").strip())
                        if parsed is None:
                            continue
                        timestamp, rssi, mac, amp = parsed
                        writer.writerow([timestamp, rssi, mac] + amp.tolist())
                        self.data_queue.put((amp, rssi))
            except serial.SerialException as e:
                print(f"Błąd portu szeregowego: {e}")
        print(f"Zapis sesji: {filepath}")

class CSICSVPlayer(CSISource):
    def __init__(self, filepath: str, data_queue: queue.Queue):
        super().__init__(data_queue)
        self._lock = threading.Lock()
        self._paused = False
        self._seek_to: int | None = None
        self._index = 0
        try:
            self.amps, self.rssi = load_csi_csv(filepath)
        except FileNotFoundError:
            print(f"Błąd: nie znaleziono pliku {filepath}")
            self.amps = np.zeros((0, NUM_SUBCARRIERS))
            self.rssi = np.zeros(0, dtype=int)

    @property
    def total(self) -> int:
        return len(self.amps)

    @property
    def index(self) -> int:
        with self._lock:
            return self._index

    def get_packet(self, i: int) -> tuple[np.ndarray, int] | None:
        if 0 <= i < self.total:
            return self.amps[i].copy(), int(self.rssi[i])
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

    def jump(self, index: int, paused: bool | None = None) -> None:
        with self._lock:
            self._index = max(0, min(int(index), max(0, self.total - 1)))
            self._seek_to = self._index
            if paused is not None:
                self._paused = paused

    def run(self) -> None:
        if self.total == 0:
            print("Brak pakietów w CSV.")
            return

        while self.running:
            with self._lock:
                if self._seek_to is not None:
                    self._index = self._seek_to
                    self._seek_to = None
                paused, idx = self._paused, self._index

            if idx >= self.total:
                self.jump(self.total - 1, paused=True)
                time.sleep(0.05)
                continue
            if paused:
                time.sleep(0.02)
                continue

            self.data_queue.put((self.amps[idx].copy(), int(self.rssi[idx])))
            with self._lock:
                if self._seek_to is None:
                    self._index = idx + 1
            time.sleep(PACKET_INTERVAL_S)

# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
class CSIDashboard(StudioWindow):
    def __init__(
        self,
        data_queue: queue.Queue,
        title: str = "Dashboard CSI",
        player: CSICSVPlayer | None = None,
    ):
        super().__init__(title, 1000, 900)
        self.data_queue = data_queue
        self.player = player
        self._seeking = False
        self._title = title
        self.history = np.zeros((HISTORY_LEN, NUM_SUBCARRIERS))
        self.var_history = np.zeros(HISTORY_LEN)

        if player is not None:
            self.top.addLayout(self._build_controls())
        else:
            self.top.addStretch(1)

        self.lbl_rssi = QtWidgets.QLabel()
        self.top.addWidget(self.lbl_rssi)
        self._set_rssi(None)
        self._setup_plots()

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._on_timer)
        self.timer.start(30)
        self.ui_timer = QtCore.QTimer()
        self.ui_timer.timeout.connect(self._refresh_seek_ui)
        if player is not None:
            self.ui_timer.start(100)

    def _build_controls(self) -> QtWidgets.QHBoxLayout:
        bar = QtWidgets.QHBoxLayout()
        add_button(bar, "Odtwarzaj", lambda: self.player and self.player.resume())
        add_button(bar, "Pauza", lambda: self.player and self.player.pause())
        add_button(bar, "Stop / od początku", self._on_stop)
        add_button(bar, "« −1", lambda: self._step(-1))
        add_button(bar, "+1 »", lambda: self._step(1))

        self.seek = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.seek.setRange(0, max(0, self.player.total - 1))
        self.seek.setPageStep(max(1, self.player.total // 20))
        self.seek.sliderPressed.connect(self._on_seek_pressed)
        self.seek.sliderMoved.connect(self._show_at)
        self.seek.sliderReleased.connect(lambda: self._show_at(self.seek.value()))
        self.seek.sliderReleased.connect(lambda: setattr(self, "_seeking", False))
        bar.addWidget(self.seek, stretch=1)

        self.lbl_pos = QtWidgets.QLabel(f"0 / {self.player.total}")
        bar.addWidget(self.lbl_pos)
        return bar

    def _on_stop(self) -> None:
        if self.player:
            self.player.jump(0, paused=True)
            self._show_at(0)

    def _step(self, delta: int) -> None:
        if not self.player:
            return
        self.player.jump(self.player.index + delta, paused=True)
        self._show_at(self.player.index)

    def _on_seek_pressed(self) -> None:
        self._seeking = True
        if self.player:
            self.player.pause()

    def _show_at(self, pos: int) -> None:
        if not self.player:
            return
        pos = int(pos)
        self.player.jump(pos, paused=True)
        drain_queue(self.data_queue)
        self._fill_history(pos)
        self._set_pos(pos)

    def _fill_history(self, center: int) -> None:
        if not self.player or self.player.total == 0:
            return
        center = max(0, min(center, self.player.total - 1))
        start = max(0, center - HISTORY_LEN + 1)
        chunk = self.player.amps[start : center + 1]
        n = len(chunk)

        self.history.fill(0)
        self.var_history.fill(0)
        self.history[-n:] = chunk
        filled_from = HISTORY_LEN - n
        for i in range(n):
            pos = filled_from + i
            self.var_history[pos] = variance_of(
                self.history[max(filled_from, pos - VARIANCE_WINDOW + 1) : pos + 1]
            )
        self._redraw(chunk[-1], int(self.player.rssi[center]))

    def _set_pos(self, idx: int) -> None:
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
        if not self.player or self._seeking or self.player.total == 0:
            return
        self._set_pos(self.player.index)
        state = "PAUZA" if self.player.is_paused() else "PLAY"
        self.setWindowTitle(f"{self._title} [{state}]")

    def _setup_plots(self) -> None:
        self.plot_amp = make_plot(
            "Amplituda sygnału (aktualny pakiet)",
            45, NUM_SUBCARRIERS, "Amplituda", "Numer podnośnej", grid=True,
        )
        self.curve_amp = self.plot_amp.plot(pen=pg.mkPen("b", width=2))
        self.root.addWidget(self.plot_amp)

        self.plot_waterfall = make_plot(
            "Spektrogram (historia kanału)",
            NUM_SUBCARRIERS, HISTORY_LEN, "Numer podnośnej", "Czas (pakiety)",
        )
        self.image_item = pg.ImageItem()
        self.plot_waterfall.addItem(self.image_item)
        cmap = pg.ColorMap(
            np.array([0.0, 0.15, 0.3, 0.5, 0.7, 0.85, 1.0]),
            np.array(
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
            ),
        )
        self.image_item.setLookupTable(cmap.getLookupTable())
        self.image_item.setLevels([0, 45])
        self.root.addWidget(self.plot_waterfall)

        self.plot_var = make_plot(
            "Wariancja amplitudy (detektor ruchu)",
            5.0, HISTORY_LEN, "Wariancja", "Czas (pakiety)", grid=True,
        )
        self.curve_var = self.plot_var.plot(pen=pg.mkPen("r", width=2))
        self.root.addWidget(self.plot_var)

    def _set_rssi(self, rssi: int | None) -> None:
        if rssi is None:
            text, color = "RSSI: -- dBm", "#555"
        else:
            text = f"RSSI: {rssi} dBm"
            color = "#2e7d32" if rssi >= -60 else "#ef6c00" if rssi >= -75 else "#c62828"
        self.lbl_rssi.setStyleSheet(
            f"font-weight: bold; font-size: 14px; padding: 4px 10px; color: {color};"
        )
        self.lbl_rssi.setText(text)

    def _push(self, amp: np.ndarray) -> None:
        # Zamiast np.roll nadpisujemy tablicę cyklicznie
        if not hasattr(self, '_ptr'):
            self._ptr = 0
            
        self.history[self._ptr] = amp
        rolled_history = np.roll(self.history, -self._ptr - 1, axis=0)
        
        self.var_history = np.roll(self.var_history, -1)
        self.var_history[-1] = float(np.mean(np.var(rolled_history[-VARIANCE_WINDOW:], axis=0)))
        
        # Zapisanie historii do wyświetlenia
        self._display_history = rolled_history
        self._ptr = (self._ptr + 1) % HISTORY_LEN
        
    def _redraw(self, amp: np.ndarray, rssi: int | None) -> None:
        self.curve_amp.setData(amp)
        # Używamy zrolowanej kopii tylko do rysowania
        display_data = getattr(self, '_display_history', self.history)
        self.image_item.setImage(display_data, autoLevels=False)
        self.curve_var.setData(self.var_history)
        self.plot_var.setYRange(0, max(5.0, float(self.var_history.max()) * 1.15), padding=0)
        self._set_rssi(rssi)

    def _on_timer(self) -> None:
        latest = None
        rssi = None
        while True:
            try:
                latest, rssi = self.data_queue.get_nowait()
            except queue.Empty:
                break
            self._push(latest)
        if latest is not None:
            self._redraw(latest, rssi)

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.ui_timer.stop()
        event.accept()

# ---------------------------------------------------------------------------
# Analiza offline
# ---------------------------------------------------------------------------

class CustomToolbar(NavigationToolbar2QT):
    """Zredukowany pasek narzędzi Matplotlib – jednolite ikony systemowe."""
    toolitems = [
        ('Center', 'Wyśrodkuj widok', 'home', 'center_view'),
        ('Pan', 'Przesuwaj wykres lewym przyciskiem myszy', 'move', 'pan'),
        ('Save', 'Zapisz obraz (PNG/PDF)', 'filesave', 'save_figure'),
        ('CSV', 'Eksportuj widoczne okno do pliku CSV', 'filesave', 'export_csv'),
    ]

    def __init__(self, canvas, parent):
        self.main_window = parent  
        super().__init__(canvas, parent)

        # Ujednolicenie ikon za pomocą wbudowanego stylu systemowego Qt
        for action in self.actions():
            text = action.text()
            if text == 'Center':
                action.setIcon(self.style().standardIcon(QtWidgets.QStyle.SP_BrowserReload))
            elif text == 'CSV':
                # Ikona strzałki w dół (symbolizująca pobieranie/eksport danych)
                action.setIcon(self.style().standardIcon(QtWidgets.QStyle.SP_ArrowDown))

    def export_csv(self, *args):
        if hasattr(self.main_window, '_export_csv'):
            self.main_window._export_csv()

    def center_view(self, *args):
        if hasattr(self.main_window, '_center_view'):
            self.main_window._center_view()

class OfflineSpectrogramWindow(StudioWindow):
    def __init__(self, file_path: str):
        super().__init__(Path(file_path).name, 1100, 850)
        self.file_path = file_path
        try:
            self.amps, self.rssi = load_csi_csv(file_path)
        except Exception as e:
            show_error(self, f"Nie można wczytać pliku:\n{e}")
            raise

        self.n_packets = len(self.amps)
        if self.n_packets == 0:
            show_error(self, "Plik CSV nie zawiera pakietów CSI.")
            raise ValueError("Pusty CSV")

        self.time_s = np.arange(self.n_packets, dtype=float) * PACKET_INTERVAL_S
        self.total_time = float(self.time_s[-1]) if self.n_packets > 0 else PACKET_INTERVAL_S
        self.var = variance_series(self.amps)

        self.current_time = 0.0
        self.window_size = 60.0  
        self.step_size = 30.0    
        self._is_updating = False
        self._is_dragging_minimap = False
        
        self.setWindowTitle(f"Analiza offline – {Path(file_path).name}  ({self.n_packets} pakietów)")

        self._build_controls()
        self._build_plots()
        self._update_view()

    def _build_controls(self):
        self.top.addWidget(QtWidgets.QLabel("Szerokość okna:"))
        self.cb_window = QtWidgets.QComboBox()
        self.cb_window.addItems(["30 s", "60 s", "90 s", "120 s"])
        self.cb_window.setCurrentIndex(1)
        self.cb_window.currentIndexChanged.connect(self._on_window_changed)
        self.top.addWidget(self.cb_window)

        add_button(self.top, f"« −{int(self.step_size)}s", lambda: self._step(-self.step_size))
        add_button(self.top, f"+{int(self.step_size)}s »", lambda: self._step(self.step_size))

        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setMinimum(0)
        self._update_slider_range()
        self.slider.valueChanged.connect(self._on_slider_changed)
        self.top.addWidget(self.slider, stretch=1)

        self.lbl_time = QtWidgets.QLabel()
        self.lbl_time.setMinimumWidth(180)
        self.top.addWidget(self.lbl_time)

    def _build_plots(self):
        self.fig = Figure(figsize=(12, 9), constrained_layout=False)
        gs = self.fig.add_gridspec(
            3, 2, height_ratios=[0.4, 1.5, 1.0], width_ratios=[1.0, 0.045],
            hspace=0.40, wspace=0.06, left=0.08, right=0.93, top=0.95, bottom=0.08,
        )
        
        self.ax3 = self.fig.add_subplot(gs[0, 0]) 
        self.ax1 = self.fig.add_subplot(gs[1, 0]) 
        cax = self.fig.add_subplot(gs[1, 1])
        self.ax2 = self.fig.add_subplot(gs[2, 0], sharex=self.ax1) 

        # 1. Minimapa
        ds = max(1, self.n_packets // 1500)
        self.ax3.plot(self.time_s[::ds], self.var[::ds], color="dimgray", linewidth=1.0)
        self.ax3.fill_between(self.time_s[::ds], self.var[::ds], color="gray", alpha=0.4)
        self.ax3.set_xlim(0, self.total_time)
        self.ax3.set_ylim(0, max(5.0, float(self.var.max()) * 1.15))
        self.ax3.set_yticks([]) 
        self.ax3.set_title("Minimapa całego nagrania")
        self.ax3.set_navigate(False)
        
        self.view_span = patches.Rectangle((0, 0), self.window_size, self.ax3.get_ylim()[1], color='dodgerblue', alpha=0.4)
        self.ax3.add_patch(self.view_span)

        # 2. Spektrogram ZOPTYMALIZOWANY (ładuje tylko fragment 0-window_size)
        t0 = 0.0
        t1 = min(self.total_time, self.window_size)
        idx_end = max(1, int(t1 / PACKET_INTERVAL_S))
        
        self.im = self.ax1.imshow(
            self.amps[:idx_end].T, aspect="auto", cmap="turbo", origin="lower",
            extent=[t0, t1, 0, NUM_SUBCARRIERS], vmin=0, vmax=45, interpolation="nearest",
        )
        self.fig.colorbar(self.im, cax=cax, label="Amplituda")
        self.ax1.set_ylabel("Podnośne (0-63)")
        self.ax1.set_ylim(0, NUM_SUBCARRIERS)
        self.ax1.tick_params(labelbottom=False)

        # 3. Wariancja
        self.ax2.plot(self.time_s, self.var, color="crimson", linewidth=1.5)
        self.ax2.fill_between(self.time_s, self.var, alpha=0.25, color="crimson")
        self.ax2.set_xlabel("Czas pomiaru (s)")
        self.ax2.set_ylabel("Wariancja")
        self.ax2.grid(True, alpha=0.3)
        self.ax2.set_ylim(0, max(5.0, float(self.var.max()) * 1.15))

        self.ax1.callbacks.connect('xlim_changed', self._on_zoom_pan)
        self.fig.canvas.mpl_connect('button_press_event', self._on_mouse_press)
        self.fig.canvas.mpl_connect('button_release_event', self._on_mouse_release)
        self.fig.canvas.mpl_connect('motion_notify_event', self._on_mouse_move)

        self.canvas = FigureCanvas(self.fig)
        self.toolbar = CustomToolbar(self.canvas, self) 
        
        self.root.addWidget(self.toolbar)
        self.root.addWidget(self.canvas)

    def _export_csv(self):
        t_start = self.current_time
        t_end = min(self.total_time, t_start + self.window_size)
        idx_start = max(0, int(t_start / PACKET_INTERVAL_S))
        idx_end = min(self.n_packets, int(t_end / PACKET_INTERVAL_S))
        
        if idx_end <= idx_start:
            show_error(self, "Brak danych w wybranym oknie.")
            return

        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Zapisz wycięty fragment do CSV", 
            str(DATA_DIR / f"fragment_{t_start:.0f}s_do_{t_end:.0f}s.csv"), 
            "CSV (*.csv)"
        )
        
        if not path:
            return
            
        try:
            # Otwieramy oryginalny plik, by przepisać dokładne linie (z prawdziwym MAC i timestampem)
            with open(self.file_path, "r", encoding="utf-8", newline="") as f_in, \
                 open(path, "w", encoding="utf-8", newline="") as f_out:
                
                reader = csv.reader(f_in)
                writer = csv.writer(f_out)
                
                # Przepisujemy oryginalny nagłówek
                header = next(reader, CSV_HEADER)
                writer.writerow(header)
                
                # Przewijamy strumień ignorując pakiety przed naszym oknem
                for _ in range(idx_start):
                    next(reader, None)
                    
                # Zapisujemy tylko pakiety z widocznego okna
                for _ in range(idx_end - idx_start):
                    row = next(reader, None)
                    if row:
                        writer.writerow(row)
                        
            QtWidgets.QMessageBox.information(self, "Eksport zakończony", f"Pomyślnie zapisano {idx_end - idx_start} pakietów.")
            
        except Exception as e:
            show_error(self, f"Wystąpił błąd podczas eksportu:\n{e}")

    def _update_slider_range(self):
        max_val = max(0, int(self.total_time - self.window_size))
        self.slider.setMaximum(max_val)

    def _on_window_changed(self):
        text = self.cb_window.currentText()
        self.window_size = float(text.replace(" s", ""))
        self._update_slider_range()
        self._step(0.0)

    def _step(self, delta: float):
        new_time = self.current_time + delta
        max_time = max(0.0, self.total_time - self.window_size)
        self.current_time = max(0.0, min(new_time, max_time))
        
        self.slider.blockSignals(True)
        self.slider.setValue(int(self.current_time))
        self.slider.blockSignals(False)

        self._update_view()

    def _on_slider_changed(self, val: int):
        self.current_time = float(val)
        self._update_view()

    def _on_mouse_press(self, event):
        if event.inaxes == self.ax3 and event.button == 1:
            self._is_dragging_minimap = True
            new_time = event.xdata - (self.window_size / 2.0)
            self._step(new_time - self.current_time)

    def _on_mouse_release(self, event):
        self._is_dragging_minimap = False

    def _on_mouse_move(self, event):
        if self._is_dragging_minimap and event.inaxes == self.ax3:
            new_time = event.xdata - (self.window_size / 2.0)
            if abs(new_time - self.current_time) > (self.window_size * 0.02):
                self._step(new_time - self.current_time)

    def _on_zoom_pan(self, ax):
        if self._is_updating:
            return
            
        xlim = self.ax1.get_xlim()
        t_start = max(0.0, xlim[0])
        t_end = min(self.total_time, xlim[1])
        
        if abs(self.current_time - t_start) < 0.1 and abs(self.window_size - (t_end - t_start)) < 0.1:
            return
            
        self.current_time = t_start
        self.window_size = t_end - t_start
        
        self.slider.blockSignals(True)
        self.slider.setValue(int(self.current_time))
        self.slider.blockSignals(False)
        
        self._update_view()

    def _sync_minimap(self, start: float, width: float):
        self.view_span.set_x(start)
        self.view_span.set_width(width)

    def _update_view(self):
        self._is_updating = True 
        
        t_start = self.current_time
        t_end = t_start + self.window_size

        if t_end > self.total_time and self.total_time > 0:
            t_end = self.total_time
            t_start = max(0.0, t_end - self.window_size)

        idx_start = max(0, int(t_start / PACKET_INTERVAL_S))
        idx_end = min(self.n_packets, int(t_end / PACKET_INTERVAL_S))
        
        if idx_end > idx_start:
            slice_amps = self.amps[idx_start:idx_end]
            self.im.set_data(slice_amps.T)
            self.im.set_extent([t_start, t_end, 0, NUM_SUBCARRIERS])

        self.ax1.set_xlim(t_start, t_end)
        self._sync_minimap(t_start, self.window_size)
        
        self.ax3.set_title(f"Minimapa nagrania (Widok: {t_start:.1f} s – {t_end:.1f} s)")
        self.lbl_time.setText(f" Widok: <b>{t_start:.1f} s – {t_end:.1f} s</b> / {self.total_time:.1f} s")
        
        self._is_updating = False
        self.canvas.draw_idle()

    def _center_view(self):
        self.ax1.set_ylim(0, NUM_SUBCARRIERS)
        
        max_var = max(5.0, float(self.var.max()) * 1.15)
        self.ax2.set_ylim(0, max_var)
        self.ax3.set_ylim(0, max_var)
        
        self.ax3.set_xlim(0, self.total_time)
        
        t_start = self.current_time
        t_end = t_start + self.window_size
        self.ax1.set_xlim(t_start, t_end)
        
        self.canvas.draw_idle()

# ---------------------------------------------------------------------------
# Menu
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
        layout.addWidget(self.combo)
        add_button(layout, "Odśwież listę", self.populate_ports)
        add_button(layout, "Połącz", self.on_connect)
        self.populate_ports()

    def populate_ports(self) -> None:
        self.combo.clear()
        for port in serial.tools.list_ports.comports():
            self.combo.addItem(f"{port.device} – {port.description}", port.device)

    def on_connect(self) -> None:
        if self.combo.count() == 0:
            QtWidgets.QMessageBox.warning(self, "Błąd", "Nie znaleziono żadnych portów COM!")
            return
        self.selected_port = self.combo.currentData()
        self.accept()

class ModeDialog(QtWidgets.QDialog):
    LIVE, CSV, OFFLINE = "live", "csv", "offline"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("CSI Studio – wybór trybu")
        self.resize(420, 260)
        self.mode = None
        self.path = None
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(
            QtWidgets.QLabel("<b>CSI Studio</b><br/>Wybierz źródło danych lub analizę offline:")
        )
        add_button(layout, "1. Port COM (na żywo + zapis CSV)", self._choose_live, 40)
        add_button(
            layout, "2. Odtwarzanie pliku CSV",
            partial(self._choose_file, self.CSV, "Wybierz plik CSI CSV"), 40,
        )
        add_button(
            layout, "3. Analiza offline (spektrogram + wariancja)",
            partial(self._choose_file, self.OFFLINE, "Wybierz plik CSI CSV do analizy"), 40,
        )
        add_button(layout, "Zakończ", self.reject)

    def _choose_live(self) -> None:
        dlg = PortSelectionDialog(self)
        if dlg.exec_() == QtWidgets.QDialog.Accepted and dlg.selected_port:
            self.mode, self.path = self.LIVE, dlg.selected_port
            self.accept()

    def _choose_file(self, mode: str, title: str) -> None:
        path = pick_csv(self, title)
        if path:
            self.mode, self.path = mode, path
            self.accept()

def run_window(app: QtWidgets.QApplication, win: StudioWindow, worker: CSISource | None = None) -> bool:
    back_to_menu = False

    def go_back() -> None:
        nonlocal back_to_menu
        back_to_menu = True
        app.quit()

    win.back_requested.connect(go_back)
    win.show()
    app.exec_()
    if worker is not None:
        worker.stop()
        worker.join(timeout=2.0)
    win.close()
    return back_to_menu

def main() -> int:
    pg.setConfigOption("background", "w")
    pg.setConfigOption("foreground", "k")
    app = QtWidgets.QApplication(sys.argv)

    while True:
        menu = ModeDialog()
        if menu.exec_() != QtWidgets.QDialog.Accepted:
            return 0

        worker = None
        if menu.mode == ModeDialog.OFFLINE:
            try:
                win: StudioWindow = OfflineSpectrogramWindow(menu.path)
            except Exception:
                continue
        else:
            data_queue: queue.Queue = queue.Queue()
            if menu.mode == ModeDialog.LIVE:
                worker = CSIDataReader(menu.path, BAUD_RATE, data_queue)
                title = f"CSI Dashboard – {menu.path}"
                player = None
            else:
                player = CSICSVPlayer(menu.path, data_queue)
                worker = player
                title = f"Symulator CSI – {Path(menu.path).name}"
            worker.start()
            win = CSIDashboard(data_queue, title, player)

        if not run_window(app, win, worker):
            return 0

if __name__ == "__main__":
    sys.exit(main())
