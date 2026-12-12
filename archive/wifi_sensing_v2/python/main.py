import sys
import queue
from datetime import datetime
from pathlib import Path

import numpy as np
import serial.tools.list_ports
import pyqtgraph as pg
from pyqtgraph.Qt import QtWidgets, QtCore

# Dodajemy folder główny do ścieżki, aby Python widział Twoje moduły
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import config
    from acquisition.serial_reader import SerialCSIReader, CSVWriter, CSIFrame
    from models.baseline import BaselineClassifier
    from motion_state import MotionDebouncer
except ImportError as e:
    print(f"Błąd importu architektury: {e}")
    print("Upewnij się, że masz pliki: config.py, acquisition/serial_reader.py oraz models/baseline.py")
    sys.exit(1)


class PortSelectionDialog(QtWidgets.QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Wybór portu COM")
        self.resize(300, 150)
        self.selected_port = None

        layout = QtWidgets.QVBoxLayout(self)
        
        self.label = QtWidgets.QLabel("Wybierz port szeregowy odbiornika:")
        layout.addWidget(self.label)
        
        self.combo = QtWidgets.QComboBox()
        self.populate_ports()
        layout.addWidget(self.combo)
        
        self.btn_refresh = QtWidgets.QPushButton("Odśwież listę")
        self.btn_refresh.clicked.connect(self.populate_ports)
        layout.addWidget(self.btn_refresh)

        self.btn_connect = QtWidgets.QPushButton("Połącz")
        self.btn_connect.clicked.connect(self.on_connect)
        layout.addWidget(self.btn_connect)

    def populate_ports(self):
        self.combo.clear()
        ports = serial.tools.list_ports.comports()
        for port in ports:
            self.combo.addItem(f"{port.device} - {port.description}", port.device)

    def on_connect(self):
        if self.combo.count() > 0:
            self.selected_port = self.combo.currentData()
            self.accept()
        else:
            QtWidgets.QMessageBox.warning(self, "Błąd", "Nie znaleziono żadnych portów COM!")


class CSIDashboard(QtWidgets.QMainWindow): 
    def __init__(self, data_queue, window_title="Dashboard CSI z AI"):
        super().__init__()
        self.data_queue = data_queue
        
        self.setWindowTitle(window_title)
        self.resize(1000, 900)
        self.setStyleSheet("background-color: white; color: black;")
        
        central_widget = QtWidgets.QWidget()
        self.setCentralWidget(central_widget)
        layout = QtWidgets.QVBoxLayout(central_widget)
        
        # ===============================================
        # INICJALIZACJA MODELU (baseline z empty)
        # ===============================================
        self.motion = MotionDebouncer()
        self._prev_motion_state = 0
        self.model_loaded = False
        
        try:
            self.classifier = BaselineClassifier()
            model_path = config.MODELS_DIR / config.BASELINE_MODEL_NAME
            
            if model_path.exists():
                self.classifier.load(model_path)
                self.model_loaded = True
                print(f"Model załadowany pomyślnie z: {model_path}")
            else:
                print(f"Brak modelu w {model_path}. Uruchom training/train_gui.py aby wytrenować.")
        except Exception as e:
            print(f"Błąd ładowania modelu: {e}")

        # Panel powiadomień w GUI
        self.status_label = QtWidgets.QLabel("STAN: OCZEKIWANIE NA DANE...")
        self.status_label.setAlignment(QtCore.Qt.AlignCenter)
        self.status_label.setStyleSheet("font-size: 26px; font-weight: bold; padding: 10px; color: gray;")
        layout.addWidget(self.status_label)
        
        pg.setConfigOption('background', 'w')
        pg.setConfigOption('foreground', 'k')
        
        self.setup_plots(layout)
        
        self.history = np.zeros((config.HISTORY_LEN, config.NUM_SUBCARRIERS))
        self.var_history = np.zeros(config.HISTORY_LEN)

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_plots)
        self.timer.start(config.PLOT_TIMER_MS)

    def setup_plots(self, layout):
        self.plot_amp = pg.PlotWidget(title="Amplituda Sygnału (Aktualny Pakiet)")
        self.plot_amp.setYRange(0, config.AMP_DISPLAY_MAX, padding=0)
        self.plot_amp.setXRange(0, config.NUM_SUBCARRIERS, padding=0)
        self.plot_amp.setMouseEnabled(x=False, y=False)
        self.plot_amp.hideButtons()
        self.plot_amp.setLabel('left', 'Amplituda')
        self.plot_amp.setLabel('bottom', 'Numer podnośnej')
        self.plot_amp.showGrid(x=True, y=True, alpha=0.3)
        self.curve_amp = self.plot_amp.plot(pen=pg.mkPen('b', width=2))
        layout.addWidget(self.plot_amp)
        
        self.plot_waterfall = pg.PlotWidget(title="Spektrogram (Historia Kanału)")
        self.image_item = pg.ImageItem()
        self.plot_waterfall.addItem(self.image_item)
        
        # Twoja wybrana paleta kolorów
        pos = np.array([0.0, 0.15, 0.3, 0.5, 0.7, 0.85, 1.0])
        colors = np.array([
            [60, 60, 60, 255],    # 0.00: Szary (Tło / szum)
            [138, 43, 226, 255],  # 0.15: Fioletowy (Słaby sygnał)
            [0, 150, 255, 255],   # 0.30: Jasnoniebieski
            [0, 255, 255, 255],   # 0.45: Cyjan
            [0, 255, 0, 255],     # 0.60: zielony
            [255, 255, 0, 255],   # 0.80: Żółty
            [255, 0, 0, 255]      # 1.00: czerwień (Pik mocy sygnału)
        ], dtype=np.ubyte)
        
        custom_colormap = pg.ColorMap(pos, colors)
        self.image_item.setLookupTable(custom_colormap.getLookupTable())
        self.image_item.setLevels([0, config.AMP_DISPLAY_MAX])
        self.plot_waterfall.setYRange(0, config.NUM_SUBCARRIERS, padding=0)
        self.plot_waterfall.setXRange(0, config.HISTORY_LEN, padding=0)      
        self.plot_waterfall.setMouseEnabled(x=False, y=False)
        self.plot_waterfall.hideButtons()
        self.plot_waterfall.setLabel('left', 'Numer podnośnej')
        self.plot_waterfall.setLabel('bottom', 'Czas (Pakiety)')
        layout.addWidget(self.plot_waterfall)
        
        self.plot_var = pg.PlotWidget(title="Wariancja Amplitudy (Detektor Ruchu)")
        self.plot_var.setYRange(0, config.VAR_DISPLAY_MAX, padding=0)
        self.plot_var.setXRange(0, config.HISTORY_LEN, padding=0)
        self.plot_var.setMouseEnabled(x=False, y=False)
        self.plot_var.hideButtons()
        self.plot_var.setLabel('left', 'Wariancja')
        self.plot_var.setLabel('bottom', 'Czas (Pakiety)')
        self.plot_var.showGrid(x=True, y=True, alpha=0.3)
        self.curve_var = self.plot_var.plot(pen=pg.mkPen('r', width=2))
        layout.addWidget(self.plot_var)

    def update_plots(self):
        new_data = False
        latest_amp = None
        
        max_items_per_tick = config.PLOT_MAX_ITEMS_PER_TICK
        processed_items = 0
        
        while not self.data_queue.empty() and processed_items < max_items_per_tick:
            try:
                # Odbieramy obiekt CSIFrame wygenerowany przez SerialCSIReader
                frame = self.data_queue.get_nowait()
                latest_amp = frame.amplitudes
                
                # Zabezpieczenie przed niepełnymi ramkami (wymuszamy dokładnie NUM_SUBCARRIERS)
                if len(latest_amp) < config.NUM_SUBCARRIERS:
                    temp = np.zeros(config.NUM_SUBCARRIERS)
                    temp[:len(latest_amp)] = latest_amp
                    latest_amp = temp
                elif len(latest_amp) > config.NUM_SUBCARRIERS:
                    latest_amp = latest_amp[:config.NUM_SUBCARRIERS]
                
                self.history = np.roll(self.history, -1, axis=0)
                self.history[-1] = latest_amp
                
                current_variance = np.mean(
                    np.var(self.history[-config.VARIANCE_WINDOW:, :], axis=0)
                )
                self.var_history = np.roll(self.var_history, -1)
                self.var_history[-1] = current_variance
                new_data = True
                processed_items += 1
                
                # ===============================================
                # PREDYKCJA AI (NA ŻYWO)
                # ===============================================
                if self.model_loaded:
                    raw_pred = self.classifier.predict_frame(frame)
                    predykcja = self.motion.update(raw_pred)
                    
                    if predykcja == 1:
                        self.status_label.setText("🚨 STAN: RUCH WYKRYTY! 🚨")
                        self.status_label.setStyleSheet("font-size: 26px; font-weight: bold; background-color: #ffcccc; color: #cc0000;")
                        # Usunięto powiadomienia pulpitowe
                    else:
                        self.status_label.setText("✅ STAN: BRAK RUCHU")
                        self.status_label.setStyleSheet("font-size: 26px; font-weight: bold; background-color: #ccffcc; color: #008800;")
                    self._prev_motion_state = predykcja
                        
            except queue.Empty:
                break
                
        if new_data and latest_amp is not None:
            self.curve_amp.setData(latest_amp)
            self.image_item.setImage(self.history, autoLevels=False)
            self.curve_var.setData(self.var_history)
            
            y_max = max(config.VAR_Y_FLOOR, np.max(self.var_history) * 1.15)
            self.plot_var.setYRange(0, y_max, padding=0)
    
    def closeEvent(self, event):
        print("Zamykanie aplikacji...")
        self.timer.stop()
        event.accept()


if __name__ == '__main__':
    app = QtWidgets.QApplication(sys.argv)
    
    # 1. Okno wyboru portu
    dialog = PortSelectionDialog()
    if dialog.exec_() == QtWidgets.QDialog.Accepted and dialog.selected_port:
        PORT = dialog.selected_port
    else:
        sys.exit(0)
        
    # 2. Przygotowanie kolejki i mechanizmu odczytu w tle
    data_queue = queue.Queue(maxsize=config.DATA_QUEUE_SIZE)
    
    # Tworzenie zapisywacza do folderu data/recordings/
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = config.RECORDINGS_DIR / f"csi_live_{timestamp_str}.csv"
    csv_writer = CSVWriter(file_path)

    # Funkcja wywoływana przy każdej nowej odebranej ramce z COM
    def on_new_frame(frame: CSIFrame):
        # Zabezpieczenie przed błędną długością podnośnych z portu COM
        if len(frame.amplitudes) < config.NUM_SUBCARRIERS:
            temp = np.zeros(config.NUM_SUBCARRIERS, dtype=np.float32)
            temp[:len(frame.amplitudes)] = frame.amplitudes
            frame.amplitudes = temp
        elif len(frame.amplitudes) > config.NUM_SUBCARRIERS:
            frame.amplitudes = frame.amplitudes[:config.NUM_SUBCARRIERS]

        csv_writer.write_frame(frame)
        data_queue.put(frame)

    # Uruchomienie Twojego oryginalnego czytnika sprzętowego z modułu acquisition
    reader = SerialCSIReader(PORT, on_frame=on_new_frame)
    reader.start()
    
    # 3. Uruchomienie interfejsu graficznego
    window = CSIDashboard(data_queue, f"Detektor CSI AI - {PORT}")
    window.show()
    
    exit_code = app.exec_()
    
    # 4. Bezpieczne zamknięcie zasobów
    reader.stop()
    csv_writer.close()
    sys.exit(exit_code)
