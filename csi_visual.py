import serial
import serial.tools.list_ports
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import threading
import time
import csv
import sys

# ==============================================================================
# USTAWIENIA
# ==============================================================================
BAUDRATE = 921600       # Musi zgadzać się z nadajnikiem/odbiornikiem
SUBCARRIERS = 64        # Całkowita ilość podnośnych sprzętowych (ESP32)
HISTORY_LEN = 100       # Ostatnie 100 pakietów na heatmapie

# --- FILTRACJA PODNOŚNYCH ---
# Definiujemy indeksy "martwych" podnośnych na podstawie fizyki sygnału OFDM:
# - Środek pasma (DC + przyległe): zazwyczaj indeksy od 27 do 37
# - Pasma ochronne (Guard bands): krawędzie 0, 1, 2 oraz 61, 62, 63
NULL_INDICES = [0, 1, 2] + list(range(27, 38)) + [61, 62, 63]

# Obliczamy tylko TE podnośne, które chcemy analizować i zapisać
ACTIVE_INDICES = [i for i in range(SUBCARRIERS) if i not in NULL_INDICES]
NUM_ACTIVE = len(ACTIVE_INDICES) # Powinno wyjść około 48 użytecznych podnośnych

# ==============================================================================
# ZMIENNE GLOBALNE I BLOKADY (DLA CZASU RZECZYWISTEGO)
# ==============================================================================
data_lock = threading.Lock()
heatmap_data = np.zeros((NUM_ACTIVE, HISTORY_LEN))
current_amplitudes = np.zeros(NUM_ACTIVE)
csv_history = []
is_running = True

def select_port():
    """Interaktywny wybór portu COM."""
    ports = serial.tools.list_ports.comports()
    if not ports:
        print("[BŁĄD] Nie znaleziono żadnych portów COM. Podłącz ESP32!")
        return None
        
    print("Dostępne porty COM:")
    for i, port in enumerate(ports):
        print(f"[{i}] {port.device} - {port.description}")
        
    try:
        idx = int(input("Wybierz numer portu (np. 0): "))
        if 0 <= idx < len(ports):
            return ports[idx].device
        else:
            print("[BŁĄD] Nieprawidłowy numer.")
            return None
    except ValueError:
        print("[BŁĄD] Podano nieprawidłowy format.")
        return None

def serial_thread_func(port_name):
    """Wątek działający w tle - non-stop czyta dane z USB bez blokowania GUI."""
    global current_amplitudes, heatmap_data, csv_history, is_running
    
    try:
        ser = serial.Serial(port_name, BAUDRATE, timeout=0.1)
        print(f"\n[INFO] Połączono z {port_name} ({BAUDRATE} bps). Nasłuchiwanie w czasie rzeczywistym...")
        print(f"[INFO] Filtrowanie włączone. Zapisuję {NUM_ACTIVE} z 64 podnośnych.")
    except Exception as e:
        print(f"\n[BŁĄD] Nie można otworzyć portu {port_name}: {e}")
        is_running = False
        return

    while is_running:
        try:
            if ser.in_waiting > 8192:
                ser.reset_input_buffer()

            line = ser.readline().decode('utf-8', errors='ignore').strip()
            
            if line.startswith("CSI"):
                parts = line.split(',')
                if len(parts) > 5:
                    timestamp = parts[1]
                    rssi = parts[2]
                    mac = parts[3]
                    
                    # Parsowanie surowych danych I/Q
                    csi_raw = [int(x) for x in parts[5:]]
                    limit = min(len(csi_raw), SUBCARRIERS * 2)
                    raw_amps = np.zeros(SUBCARRIERS)
                    
                    # Wyliczenie amplitudy: sqrt(I^2 + Q^2) dla wszystkich 64
                    for i in range(0, limit, 2):
                        I = csi_raw[i]
                        Q = csi_raw[i+1]
                        raw_amps[i // 2] = np.sqrt(I**2 + Q**2)
                    
                    # WYCIĘCIE TYLKO AKTYWNYCH PODNOŚNYCH
                    filtered_amps = raw_amps[ACTIVE_INDICES]
                    
                    # --- BEZPIECZNA AKTUALIZACJA DANYCH GUI ---
                    with data_lock:
                        current_amplitudes = filtered_amps
                        heatmap_data = np.roll(heatmap_data, -1, axis=1)
                        heatmap_data[:, -1] = filtered_amps
                    
                    # Zapis do historii CSV (Tylko odfiltrowane podnośne)
                    csv_history.append([timestamp, rssi, mac] + filtered_amps.tolist())
                    
        except Exception:
            pass
            
    if 'ser' in locals() and ser.is_open:
        ser.close()
    print("[INFO] Port szeregowy zamknięty.")

def save_to_csv():
    """Eksportuje przefiltrowane dane do pliku po zakończeniu działania aplikacji."""
    if not csv_history:
        print("[INFO] Brak danych do zapisania w CSV.")
        return
        
    filename = f"csi_history_filtered_{int(time.time())}.csv"
    print(f"\n[INFO] Zapisuję {len(csv_history)} pakietów do {filename}...")
    
    try:
        with open(filename, mode='w', newline='') as file:
            writer = csv.writer(file)
            # Nagłówki zawierają oryginalne indeksy podnośnych (np. Sub_3, Sub_4...)
            headers = ["Timestamp(us)", "RSSI", "MAC"] + [f"Sub_{i}" for i in ACTIVE_INDICES]
            writer.writerow(headers)
            writer.writerows(csv_history)
        print(f"[SUKCES] Dane zapisane. Gotowe do analizy.")
    except Exception as e:
        print(f"[BŁĄD] Zapis CSV nie powiódł się: {e}")

def main():
    global is_running
    
    port_name = select_port()
    if not port_name:
        sys.exit(1)

    thread = threading.Thread(target=serial_thread_func, args=(port_name,))
    thread.daemon = True
    thread.start()

    # --- KONFIGURACJA GUI (MATPLOTLIB) ---
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8))
    fig.canvas.manager.set_window_title('Projekt Wi-Fi Sensing - Przefiltrowane CSI')

    # Wykres 1: Linia
    line, = ax1.plot(range(NUM_ACTIVE), np.zeros(NUM_ACTIVE), color='blue', linewidth=2)
    ax1.set_title("Amplituda aktywnych podnośnych sygnału OFDM")
    ax1.set_xlabel("Kolejne aktywne podnośne (Pominięto strefy Guard i DC)")
    ax1.set_ylabel("Amplituda")
    ax1.set_xlim(0, NUM_ACTIVE - 1)
    ax1.set_ylim(0, 40)
    ax1.grid(True)

    # Wykres 2: Heatmapa
    im = ax2.imshow(heatmap_data, aspect='auto', cmap='viridis', origin='lower', vmin=0, vmax=40)
    ax2.set_title("Heatmapa wyczyszczonego CSI (Czas vs Aktywne Częstotliwości)")
    ax2.set_xlabel("Czas (Ostatnie 100 pakietów)")
    ax2.set_ylabel("Kolejne aktywne podnośne")
    fig.colorbar(im, ax=ax2, label="Amplituda")

    def update(frame):
        with data_lock:
            amps_copy = current_amplitudes.copy()
            heat_copy = heatmap_data.copy()

        line.set_ydata(amps_copy)
        
        # Używamy 98. percentyla - ignorujemy 2% najbardziej odstających "szpilek" szumu
        max_val = np.percentile(amps_copy, 98) if len(amps_copy) > 0 else 40        
        if max_val > ax1.get_ylim()[1] * 0.9:
            ax1.set_ylim(0, max_val * 1.2)
            im.set_clim(vmin=0, vmax=max_val * 1.2)
        elif max_val < ax1.get_ylim()[1] * 0.3 and ax1.get_ylim()[1] > 40:
            ax1.set_ylim(0, max(40, ax1.get_ylim()[1] * 0.9))
            im.set_clim(vmin=0, vmax=max(40, ax1.get_ylim()[1] * 0.9))

        im.set_array(heat_copy)
        return line, im

    ani = animation.FuncAnimation(fig, update, interval=30, blit=False, cache_frame_data=False)

    try:
        plt.tight_layout()
        plt.show() 
    except KeyboardInterrupt:
        pass
    finally:
        is_running = False
        print("\n[INFO] Zamykanie aplikacji...")
        thread.join(timeout=1.0)
        save_to_csv()

if __name__ == '__main__':
    main()