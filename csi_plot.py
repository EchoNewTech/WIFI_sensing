import serial
import serial.tools.list_ports
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import threading
from collections import deque
import sys
import time
import csv
from datetime import datetime

# KONFIGURACJA
<<<<<<< HEAD
# ==============================================================================
BAUD_RATE = 921600
NUM_SUBCARRIERS = 64 # Liczba podnośnych dla kanału 20MHz w 802.11n

def get_port():
    ports = serial.tools.list_ports.comports()
    if not ports:
        print("[ERROR] Nie znaleziono żadnych portów szeregowych. Upewnij się, że ESP32 jest podłączone.")
        sys.exit(1)

    print("Dostępne porty szeregowe:")
    for i, port in enumerate(ports):
        print(f"{i}: {port.device} - {port.description}")
    try:
        choice = input("Wybierz numer portu, do którego jest podłączone ESP32: ")
        if 0 <= int(choice) < len(ports):
            return ports[int(choice)].device
        else:
            raise ValueError
    except (IndexError, ValueError):
        print("[ERROR] Nieprawidłowy wybór portu.")
        sys.exit(1)
PORT = get_port()

# Kolejka o rozmiarze 1 - przechowuje tylko najnowszą, poprawną klatkę danych CSI
# Jest bezpieczna wielowątkowo (thread-safe)
=======
PORT = 'COM7'  # Zmień na swój port
BAUD_RATE = 921600
NUM_SUBCARRIERS = 64 # Liczba podnośnych dla kanału 20MHz w 802.11n

# Kolejka o rozmiarze 1 - przechowuje tylko najnowszą klatkę do rysowania wykresu
>>>>>>> d847cc5 (korekty)
latest_data = deque(maxlen=1)
is_running = True

# INICJALIZACJA PLIKU CSV DO BADAŃ
# Generujemy unikalną nazwę pliku z datą i godziną, aby eksperymenty się nie nadpisywały
timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
csv_filename = f"csi_{timestamp_str}.csv"

try:
    csv_file = open(csv_filename, mode='w', newline='')
    csv_writer = csv.writer(csv_file)
    
    # Tworzymy nagłówek CSV: Czas_ESP, RSSI, MAC, Podnosna_0, Podnosna_1, ..., Podnosna_63
    header = ['Timestamp_us', 'RSSI', 'MAC'] + [f'Subcarrier_{i}' for i in range(NUM_SUBCARRIERS)]
    csv_writer.writerow(header)
    print(f"[INFO] Rozpoczęto nagrywanie danych do pliku: {csv_filename}")
except Exception as e:
    print(f"[ERROR] Błąd podczas tworzenia pliku CSV: {e}")
    sys.exit(1)

# INICJALIZACJA PORTU SZEREGOWEGO
try:
    ser = serial.Serial(PORT, BAUD_RATE, timeout=0.1)
    print(f"[INFO] Połączono z {PORT} przy prędkości {BAUD_RATE} bps.")
except Exception as e:
    print(f"[ERROR] Błąd otwarcia portu: {e}")
    csv_file.close()
    sys.exit(1)

# WĄTEK TŁA: ODCZYT DANYCH Z UART I ZAPIS DO CSV
def serial_reader():
    global is_running
    print("[INFO] Wątek odczytu UART uruchomiony.")
    
    while is_running:
        if ser.in_waiting > 0:
            try:
                # Odczyt pojedynczej linii
                raw_line = ser.readline().decode('utf-8', errors='ignore').strip()
                
                # Ignoruj logi systemowe i puste linie
                if not raw_line.startswith("CSI,"):
                    continue
                    
                parts = raw_line.split(',')
                
                # Walidacja wstępna
                if len(parts) < 5:
                    continue
                
                esp_timestamp = parts[1]
                rssi = parts[2]
                mac_addr = parts[3]
                csi_len = int(parts[4])
                
                # Rygorystyczna walidacja struktury
                if len(parts) < 5 + csi_len:
                    continue 
                
                # Ekstrakcja surowych danych
                csi_raw = np.array(parts[5:5+csi_len], dtype=int)
                
                # Filtracja anomalii (dane CSI to liczby 8-bitowe ze znakiem)
                if np.any(csi_raw > 127) or np.any(csi_raw < -128):
                    continue
                
                # Format danych: [Urojona1, Rzeczywista1, Urojona2, Rzeczywista2, ...]
                imaginary = csi_raw[0::2]
                real = csi_raw[1::2]
                
                # Obliczanie amplitudy sygnału: A = sqrt(Re^2 + Im^2)
                amplitude = np.sqrt(real.astype(float)**2 + imaginary.astype(float)**2)
                
                # Zabezpieczenie długości wektora amplitudy (do równego zapisu w CSV)
                amp_list = np.round(amplitude, 2).tolist()
                if len(amp_list) > NUM_SUBCARRIERS:
                    amp_list = amp_list[:NUM_SUBCARRIERS]
                elif len(amp_list) < NUM_SUBCARRIERS:
                    amp_list.extend([0.0] * (NUM_SUBCARRIERS - len(amp_list)))

                # ZAPIS DO PLIKU CSV
                row = [esp_timestamp, rssi, mac_addr] + amp_list
                csv_writer.writerow(row)
                
                # Przekazanie do kolejki GUI
                latest_data.append(amplitude)
                
            except Exception as e:
                pass # Ignoruj pojedyncze uszkodzone ramki
        else:
            time.sleep(0.001)

read_thread = threading.Thread(target=serial_reader, daemon=True)
read_thread.start()

# GUI MATPLOTLIB
fig, ax = plt.subplots(figsize=(10, 6))
x_data = np.arange(NUM_SUBCARRIERS) 
line, = ax.plot(x_data, np.zeros(NUM_SUBCARRIERS), '-', color='b', linewidth=2)

ax.set_ylim(0, 150)
ax.set_xlim(0, NUM_SUBCARRIERS - 1)
ax.set_title(f"Analiza CSI na żywo (Nagrywanie do: {csv_filename})", fontsize=14, fontweight='bold')
ax.set_xlabel("Indeks podnośnej (Subcarrier Index)", fontsize=12)
ax.set_ylabel("Amplituda sygnału", fontsize=12)
ax.grid(True, linestyle='--', alpha=0.7)

def update(frame):
    if latest_data:
        amplitude = latest_data[0]
        plot_len = min(len(amplitude), NUM_SUBCARRIERS)
        
        y_data = np.zeros(NUM_SUBCARRIERS)
        y_data[:plot_len] = amplitude[:plot_len]
        line.set_ydata(y_data)
        
    return line,

def on_close(event):
    global is_running
    print("\n[INFO] Zamykanie aplikacji i zapisywanie pliku CSV...")
    is_running = False
    
fig.canvas.mpl_connect('close_event', on_close)

ani = animation.FuncAnimation(fig, update, interval=50, blit=True, cache_frame_data=False)

try:
    plt.tight_layout()
    plt.show()
except KeyboardInterrupt:
    is_running = False
finally:
    # Bezpieczne zamknięcie zasobów
    is_running = False
    read_thread.join(timeout=1.0)
    
    if ser.is_open:
        ser.close()
        
    if not csv_file.closed:
        csv_file.close()
        
    print(f"[INFO] Program zakończony. Plik z eksperymentem zapisany jako: {csv_filename}")