# WIFI_sensing

Detekcja ruchu na podstawie **surowych danych CSI** (Channel State Information) z pary ESP32. Bez filtracji, wygładzania, korekcji fazy ani redukcji szumu.

Model uczy się **wyłącznie z nagrania pustego pomieszczenia**. Każda ramka, której cechy odbiegają od wyuczonego profilu, jest traktowana jako ruch.

Szczegółowy opis architektury, cech i algorytmu: [README_EXTENDED.md](README_EXTENDED.md).

---

## Wymagania

- 2× ESP32 (nadajnik TX + odbiornik RX)
- PC z Pythonem 3.10+
- Port USB do odbiornika (RX)

```bash
cd python
pip install -r requirements.txt
```

---

## Jak to działa (skrót)

```
ESP32-TX ──ESP-NOW──► ESP32-RX ──USB Serial──► PC
                                              ├─ zapis CSV
                                              ├─ trening (profil empty)
                                              └─ detekcja na żywo + GUI
```

1. **TX** wysyła pakiety Wi‑Fi (~20 Hz, kanał 13).
2. **RX** zbiera CSI i wysyła linie `CSI,...` przez serial (921600 baud).
3. **PC** liczy amplitudy podnośnych, buduje wektor cech i porównuje z profilem pustego pokoju.
4. Odchył powyżej progu = ruch; wynik jest stabilizowany asymetrycznym debounce (szybkie 0→1, wolniejsze 1→0).

---

## Instrukcja dla użytkownika

### Krok 0 — Firmware

1. Wgraj `firmware/TX.cpp` na nadajnik, `firmware/RX.cpp` na odbiornik.
2. Ustaw adresy MAC:
   - w **TX**: `RECEIVER_MAC` = MAC odbiornika,
   - w **RX**: `TARGET_MAC` = MAC nadajnika (gdy `USE_MAC_FILTER = true`).
3. Oba urządzenia muszą pracować na tym samym kanale (`WIFI_CHANNEL`, domyślnie 13).
4. Podłącz RX do PC przez USB.

### Krok 1 — Nagranie pustego pokoju

```bash
cd python
python main.py
```

1. Wybierz port COM odbiornika.
2. Upewnij się, że w pomieszczeniu **nikogo nie ma** i nic się nie rusza.
3. Nagraj **2–3 minuty**.
4. Plik CSV trafi do `data/recordings/` (np. `csi_live_YYYYMMDD_HHMMSS.csv`).
5. Zamknij aplikację. Skopiuj / zmień nazwę nagrania na czytelniejszą (np. `empty.csv`), jeśli chcesz.

### Krok 2 — Trening modelu

```bash
cd python
python training/train_gui.py
```

1. Kliknij **Wybierz CSV** i wskaż nagranie pustego pokoju.
2. Kliknij **Trenuj model**.
3. Model zapisze się jako `models_saved/baseline.pkl` (oraz `training_summary.json`).

Alternatywa bez GUI:

```bash
cd python
python -c "from training.train import train_from_empty; print(train_from_empty(r'..\data\empty.csv'))"
```

### Krok 3 — Detekcja na żywo

```bash
cd python
python main.py
```

1. Wybierz port COM.
2. Jeśli `baseline.pkl` istnieje, dashboard pokaże status **RUCH** / **BRAK RUCHU**.
3. Sesja jest jednocześnie nagrywana do nowego CSV w `data/recordings/`.

Bez wytrenowanego modelu aplikacja nadal pokazuje wykresy CSI, ale bez detekcji AI.

---

## Strojenie

Wszystkie kluczowe parametry są w `python/config.py`:

| Parametr | Znaczenie | Domyślnie |
|----------|-----------|-----------|
| `SERIAL_BAUD` | Prędkość serial | 921600 |
| `NUM_SUBCARRIERS` | Liczba podnośnych (HT20=64) | 64 |
| `BASELINE_PERCENTILE` | Próg odległości od profilu empty | 99.0 |
| `MOTION_CONFIRM_FRAMES` | Ile ramek z ruchem, by przejść 0→1 | 3 |
| `MOTION_RELEASE_FRAMES` | Ile ramek ciszy, by wrócić 1→0 | 15 |

- Częstsze fałszywe alarmy → podnieś `BASELINE_PERCENTILE` lub `MOTION_CONFIRM_FRAMES`.
- Opóźnione wykrycie → obniż `MOTION_CONFIRM_FRAMES`.
- Zbyt długie trzymanie stanu „ruch” → obniż `MOTION_RELEASE_FRAMES`.

---

## Format CSV

Wszystkie nagrania mają ten sam nagłówek:

```
timestamp_us,rssi,amp_0,amp_1,...,amp_63
```

---

## Struktura projektu

```
├── data/
│   ├── empty.csv              # przykładowe / robocze nagrania
│   ├── presence.csv
│   └── recordings/            # nagrania z main.py
├── firmware/
│   ├── RX.cpp                 # odbiornik CSI → serial
│   └── TX.cpp                 # nadajnik ESP-NOW
├── models_saved/
│   ├── baseline.pkl           # wytrenowany profil empty
│   └── training_summary.json
├── python/
│   ├── acquisition/
│   │   └── serial_reader.py   # odczyt COM, CSIFrame, CSV
│   ├── features/
│   │   └── extractor.py       # wektor cech z amplitud
│   ├── models/
│   │   └── baseline.py        # klasyfikator odchyłu od empty
│   ├── training/
│   │   ├── train.py           # trening z CLI / API
│   │   └── train_gui.py       # trening z GUI
│   ├── config.py              # jedno źródło konfiguracji
│   ├── main.py                # dashboard + nagranie + detekcja
│   └── motion_state.py        # asymetryczny debounce
├── README.md
└── README_EXTENDED.md
```

---

## Typowe problemy

| Objaw | Co sprawdzić |
|-------|----------------|
| Brak portów COM | Sterownik USB, kabel, czy RX jest podłączony |
| Brak danych / puste wykresy | Firmware TX+RX, ten sam kanał, poprawne MAC, baud 921600 |
| „Brak modelu” | Uruchom `train_gui.py` na nagraniu empty |
| Ciągły ruch przy pustym pokoju | Nowe nagranie empty w tych samych warunkach; podnieś percentyl / confirm |
| Wolne zejście ze stanu ruchu | `MOTION_RELEASE_FRAMES` w `config.py` |
