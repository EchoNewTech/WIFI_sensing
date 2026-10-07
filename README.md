# WIFI_sensing – detekcja obecności na bazie ESP32 CSI

System bezinwazyjnej detekcji ruchu człowieka w pomieszczeniu z wykorzystaniem **Channel State Information (CSI)** sieci Wi‑Fi.

Para mikrokontrolerów ESP32 wymienia pakiety ESP-NOW. Odbiornik zbiera wektor CSI, a aplikacja na PC analizuje zmiany amplitudy podnośnych.

---

## Architektura

```
ESP32-WROOM-32U (TX)  ──ESP-NOW──►  ESP32-S3 (RX)  ──USB Serial──►  PC (Python)
     ~20 Hz, kanał 13                 CSI + RSSI                    analiza / GUI
```

| Rola | Płytka | Zadanie |
|------|--------|---------|
| **Nadajnik** | ESP32-WROOM-32U | Ramki ESP-NOW 20 Hz, PHY 24M, bez power-save |
| **Odbiornik** | ESP32-S3 | CSI w trybie promiscuous, UART 921600 |
| **PC** | — | Wizualizacja, zapis CSV, detekcja ruchu |

---

## Struktura repozytorium (branche)

| Branch | Zawartość |
|--------|-----------|
| **main** | Aktualny stan (v4 + firmware ESP32) |
| **WS_v4** | CSI Studio z RSSI w UI, `VARIANCE_WINDOW = 20` |
| **WS_v3** | CSI Studio (live / odtwarzanie CSV / analiza offline) |
| **WS_v2** | Detekcja z profilem pustego pomieszczenia + modele ML |
| **WS_v1** | Pierwsza prosta analiza CSV |
| **firmwareANDinfo** | Firmware TX/RX + literatura / materiały |

### Którą wersję wybrać?

| Wersja | Branch | Podejście | Kiedy |
|--------|--------|-----------|--------|
| **v4** | `WS_v4` / `main` | Wariancja amplitudy + RSSI w GUI | Docelowa aplikacja do pomiarów i pracy |
| **v3** | `WS_v3` | Wariancja amplitudy, bez etykiety RSSI | Wcześniejsza wersja CSI Studio |
| **v2** | `WS_v2` | Profil pustego pokoju + ML | Eksperymenty z uczeniem |
| **v1** | `WS_v1` | Prosta analiza CSV | Historyczna |

```bash
# przełączenie na wybraną wersję
git checkout WS_v4
```

---

## Wymagania sprzętowe

1. **Nadajnik (TX):** ESP32-WROOM-32U  
   Zalecana zewnętrzna antena (U.FL).
2. **Odbiornik (RX):** ESP32-S3 (np. N8R2)  
   Więcej RAM, stabilniejszy CSI + UART 921600.

Oba urządzenia na **tym samym kanale** (domyślnie **13**).

---

## Firmware

Kody znajdują się na branchu `main` (oraz historycznie na `firmware` / `firmwareANDinfo`).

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

## Aplikacje Python

### v4 / main – CSI Studio (zalecane)

```bash
git checkout main   # lub WS_v4
pip install numpy pandas pyserial PyQt5 pyqtgraph matplotlib
python analize_rssi.py
```

Menu:
1. Port COM – pomiar na żywo + zapis CSV  
2. Odtwarzanie CSV – play / pauza / suwak  
3. Analiza offline – spektrogram + wariancja  

W dashboardzie: aktualne **RSSI** (kolorowy wskaźnik).

### v3 – CSI Studio (bez etykiety RSSI)

```bash
git checkout WS_v3
python analize.py
```

### v2 – profil pustego pomieszczenia

```bash
git checkout WS_v2
cd python
pip install -r requirements.txt
python main.py                  # nagranie / detekcja
python training/train_gui.py    # trening z nagrania empty
```

---

## Format danych CSV

| Timestamp_us | RSSI | MAC | Subcarrier_0 | … | Subcarrier_63 |
|--------------|------|-----|--------------|---|---------------|
| 1698234…     | -45  | …   | 12.4         | … | 8.2           |

- Amplitudy liczone z I/Q: `sqrt(I² + Q²)`
- RSSI służy do diagnostyki, **nie** do decyzji o ruchu
- Detekcja: wariancja amplitudy (v3/v4) albo odchylenie od profilu empty (v2)

---

## Parametry radiowe

| Parametr | Wartość |
|----------|---------|
| Częstotliwość pakietów | 20 Hz (50 ms) |
| Kanał | 13 (2,4 GHz) |
| PHY rate | 24 Mbps (stały) |
| Power-save | wyłączony |
| Baudrate RX → PC | 921600 |

---

## Szybki start (main / v4)

```bash
git clone <url-repozytorium>
cd WifiSensing
git checkout main

# firmware – PlatformIO: wgraj TX, potem RX (ustaw MAC-i)

pip install numpy pandas pyserial PyQt5 pyqtgraph matplotlib
python analize_rssi.py
```

1. Wybierz port COM odbiornika.  
2. Nagraj sekwencję.  
3. W menu wybierz analizę offline i wskaż zapisany CSV.

---

## Autor

Projekt w ramach pracy dyplomowej inżynierskiej  
**Politechnika Wrocławska** – Teleinformatyka (TIN)  
Temat: *Projekt i implementacja systemu detekcji obecności człowieka z wykorzystaniem analizy wektora CSI sieci bezprzewodowej.*
