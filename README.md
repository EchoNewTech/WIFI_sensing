# WIFI_sensing – detekcja obecności na bazie ESP32 CSI

System bezinwazyjnej detekcji ruchu człowieka w pomieszczeniu z wykorzystaniem **Channel State Information (CSI)** sieci Wi‑Fi.

Para mikrokontrolerów ESP32 wymienia pakiety ESP-NOW. Odbiornik zbiera wektor CSI, a aplikacja na PC (`api.py`) analizuje zmiany amplitudy podnośnych (wariancja w oknie przesuwnym).

---

## Architektura

```
ESP32-WROOM-32U (TX)  ──ESP-NOW──►  ESP32-S3 (RX)  ──USB Serial──►  PC (Python)
     ~20 Hz, kanał 13                 CSI + RSSI                    api.py (CSI Studio)
```

| Rola        | Płytka           | Zadanie                                      |
|-------------|------------------|----------------------------------------------|
| **Nadajnik** | ESP32-WROOM-32U | Ramki ESP-NOW 20 Hz, PHY 24M, bez power-save |
| **Odbiornik**| ESP32-S3         | CSI w trybie promiscuous, UART 921600        |
| **PC**      | —                | Wizualizacja, zapis CSV, detekcja ruchu      |

---

## Struktura repozytorium (zalecana)

```
WIFI_sensing/
├── README.md                 # ten plik
├── api.py                    # ← główna aplikacja (CSI Studio v4+)
├── requirements.txt
├── firmware/
│   ├── TX/                   # PlatformIO – nadajnik
│   └── RX/                   # PlatformIO – odbiornik
├── data/                     # nagrania CSV (tworzone automatycznie)
└── archive/                  # starsze wersje i materiały
    ├── wifi_sensing_v1/
    ├── wifi_sensing_v2/
    ├── wifi_sensing_v3/
    ├── wifi_sensing_v4/
    └── info/
```

Starsze wersje (`v1`–`v4`) oraz materiały z folderu `info` należy traktować jako **archiwum / testy**.  
Do codziennej pracy i analizy używaj wyłącznie **`api.py`** + firmware z katalogu głównego.

---

## Wymagania sprzętowe

1. **Nadajnik (TX):** ESP32-WROOM-32U  
   Zalecana zewnętrzna antena (U.FL).
2. **Odbiornik (RX):** ESP32-S3 (np. N8R2)  
   Więcej RAM, stabilniejszy CSI + UART 921600.

Oba urządzenia na **tym samym kanale** (domyślnie **13**).

---

## Firmware

Kody znajdują się w katalogu `firmware/`.

### PlatformIO

```
firmware/
├── TX/     → board: esp32dev
└── RX/     → board: esp32-s3-devkitc-1
```

### Konfiguracja

1. Wgraj **TX** na ESP32-WROOM-32U → odczytaj MAC z Serial (115200).
2. Wgraj **RX** na ESP32-S3.
3. Ustaw:
   - TX: `RECEIVER_MAC` = MAC odbiornika  
   - RX: `TARGET_MAC` = MAC nadajnika (gdy filtr MAC włączony)
4. Kanał: `WIFI_CHANNEL = 13` (oba).
5. TX: `WIFI_PS_NONE`, PHY rate 24M.

---

## Aplikacja Python – CSI Studio (`api.py`)

Jedna aplikacja do:

- odczytu na żywo z portu COM + automatycznego zapisu CSV,
- odtwarzania nagranych plików CSV (play / pauza / stop / ±1 / suwak),
- analizy offline (pełny spektrogram + wariancja amplitudy).

### Instalacja zależności

```bash
pip install numpy pandas pyserial PyQt5 pyqtgraph matplotlib
```

### Uruchomienie

```bash
python api.py
```

### Menu

1. **Port COM** – pomiar na żywo + zapis CSV  
2. **Odtwarzanie CSV** – play / pauza / suwak  
3. **Analiza offline** – spektrogram + wariancja  

W dashboardzie wyświetlane jest aktualne **RSSI** (kolorowy wskaźnik).

Detekcja ruchu opiera się na **wariancji amplitudy** w oknie przesuwnym (`VARIANCE_WINDOW = 20`). Brak uczenia maszynowego.

---

## Format danych CSV

| Timestamp_us | RSSI | MAC | Subcarrier_0 | … | Subcarrier_63 |
|--------------|------|-----|--------------|---|---------------|
| 1698234…     | -45  | …   | 12.4         | … | 8.2           |

- Amplitudy liczone z I/Q: `sqrt(I² + Q²)`
- RSSI służy do diagnostyki, **nie** do decyzji o ruchu
- Detekcja: wariancja amplitudy w oknie czasowym

---

## Parametry radiowe

| Parametr               | Wartość          |
|------------------------|------------------|
| Częstotliwość pakietów | 20 Hz (50 ms)    |
| Kanał                  | 13 (2,4 GHz)     |
| PHY rate               | 24 Mbps (stały)  |
| Power-save             | wyłączony        |
| Baudrate RX → PC       | 921600           |

---

## Szybki start

```bash
git clone https://github.com/EchoNewTech/WIFI_sensing.git
cd WIFI_sensing

# 1. Firmware – PlatformIO: wgraj TX, potem RX (ustaw MAC-i)

# 2. Zależności i uruchomienie
pip install numpy pandas pyserial PyQt5 pyqtgraph matplotlib
python api.py
```

1. Wybierz port COM odbiornika.  
2. Nagraj sekwencję.  
3. W menu wybierz analizę offline i wskaż zapisany CSV.

---

## Archiwum starszych wersji

| Folder / plik              | Opis                                      | Status      |
|----------------------------|-------------------------------------------|-------------|
| `archive/wifi_sensing_v1/` | Prosta analiza CSV                        | historyczna |
| `archive/wifi_sensing_v2/` | Profil pustego pokoju + modele ML         | eksperyment |
| `archive/wifi_sensing_v3/` | CSI Studio (bez etykiety RSSI)            | poprzednia  |
| `archive/wifi_sensing_v4/` | CSI Studio z RSSI, VARIANCE_WINDOW = 20   | poprzednia  |
| `archive/info/`            | Materiały, literatura, opis tematu        | archiwum    |

Szczegółowe dokumentacje poszczególnych wersji znajdują się w plikach `v1.md`, `v3.md`, `v4.md` oraz `README.md` / `README_EXTENDED.md` w odpowiednich podkatalogach archiwum.

---

## Autor

Projekt w ramach pracy dyplomowej inżynierskiej  
**Politechnika Wrocławska** – Teleinformatyka (TIN)  

Temat: *Projekt i implementacja systemu detekcji obecności człowieka z wykorzystaniem analizy wektora CSI sieci bezprzewodowej.*
