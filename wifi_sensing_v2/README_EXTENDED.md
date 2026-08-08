# WIFI_sensing — dokumentacja rozszerzona

Szczegółowy opis zasady działania, przepływu danych, cech, modelu i firmware.  
Szybki start i instrukcja użytkownika: [README.md](README.md).

---

## 1. Idea systemu

Wi‑Fi Sensing opiera się na tym, że **ruch w przestrzeni zmienia multipath** — czyli jak fale radiowe odbijają się od ścian, mebli i ciała człowieka. Te zmiany widać w **CSI (Channel State Information)**: zestawie zespolonych współczynników kanału dla kolejnych podnośnych OFDM.

Ten projekt:

- nie filtruje ani nie wygładza CSI,
- nie koryguje fazy,
- nie używa klasycznego supervised learning z etykietami „ruch / brak ruchu”,
- uczy się **wyłącznie profilu pustego pomieszczenia**.

Konsekwencja: wszystko, co istotnie odbiega od „pustki”, jest klasyfikowane jako ruch. To prosty, interpretowalny detektor anomalii w przestrzeni cech CSI.

---

## 2. Architektura end-to-end

```
┌─────────────┐     ESP-NOW      ┌─────────────┐    USB Serial     ┌──────────────────┐
│  ESP32-TX   │ ───────────────► │  ESP32-RX   │ ────────────────► │  PC (Python)     │
│  ~20 Hz     │   pakiety Wi‑Fi  │  CSI callback│   linie CSI,...   │                  │
│  kanał 13   │                  │  → kolejka   │   921600 baud     │  SerialCSIReader │
└─────────────┘                  │  → Serial    │                   └────────┬─────────┘
                                 └─────────────┘                            │
                                                                            ▼
                                                              ┌─────────────────────────┐
                                                              │ CSIFrame                │
                                                              │ timestamp, rssi, amps[] │
                                                              └────────────┬────────────┘
                                                     ┌─────────────────────┼─────────────────────┐
                                                     ▼                     ▼                     ▼
                                               CSVWriter            feature vector        GUI / wykresy
                                               (nagranie)           BaselineClassifier    (amplituda,
                                                                          │               spektrogram,
                                                                          ▼               wariancja)
                                                                   raw 0/1
                                                                          │
                                                                          ▼
                                                                   MotionDebouncer
                                                                          │
                                                                          ▼
                                                                   status RUCH / BRAK
```

### Role modułów Python

| Moduł | Odpowiedzialność |
|-------|------------------|
| `acquisition/serial_reader.py` | Odczyt serial, parse `CSI,...`, I/Q → amplitudy, CSV R/W |
| `features/extractor.py` | Budowa wektora cech z jednej ramki / całego nagrania |
| `models/baseline.py` | Trening profilu empty, próg, predykcja odległości |
| `motion_state.py` | Stabilizacja stanu (debounce asymetryczny) |
| `training/train.py` | Pipeline: CSV empty → `baseline.pkl` + summary JSON |
| `training/train_gui.py` | GUI do wyboru pliku i uruchomienia treningu |
| `main.py` | Wybór COM, nagranie, dashboard PyQt, detekcja online |
| `config.py` | Ścieżki, baud, podnośne, percentyl, debounce, skalowanie wykresów |

W katalogu `models/` leżą też eksperymentalne / legacy warianty (`rule_based`, `random_forest`, `lstm_model`). **Ścieżka produkcyjna w `main.py` używa wyłącznie `BaselineClassifier`.**

---

## 3. Firmware

### 3.1 Nadajnik (`firmware/TX.cpp`)

- Tryb Wi‑Fi STA + ESP-NOW.
- Wysyła krótkie pakiety do `RECEIVER_MAC` z częstotliwością ok. **20 Hz** (`vTaskDelayUntil` 50 ms).
- Kanał ustawiany jawnie (`WIFI_CHANNEL`, domyślnie 13).
- Wyłączone power-save (`WIFI_PS_NONE`) — ważne dla ciągłości ruchu.
- PHY rate zablokowany (`WIFI_PHY_RATE_24M`), żeby CSI było bardziej powtarzalne.
- Statystyki TX (OK / FAIL / queue full) co 1000 pakietów na Serial 115200.

### 3.2 Odbiornik (`firmware/RX.cpp`)

- Włącza CSI (`esp_wifi_set_csi`) i rejestruje callback.
- Opcjonalny filtr MAC (`USE_MAC_FILTER` + `TARGET_MAC`) — ignoruje obce nadajniki.
- Callback wrzuca pakiet do kolejki FreeRTOS (nie drukuje w ISR).
- Osobne zadanie składa linię tekstową w buforze RAM i wysyła ją na Serial **921600**.

### 3.3 Format linii serial

```
CSI,<timestamp_us>,<rssi>,<AA:BB:CC:DD:EE:FF>,<len>,<v0>,<v1>,...,<v{len-1}>
```

Wartości `v*` to surowe próbki I/Q jako `int8` naprzemiennie. Python oczekuje zakresu [-128, 127]; poza tym ramka jest odrzucana.

---

## 4. Akwizycja na PC

### 4.1 `CSIFrame`

```text
timestamp_us : int
rssi         : int
amplitudes   : float32[num_subcarriers]
```

### 4.2 Parsowanie (`SerialCSIReader`)

1. Czyta linie z COM w wątku daemon.
2. Odrzuca linie nie zaczynające się od `CSI,`.
3. Bierze `csi_len` wartości raw.
4. Dzieli na imaginary (parzyste indeksy) i real (nieparzyste).
5. Liczy amplitudy: `hypot(real, imag)`, zaokrąglenie do 2 miejsc.
6. Wywołuje `on_frame(frame)` — w `main.py` to zapis CSV + wrzucenie do kolejki GUI.

### 4.3 CSV

Nagłówek generowany przez `config.csv_header()`:

```text
timestamp_us,rssi,amp_0,...,amp_{N-1}
```

`CSVReader.load()` wymusza zgodność nagłówka — inne formaty są odrzucane. Dzięki temu trening i live używają tego samego schematu.

Domyślnie `NUM_SUBCARRIERS = 64` (HT20). Dla HT40 ustaw 128 w `config.py` i upewnij się, że firmware faktycznie dostarcza tyle podnośnych po konwersji I/Q→amp.

---

## 5. Ekstrakcja cech

Plik: `python/features/extractor.py`.

Zasada: **bez preprocessingu**. Cechy są liczone bezpośrednio na amplitudach.

Dla ramki `i`:

| Blok | Opis | Wymiar (przy 64 SC) |
|------|------|---------------------|
| `amps` | Amplitudy podnośnych | 64 |
| `diffs` | `amps[i] - amps[i-1]` (dla pierwszej ramki: zera) | 64 |
| `energy` | `sum(amps²)` | 1 |
| `std` | odchylenie std amplitud w ramce | 1 |
| `var` | wariancja amplitud w ramce | 1 |
| `rssi` | RSSI z firmware | 1 |

**Łącznie: 132 cechy** przy 64 podnośnych.

`diffs` wnoszą informację o **zmianie czasowej** — ruch często widać jako skoki między kolejnymi ramkami, nawet gdy absolutny kształt spektrum wygląda „normalnie”.

Wariancja na wykresie w GUI (`VARIANCE_WINDOW`) jest **tylko podglądem**; klasyfikator używa własnego wektora cech, nie tej krzywej.

---

## 6. Model baseline (detektor anomalii)

Plik: `python/models/baseline.py`.

### 6.1 Trening (tylko empty)

Wejście: macierz amplitud `(N, S)` i wektor RSSI `(N,)`.

1. Zbuduj macierz cech `X` kształtu `(N, F)` (`build_feature_matrix`).
2. Policz `mean` i `std` po kolumnach cech (po całym nagraniu empty).
3. Dla każdej ramki: z-score → norma euklidesowa wektora z-score:

   ```text
   dist_i = || (x_i - mean) / std ||_2
   ```

4. Próg:

   ```text
   threshold = percentile(dist, BASELINE_PERCENTILE)   # domyślnie 99.
   ```

Interpretacja: w pustym pokoju 99% ramek ma odległość ≤ progu. To, co wychodzi poza ten „balon” w przestrzeni cech, jest anomalią (ruchem).

`std` przycinane od dołu (`1e-6`), żeby uniknąć dzielenia przez zero na prawie stałych cechach.

### 6.2 Predykcja online

Dla każdej nowej ramki:

1. `extract_frame_features(frame, previous_amps)` — wymaga stanu poprzedniej amplitudy (`_previous_amps`).
2. Policz `dist` względem zapisanego `mean`/`std`.
3. `raw = 1` jeśli `dist > threshold`, inaczej `0`.

Model zapisywany do pickle: `mean`, `std`, `threshold`, `percentile`.

### 6.3 Co model *nie* robi

- Nie uczy się klasy „ruch” z osobnego nagrania presence.
- Nie kalibruje fazy / CFO / SSO.
- Nie stosuje Hampel / Butterworth / PCA / autoencoderów.
- Nie wygładza szeregu czasowego przed decyzją — to robi dopiero debounce.

---

## 7. Debounce stanu ruchu

Plik: `python/motion_state.py`, klasa `MotionDebouncer`.

Surowe `0/1` z modelu migają. Debounce daje **stabilny stan UI**:

| Przejście | Warunek | Parametr |
|-----------|---------|----------|
| 0 → 1 | ≥ N kolejnych ramek z `raw=1` | `MOTION_CONFIRM_FRAMES` (3) |
| 1 → 0 | ≥ M kolejnych ramek z `raw=0` | `MOTION_RELEASE_FRAMES` (15) |

Asymetria jest celowa:

- **szybkie wejście** — ruch widać prawie od razu,
- **wolniejsze wyjście** — krótkie „dziury” w detekcji nie gaszą statusu.

Każda rama `raw=1` zeruje streak ciszy i na odwrót.

---

## 8. Dashboard (`main.py`)

### Start

1. Dialog wyboru portu COM.
2. `CSVWriter` otwiera nowy plik w `data/recordings/`.
3. `SerialCSIReader.start()` — wątek odczytu.
4. `CSIDashboard` ładuje `models_saved/baseline.pkl` (jeśli jest).
5. Timer Qt co `PLOT_TIMER_MS` (30 ms) opróżnia kolejkę (max `PLOT_MAX_ITEMS_PER_TICK` ramek).

### Wykresy

1. **Amplituda** — bieżąca ramka (oś: numer podnośnej).
2. **Spektrogram** — historia `HISTORY_LEN` ramek × podnośne (ImageItem).
3. **Wariancja** — średnia wariancji po podnośnych w oknie `VARIANCE_WINDOW` (wskaźnik „żywości” kanału, nie decyzja modelu).

### Status

- Model załadowany → tekst **RUCH WYKRYTY** / **BRAK RUCHU** po debounce.
- Brak modelu → wykresy działają, status zostaje w stanie oczekiwania / bez AI.

Przy zamknięciu okna: stop timera, `reader.stop()`, zamknięcie CSV.

---

## 9. Workflow danych

### Nagranie empty

```text
main.py → Serial → CSV (puste pomieszczenie, 2–3 min)
```

### Trening

```text
empty.csv
  → CSVReader
  → build_feature_matrix
  → BaselineClassifier.train
  → baseline.pkl + training_summary.json
```

### Live

```text
Serial → CSIFrame → cechy → dist vs threshold → raw
      → MotionDebouncer → status
      → równolegle CSV sesji + wykresy
```

---

## 10. Parametry i ich wpływ

Źródło prawdy: `python/config.py`.

### Akwizycja / CSI

| Parametr | Efekt |
|----------|--------|
| `SERIAL_BAUD` | Musi zgadzać się z RX (921600) |
| `NUM_SUBCARRIERS` | Wymiar amplitud i cech; musi pasować do rzeczywistych danych |
| `DATA_QUEUE_SIZE` | Bufor między wątkiem serial a GUI |

### Model

| Parametr | Efekt |
|----------|--------|
| `BASELINE_PERCENTILE` | Wyższy = mniej czuły (mniej FP, więcej FN). Niższy = bardziej czuły |

### Debounce

| Parametr | Efekt |
|----------|--------|
| `MOTION_CONFIRM_FRAMES` | Większy = wolniejsze / pewniejsze wejście w ruch |
| `MOTION_RELEASE_FRAMES` | Większy = dłuższe trzymanie stanu ruchu |

### GUI

| Parametr | Efekt |
|----------|--------|
| `HISTORY_LEN` | Długość spektrogramu / historii wariancji |
| `VARIANCE_WINDOW` | Okno do podglądowej wariancji |
| `AMP_DISPLAY_MAX` / `VAR_*` | Skale osi (tylko wyświetlanie) |

---

## 11. Ograniczenia i dobre praktyki

1. **Profil empty jest lokalny** — zmiana ustawienia mebli, drzwi, TX/RX, kanału lub mocy wymaga nowego nagrania i treningu.
2. **Ludzie stojący bez ruchu** mogą dawać słabszy sygnał niż chodzenie; system jest detektorem zmian multipath, nie „obecności” w sensie occupancy sensorów PIR.
3. **Zakłócenia Wi‑Fi** na tym samym kanale zwiększają wariancję empty — lepiej stały kanał i filtr MAC na RX.
4. **Nagranie empty musi być czyste** — ruch w trakcie „pustki” zawyża próg albo psuje `mean`/`std`.
5. **Długość empty** — zbyt krótkie nagranie daje niestabilny percentyl; 2–3 minuty przy ~20 Hz to rząd tysięcy ramek.
6. Model nie rozróżnia *rodzaju* ruchu (osoba vs wentylator) — tylko odchył od empty.

---

## 12. Pliki wynikowe

| Plik | Zawartość |
|------|-----------|
| `data/recordings/csi_live_*.csv` | Sesje z `main.py` |
| `models_saved/baseline.pkl` | `mean`, `std`, `threshold`, `percentile` |
| `models_saved/training_summary.json` | Metryki ostatniego treningu (liczba ramek, próg, ścieżka źródła) |

---

## 13. Diagram decyzji (jedna ramka live)

```text
                    nowa ramka CSI
                           │
                           ▼
              amps, diffs, energy, std, var, rssi
                           │
                           ▼
                 z = (feat - mean) / std
                 dist = ||z||
                           │
              ┌────────────┴────────────┐
              │                         │
         dist > thr                dist ≤ thr
              │                         │
           raw = 1                   raw = 0
              │                         │
              └────────────┬────────────┘
                           ▼
                    MotionDebouncer
                           │
              ┌────────────┴────────────┐
              │                         │
     confirm streak OK           release streak OK
              │                         │
           state = 1                 state = 0
         (RUCH)                   (BRAK RUCHU)
```

---

## Powiązane pliki startowe

| Cel | Komenda |
|-----|---------|
| Nagranie / live | `python main.py` (katalog `python/`) |
| Trening GUI | `python training/train_gui.py` |
| Trening API | `train_from_empty(path)` w `training/train.py` |
| Konfiguracja | `python/config.py` |
