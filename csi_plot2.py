import serial
import serial.tools.list_ports
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import threading
from collections import deque
import time
import csv
import sys
from datetime import datetime

# Konfiguracja
BAUD_RATE = 921600
NUM_SUBCARRIERS = 64

latest_data = deque(maxlen=1)
is_running = True

def get_port():
    ports = serial.tools.list_ports.comports()
    if not ports:
        print("Brak portów COM. Podłącz sprzęt.")
        sys.exit(1)

    if len(ports) == 1:
        print(f"Znaleziono {ports[0].device}. Łączę automatycznie...")
        return ports[0].device

    print("Dostępne porty:")
    for i, p in enumerate(ports):
        print(f"{i}: {p.device} ({p.description})")
        
    choice = input("Wybierz port (np. 0, 1...): ")
    return ports[int(choice)].device

PORT = get_port()

# Inicjalizacja CSV
csv_filename = f"csi_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
try:
    csv_file = open(csv_filename, 'w', newline='')
    csv_writer = csv.writer(csv_file)
    csv_writer.writerow(['Timestamp_us', 'RSSI', 'MAC'] + [f'Sub_{i}' for i in range(NUM_SUBCARRIERS)])
    print(f"Loguję do: {csv_filename}")
except Exception as e:
    print(f"Błąd CSV: {e}")
    sys.exit(1)

# Połączenie UART
try:
    ser = serial.Serial(PORT, BAUD_RATE, timeout=0.1)
except Exception as e:
    print(f"Błąd portu {PORT}: {e}")
    csv_file.close()
    sys.exit(1)

def serial_reader():
    global is_running
    while is_running:
        if ser.in_waiting:
            try:
                line = ser.readline().decode('utf-8', errors='ignore').strip()
                if not line.startswith("CSI,"):
                    continue
                    
                parts = line.split(',')
                if len(parts) < 5:
                    continue
                
                esp_timestamp, rssi, mac_addr = parts[1], parts[2], parts[3]
                csi_len = int(parts[4])
                
                if len(parts) < 5 + csi_len:
                    continue 
                
                csi_raw = np.array(parts[5:5+csi_len], dtype=int)
                
                # Ignoruj ewidentne śmieci z bufora
                if np.any(csi_raw > 127) or np.any(csi_raw < -128):
                    continue
                
                # Wyciągnięcie Re i Im, liczenie amplitudy
                imaginary = csi_raw[0::2]
                real = csi_raw[1::2]
                amplitude = np.sqrt(real.astype(float)**2 + imaginary.astype(float)**2)
                
                amp_list = np.round(amplitude, 2).tolist()
                
                # Pilnowanie stałego rozmiaru wektora (64)
                if len(amp_list) > NUM_SUBCARRIERS:
                    amp_list = amp_list[:NUM_SUBCARRIERS]
                elif len(amp_list) < NUM_SUBCARRIERS:
                    amp_list.extend([0.0] * (NUM_SUBCARRIERS - len(amp_list)))

                csv_writer.writerow([esp_timestamp, rssi, mac_addr] + amp_list)
                latest_data.append(amplitude)
                
            except Exception:
                pass # Olewamy pojedyncze błędy parsowania
        else:
            time.sleep(0.001)

# Start wątku czytającego
thread = threading.Thread(target=serial_reader, daemon=True)
thread.start()

# GUI Matplotlib
fig, ax = plt.subplots(figsize=(10, 6))
line, = ax.plot(np.arange(NUM_SUBCARRIERS), np.zeros(NUM_SUBCARRIERS), 'b-', lw=2)

ax.set_ylim(0, 150)
ax.set_xlim(0, NUM_SUBCARRIERS - 1)
ax.set_title("CSI na żywo")
ax.set_xlabel("Podnośna")
ax.set_ylabel("Amplituda")
ax.grid(True, ls='--', alpha=0.7)

def update(frame):
    if latest_data:
        amp = latest_data[0]
        plot_len = min(len(amp), NUM_SUBCARRIERS)
        y = np.zeros(NUM_SUBCARRIERS)
        y[:plot_len] = amp[:plot_len]
        line.set_ydata(y)
    return line,

def on_close(event):
    global is_running
    is_running = False

fig.canvas.mpl_connect('close_event', on_close)
ani = animation.FuncAnimation(fig, update, interval=50, blit=True, cache_frame_data=False)

try:
    plt.tight_layout()
    plt.show()
except KeyboardInterrupt:
    is_running = False
finally:
    # Sprzątanie przy wyjściu
    is_running = False
    thread.join(timeout=1.0)
    if ser.is_open: ser.close()
    if not csv_file.closed: csv_file.close()
    print("Koniec. Zapisano dane i zwolniono port.")
