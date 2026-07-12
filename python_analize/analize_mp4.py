import sys
import csv
import queue
import threading
import time
from datetime import datetime

import cv2
import numpy as np
import serial
import serial.tools.list_ports
import pyqtgraph as pg
from pyqtgraph.Qt import QtWidgets, QtCore, QtGui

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

class VideoWriterThread(threading.Thread):
    def __init__(self, filename, fps):
        super().__init__(daemon=True)
        self.filename = filename
        self.fps = fps
        self.frame_queue = queue.Queue(maxsize=30)
        self.writer = None
        self.running = True

    def run(self):
        while self.running or not self.frame_queue.empty():
            try:
                frame = self.frame_queue.get(timeout=0.5)
                if self.writer is None:
                    h, w, _ = frame.shape
                    fourcc = cv2.VideoWriter_fourcc(*'XVID')
                    self.writer = cv2.VideoWriter(self.filename, fourcc, self.fps, (w, h))
                self.writer.write(frame)
            except queue.Empty:
                continue

    def stop(self):
        self.running = False
        self.join()
        if self.writer:
            self.writer.release()

class CSIDataReader(threading.Thread):
    def __init__(self, port, baud_rate, data_queue):
        super().__init__(daemon=True)
        self.port = port
        self.baud_rate = baud_rate
        self.data_queue = data_queue
        self.running = True
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.csv_file = open(f"csi_{timestamp}.csv", mode='w', newline='')
        self.csv_writer = csv.writer(self.csv_file)
        self.csv_writer.writerow(['Timestamp_us', 'RSSI', 'MAC'] + [f'Subcarrier_{i}' for i in range(NUM_SUBCARRIERS)])

    def run(self):
        try:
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
                        timestamp, rssi, mac, csi_len = parts[1:5]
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

                        self.csv_writer.writerow([timestamp, rssi, mac] + amp_list)
                        self.data_queue.put(np.array(amp_list))
                        
                    except ValueError:
                        continue
        except serial.SerialException as e:
            print(f"Błąd portu szeregowego: {e}")
        finally:
            self.csv_file.close()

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

        self.record_fps = 10
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.video_thread = VideoWriterThread(f"csi_{timestamp}.avi", self.record_fps)
        self.video_thread.start()
        self.record_size = None
        
        self.record_timer = QtCore.QTimer()
        self.record_timer.timeout.connect(self.record_frame)
        self.record_timer.start(1000 // self.record_fps)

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
        self.image_item.setLookupTable(pg.colormap.get('viridis').getLookupTable())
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

    def record_frame(self):
        if self.video_thread.frame_queue.full():
            return

        image = self.grab().toImage().convertToFormat(QtGui.QImage.Format_RGB888)
        width, height = image.width(), image.height()
        
        ptr = image.constBits()
        ptr.setsize(image.byteCount())
        arr = np.array(ptr).reshape(height, width, 3)
        frame = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        
        if self.record_size is None:
            self.record_size = (width, height)
        elif (width, height) != self.record_size:
            frame = cv2.resize(frame, self.record_size)
            
        self.video_thread.frame_queue.put(frame)

    def closeEvent(self, event):
        print("Zamykanie aplikacji...")
        self.timer.stop()
        self.video_thread.stop()
        event.accept()

if __name__ == '__main__':
    app = QtWidgets.QApplication(sys.argv)
    
    PORT = find_serial_ports()
    if not PORT:
        sys.exit(1)
        
    data_queue = queue.Queue(maxsize=1000)
    reader_thread = CSIDataReader(PORT, BAUD_RATE, data_queue)
    reader_thread.start()
    
    window = CSIDashboard(data_queue, f"CSI Dashboard - {PORT}")
    window.show()
    
    exit_code = app.exec_()
    
    reader_thread.stop()
    sys.exit(exit_code)