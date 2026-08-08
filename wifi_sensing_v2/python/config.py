"""Konfiguracja systemu WiFi Sensing CSI – jedno miejsce do strojenia."""

from pathlib import Path

# ---------------------------------------------------------------------------
# Ścieżki projektu
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RECORDINGS_DIR = DATA_DIR / "recordings"
MODELS_DIR = PROJECT_ROOT / "models_saved"

DATA_DIR.mkdir(exist_ok=True)
RECORDINGS_DIR.mkdir(exist_ok=True)
MODELS_DIR.mkdir(exist_ok=True)

# ---------------------------------------------------------------------------
# Serial / akwizycja
# ---------------------------------------------------------------------------
SERIAL_PORT = "COM7"       # Zmień na właściwy port (Linux: /dev/ttyUSB0)
SERIAL_BAUD = 921600
SERIAL_BUFFER_SIZE = 5000
DATA_QUEUE_SIZE = 1000

# ---------------------------------------------------------------------------
# CSI
# ---------------------------------------------------------------------------
NUM_SUBCARRIERS = 64       # HT20; ustaw 128 dla HT40

# Format CSV (wszystkie nagrania)
def csv_header(num_subcarriers: int = NUM_SUBCARRIERS) -> list[str]:
    return ["timestamp_us", "rssi"] + [f"amp_{i}" for i in range(num_subcarriers)]

# ---------------------------------------------------------------------------
# Baseline (uczenie z pustego pokoju)
# ---------------------------------------------------------------------------
BASELINE_PERCENTILE = 99.0
BASELINE_MODEL_NAME = "baseline.pkl"

# ---------------------------------------------------------------------------
# Detekcja ruchu online (asymetryczny debounce)
# ---------------------------------------------------------------------------
MOTION_CONFIRM_FRAMES = 3   # 0→1: ile kolejnych ramek z odchyłem
MOTION_RELEASE_FRAMES = 15  # 1→0: ile kolejnych ramek ciszy (powrót do normy)

# ---------------------------------------------------------------------------
# Dashboard / podgląd na żywo
# ---------------------------------------------------------------------------
HISTORY_LEN = 100           # długość historii na wykresach
VARIANCE_WINDOW = 10        # okno ramek do liczenia wariancji
PLOT_TIMER_MS = 30          # odświeżanie GUI [ms]
PLOT_MAX_ITEMS_PER_TICK = 30
AMP_DISPLAY_MAX = 45.0      # skala amplitudy / spektrogramu
VAR_DISPLAY_MAX = 5.0       # początkowa skala wariancji
VAR_Y_FLOOR = 15.0          # minimalna górna granica osi Y wariancji
