import sys
import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtWidgets, QtCore
import serial
import serial.tools.list_ports
import threading
import queue
import csv
from datetime import datetime
import time

BAUD_RATE = 921600
NUM_SUBCARRIERS = 64
HISTORY_LEN = 100

def find_serial_ports():
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        return None

    for i, port in enumerate(ports):
        print(f"[{i}]: {port.device} - {port.description}")

    if len(ports) == 1:
        return ports[0].device
        
    while True:
        try:
            choice = int(input("Wybierz port (numer): "))
            if 0 <= choice < len(ports):
                return ports[choice].device
        except ValueError:
            pass

class CSIDataReader(threading.Thread):
    def __init__(self, port, baud_rate, data_queue):
        super().__init__()
        self.port = port
        self.baud_rate = baud_rate
        self.data_queue = data_queue
        self.running = True
        self.serial_conn = None
        
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.csv_filename = f"csi_{timestamp_str}.csv"
        self.csv_file = open(self.csv_filename, mode='w', newline='')
        self.csv_writer = csv.writer(self.csv_file)
        
        header = ['Timestamp_us', 'RSSI', 'MAC'] + [f'Subcarrier_{i}' for i in range(NUM_SUBCARRIERS)]
        self.csv_writer.writerow(header)

    def run(self):
        try:
            self.serial_conn = serial.Serial(self.port, self.baud_rate, timeout=1)
            while self.running:
                if self.serial_conn.in_waiting > 0:
                    raw_line = self.serial_conn.readline().decode('utf-8', errors='ignore').strip()
                    if not raw_line.startswith("CSI,"):
                        continue
                        
                    parts = raw_line.split(',')
                    if len(parts) < 5:
                        continue
                    
                    try:
                        esp_timestamp = parts[1]
                        rssi = parts[2]
                        mac_addr = parts[3]
                        csi_len = int(parts[4])
                        
                        if len(parts) < 5 + csi_len:
                            continue 
                        
                        raw_values = [x for x in parts[5:5+csi_len] if x.strip()]
                        if not raw_values:
                            continue
                            
                        csi_raw = np.array(raw_values, dtype=int)
                        if np.any(csi_raw > 127) or np.any(csi_raw < -128):
                            continue
                        
                        imaginary = csi_raw[0::2]
                        real = csi_raw[1::2]
                        amplitude = np.round(np.hypot(real, imaginary), 2)                         
                        amp_out = np.zeros(NUM_SUBCARRIERS)
                        limit = min(len(amplitude), NUM_SUBCARRIERS)
                        amp_out[:limit] = amplitude[:limit]
                        amp_list = amp_out.tolist()

                        row = [esp_timestamp, rssi, mac_addr] + amp_list
                        self.csv_writer.writerow(row)
                        self.csv_file.flush()
                        self.data_queue.put(np.array(amp_list))
                        
                    except ValueError:
                        continue
                else:
                    time.sleep(0.001)
        except Exception:
            pass

    def stop(self):
        self.running = False
        if self.csv_file and not self.csv_file.closed:
            self.csv_file.close()
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()

class CSIDashboard(QtWidgets.QMainWindow): 
    def __init__(self, data_queue, window_title="Dashboard CSI"):
        super().__init__()
        self.data_queue = data_queue
        
        self.setWindowTitle(window_title)
        self.resize(1000, 850)
        
        # Wymuszenie jasnego tła dla całego okna Qt
        self.setStyleSheet("background-color: white; color: black;")
        
        central_widget = QtWidgets.QWidget()
        self.setCentralWidget(central_widget)
        layout = QtWidgets.QVBoxLayout(central_widget)
        
        # Konfiguracja pyqtgraph na jasny motyw
        pg.setConfigOption('background', 'w') # 'w' = white
        pg.setConfigOption('foreground', 'k') # 'k' = black
        
        self.plot_amp = pg.PlotWidget(title="Amplituda Sygnału (Aktualny Pakiet)")
        self.plot_amp.setYRange(0, 45, padding=0)
        self.plot_amp.setXRange(0, NUM_SUBCARRIERS, padding=0)
        self.plot_amp.setMouseEnabled(x=False, y=False)
        self.plot_amp.hideButtons()
        self.plot_amp.setLabel('left', 'Amplituda')
        self.plot_amp.setLabel('bottom', 'Numer podnośnej')
        self.plot_amp.showGrid(x=True, y=True, alpha=0.3)
        # Zmiana z 'c' (cyan) na 'b' (niebieski) dla lepszego kontrastu na białym tle
        self.curve_amp = self.plot_amp.plot(pen=pg.mkPen('b', width=2))
        layout.addWidget(self.plot_amp)
        
        self.plot_waterfall = pg.PlotWidget(title="Spektrogram (Historia Kanału)")
        self.image_item = pg.ImageItem()
        self.plot_waterfall.addItem(self.image_item)
        
        colormap = pg.colormap.get('viridis')
        self.image_item.setLookupTable(colormap.getLookupTable())
        self.image_item.setLevels([0, 45])
        
        self.plot_waterfall.setYRange(0, NUM_SUBCARRIERS, padding=0) 
        self.plot_waterfall.setXRange(0, HISTORY_LEN, padding=0)       
        self.plot_waterfall.setMouseEnabled(x=False, y=False)
        self.plot_waterfall.hideButtons()
        self.plot_waterfall.setLabel('left', 'Numer podnośnej')
        self.plot_waterfall.setLabel('bottom', 'Czas (Pakiety)')
        layout.addWidget(self.plot_waterfall)
        
        self.plot_var = pg.PlotWidget(title="Wariancja Amplitudy (Detektor Ruchu)")
        self.max_var_seen = 5.0
        self.plot_var.setYRange(0, self.max_var_seen, padding=0)
        self.plot_var.setXRange(0, HISTORY_LEN, padding=0)
        self.plot_var.setMouseEnabled(x=False, y=False)
        self.plot_var.hideButtons()
        self.plot_var.setLabel('left', 'Wariancja')
        self.plot_var.setLabel('bottom', 'Czas (Pakiety)')
        self.plot_var.showGrid(x=True, y=True, alpha=0.3)
        self.curve_var = self.plot_var.plot(pen=pg.mkPen('r', width=2))
        layout.addWidget(self.plot_var)
        
        self.history = np.zeros((HISTORY_LEN, NUM_SUBCARRIERS))
        self.var_history = np.zeros(HISTORY_LEN)
        self.current_y_max = 5.0

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_plots)
        self.timer.start(30) 
        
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
            
            minimalne_y = 15.0 
            najwyzszy_pik = np.max(self.var_history) * 1.15
            stala_wartosc_y = max(minimalne_y, najwyzszy_pik)

            self.plot_var.setYRange(0, stala_wartosc_y, padding=0)

if __name__ == '__main__':
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(sys.argv)
        
    PORT = find_serial_ports()
    if not PORT:
        sys.exit(1)
        
    data_queue = queue.Queue(maxsize=1000)
    reader_thread = CSIDataReader(PORT, BAUD_RATE, data_queue)
    reader_thread.start()
    
    window = CSIDashboard(data_queue, f"CSI Dashboard - {PORT}")
    window.show()
    
    if hasattr(app, 'exec'):
        exit_code = app.exec()
    else:
        exit_code = app.exec_()
    
    reader_thread.stop()
    reader_thread.join(timeout=2.0)
    sys.exit(exit_code)