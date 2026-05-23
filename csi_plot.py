import serial
import serial.tools.list_ports
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import threading
from collections import deque
import sys
import time

# ==============================================================================
# KONFIGURACJA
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
latest_data = deque(maxlen=1)
is_running = True

# ==============================================================================
# INICJALIZACJA PORTU SZEREGOWEGO
# ==============================================================================
try:
    ser = serial.Serial(PORT, BAUD_RATE, timeout=0.1)
    print(f"[INFO] Połączono z {PORT} przy prędkości {BAUD_RATE} bps.")
except Exception as e:
    print(f"[ERROR] Błąd otwarcia portu: {e}")
    sys.exit(1)

# ==============================================================================
# WĄTEK TŁA: ODCZYT DANYCH Z UART
# ==============================================================================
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
                
                # Walidacja wstępna - minimum 5 elementów nagłówka
                if len(parts) < 5:
                    continue
                
                csi_len = int(parts[4])
                
                # Rygorystyczna walidacja struktury: Nagłówek (5) + Dane CSI (csi_len)
                if len(parts) < 5 + csi_len:
                    continue 
                
                # Ekstrakcja surowych danych i konwersja na liczby całkowite
                csi_raw = np.array(parts[5:5+csi_len], dtype=int)
                
                # Filtracja anomalii (dane CSI to liczby 8-bitowe ze znakiem)
                if np.any(csi_raw > 127) or np.any(csi_raw < -128):
                    continue
                
                # Format danych z ESP32: [Urojona1, Rzeczywista1, Urojona2, Rzeczywista2, ...]
                imaginary = csi_raw[0::2]
                real = csi_raw[1::2]
                
                # Obliczanie amplitudy sygnału: A = sqrt(Re^2 + Im^2)
                amplitude = np.sqrt(real.astype(float)**2 + imaginary.astype(float)**2)
                
                # Wrzucenie najświeższych obliczeń do kolejki (nadpisuje poprzednie)
                latest_data.append(amplitude)
                
            except Exception as e:
                # W przypadku sporadycznego błędu formatowania, ignorujemy ramkę
                pass
        else:
            # Krótkie uśpienie wątku, aby nie obciążać procesora na 100% (odciąża rdzeń)
            time.sleep(0.001)

# Uruchomienie wątku w trybie daemon (zostanie zabity automatycznie przy wyjściu z aplikacji)
read_thread = threading.Thread(target=serial_reader, daemon=True)
read_thread.start()

# ==============================================================================
# WĄTEK GŁÓWNY: PRZYGOTOWANIE I AKTUALIZACJA WYKRESU GUI
# ==============================================================================
fig, ax = plt.subplots(figsize=(10, 6))
x_data = np.arange(NUM_SUBCARRIERS) 
line, = ax.plot(x_data, np.zeros(NUM_SUBCARRIERS), '-', color='b', linewidth=2)

ax.set_ylim(0, 150)
ax.set_xlim(0, NUM_SUBCARRIERS - 1)
ax.set_title("Analiza CSI w czasie rzeczywistym (Amplituda)", fontsize=14, fontweight='bold')
ax.set_xlabel("Indeks podnośnej (Subcarrier Index)", fontsize=12)
ax.set_ylabel("Amplituda sygnału", fontsize=12)
ax.grid(True, linestyle='--', alpha=0.7)

def update(frame):
    # Jeśli w kolejce są nowe dane, zaktualizuj wykres
    if latest_data:
        amplitude = latest_data[0]
        plot_len = min(len(amplitude), NUM_SUBCARRIERS)
        
        y_data = np.zeros(NUM_SUBCARRIERS)
        y_data[:plot_len] = amplitude[:plot_len]
        line.set_ydata(y_data)
        
    return line,

# Funkcja wywoływana przy zamykaniu okna wykresu
def on_close(event):
    global is_running
    print("\n[INFO] Zamykanie aplikacji...")
    is_running = False
    
fig.canvas.mpl_connect('close_event', on_close)

# Uruchomienie animacji odświeżanej co 50 ms (20 FPS)
ani = animation.FuncAnimation(fig, update, interval=50, blit=True, cache_frame_data=False)

try:
    plt.tight_layout()
    plt.show()
except KeyboardInterrupt:
    is_running = False
finally:
    # Upewniamy się, że port szeregowy zostaje zwolniony
    is_running = False
    read_thread.join(timeout=1.0)
    if ser.is_open:
        ser.close()
    print("[INFO] Port szeregowy zamknięty. Program zakończony.")