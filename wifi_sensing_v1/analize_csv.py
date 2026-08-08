import sys
import csv
import queue
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import serial
import serial.tools.list_ports
import pyqtgraph as pg
from pyqtgraph.Qt import QtWidgets, QtCore

BAUD_RATE = 921600
NUM_SUBCARRIERS = 64
HISTORY_LEN = 100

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


class CSIDataReader(threading.Thread):
    def __init__(self, port, baud_rate, data_queue):
        super().__init__(daemon=True)
        self.port = port
        self.baud_rate = baud_rate
        self.data_queue = data_queue
        self.running = True
        
    def run(self):
        BASE_DIR = Path(__file__).resolve().parent
        output_dir = BASE_DIR / "data"
        output_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = output_dir / f"csi_{timestamp}.csv"
        
        with open(filepath, mode='w', newline='') as csv_file:
            csv_writer = csv.writer(csv_file)
            csv_writer.writerow(['Timestamp_us', 'RSSI', 'MAC'] + [f'Subcarrier_{i}' for i in range(NUM_SUBCARRIERS)])
            
            try:
                # Otwieramy port szeregowy
                with serial.Serial(self.port, self.baud_rate, timeout=0.1) as ser:
                    while self.running:
                        line = ser.readline()
                        if not line:
                            continue
                            
                        raw_line = line.decode('utf-8', errors='ignore').strip()
                        if not raw_line.startswith("CSI,"):
                            continue
                            
                        parts = raw_line.split(',')
                        if len(parts) < 5:
                            continue
                        
                        try:
                            timestamp_val, rssi, mac, csi_len = parts[1:5]
                            csi_len = int(csi_len)
                            
                            if len(parts) < 5 + csi_len:
                                continue 
                            
                            raw_values = np.array(parts[5:5+csi_len], dtype=int)
                            if np.any(raw_values > 127) or np.any(raw_values < -128):
                                continue
                            
                            imaginary = raw_values[0::2]
                            real = raw_values[1::2]
                            amplitude = np.round(np.hypot(real, imaginary), 2)
                            
                            amp_list = amplitude[:NUM_SUBCARRIERS].tolist()
                            if len(amp_list) < NUM_SUBCARRIERS:
                                amp_list.extend([0.0] * (NUM_SUBCARRIERS - len(amp_list)))

                            csv_writer.writerow([timestamp_val, rssi, mac] + amp_list)
                            self.data_queue.put(np.array(amp_list))
                            
                        except ValueError:
                            continue
            except serial.SerialException as e:
                print(f"Błąd portu szeregowego: {e}")

    def stop(self):
        self.running = False


class CSIDashboard(QtWidgets.QMainWindow): 
    def __init__(self, data_queue, window_title="Dashboard CSI"):
        super().__init__()
        self.data_queue = data_queue
        
        self.setWindowTitle(window_title)
        self.resize(1000, 850)
        self.setStyleSheet("background-color: white; color: black;")
        
        central_widget = QtWidgets.QWidget()
        self.setCentralWidget(central_widget)
        layout = QtWidgets.QVBoxLayout(central_widget)
        
        pg.setConfigOption('background', 'w')
        pg.setConfigOption('foreground', 'k')
        
        self.setup_plots(layout)
        
        self.history = np.zeros((HISTORY_LEN, NUM_SUBCARRIERS))
        self.var_history = np.zeros(HISTORY_LEN)

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_plots)
        self.timer.start(30) 

    def setup_plots(self, layout):
        self.plot_amp = pg.PlotWidget(title="Amplituda Sygnału (Aktualny Pakiet)")
        self.plot_amp.setYRange(0, 45, padding=0)
        self.plot_amp.setXRange(0, NUM_SUBCARRIERS, padding=0)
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
        self.image_item.setLevels([0, 45])
        self.plot_waterfall.setYRange(0, NUM_SUBCARRIERS, padding=0) 
        self.plot_waterfall.setXRange(0, HISTORY_LEN, padding=0)       
        self.plot_waterfall.setMouseEnabled(x=False, y=False)
        self.plot_waterfall.hideButtons()
        self.plot_waterfall.setLabel('left', 'Numer podnośnej')
        self.plot_waterfall.setLabel('bottom', 'Czas (Pakiety)')
        layout.addWidget(self.plot_waterfall)
        
        self.plot_var = pg.PlotWidget(title="Wariancja Amplitudy (Detektor Ruchu)")
        self.plot_var.setYRange(0, 5.0, padding=0)
        self.plot_var.setXRange(0, HISTORY_LEN, padding=0)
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
            
            while not self.data_queue.empty():
                try:
                    latest_amp = self.data_queue.get_nowait()
                    self.history = np.roll(self.history, -1, axis=0)
                    self.history[-1] = latest_amp
                    
                    current_variance = np.mean(np.var(self.history[-10:, :], axis=0))
                    self.var_history = np.roll(self.var_history, -1)
                    self.var_history[-1] = current_variance
                    new_data = True
                except queue.Empty:
                    break
                    
            if new_data and latest_amp is not None:
                self.curve_amp.setData(latest_amp)
                self.image_item.setImage(self.history, autoLevels=False)
                self.curve_var.setData(self.var_history)
                
                y_max = max(15.0, np.max(self.var_history) * 1.15)
                self.plot_var.setYRange(0, y_max, padding=0)
    
    def closeEvent(self, event):
        print("Zamykanie aplikacji...")
        self.timer.stop()
        event.accept()

if __name__ == '__main__':
    app = QtWidgets.QApplication(sys.argv)
    
    # 1. Uruchomienie okna wyboru portu
    dialog = PortSelectionDialog()
    if dialog.exec_() == QtWidgets.QDialog.Accepted and dialog.selected_port:
        PORT = dialog.selected_port
    else:
        # Jeśli użytkownik zamknął okno krzyżykiem, kończymy program
        sys.exit(0)
        
    # 2. Uruchomienie głównej logiki po wybraniu portu
    data_queue = queue.Queue(maxsize=1000)
    reader_thread = CSIDataReader(PORT, BAUD_RATE, data_queue)
    reader_thread.start()
    
    window = CSIDashboard(data_queue, f"CSI Dashboard - {PORT}")
    window.show()
    
    exit_code = app.exec_()
    
    reader_thread.stop()
    sys.exit(exit_code)