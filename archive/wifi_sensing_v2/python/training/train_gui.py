"""Okno treningu – uczenie z nagrania pustego pokoju."""

import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

import tkinter as tk

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from training.train import train_from_empty


class TrainApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Trening detektora CSI")
        self.resizable(False, False)

        self.empty_path = tk.StringVar()

        pad = {"padx": 12, "pady": 6}

        ttk.Label(
            self,
            text="Uczenie z pustego pokoju (0)\nOdchył od profilu = ruch (1)",
            justify="center",
        ).pack(**pad)

        frame = ttk.Frame(self)
        frame.pack(fill="x", **pad)

        ttk.Entry(frame, textvariable=self.empty_path, width=50).pack(side="left", fill="x", expand=True)
        ttk.Button(frame, text="Wybierz CSV", command=self.pick_file).pack(side="left", padx=(8, 0))

        ttk.Label(
            self,
            text=f"Domyślny folder nagrań: {config.RECORDINGS_DIR}",
            foreground="gray",
        ).pack(anchor="w", padx=12)

        self.train_btn = ttk.Button(self, text="Trenuj model", command=self.start_training)
        self.train_btn.pack(**pad)

        self.log = scrolledtext.ScrolledText(self, width=62, height=12, state="disabled")
        self.log.pack(padx=12, pady=(0, 12))

    def pick_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Wybierz nagranie pustego pokoju",
            initialdir=config.RECORDINGS_DIR,
            filetypes=[("CSV", "*.csv"), ("Wszystkie", "*.*")],
        )
        if path:
            self.empty_path.set(path)

    def log_line(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start_training(self) -> None:
        path = self.empty_path.get().strip()
        if not path:
            messagebox.showwarning("Brak pliku", "Wybierz plik CSV z nagraniem pustego pokoju.")
            return
        if not Path(path).is_file():
            messagebox.showerror("Błąd", f"Plik nie istnieje:\n{path}")
            return

        self.train_btn.configure(state="disabled")
        self.log_line(f"Trening z: {path}")

        def run() -> None:
            try:
                summary = train_from_empty(path)
                self.after(0, lambda: self.on_success(summary))
            except Exception as exc:
                error_msg = str(exc)
                self.after(0, lambda: self.on_error(error_msg))

        threading.Thread(target=run, daemon=True).start()

    def on_success(self, summary: dict) -> None:
        self.log_line(f"Ramek: {summary['frames']}")
        self.log_line(f"Próg odchyłu: {summary['threshold']:.4f}")
        self.log_line(f"Model zapisany: {summary['model']}")
        self.log_line("Gotowe.")
        self.train_btn.configure(state="normal")
        messagebox.showinfo("Sukces", "Model wytrenowany i zapisany.")

    def on_error(self, msg: str) -> None:
        self.log_line(f"BŁĄD: {msg}")
        self.train_btn.configure(state="normal")
        messagebox.showerror("Błąd treningu", msg)


if __name__ == "__main__":
    app = TrainApp()
    app.mainloop()
