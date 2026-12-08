"""Widget de escritorio: material en proceso de una estación.

Consulta la API cada minuto y muestra el resultado en una ventana
flotante, siempre visible, que se puede arrastrar por la barra superior.

Cada trabajo (ítem + longitud) se anota en data/WorkOrder.log
cuando aparece en la API y cuando deja de venir, con cantidad y horas.
"""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
import tkinter as tk

WORKSTATION = "KBDMAT-175"
API_URL = f"http://reynosa:5003/api/WorkstationSlots/inprocess/{WORKSTATION}"
REFRESH_SEC = 60
REQUEST_TIMEOUT = 12

BG = "#121418"
HEADER = "#1a1f27"
CARD = "#1c2128"
LINE = "#2a313b"
TEXT = "#f2f4f7"
MUTED = "#8b949e"
OK = "#3dd68c"
WARN = "#f0c14a"
DANGER = "#f07178"

NAMED_COLORS = {
    "BLACK": "#2b2b2b",
    "WHITE": "#f3f3f3",
    "RED": "#e53935",
    "BLUE": "#1e88e5",
    "GREEN": "#43a047",
    "YELLOW": "#fdd835",
    "ORANGE": "#fb8c00",
    "GRAY": "#757575",
    "GREY": "#757575",
    "BROWN": "#6d4c41",
    "PINK": "#ec407a",
    "PURPLE": "#8e24aa",
    "CLEAR": "#cfd8dc",
    "NATURAL": "#d7ccc8",
    "SILVER": "#b0bec5",
}

POS_PATH = Path(os.environ.get("APPDATA", str(Path.home()))) / "DMAT_TM" / "widget_inprocess_pos.json"
DATA_DIR = Path(__file__).resolve().parent / "data"
LOG_PATH = DATA_DIR / "WorkOrder.log"
OPEN_PATH = DATA_DIR / "WorkOrder.json"
WIDTH = 420


def _dpi():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _chip_fg(hex_color):
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return TEXT
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return "#111111" if (0.299 * r + 0.587 * g + 0.114 * b) > 160 else "#f5f5f5"


def _job_key(slot):
    item = str(slot.get("item") or "").strip()
    return f"{item}|{slot.get('length')}"


def _stamp(moment):
    return moment.strftime("%d/%m/%y %H:%M:%S")


def _load_open_jobs():
    try:
        data = json.loads(OPEN_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _save_open_jobs(state):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OPEN_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _append_log(line):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def track_jobs(slots, when):
    """Anota apertura al aparecer un ítem y cierre cuando la API ya no lo trae."""
    state = _load_open_jobs()
    seen = set()
    changed = False
    for slot in slots:
        item = str(slot.get("item") or "").strip()
        if not item:
            continue
        key = _job_key(slot)
        seen.add(key)
        qty = slot.get("qty")
        if key not in state:
            state[key] = {
                "item": item,
                "length": slot.get("length"),
                "qty_open": qty,
                "qty": qty,
                "opened": when.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            _append_log(
                f"{_stamp(when)} | OPEN  | ITEM {item} | LEN {slot.get('length')} | QTY {qty}"
            )
            changed = True
        elif state[key].get("qty") != qty:
            state[key]["qty"] = qty
            changed = True
    for key in [k for k in state if k not in seen]:
        rec = state.pop(key)
        _append_log(
            f"{_stamp(when)} | CLOSE | ITEM {rec['item']} | LEN {rec['length']} | "
            f"QTY {rec.get('qty')}"
        )
        changed = True
    if changed:
        _save_open_jobs(state)


def fetch_slots():
    req = urllib.request.Request(API_URL, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        raw = resp.read().decode("utf-8").strip()
    if not raw:
        return []
    payload = json.loads(raw)
    if payload is None:
        return []
    if isinstance(payload, dict):
        if not (payload.get("item") or payload.get("modelo")):
            return []
        payload = [payload]
    if not isinstance(payload, list):
        raise ValueError("La respuesta no es una lista")
    return [
        row for row in payload
        if isinstance(row, dict) and (row.get("item") or row.get("modelo"))
    ]


class InProcessWidget(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{WORKSTATION} · En proceso")
        self.configure(bg=BG)
        self.resizable(False, False)
        self._fetching = False
        self._slots = []
        self._error = None
        self._updated = None
        self._next_at = time.monotonic() + REFRESH_SEC
        self._drag = None

        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self._build()
        self._place()
        self.deiconify()
        self.lift()

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<F5>", lambda _e: self.refresh())
        self.after(150, self.refresh)
        self.after(1000, self._tick)

    def _build(self):
        shell = tk.Frame(self, bg=BG, highlightthickness=1, highlightbackground=LINE)
        shell.pack(fill="both", expand=True)

        header = tk.Frame(shell, bg=HEADER, height=52)
        header.pack(fill="x")
        header.pack_propagate(False)
        for seq in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"):
            header.bind(seq, self._on_drag)

        dot = tk.Label(header, text="●", fg=OK, bg=HEADER, font=("Segoe UI", 10))
        dot.pack(side="left", padx=(14, 6))
        self._dot = dot

        titles = tk.Frame(header, bg=HEADER)
        titles.pack(side="left", fill="y")
        for seq in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"):
            titles.bind(seq, self._on_drag)
        station = tk.Label(
            titles, text=WORKSTATION, fg=TEXT, bg=HEADER,
            font=("Segoe UI Semibold", 12), anchor="w",
        )
        station.pack(anchor="w", pady=(8, 0))
        sub = tk.Label(
            titles, text="En proceso", fg=MUTED, bg=HEADER,
            font=("Segoe UI", 9), anchor="w",
        )
        sub.pack(anchor="w")
        for w in (station, sub):
            for seq in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"):
                w.bind(seq, self._on_drag)

        self._btn_close = self._header_button(header, "✕", self.destroy)
        self._btn_close.pack(side="right", padx=(0, 8))
        self._btn_refresh = self._header_button(header, "↻", self.refresh)
        self._btn_refresh.pack(side="right", padx=(0, 2))

        self._body = tk.Frame(shell, bg=BG)
        self._body.pack(fill="both", expand=True, padx=10, pady=(10, 4))

        footer = tk.Frame(shell, bg=BG)
        footer.pack(fill="x", padx=14, pady=(2, 10))
        self._status = tk.Label(
            footer, text="Consultando…", fg=MUTED, bg=BG,
            font=("Segoe UI", 8), anchor="w",
        )
        self._status.pack(side="left")
        self._countdown = tk.Label(
            footer, text="", fg=MUTED, bg=BG,
            font=("Segoe UI", 8), anchor="e",
        )
        self._countdown.pack(side="right")

        self._render_slots()

    def _header_button(self, parent, text, command):
        btn = tk.Label(
            parent, text=text, fg=MUTED, bg=HEADER,
            font=("Segoe UI", 12), padx=8, pady=4, cursor="hand2",
        )
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind("<Enter>", lambda _e: btn.configure(fg=TEXT))
        btn.bind("<Leave>", lambda _e: btn.configure(fg=MUTED))
        return btn

    def _render_slots(self):
        for child in self._body.winfo_children():
            child.destroy()

        slots = self._slots
        if not slots:
            msg = "Sin material en proceso" if not self._error else "Sin datos"
            tk.Label(
                self._body, text=msg, fg=MUTED, bg=BG,
                font=("Segoe UI", 11), pady=18,
            ).pack(fill="x")
        else:
            for i, slot in enumerate(slots):
                self._card(slot)
                if i < len(slots) - 1:
                    tk.Frame(self._body, bg=LINE, height=1).pack(fill="x", pady=8)

        self.update_idletasks()
        height = min(self.winfo_reqheight(), int(self.winfo_screenheight() * 0.75))
        x, y = self.winfo_x(), self.winfo_y()
        if x < 0 or y < 0:
            return
        self.geometry(f"{WIDTH}x{height}+{x}+{y}")

    def _card(self, slot):
        row = tk.Frame(self._body, bg=BG)
        row.pack(fill="x")

        color_name = str(slot.get("color") or "").strip()
        bar_color = NAMED_COLORS.get(color_name.upper(), OK)
        tk.Frame(row, bg=bar_color, width=4).pack(side="left", fill="y", padx=(0, 10))

        qty = slot.get("qty", "—")
        qty_box = tk.Frame(row, bg=BG)
        qty_box.pack(side="right", anchor="n")
        tk.Label(
            qty_box, text=str(qty), fg=WARN, bg=BG,
            font=("Segoe UI Semibold", 18),
        ).pack(anchor="e")
        tk.Label(
            qty_box, text="pzas", fg=MUTED, bg=BG, font=("Segoe UI", 8),
        ).pack(anchor="e")

        info = tk.Frame(row, bg=BG)
        info.pack(side="left", fill="x", expand=True)

        item = str(slot.get("item") or "—")
        tk.Label(
            info, text=item, fg=TEXT, bg=BG, anchor="w", justify="left",
            font=("Segoe UI Semibold", 11), wraplength=250,
        ).pack(anchor="w")

        desc = str(slot.get("desc") or "").strip()
        if desc:
            tk.Label(
                info, text=desc, fg=MUTED, bg=BG, anchor="w", justify="left",
                font=("Segoe UI", 9), wraplength=250,
            ).pack(anchor="w", pady=(2, 6))

        meta = tk.Frame(info, bg=BG)
        meta.pack(anchor="w")
        if color_name:
            chip_bg = NAMED_COLORS.get(color_name.upper(), "#3a414c")
            tk.Label(
                meta, text=color_name, fg=_chip_fg(chip_bg), bg=chip_bg,
                font=("Segoe UI", 8), padx=6, pady=1,
            ).pack(side="left", padx=(0, 8))
        length = slot.get("length", "—")
        tk.Label(
            meta, text=f"Longitud  {length}", fg=TEXT, bg=BG, font=("Segoe UI", 9),
        ).pack(side="left")

    def refresh(self):
        if self._fetching:
            return
        self._fetching = True
        self._next_at = time.monotonic() + REFRESH_SEC
        self._dot.configure(fg=WARN)
        if self._updated is None and not self._error:
            self._status.configure(text="Consultando…", fg=MUTED)
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        slots = None
        error = None
        try:
            slots = fetch_slots()
        except Exception as exc:
            error = exc
        self.after(0, lambda: self._apply(slots, error))

    def _apply(self, slots, error):
        self._fetching = False
        if not self.winfo_exists():
            return
        if error is None:
            self._slots = slots
            self._error = None
            self._updated = datetime.now()
            try:
                track_jobs(slots, self._updated)
            except Exception:
                pass
            self._dot.configure(fg=OK)
            stamp = self._updated.strftime("%H:%M:%S")
            n = len(slots)
            piece = "registro" if n == 1 else "registros"
            self._status.configure(text=f"{n} {piece} · {stamp}", fg=MUTED)
        else:
            self._error = error
            self._dot.configure(fg=DANGER)
            text = str(error).replace("\n", " ").strip()
            if len(text) > 72:
                text = text[:69] + "…"
            prefix = "Sin conexión" if self._slots else "Error"
            self._status.configure(text=f"{prefix}: {text}", fg=DANGER)
        self._render_slots()
        self._paint_countdown()

    def _tick(self):
        if not self.winfo_exists():
            return
        if time.monotonic() >= self._next_at:
            self.refresh()
        self._paint_countdown()
        self.after(1000, self._tick)

    def _paint_countdown(self):
        left = max(0, int(self._next_at - time.monotonic()))
        minutes, seconds = divmod(left, 60)
        self._countdown.configure(text=f"próx. {minutes:02d}:{seconds:02d}")

    def _on_drag(self, event):
        if event.type == tk.EventType.ButtonPress:
            self._drag = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())
        elif event.type == tk.EventType.Motion and self._drag:
            x = event.x_root - self._drag[0]
            y = event.y_root - self._drag[1]
            self.geometry(f"+{x}+{y}")
        elif event.type == tk.EventType.ButtonRelease:
            self._drag = None
            self._save_pos()

    def _place(self):
        self.update_idletasks()
        w, h = WIDTH, max(self.winfo_reqheight(), 140)
        x, y = self._load_pos(w, h)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _load_pos(self, w, h):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x, y = sw - w - 24, sh - h - 72
        try:
            saved = json.loads(POS_PATH.read_text(encoding="utf-8"))
            x, y = int(saved["x"]), int(saved["y"])
        except Exception:
            pass
        # Si la posición quedó en un monitor que ya no existe, volver a esquina.
        if x >= sw or y >= sh or x + w <= 0 or y + 40 <= 0:
            x, y = sw - w - 24, sh - h - 72
        x = max(0, min(x, max(0, sw - w)))
        y = max(0, min(y, max(0, sh - 40)))
        return x, y

    def _save_pos(self):
        try:
            POS_PATH.parent.mkdir(parents=True, exist_ok=True)
            POS_PATH.write_text(
                json.dumps({"x": self.winfo_x(), "y": self.winfo_y()}),
                encoding="utf-8",
            )
        except Exception:
            pass


def main():
    _dpi()
    InProcessWidget().mainloop()


if __name__ == "__main__":
    main()
