# Dokumentacja `api.py` – CSI Studio

Jedna aplikacja Python do pracy z danymi CSI z odbiornika ESP32-S3:

- odczyt na żywo z portu COM + automatyczny zapis CSV
- odtwarzanie nagranych plików CSV (play, pauza, stop, ±1, suwak)
- analiza offline (pełny spektrogram + wariancja amplitudy)
- powrót do menu głównego przyciskiem wstecz

Detekcja ruchu opiera się na **wariancji amplitudy** w przesuwnym oknie czasowym.  
Nie ma uczenia maszynowego.

---

## Wymagania

- Python 3.10+
- Odbiornik ESP32-S3 wysyłający linie w formacie:

```text
CSI,<timestamp_us>,<rssi>,<MAC>,<len>,<v0>,<v1>,...
```

- Biblioteki:

```bash
pip install numpy pandas pyserial PyQt5 pyqtgraph matplotlib
```

---

## Uruchomienie

```bash
python api.py
```

Po starcie pojawia się menu:

1. **Port COM (na żywo + zapis CSV)** – wybór portu odbiornika, pomiar i zapis  
2. **Odtwarzanie pliku CSV** – wczytanie wcześniejszego nagrania  
3. **Analiza offline (spektrogram + wariancja)** – pełny przegląd zapisanego pliku  

Nagrania CSV trafiają do folderu `data/` obok skryptu (folder tworzy się automatycznie).

---

## Tryby działania

### 1. Live (port COM)

- Odczyt ramek CSI z UART (921600 baud)
- Na żywo: amplituda podnośnych, spektrogram (historia), wariancja
- Równoległy zapis do `data/csi_YYYYMMDD_HHMMSS.csv`
- Wyświetlanie aktualnego **RSSI** (kolorowy wskaźnik)

### 2. Odtwarzanie CSV

- Sterowanie jak w odtwarzaczu wideo: Odtwarzaj / Pauza / Stop / ±1 pakiet / suwak
- Te same wykresy co w trybie live
- Po seek spektrogram i wariancja wypełniają się kontekstem wokół wybranej pozycji

### 3. Analiza offline

- Wczytanie całego pliku CSV
- Górny wykres: pełny spektrogram (czas × podnośne)
- Dolny wykres: wariancja amplitudy w czasie (detektor ruchu)

---

## Format CSV

| Kolumna                    | Opis                                              |
|----------------------------|---------------------------------------------------|
| Timestamp_us               | Znacznik czasu z ESP32 (µs)                       |
| RSSI                       | Siła sygnału [dBm] (diagnostyka, nie do detekcji) |
| MAC                        | Adres MAC źródła                                  |
| Subcarrier_0 … Subcarrier_63 | Amplitudy 64 podnośnych                         |

Amplitudy liczone są z surowych I/Q: `sqrt(I² + Q²)`.

---

## Parametry (początek pliku `api.py`)

```python
BAUD_RATE = 921600
NUM_SUBCARRIERS = 64
HISTORY_LEN = 100          # długość historii na spektrogramie live
PACKET_INTERVAL_S = 0.05   # założone 20 Hz przy odtwarzaniu
VARIANCE_WINDOW = 20       # okno wariancji (liczba pakietów)
```

Żeby wygładzić wykres wariancji, zwiększ `VARIANCE_WINDOW` (np. do 30–40).  
Żeby zwiększyć czułość – zmniejsz okno.

---

## Jak liczone jest CSI i ruch

1. Z linii serial brane są surowe wartości I/Q (`int8`).
2. Amplituda każdej podnośnej: `hypot(real, imag)`.
3. W trybie live / odtwarzania:
   - historia ostatnich `HISTORY_LEN` ramek → spektrogram
   - wariancja po podnośnych w oknie `VARIANCE_WINDOW` → wykres detektora
4. Wariancja liczona jest jako średnia wariancji po podnośnych w oknie przesuwnym.

RSSI jest zapisywane do CSV i pokazywane w UI, ale **nie wpływa** na decyzję o ruchu.

---

## Wskaźnik RSSI

W górnej części dashboardu:

| Zakres RSSI   | Kolor     | Interpretacja      |
|---------------|-----------|--------------------|
| ≥ −60 dBm     | zielony   | dobry sygnał       |
| ≥ −75 dBm     | pomarańczowy | średni          |
| < −75 dBm     | czerwony  | słaby sygnał       |

---

## Współpraca z firmware

Aplikacja zakłada:

- nadajnik ESP32 wysyła pakiety ESP-NOW ~20 Hz
- odbiornik ESP32-S3 w trybie promiscuous zbiera CSI i wysyła linie `CSI,...` przez Serial 921600
- opcjonalny filtr MAC po stronie RX (ustawiany w firmware)

Kody TX/RX powinny leżeć w katalogu `firmware/` projektu.

---

## Struktura po uruchomieniu

```
katalog_ze_skryptem/
├── api.py
├── README.md
└── data/
    └── csi_20261212_143022.csv   # przykładowe nagranie
```

---

## Typowy przebieg pracy

1. Wgraj firmware TX i RX, ustaw MAC-i i kanał 13.
2. Uruchom `python api.py` → tryb **1. Port COM**.
3. Nagraj sekwencję (pusty pokój, potem ruch).
4. Zamknij okno / wróć do menu.
5. Wybierz **3. Analiza offline** i wskaż zapisany CSV.
6. Obejrzyj spektrogram i przebieg wariancji.

---

## Uwagi

- Ciemny poziomy pas na spektrogramie (okolice środkowych podnośnych) to zwykle null subcarriers / prążek DC – normalne dla surowego CSI z ESP32.
- Przy starcie nagrania wariancja bywa wyższa (rozruch radia / pierwsze ramki).
- Aplikacja nie filtruje fazy i nie stosuje ML – tylko amplituda i jej wariancja w czasie.
- `api.py` jest aktualną, docelową wersją aplikacji (ewolucja z `analize_rssi.py` / v4).
