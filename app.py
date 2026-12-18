import json
import math
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from flask import Flask, jsonify, render_template, request
from werkzeug.serving import BaseWSGIServer, WSGIRequestHandler

_QUIET_HTTP_LOG_PREFIXES = (
    "/api/motion/status",
    "/api/plc/status",
    "/api/prefeeder/status",
    "/api/state",
    "/api/gross-time",
)


class _QuietRequestHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        path = (getattr(self, "path", "") or "").split("?", 1)[0]
        if code == 200 and any(path == p or path.startswith(p + "/") for p in _QUIET_HTTP_LOG_PREFIXES):
            return
        super().log_request(code, size)

_CLASS_DIR = Path(__file__).resolve().parent / "Class"
if str(_CLASS_DIR) not in sys.path:
    sys.path.insert(0, str(_CLASS_DIR))

import error_codes

app = Flask(__name__)

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
LOGS_DIR = ROOT_DIR / "Logs"
MOTION_PATH = DATA_DIR / "Motion.json"
PFEEDER_PATH = DATA_DIR / "PreFeeder.json"
CYCLE_PATH = DATA_DIR / "cycle.json"
PROD_CYCLE_LOG_PATH = LOGS_DIR / "cycle.log"
OPERATOR_UI_LOG_PATH = LOGS_DIR / "operator.log"
GROSS_TIME_LOG_PATH = LOGS_DIR / "gross.log"
GROSS_TIME_OPEN_PATH = DATA_DIR / "GrossTime.json"
SERIAL_PATH = DATA_DIR / "serial.json"
MANT_PATH = DATA_DIR / "mantenimiento.json"
CHECKLIST_LOG_PATH = DATA_DIR / "checklist.json"
_ERROR_HIST_MAX = 200


def _migrate_logs_from_data() -> None:
    """Una vez: mueve *.log legados de data/ a Logs/ y renombra nombres viejos."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    renames = (
        ("cycle_production.log", "cycle.log"),
        ("operator_ui.log", "operator.log"),
        ("GrossTime.log", "gross.log"),
    )
    for old_name, new_name in renames:
        dst = LOGS_DIR / new_name
        for src in (DATA_DIR / old_name, LOGS_DIR / old_name, DATA_DIR / new_name):
            if not src.is_file() or src.resolve() == dst.resolve():
                continue
            if dst.exists():
                try:
                    src.unlink()
                except OSError:
                    pass
                continue
            try:
                src.replace(dst)
            except OSError:
                pass


_migrate_logs_from_data()

WORKSTATION_ID = os.environ.get("HMI_WORKSTATION", "KBDMAT-175").strip() or "KBDMAT-175"
INPROCESS_API_URL = (
    os.environ.get("HMI_INPROCESS_API", "").strip()
    or f"http://reynosa:5003/api/WorkstationSlots/inprocess/{WORKSTATION_ID}"
)
INPROCESS_TIMEOUT_S = 10

PURGE_PARK_MM = 250.0
PURGE_DEPOSIT_MM = 280.0  # depósito scrap fijo (purga/checklist); UI: deposit_scrap_mm
PURGE_CLEAN_MS = 3000
PURGE_AFTER_CUT_MS = 500
PURGE_FEED_RPM = 30.0
LMGUIDE_PIECE_OFFSET_MM = 55.0
LMGUIDE_MAX_TRAVEL_MM = 1460.0
LMGUIDE_TRAVEL_WARN_MARGIN_MM = 30.0
CHECKLIST_MAX_CYCLES = 10000
CHECKLIST_HOLGURA_REF = "img/checklist-holgura.jpg"
CHECKLIST_HOLGURA_LIMIT_CM = 17
CHECKLIST_AIRE_HOLD_MS = 2000
CHECKLIST_PIEZAS_MM = 200.0
CHECKLIST_PIEZAS_TOL_MM = 3.0
LMGUIDE_STEPS_PER_MM = (770.0 / 45.0) * (550.0 / 548.0)
LMGUIDE_PUU_SIGN = -1
LMGUIDE_MM_RES = 0.10
LMGUIDE_PR_RPM_MIN = 400.0
LMGUIDE_PR_RPM_MAX = 5000.0
LMGUIDE_TRAVEL_RPM = 3000.0
LMGUIDE_TRAVEL_ACCEL_MS = 100
LMGUIDE_TRAVEL_DECEL_MS = 100
LMGUIDE_ACCEL_MS_DEFAULT = 200
LMGUIDE_DECEL_MS_DEFAULT = 500
LMGUIDE_RAMP_MS_MIN = 1
LMGUIDE_RAMP_MS_MAX = 65500
_ERROR_RESET_STABLE_MS = 200
FEED_SHAFT_INC_PER_REV = 10000.0
FEED_MAX_RPM = 3000
FEED_SPEED_SWITCH_MS_DEFAULT = 800
FEED_SPEED_SWITCH_MS_MAX = 15000
FEED_LASER_DEBOUNCE_MS_DEFAULT = 5
FEED_LASER_DEBOUNCE_MS_MAX = 50


def _clamp_feed_pps(value, default: int) -> int:
    try:
        x = int(round(float(value)))
    except (TypeError, ValueError):
        x = int(default)
    max_pps = int(round(FEED_MAX_RPM * FEED_SHAFT_INC_PER_REV / 60.0))
    if x < 0:
        x = 0
    if x > max_pps:
        x = max_pps
    return x


def _clamp_speed_switch_ms(value, default: int = FEED_SPEED_SWITCH_MS_DEFAULT) -> int:
    try:
        x = int(round(float(value)))
    except (TypeError, ValueError):
        x = int(default)
    if x < 0:
        x = 0
    if x > FEED_SPEED_SWITCH_MS_MAX:
        x = FEED_SPEED_SWITCH_MS_MAX
    return x


def _clamp_laser_debounce_ms(value, default: int = FEED_LASER_DEBOUNCE_MS_DEFAULT) -> int:
    try:
        x = int(round(float(value)))
    except (TypeError, ValueError):
        x = int(default)
    if x < 0:
        x = 0
    if x > FEED_LASER_DEBOUNCE_MS_MAX:
        x = FEED_LASER_DEBOUNCE_MS_MAX
    return x

_serial_lock = threading.Lock()
_motion_write_lock = threading.Lock()
_motion_serial = None
_MOTION_RX_CARRY = bytearray()
_MOTION_NEED_REOPEN = False
_MOTION_LAST_SEND_REASON = ""
_LAST_MODULE_LINK_DIAG: dict = {"module": "", "diag": "", "detail": ""}
_MOTION_DIAG_LOCK_WAIT_S = 2.0
_MOTION_DIAG_STATUS_S = 2.5
_MOTION_DIAG_REOPEN_STATUS_S = 5.0
_MOTION_DIAG_TEST_TIMEOUT_MS = 22000
_serial_cfg_lock = threading.Lock()
_serial_cfg = {
    "motion": "",
    "plc": "",
    "andon": "",
    "prefeeder": "",
    "online": {},
    "usb_serial": {
        "motion": "",
        "plc": "",
        "andon": "",
        "prefeeder": "",
    },
}
_listed_ports_cache = {"at": 0.0, "ports": None}
# Orquestador del ciclo automático
_STATE_LOCK = threading.Lock()
_CYCLE_SPAWN_LOCK = threading.Lock()
_CYCLE_WORKER_TLS = threading.local()
_PROCESS_SESSION = secrets.token_hex(8)
_CYCLE_CTRL = {
    "thread": None,
    "gen": 0,
    "stop_epoch": 0,
    "stopping": 0,
    "stop": threading.Event(),
    "pause_after_step": threading.Event(),
    "step_mode": False,
}

_ROUTINE = {
    "thread": None,
    "stop": threading.Event(),
    "from_lote": False,
    "soft_stop": False,
}
# Interlocks del orquestador
_CYCLE_LATCH = {
    "holder_encoder_active": False,
    "feed_validated": False,
    "gripper_active": False,
    "lm_at_cut": False,
    "cut_done": False,
    "discharge_done": False,
}
_FEED_EDGE_NEXT = False
_PLC_MIRROR = {
    "known": False,
    "holder": False,
    "encoder": False,
    "gripper": False,
    "cutter_r": False,
    "cutter_l": False,
    "fault_holder": False,
    "fault_encoder": False,
    "fault_gripper": False,
    "fault_cutter": False,
}
_PLC_MIRROR_LOCK = threading.Lock()
_MOTION_BLOWER_ON = False
_CYCLE_SET_DATA_ON_HOME = False
_GRIPPER_HOLDING = False
_SIDE_READY = {
    "R": True,
    "L": True,
    "need_purge_R": False,
    "need_purge_L": False,
    "purge_ok_R": False,
    "purge_ok_L": False,
    "mat_absent_R": False,
    "mat_absent_L": False,
    "require_holgura_R": False,
    "require_holgura_L": False,
    "both_empty_lock": False,
}
_MATERIAL_REC = {
    "defer_finish": False,
    "hold_grippers": False,
    "healthy_already_credited": False,
    "classifiable": "",
    "pending_sides": "",
}
_MATERIAL_CODES = frozenset({"E053", "E054", "E055"})
_LOT = {
    "active": False,
    "tray_wait": False,
    "home_before": False,
    "purge_before": False,
    "log_id": 0,
    "cycles_total": 0,
    "cycles_done": 0,
    "qty_total": 0,
    "pieces_r": 0,
    "pieces_l": 0,
    "target_r": 0,
    "target_l": 0,
    "stacks": 0,
    "deposits_per_tray": 0,
    "batch_size": 50,
    "cut_mm": 0.0,
    "cut_offset_mm": 0.0,
    "cut_comp_mode": True,
    "cut_comp_dual_mm": 0.0,
    "cut_comp_r_mm": 0.0,
    "cut_comp_l_mm": 0.0,
    "length_mm": 0.0,
    "scrap_mm": 0.0,
    "work_gap_mm": 0.0,
    "work_mm": 0.0,
    "gap_mm": 0.0,
    "clearance_mm": 0.0,
    "cycle_params": {},
    "sides": "R",
    "cycle_sides": "R",
}
_LAST_PIECE_S = 0.0
_PREV_PIECE_END_T: float | None = None
_CADENCE_T0: float | None = None
_CADENCE_INTERRUPTED = False
_CADENCE_RECORDED = False
_PIECE_TICK0: float | None = None
_LOT_T0: float | None = None
_PIECE_BLOWER_MM = None
_PIECE_FEED = {"R": None, "L": None}

_OVERLAP = {
    "gen": 0,
    "on": False,
    "feed_sent": False,
    "feed_done": False,
    "holder_error": "",
    "holder_ready": threading.Event(),
    "feed_after_t": 0.0,
    "feed": None,
    "blower_mm": None,
    "t0": None,
    "feed_error": False,
    "feed_error_name": "",
    "feed_task_started": False,
    "feed_t0": None,
    "sides": "",
}
_OVERLAP_FEED_LOCK = threading.Lock()
_STEP4_CLOSES = False
CYCLE_FEEDER_SOFT_AFTER_GRIP = False

_FEED_PRIME = {
    "ready": False,
    "feed": None,
    "sides": "",
    "blower_mm": None,
}
# Pasos del ciclo automático
CYCLE_STEPS = (
    {"id": "1", "label": "Start — inicio del ciclo", "actor": "Maestro"},
    {"id": "2", "label": "Cierra holder & encoder / Envia datos de movimiento.", "actor": "plc"},
    {"id": "3", "label": "Inicia alimentacion a los alimentadores configurados.", "actor": "motion"},
    {"id": "4", "label": "Cierra grippers antes de traccionar.", "actor": "plc"},
    {"id": "5", "label": "LM Guide va a posicon de corte.", "actor": "motion"},
    {"id": "6", "label": "Se realiza corte y aplica la compensacion necesaria por lado.", "actor": "plc"},
    {"id": "7", "label": "Se descarga la pieza y se abre los grippers.", "actor": "motion+plc"},
    {"id": "8", "label": "Se despeja el gripper y se va a home.", "actor": "motion"},
)
# ── Registro de producción ──
_LOT_SEQ = 0
_PROD_CADENCE_SAMPLES: list[float] = []
_PROD_LOG_LOCK = threading.Lock()
_PROD_STEP_DESC = {
    "0": "Sync config Motion→drives",
    "1": "Configuración inicial",
    "2": "Holder + encoder",
    "3": "Alimentación L/R",
    "4": "Pinzas + antes de jalar",
    "5": "LM Guide — corte",
    "6": "Corte R/L",
    "7": "Descarga de pieza",
    "8": "ReleasePart home + blower",
    "SRV": "ServoCAN habilitación",
    "SYNC": "Espera sync ReleasePart∩Feed",
}
def _lot_cycle_sides_now() -> str:
    """Lados efectivos del ciclo actual (catch-up puede ser R o L solo)."""
    raw = str(_LOT.get("cycle_sides") or _LOT.get("sides") or "R").strip().upper()
    if raw in ("LR", "RL", "BOTH", "AMBOS"):
        return "LR"
    if raw == "L":
        return "L"
    return "R"


def _lot_catchup_side() -> str:
    """Lado que está reponiendo para empatar ('' si no aplica).

    Pedido Ambos + ciclo actual solo R o L, con ambos lados listos.
    """
    if not (_LOT.get("active") or _LOT.get("tray_wait")):
        return ""
    base = str(_LOT.get("sides") or "").strip().upper()
    if base not in ("LR", "RL", "BOTH", "AMBOS"):
        return ""
    if _sides_ready_mask() != "LR":
        return ""
    cyc = _lot_cycle_sides_now()
    if cyc in ("R", "L"):
        return cyc
    return ""


def _lot_catchup_notice(side: str | None = None) -> str:
    """Texto de aviso: reponiendo un lado para empatar contadores."""
    s = str(side if side is not None else _lot_catchup_side() or "").strip().upper()
    if s not in ("R", "L"):
        return ""
    pr = int(_LOT.get("pieces_r") or 0)
    pl = int(_LOT.get("pieces_l") or 0)
    other = "L" if s == "R" else "R"
    return f"Reponiendo lado {s} para empatar con {other} · R{pr}/L{pl}"


def _lot_credit_sides_now() -> tuple[str, ...]:
    """Lados que entregan pieza válida en el ciclo actual."""
    sides = _lot_cycle_sides_now()
    out: list[str] = []
    if sides in ("R", "LR"):
        out.append("R")
    if sides in ("L", "LR"):
        out.append("L")
    return tuple(out)


def _lot_predict_counts_after_credit() -> tuple[int, int]:
    r = int(_LOT.get("pieces_r") or 0)
    l = int(_LOT.get("pieces_l") or 0)
    for side in _lot_credit_sides_now():
        if side == "R":
            r += 1
        elif side == "L":
            l += 1
    return r, l


def _side_ready(side: str) -> bool:
    s = str(side or "").strip().upper()
    if s not in ("R", "L"):
        return False
    if _SIDE_READY.get("both_empty_lock"):
        return False
    return bool(_SIDE_READY.get(s, True)) and not _prefeeder_side_in_standby(s)


def _sides_ready_mask() -> str:
    """Máscara de lados operativos: '', 'R', 'L' o 'LR'."""
    r = _side_ready("R")
    l = _side_ready("L")
    if r and l:
        return "LR"
    if r:
        return "R"
    if l:
        return "L"
    return ""


def _lot_sides_for_counts(pieces_r: int, pieces_l: int) -> str:
    """Lados del siguiente ciclo para empatar y completar metas R/L."""
    base = str(_LOT.get("sides") or "R").strip().upper()
    if base in ("LR", "RL", "BOTH", "AMBOS"):
        base = "LR"
    elif base != "L":
        base = "R"
    ready = _sides_ready_mask()
    if base != "LR":
        if base == "R" and not _side_ready("R"):
            return ""
        if base == "L" and not _side_ready("L"):
            return ""
        return base
    if not ready:
        return ""
    tr = int(_LOT.get("target_r") or 0)
    tl = int(_LOT.get("target_l") or 0)
    need_r = pieces_r < tr and _side_ready("R")
    need_l = pieces_l < tl and _side_ready("L")
    if not need_r and not need_l:
        pending_r = pieces_r < tr
        pending_l = pieces_l < tl
        if pending_r or pending_l:
            return ""
        if _side_ready("R") and _side_ready("L"):
            return "LR"
        return ready
    if need_r and need_l:
        if pieces_r < pieces_l:
            return "R"
        if pieces_l < pieces_r:
            return "L"
        return "LR"
    if need_r:
        return "R"
    if need_l:
        return "L"
    return ready


def _lot_next_cycle_sides() -> str:
    return _lot_sides_for_counts(
        int(_LOT.get("pieces_r") or 0),
        int(_LOT.get("pieces_l") or 0),
    )


def _lot_predict_next_cycle_sides() -> str:
    r, l = _lot_predict_counts_after_credit()
    return _lot_sides_for_counts(r, l)


def _lot_display_pieces(*, preview: bool = True) -> tuple[int, int]:
    r = int(_LOT.get("pieces_r") or 0)
    l = int(_LOT.get("pieces_l") or 0)
    if preview and _LOT.get("active"):
        for side in _lot_credit_sides_now():
            if side == "R":
                r += 1
            elif side == "L":
                l += 1
    return r, l


def _lot_credit_completed_piece() -> tuple[str, ...]:
    """Suma piezas buenas del ciclo que acaba de terminar. No toca cycles_done."""
    credited = _lot_credit_sides_now()
    kept: list[str] = []
    for side in credited:
        if side == "R":
            cap = int(_LOT.get("target_r") or 0)
            cur = int(_LOT.get("pieces_r") or 0)
            if cap <= 0 or cur >= cap:
                continue
            _LOT["pieces_r"] = cur + 1
            kept.append("R")
        elif side == "L":
            cap = int(_LOT.get("target_l") or 0)
            cur = int(_LOT.get("pieces_l") or 0)
            if cap <= 0 or cur >= cap:
                continue
            _LOT["pieces_l"] = cur + 1
            kept.append("L")
    for side in kept:
        _mant_add_side_piece(side)
    return tuple(kept)


def _lot_targets_met() -> bool:
    if not _LOT.get("active") and int(_LOT.get("qty_total") or 0) <= 0:
        return False
    return (
        int(_LOT.get("pieces_r") or 0) >= int(_LOT.get("target_r") or 0)
        and int(_LOT.get("pieces_l") or 0) >= int(_LOT.get("target_l") or 0)
        and (
            int(_LOT.get("target_r") or 0) > 0
            or int(_LOT.get("target_l") or 0) > 0
        )
    )


def _lot_would_need_another_after_credit() -> bool:
    r, l = _lot_predict_counts_after_credit()
    tr = int(_LOT.get("target_r") or 0)
    tl = int(_LOT.get("target_l") or 0)
    return r < tr or l < tl


def _lot_pieces_done_total() -> int:
    return int(_LOT.get("pieces_r") or 0) + int(_LOT.get("pieces_l") or 0)


def _lot_resume_pending() -> bool:
    """Pedido aún no terminado (aunque active haya quedado en False tras error/purga)."""
    if _LOT.get("active") or _LOT.get("tray_wait"):
        return True
    qty = int(_LOT.get("qty_total") or 0)
    tr = int(_LOT.get("target_r") or 0)
    tl = int(_LOT.get("target_l") or 0)
    if qty <= 0 or (tr <= 0 and tl <= 0):
        return False
    if _lot_targets_met():
        return False
    return True


def _lot_ensure_active_for_resume() -> bool:
    """Reactiva el lote sin tocar pieces_r/l ni cycles_done. True si el lote queda abierto."""
    if _LOT.get("tray_wait"):
        return True
    if _LOT.get("active"):
        return True
    if not _lot_resume_pending():
        return False
    _LOT["active"] = True
    return True


def _lot_init_piece_targets(qty: int, sides: str) -> None:
    """Metas R/L a partir de la cantidad total del pedido."""
    qty = max(0, int(qty))
    raw = str(sides or "R").strip().upper()
    if raw in ("LR", "RL", "BOTH", "AMBOS"):
        raw = "LR"
    elif raw != "L":
        raw = "R"
    _LOT["qty_total"] = qty
    _LOT["pieces_r"] = 0
    _LOT["pieces_l"] = 0
    if raw == "LR":
        half = qty // 2
        _LOT["target_r"] = half
        _LOT["target_l"] = half
    elif raw == "L":
        _LOT["target_r"] = 0
        _LOT["target_l"] = qty
    else:
        _LOT["target_r"] = qty
        _LOT["target_l"] = 0
    _LOT["sides"] = raw
    _LOT["cycle_sides"] = raw


def _lot_retarget_for_sides(want: str) -> None:
    """Recalcula target_r/l al cambiar lados a mitad de lote (no borra piezas)."""
    raw = str(want or "R").strip().upper()
    if raw in ("LR", "RL", "BOTH", "AMBOS"):
        raw = "LR"
    elif raw != "L":
        raw = "R"
    qty = max(0, int(_LOT.get("qty_total") or 0))
    pr = max(0, int(_LOT.get("pieces_r") or 0))
    pl = max(0, int(_LOT.get("pieces_l") or 0))
    done = pr + pl
    rem = max(0, qty - done)
    if raw == "LR":
        half = qty // 2
        if pr <= half and pl <= half:
            _LOT["target_r"] = half
            _LOT["target_l"] = half
        else:
            tr, tl = pr, pl
            give_r = True
            for _ in range(rem):
                if tr < tl:
                    tr += 1
                elif tl < tr:
                    tl += 1
                elif give_r:
                    tr += 1
                    give_r = False
                else:
                    tl += 1
                    give_r = True
            _LOT["target_r"] = tr
            _LOT["target_l"] = tl
    elif raw == "L":
        _LOT["target_r"] = pr
        _LOT["target_l"] = pl + rem
    else:
        _LOT["target_l"] = pl
        _LOT["target_r"] = pr + rem
    _LOT["sides"] = raw


def _prod_ts() -> str:
    """Fecha/hora corta con segundos y milisegundos."""
    now = datetime.now()
    return now.strftime("%d/%m/%y %H:%M:%S.") + f"{now.microsecond // 1000:03d}"


def _prod_actor(step_id: str) -> str:
    _, meta = _cycle_step_meta(step_id)
    if not meta:
        return "MOTION"
    actor = str(meta.get("actor") or "motion").lower()
    if actor == "coordinator":
        return "MOTION"
    if actor == "plc":
        return "PLC"
    if actor == "motion":
        return "MOTION"
    if "+" in actor or "motion" in actor and "plc" in actor:
        return "PLC+MOTION"
    return actor.upper()


_PROD_UI_MAX = 400
_PROD_UI_LINES: list[str] = []
_PROD_UI_WRITES = 0
_PROD_UI_VIEW_FROM = 0
_PROD_UI_REV = 0
_PROD_UI_BOOTED = False


def _prod_ui_append_locked(stamped: str) -> None:
    """Append a buffer de vista. Caller ya tiene _PROD_LOG_LOCK."""
    global _PROD_UI_WRITES, _PROD_UI_REV, _PROD_UI_VIEW_FROM
    _PROD_UI_LINES.append(stamped)
    _PROD_UI_WRITES += 1
    overflow = len(_PROD_UI_LINES) - _PROD_UI_MAX
    if overflow > 0:
        del _PROD_UI_LINES[:overflow]
        base = _PROD_UI_WRITES - len(_PROD_UI_LINES)
        if _PROD_UI_VIEW_FROM < base:
            _PROD_UI_VIEW_FROM = base
    _PROD_UI_REV += 1


def _prod_ui_bootstrap_from_file() -> None:
    """Carga las últimas líneas del archivo para la vista (no todo el histórico)."""
    global _PROD_UI_BOOTED, _PROD_UI_WRITES, _PROD_UI_VIEW_FROM, _PROD_UI_REV
    with _PROD_LOG_LOCK:
        if _PROD_UI_BOOTED:
            return
        _PROD_UI_BOOTED = True
        if not PROD_CYCLE_LOG_PATH.exists():
            return
        try:
            with PROD_CYCLE_LOG_PATH.open("r", encoding="utf-8") as f:
                raw = f.readlines()
        except OSError:
            return
        tail = [ln.rstrip("\r\n") for ln in raw[-_PROD_UI_MAX:] if ln.strip()]
        _PROD_UI_LINES.clear()
        _PROD_UI_LINES.extend(tail)
        _PROD_UI_WRITES = len(tail)
        _PROD_UI_VIEW_FROM = 0
        _PROD_UI_REV += 1


def _prod_ui_snapshot() -> tuple[list[str], int]:
    """Líneas visibles + rev, atómicas respecto a escrituras del buffer."""
    _prod_ui_bootstrap_from_file()
    with _PROD_LOG_LOCK:
        base = _PROD_UI_WRITES - len(_PROD_UI_LINES)
        start_i = max(0, _PROD_UI_VIEW_FROM - base)
        return list(_PROD_UI_LINES[start_i:]), _PROD_UI_REV


def _prod_ui_clear_view() -> int:
    """Oculta lo ya mostrado en UI; no borra cycle.log."""
    global _PROD_UI_VIEW_FROM, _PROD_UI_REV
    _prod_ui_bootstrap_from_file()
    with _PROD_LOG_LOCK:
        _PROD_UI_VIEW_FROM = _PROD_UI_WRITES
        _PROD_UI_REV += 1
        return _PROD_UI_REV


def _prod_write(line: str) -> None:
    stamped = f"{_prod_ts()} | {line}"
    _prod_ui_bootstrap_from_file()
    with _PROD_LOG_LOCK:
        PROD_CYCLE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with PROD_CYCLE_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(stamped + "\n")
        _prod_ui_append_locked(stamped)
    print(f"[PROD] {stamped}", flush=True)


def _prod_log_op(
    step_id: str,
    duration_s: float,
    *,
    piece: int | None = None,
    parallel: bool = False,
    status: str = "OK",
    detail: str = "",
    feed: dict | None = None,
) -> None:
    if parallel and status == "OK":
        return
    try:
        step_no = f"STEP {int(step_id):02d}"
    except (TypeError, ValueError):
        step_no = f"STEP {step_id or '?'}"
    desc = _PROD_STEP_DESC.get(str(step_id), str(step_id or "?"))
    actor = _prod_actor(step_id)
    flag = status if status not in ("OK",) else "OK"
    line = f"{step_no} | {desc} | {actor} | {duration_s:.3f} s | {flag}"
    if detail and flag in ("ERROR", "WARNING"):
        line += f" | {detail}"
    _prod_write(line)


_PROD_COMPLETE_PENDING: tuple[float, str] | None = None


def _prod_log_complete(duration_s: float, kind: str) -> None:
    """kind: FIRST | NORMAL | INTERRUPTED (cadencia en Gripper OFF)."""
    _prod_flush_piece_close_lines()
    if kind == "INTERRUPTED":
        _prod_write(f"COMPLETE | {duration_s:.3f} s")
    else:
        _prod_write(f"COMPLETE | {duration_s:.3f} s | {kind}")


def _prod_emit_pending_piece_close() -> None:
    """Escribe Feed diferido + COMPLETE pendiente (tras STEP 08 o en error)."""
    global _PROD_COMPLETE_PENDING
    pending = _PROD_COMPLETE_PENDING
    _PROD_COMPLETE_PENDING = None
    if pending is not None:
        _prod_log_complete(pending[0], pending[1])
    else:
        _prod_flush_piece_close_lines()


_PROD_PIECE_SEG_KEY: tuple | None = None
_PROD_LAST_ERROR: str = ""


def _prod_log_lot_qty_header() -> None:
    """Separador de lote: id + cantidad (enlaza con operator.log)."""
    lot_id = int(_LOT.get("log_id") or 0)
    qty = int(_LOT.get("qty_total") or _MACHINE_STATE.get("cantidad") or 0)
    _prod_write(f"======== LOTE {lot_id} | Cantidad de piezas a producir: {qty} ========")
    _op_ui_lot_open()


def _prod_piece_seg_key() -> tuple:
    return (
        int(_LOT.get("cycles_done") or 0),
        str(_lot_cycle_sides_now()),
        int(_LOT.get("pieces_r") or 0),
        int(_LOT.get("pieces_l") or 0),
    )


def _prod_piece_label() -> str:
    r, l = _lot_display_pieces(preview=True)
    sides = _lot_cycle_sides_now()
    if sides == "L":
        return f"L{l:03d}"
    if sides == "R":
        return f"R{r:03d}"
    return f"R{r:03d} / L{l:03d}"


_PROD_ERROR_OUTCOMES = frozenset({"reanudado", "skip", "abortado"})
_PROD_ERROR_OUTCOME_LABEL = {
    "reanudado": "Reanudado",
    "skip": "Skip & Retry",
    "abortado": "Abortado",
}


def _prod_log_error_outcome(outcome: str) -> None:
    """Cierra un error pendiente: reanudado | Skip & Retry | abortado."""
    global _PROD_LAST_ERROR, _PROD_PIECE_SEG_KEY
    err = str(_PROD_LAST_ERROR or "").strip()
    if not err:
        return
    out = str(outcome or "").strip().lower()
    if out not in _PROD_ERROR_OUTCOMES:
        out = "reanudado"
    label = _PROD_ERROR_OUTCOME_LABEL.get(out, out)
    _prod_write(f"-------- ERROR: {err} | {label}")
    _PROD_LAST_ERROR = ""
    if out == "abortado":
        _PROD_PIECE_SEG_KEY = None


def _prod_log_piece_segment() -> None:
    """Separador de pieza (R/L)."""
    _prod_write(f"-------- {_prod_piece_label()} --------")


def _prod_note_piece_segment() -> None:
    """Header nuevo si cambió la pieza; si es la misma tras error → reanudado."""
    global _PROD_PIECE_SEG_KEY
    key = _prod_piece_seg_key()
    if _PROD_PIECE_SEG_KEY != key:
        _prod_log_piece_segment()
        _PROD_PIECE_SEG_KEY = key
    elif _PROD_LAST_ERROR:
        _prod_log_error_outcome("reanudado")


def _cadence_mark_interrupted() -> None:
    """Marca el intervalo de cadencia en curso como interrumpido (fuera del promedio)."""
    global _CADENCE_INTERRUPTED
    _CADENCE_INTERRUPTED = True


def _cadence_on_gripper_off() -> None:
    """Cadencia productiva: Gripper OFF confirmado (paso 7). No usa el paso 8."""
    global _LAST_PIECE_S, _PREV_PIECE_END_T, _PIECE_TICK0
    global _PROD_CADENCE_SAMPLES, _CADENCE_INTERRUPTED, _CADENCE_RECORDED
    global _PROD_COMPLETE_PENDING
    if _CADENCE_RECORDED:
        return
    now = time.perf_counter()
    first = _PREV_PIECE_END_T is None
    if not first:
        dt = now - float(_PREV_PIECE_END_T)
    elif _CADENCE_T0 is not None:
        dt = now - float(_CADENCE_T0)
    else:
        dt = 0.0
    if dt < 0.0:
        dt = 0.0
    _LAST_PIECE_S = dt
    _CADENCE_RECORDED = True
    interrupted = bool(_CADENCE_INTERRUPTED)
    if interrupted:
        kind = "INTERRUPTED"
    elif first:
        kind = "FIRST"
    else:
        kind = "NORMAL"
    if kind == "NORMAL" and dt > 0.0:
        _PROD_CADENCE_SAMPLES.append(dt)
    _PREV_PIECE_END_T = now
    _CADENCE_INTERRUPTED = False
    _PIECE_TICK0 = time.time()
    _set_machine_ui(tiempo_ciclo_s=round(_LAST_PIECE_S, 1))
    _PROD_COMPLETE_PENDING = (_LAST_PIECE_S, kind)


def _prod_log_summary(done: int, total: int, avg_cadence: float) -> None:
    _prod_write(f"SUMMARY | AVG CADENCE: {avg_cadence:.3f} s")
    _op_ui_lot_close("Completado")


# --- Log de UI del operador ---
_OP_UI_LOG_LOCK = threading.Lock()
_OP_UI_LOT_OPEN = False
_OP_UI_ACTION_LABELS = {
    "start": "Iniciar lote",
    "resume": "Reanudar",
    "pause": "Pausa",
    "stop": "Detener",
    "reset": "Reset",
    "step_start": "Paso a paso — Iniciar",
    "step_next": "Paso a paso — Siguiente",
    "recovery_skip": "SKIP recuperación",
    "recovery_done": "Volver y reanudar",
    "recovery_confirm_piezas": "Confirmar sensores apagados",
    "recovery_confirm_manguera": "Confirmar sensores apagados",
    "recovery_invalidate_sensors": "Invalidar sensores",
    "recovery_purga_start": "Purgar",
    "recovery_retry_purga": "Reintentar sensores",
    "recovery_cancel_purga": "Detener purga",
    "recovery_material_liberar": "Liberar piezas",
    "recovery_material_liberar_continue": "Continuar liberación",
    "recovery_material_expulsar": "Expulsar",
    "recovery_material_liberar_helper": "Liberar",
    "recovery_material_continue": "Continuar material",
    "recovery_material_inspect": "Inspección material",
    "purga_start": "Purga START",
    "purga_end": "Purga END",
    "purga_abort": "Purga ABORTADA",
    "posicion_inicial": "Posición inicial",
    "habilitar_lado": "Habilitar lado",
    "materialista": "Andon materialista",
    "jefe": "Andon jefe",
    "tecnico": "Andon técnico",
}


def _op_ui_write(line: str) -> None:
    stamped = f"{_prod_ts()} | {line}"
    with _OP_UI_LOG_LOCK:
        OPERATOR_UI_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with OPERATOR_UI_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(stamped + "\n")


def _op_ui_lot_open() -> None:
    global _OP_UI_LOT_OPEN
    lot_id = int(_LOT.get("log_id") or 0)
    qty = int(_LOT.get("qty_total") or 0)
    sides = str(_LOT.get("sides") or _LOT.get("cycle_sides") or "").upper() or "?"
    _op_ui_write(
        f"======== LOTE {lot_id} | Cantidad: {qty} | Lados: {sides} ========"
    )
    _OP_UI_LOT_OPEN = True


def _op_ui_lot_close(reason: str = "FIN") -> None:
    global _OP_UI_LOT_OPEN
    if not _OP_UI_LOT_OPEN:
        return
    lot_id = int(_LOT.get("log_id") or 0)
    _op_ui_write(f"======== LOTE {lot_id} | {reason} ========")
    _OP_UI_LOT_OPEN = False


def _op_ui_should_log() -> bool:
    if _OP_UI_LOT_OPEN or _LOT.get("active") or _LOT.get("tray_wait"):
        return True
    try:
        return bool(_recovery_get().get("active"))
    except Exception:
        return False


def _op_ui_log_action(action_name: str, data: dict | None = None) -> None:
    """Registra decisión/acción de UI durante lote o recuperación."""
    name = str(action_name or "").strip()
    if not name:
        return
    if not _op_ui_should_log() and name not in ("start", "step_start"):
        return
    label = _OP_UI_ACTION_LABELS.get(name, name)
    parts: list[str] = []
    if _LOT.get("active") or _OP_UI_LOT_OPEN:
        try:
            parts.append(_prod_piece_label())
        except Exception:
            pass
    parts.append(label)
    emp = ""
    if isinstance(data, dict):
        emp = str(data.get("empleado") or "").strip()
    if emp:
        parts.append(f"Empleado {emp}")
    _op_ui_write(" | ".join(parts))


_OP_UI_PARAM_LABELS = {
    "cut_comp_dual_mm": "Comp Dual",
    "cut_comp_r_mm": "Comp R",
    "cut_comp_l_mm": "Comp L",
    "feed_sides": "Lados feed",
    "ms_holder_enc_stable": "ms Holder/Enc",
    "ms_after_feed": "ms tras feed",
    "ms_lm_at_cut": "ms LM corte",
    "ms_lm_at_discharge": "ms LM descarga",
    "ms_cutter_on": "ms cortador",
    "ms_after_cutter": "ms tras corte",
    "ms_after_grip_release": "ms soltar pinzas",
    "ms_before_overlap_feed": "ms antes feed solape",
    "ms_at_home_end": "ms en home",
    "deposit_batch_size": "Batch depósito",
    "deposit_scrap_mm": "Depósito scrap mm",
    "deposit_work_gap_mm": "Gap trabajo desde scrap mm",
    "deposit_stack_gap_mm": "Separación batches mm",
    "gripper_clearance_mm": "Despeje pinzas mm",
}

_OP_UI_NESTED_PARAM_LABELS = {
    "feed_stage.R.laser_debounce_ms": "Debounce láser R ms",
    "feed_stage.L.laser_debounce_ms": "Debounce láser L ms",
    "feed_stage.dual_speed_enable": "Doble velocidad feed",
    "feed_stage.laser_confirm_enable": "Confirmación láser tras el paro",
    "feeder.R.profile_velocity_pps": "Feed R primaria RPM",
    "feeder.R.secondary_velocity_pps": "Feed R secundaria RPM",
    "feeder.R.speed_switch_ms": "Feed R cambio vel ms",
    "feeder.R.target_position_counts": "Feed R target counts",
    "feeder.L.profile_velocity_pps": "Feed L primaria RPM",
    "feeder.L.secondary_velocity_pps": "Feed L secundaria RPM",
    "feeder.L.speed_switch_ms": "Feed L cambio vel ms",
    "feeder.L.target_position_counts": "Feed L target counts",
    "lmguide.pr_speed_rpm": "LM vel corte RPM",
    "lmguide.accel_ms": "LM accel corte ms",
    "lmguide.decel_ms": "LM decel corte ms",
    "lmguide.travel_pr_speed_rpm": "LM vel viaje RPM",
    "lmguide.travel_accel_ms": "LM accel viaje ms",
    "lmguide.travel_decel_ms": "LM decel viaje ms",
    "lmguide.pos_puu": "LM pos mm",
    "lmguide.steps_per_mm": "LM pasos/mm",
    "L.rpm": "PreAlim L RPM",
    "L.puller_rpm": "PreAlim L puller RPM",
    "L.settle_ms": "PreAlim L settle ms",
    "L.on_s": "PreAlim L on s",
    "L.empty_idle_ms": "PreAlim L idle holgura vacía ms",
    "R.rpm": "PreAlim R RPM",
    "R.puller_rpm": "PreAlim R puller RPM",
    "R.settle_ms": "PreAlim R settle ms",
    "R.on_s": "PreAlim R on s",
    "R.empty_idle_ms": "PreAlim R idle holgura vacía ms",
    "target_length_mm": "Motion target length mm",
    "modelo_id": "Motion modelo",
    "measure_comp_mm": "Motion measure_comp mm",
}


def _op_ui_fmt_val(value) -> str:
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, bool):
        return "sí" if value else "no"
    return str(value)


def _op_ui_flatten(obj, prefix: str = "") -> dict:
    """Dict anidado → claves con punto (feeder.R.speed_switch_ms)."""
    out: dict = {}
    if not isinstance(obj, dict):
        return out
    for raw_k, raw_v in obj.items():
        key = f"{prefix}.{raw_k}" if prefix else str(raw_k)
        if isinstance(raw_v, dict):
            out.update(_op_ui_flatten(raw_v, key))
        else:
            out[key] = raw_v
    return out


def _op_ui_fmt_nested_val(key: str, value, *, steps_per_mm: float | None = None) -> str:
    """Unidades HMI: feed PPS→RPM; LM pos PUU→mm."""
    if key.endswith(".profile_velocity_pps") or key.endswith(".secondary_velocity_pps"):
        try:
            rpm = float(value) * 60.0 / float(FEED_SHAFT_INC_PER_REV)
            return _op_ui_fmt_val(rpm)
        except (TypeError, ValueError):
            return _op_ui_fmt_val(value)
    if key == "lmguide.pos_puu" and steps_per_mm and float(steps_per_mm) != 0:
        try:
            mm = float(value) / float(steps_per_mm) * float(LMGUIDE_PUU_SIGN)
            return _op_ui_fmt_val(round(mm, 3))
        except (TypeError, ValueError):
            return _op_ui_fmt_val(value)
    return _op_ui_fmt_val(value)


def _op_ui_log_param_changes(changes: list[str]) -> None:
    """Registra todo cambio de parámetros/ajustes guardado desde la HMI."""
    if not changes:
        return
    parts: list[str] = []
    if _LOT.get("active") or _OP_UI_LOT_OPEN:
        try:
            parts.append(_prod_piece_label())
        except Exception:
            pass
    parts.append("Parámetro")
    parts.append("; ".join(changes))
    _op_ui_write(" | ".join(parts))


def _op_ui_values_equal(old_v, new_v) -> bool:
    if old_v == new_v:
        return True
    if not isinstance(old_v, bool) and not isinstance(new_v, bool):
        try:
            if float(old_v) == float(new_v):
                return True
        except (TypeError, ValueError):
            pass
    elif _parse_bool(old_v, False) == _parse_bool(new_v, False) and isinstance(
        old_v, (bool, int)
    ) and isinstance(new_v, (bool, int)):
        return True
    return False


def _op_ui_diff_params(before: dict, after: dict, keys) -> list[str]:
    out: list[str] = []
    for key in keys:
        if key not in before and key not in after:
            continue
        old_v = before.get(key)
        new_v = after.get(key)
        if _op_ui_values_equal(old_v, new_v):
            continue
        lab = _OP_UI_PARAM_LABELS.get(key, key)
        out.append(f"{lab} {_op_ui_fmt_val(old_v)}→{_op_ui_fmt_val(new_v)}")
    return out


def _op_ui_diff_nested(
    before: dict,
    after: dict,
    *,
    labels: dict | None = None,
    skip_keys: set | None = None,
) -> list[str]:
    """Diff de dicts anidados (Motion / PreFeeder / data) a líneas de operator.log."""
    lab_map = labels if isinstance(labels, dict) else _OP_UI_NESTED_PARAM_LABELS
    skip = skip_keys or set()
    before_f = _op_ui_flatten(before)
    after_f = _op_ui_flatten(after)
    steps = None
    try:
        steps = float(
            (after.get("lmguide") or {}).get("steps_per_mm")
            if isinstance(after.get("lmguide"), dict)
            else after_f.get("lmguide.steps_per_mm")
        )
    except (TypeError, ValueError):
        steps = None
    out: list[str] = []
    for key in sorted(set(before_f) | set(after_f)):
        if key in skip:
            continue
        old_v = before_f.get(key)
        new_v = after_f.get(key)
        if _op_ui_values_equal(old_v, new_v):
            continue
        lab = lab_map.get(key, key)
        out.append(
            f"{lab} {_op_ui_fmt_nested_val(key, old_v, steps_per_mm=steps)}"
            f"→{_op_ui_fmt_nested_val(key, new_v, steps_per_mm=steps)}"
        )
    return out


def _prod_log_error(code: str, mensaje: str) -> None:
    """Escribe el error al caer; guarda texto para el cierre al reanudar/skip/abort."""
    global _PROD_LAST_ERROR
    _PROD_LAST_ERROR = str(mensaje or code or "").strip()
    _prod_emit_pending_piece_close()
    if not _PROD_LAST_ERROR:
        return
    _prod_write(f"-------- ERROR: {_PROD_LAST_ERROR}")
    if _op_ui_should_log() or _OP_UI_LOT_OPEN:
        try:
            _op_ui_write(f"ERROR: {_PROD_LAST_ERROR}")
        except Exception:
            pass


_DEFAULT_CYCLE_PARAMS = {
    "ms_holder_enc_stable": 100,
    "ms_after_feed": 100,
    "ms_lm_at_cut": 100,
    "ms_lm_at_discharge": 100,
    "ms_cutter_on": 50,
    "ms_after_cutter": 100,
    "ms_after_grip_release": 50,
    "ms_before_overlap_feed": 50,
    "ms_at_home_end": 50,
    "cut_offset_mm": 0.0,
    "cut_comp_mode": True,
    "cut_comp_dual_mm": 0.0,
    "cut_comp_r_mm": 0.0,
    "cut_comp_l_mm": 0.0,
    "deposit_batch_size": 50,
    "deposit_scrap_mm": PURGE_DEPOSIT_MM,
    "deposit_work_gap_mm": 50.0,
    "deposit_stack_gap_mm": 100.0,
    "deposit_max_travel_mm": LMGUIDE_MAX_TRAVEL_MM,
    "gripper_clearance_mm": 20.0,
    "feed_sides": "R",
}

_HMI_CYCLE_EXTRA_KEYS = (
    "cantidad",
    "numero_modelo",
    "longitud_modelo_mm",
    "modelo_desc",
    "modelo_color",
    "app_mode",
)

_WORK_ORDER = {
    "status": "sin_orden",
    "error": "",
    "item": "",
    "desc": "",
    "length_mm": None,
    "color": None,
    "qty": None,
    "updated_at": None,
}
_WORK_ORDER_FETCH_LOCK = threading.Lock()
_WORK_ORDER_FETCHING = False
_WORK_ORDER_SEQ = 0

_APP_MODE = "produccion"
_PROD_SNAPSHOT = None
TRIAL_MODEL = {
    "item": "TRIAL-TUBE",
    "desc": "Modelo trial (develop)",
    "longitud_mm": 575.0,
    "color": "GREEN",
    "qty": 10,
}

# Estado inicial (orquestador + UI)
_MACHINE_STATE = {
    "estado": "idle",
    "estado_label": "En espera",
    "mensaje": "",
    "progreso_pct": 0,
    "ciclo_paso_id": "",
    "ciclo_paso_label": "",
    "ciclo_paso_indice": 0,
    "ciclo_paralelo_id": "",
    "ciclo_en_curso": False,
    "ciclo_error": "",
    "ciclo_feed": {"R": None, "L": None},
    "numero_modelo": "",
    "modelo_desc": "",
    "modelo_color": None,
    "cantidad": 1,
    "longitud_modelo_mm": None,
    "compensacion_medicion_mm": 0.0,
    "tiempo_ciclo_s": None,
    "tiempo_estimado_s": 0,
    "tiempo_corriendo_s": 0,
    "rutina": "",
    "rutina_fase": "",
    "rutina_manos": False,
    "post_error_purga": False,
    "lote_terminado_until": 0.0,
    "recovery": {
        "active": False,
        "step": "",
        "code": "",
        "mensaje": "",
        "kind": "",
        "side": "",
        "origin": "",
        "busy": False,
    },
    "ciclos_mant": 0,
    "ciclos_mant_r": 0,
    "ciclos_mant_l": 0,
    "checklist": {
        "ok": os.environ.get("HMI_CHECKLIST_SKIP", "0").strip() == "1",
        "paso": 1,
        "empleado": "",
        "com_results": {},
        "com_ok": False,
        "hw_init_ok": False,
        "aire_ok": False,
        "aire_sample": None,
        "piezas_cortadas": False,
        "mm_l": None,
        "mm_r": None,
    },
    "actuators": {
        "state": "offline",
        "stage": "",
    },
    "andon_call": "",
    "andon_buzzer_muted": False,
}

_HW_INIT_STAGE_LABELS = {
    "feeder_init": "feeder",
    "lmguide_init": "lmguide",
    "lmguide_home": "home",
}


def _actuators_set(state: str, stage: str = "") -> None:
    """Actualiza Offline / etapa (feeder|lmguide|home) / Online para la franja Motion."""
    st = str(state or "offline").strip().lower()
    if st not in ("offline", "initializing", "online"):
        st = "offline"
    stage_txt = str(stage or "").strip() if st == "initializing" else ""
    with _STATE_LOCK:
        act = _MACHINE_STATE.setdefault(
            "actuators", {"state": "offline", "stage": ""}
        )
        act["state"] = st
        act["stage"] = stage_txt


def _actuators_sync_from_motion_status(status: dict | None) -> bool:
    """Marca online solo si ready + servo_on + lm_homed. Baja a offline si falta algo."""
    if not isinstance(status, dict):
        return False
    _side_note_motion_material(status)
    ready = (
        status.get("feeder_r_ready") is True
        and status.get("feeder_l_ready") is True
        and status.get("lm_homed") is True
        and status.get("feeder_r_servo_on") is True
        and status.get("feeder_l_servo_on") is True
        and status.get("lm_servo_on") is True
    )
    if ready:
        _actuators_set("online")
        return True
    act = (_MACHINE_STATE.get("actuators") or {})
    if str(act.get("state") or "") != "initializing":
        known_off = (
            status.get("feeder_r_servo_on") is False
            or status.get("feeder_l_servo_on") is False
            or status.get("lm_servo_on") is False
            or status.get("feeder_r_ready") is False
            or status.get("feeder_l_ready") is False
        )
        if known_off and str(act.get("state") or "") == "online":
            _actuators_set("offline")
    return False


def _hw_init_on_line(msg: dict) -> None:
    """Etapas intermedias de motion_hw_init (sin cerrar la espera de la respuesta final)."""
    if not isinstance(msg, dict):
        return
    op = str(msg.get("op") or "")
    if op == "hw_init_stage":
        key = str(msg.get("stage") or "").strip()
        label = _HW_INIT_STAGE_LABELS.get(key) or key.replace("_", " ")
        if label:
            _actuators_set("initializing", label)
        return
    if op == "feeder_init" and msg.get("ok") is True:
        _actuators_set("initializing", "lmguide")

def _dig(src, path, default):
    cur = src
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return cur


def _as_float(src, path, default):
    try:
        return float(_dig(src, path, default))
    except (TypeError, ValueError):
        return float(default)


def _as_int(src, path, default):
    try:
        return int(round(float(_dig(src, path, default))))
    except (TypeError, ValueError):
        return int(default)


def _clamp_lm_pr_speed_rpm(value) -> float:
    try:
        x = float(value)
    except (TypeError, ValueError):
        x = 1200.0
    return max(LMGUIDE_PR_RPM_MIN, min(LMGUIDE_PR_RPM_MAX, x))


def _clamp_lm_ramp_ms(value, default: int) -> int:
    try:
        x = int(round(float(value)))
    except (TypeError, ValueError):
        x = int(default)
    return max(LMGUIDE_RAMP_MS_MIN, min(LMGUIDE_RAMP_MS_MAX, x))


def _as_bool(src, path, default=False) -> bool:
    value = _dig(src, path, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "on", "yes")
    return bool(value)


def _canonical_motion_tune(src):
    """Parámetros persistidos en Motion.json. Defaults alineados con Parameters.h."""
    src = src if isinstance(src, dict) else {}
    pri_r = _clamp_feed_pps(_dig(src, ("feeder", "R", "profile_velocity_pps"), 42500), 42500)
    pri_l = _clamp_feed_pps(_dig(src, ("feeder", "L", "profile_velocity_pps"), 42500), 42500)
    sec_r = _clamp_feed_pps(
        _dig(src, ("feeder", "R", "secondary_velocity_pps"), pri_r), pri_r
    )
    sec_l = _clamp_feed_pps(
        _dig(src, ("feeder", "L", "secondary_velocity_pps"), pri_l), pri_l
    )
    if sec_r > pri_r:
        sec_r = pri_r
    if sec_l > pri_l:
        sec_l = pri_l

    sw_legacy = _dig(src, ("feed_stage", "speed_switch_ms"), None)
    sw_r = _clamp_speed_switch_ms(
        _dig(src, ("feeder", "R", "speed_switch_ms"), sw_legacy
             if sw_legacy is not None else FEED_SPEED_SWITCH_MS_DEFAULT),
        FEED_SPEED_SWITCH_MS_DEFAULT,
    )
    sw_l = _clamp_speed_switch_ms(
        _dig(src, ("feeder", "L", "speed_switch_ms"), sw_legacy
             if sw_legacy is not None else FEED_SPEED_SWITCH_MS_DEFAULT),
        FEED_SPEED_SWITCH_MS_DEFAULT,
    )

    deb_legacy = _dig(src, ("feed_stage", "laser_debounce_ms"), None)
    deb_r = _clamp_laser_debounce_ms(
        _dig(src, ("feed_stage", "R", "laser_debounce_ms"),
             deb_legacy if deb_legacy is not None else FEED_LASER_DEBOUNCE_MS_DEFAULT),
        FEED_LASER_DEBOUNCE_MS_DEFAULT,
    )
    deb_l = _clamp_laser_debounce_ms(
        _dig(src, ("feed_stage", "L", "laser_debounce_ms"),
             deb_legacy if deb_legacy is not None else FEED_LASER_DEBOUNCE_MS_DEFAULT),
        FEED_LASER_DEBOUNCE_MS_DEFAULT,
    )

    return {
        "feeder": {
            "R": {
                "profile_velocity_pps": pri_r,
                "secondary_velocity_pps": sec_r,
                "speed_switch_ms": sw_r,
                "target_position_counts": _as_int(src, ("feeder", "R", "target_position_counts"), 42500),
            },
            "L": {
                "profile_velocity_pps": pri_l,
                "secondary_velocity_pps": sec_l,
                "speed_switch_ms": sw_l,
                "target_position_counts": _as_int(src, ("feeder", "L", "target_position_counts"), 42500),
            },
        },
        "lmguide": {
            "pr_speed_rpm": _clamp_lm_pr_speed_rpm(_as_float(src, ("lmguide", "pr_speed_rpm"), 1200.0)),
            "accel_ms": _clamp_lm_ramp_ms(
                _dig(src, ("lmguide", "accel_ms"), LMGUIDE_ACCEL_MS_DEFAULT),
                LMGUIDE_ACCEL_MS_DEFAULT,
            ),
            "decel_ms": _clamp_lm_ramp_ms(
                _dig(src, ("lmguide", "decel_ms"), LMGUIDE_DECEL_MS_DEFAULT),
                LMGUIDE_DECEL_MS_DEFAULT,
            ),
            "travel_pr_speed_rpm": _clamp_lm_pr_speed_rpm(
                _as_float(src, ("lmguide", "travel_pr_speed_rpm"), LMGUIDE_TRAVEL_RPM)
            ),
            "travel_accel_ms": _clamp_lm_ramp_ms(
                _dig(src, ("lmguide", "travel_accel_ms"), LMGUIDE_TRAVEL_ACCEL_MS),
                LMGUIDE_TRAVEL_ACCEL_MS,
            ),
            "travel_decel_ms": _clamp_lm_ramp_ms(
                _dig(src, ("lmguide", "travel_decel_ms"), LMGUIDE_TRAVEL_DECEL_MS),
                LMGUIDE_TRAVEL_DECEL_MS,
            ),
            "pos_puu": _as_int(src, ("lmguide", "pos_puu"), 0),
            "steps_per_mm": _clamp_lm_steps_per_mm(
                _as_float(src, ("lmguide", "steps_per_mm"), LMGUIDE_STEPS_PER_MM)
            ),
        },
        "feed_stage": {
            "dual_speed_enable": _as_bool(src, ("feed_stage", "dual_speed_enable"), True),
            "laser_confirm_enable": _as_bool(src, ("feed_stage", "laser_confirm_enable"), True),
            "R": {"laser_debounce_ms": deb_r},
            "L": {"laser_debounce_ms": deb_l},
        },
    }


def _save_motion_tune(tune):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MOTION_PATH.write_text(
        json.dumps(tune, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _load_motion_tune():
    if not MOTION_PATH.exists():
        tune = _canonical_motion_tune({})
        _save_motion_tune(tune)
        return tune
    with MOTION_PATH.open(encoding="utf-8-sig") as f:
        data = json.load(f)
    return _canonical_motion_tune(data)


def _canonical_prefeeder_side(src: dict, side: str) -> dict:
    src = src if isinstance(src, dict) else {}
    defaults = {
        "L": {
            "rpm": 60.0,
            "puller_rpm": 60.0,
            "settle_ms": 150,
            "on_s": 2.0,
            "empty_idle_ms": 5000,
        },
        "R": {
            "rpm": 60.0,
            "puller_rpm": 60.0,
            "settle_ms": 150,
            "on_s": 2.0,
            "empty_idle_ms": 5000,
        },
    }[side]
    block = src.get(side) if isinstance(src.get(side), dict) else {}
    empty_idle_ms = _as_int(block, ("empty_idle_ms",), defaults["empty_idle_ms"])
    if empty_idle_ms < 1000:
        empty_idle_ms = 1000
    if empty_idle_ms > 20000:
        empty_idle_ms = 20000
    return {
        "rpm": _as_float(block, ("rpm",), defaults["rpm"]),
        "puller_rpm": _as_float(block, ("puller_rpm",), defaults["puller_rpm"]),
        "settle_ms": _as_int(block, ("settle_ms",), defaults["settle_ms"]),
        "on_s": _as_float(block, ("on_s",), defaults["on_s"]),
        "empty_idle_ms": empty_idle_ms,
    }


def _canonical_prefeeder_tune(src):
    src = src if isinstance(src, dict) else {}
    return {
        "L": _canonical_prefeeder_side(src, "L"),
        "R": _canonical_prefeeder_side(src, "R"),
    }


def _save_prefeeder_tune(tune: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PFEEDER_PATH.write_text(
        json.dumps(tune, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _load_prefeeder_tune():
    if not PFEEDER_PATH.exists():
        tune = _canonical_prefeeder_tune({})
        _save_prefeeder_tune(tune)
        return tune
    with PFEEDER_PATH.open(encoding="utf-8-sig") as f:
        data = json.load(f)
    return _canonical_prefeeder_tune(data)


def _prefeeder_cfg_signature(side_cfg: dict) -> tuple:
    c = side_cfg
    return (
        round(c["rpm"], 2),
        round(c["puller_rpm"], 2),
        c["settle_ms"],
        round(c["on_s"], 3),
        c["empty_idle_ms"],
    )


_MOTION_DATA = {
    "target_length_mm": None,
    "modelo_id": "",
    "measure_comp_mm": 0.0,
}

_MOTION_CFG = {
    "ok": False,
    "tune_fp": "",
    "data_fp": "",
    "last_sync_s": 0.0,
}


def _motion_data_fingerprint(data: dict | None = None) -> str:
    d = data if isinstance(data, dict) else _MOTION_DATA
    return (
        f"{d.get('modelo_id') or ''}|"
        f"{float(d.get('target_length_mm') or 0):.4f}|"
        f"{float(d.get('measure_comp_mm') or 0):.4f}"
    )


def _motion_tune_fingerprint(tune: dict | None = None) -> str:
    t = _canonical_motion_tune(tune or _load_motion_tune())
    return _compact(_motion_tune_flat(t))


def _lm_profile_name(*, for_cut: bool = False) -> str:
    return "cut" if for_cut else "travel"


def _lm_cmd_fields(tune: dict | None = None, *, for_cut: bool = False) -> dict:
    """Rampas LM embebidas (compat / sync). Ciclo slim usa profile cut|travel."""
    lm = _canonical_motion_tune(tune or {})["lmguide"]
    if for_cut:
        return {
            "lm_pr_speed_rpm": lm["pr_speed_rpm"],
            "lm_accel_ms": lm["accel_ms"],
            "lm_decel_ms": lm["decel_ms"],
        }
    return {
        "lm_pr_speed_rpm": lm["travel_pr_speed_rpm"],
        "lm_accel_ms": lm["travel_accel_ms"],
        "lm_decel_ms": lm["travel_decel_ms"],
    }


def _lm_move_exec_fields(tune: dict | None = None, *, for_cut: bool = False) -> dict:
    """Campos de ejecución LM: profile si config OK; rampas si no."""
    fields = {"profile": _lm_profile_name(for_cut=for_cut)}
    if not _MOTION_CFG.get("ok"):
        fields.update(_lm_cmd_fields(tune, for_cut=for_cut))
    return fields


def _motion_tune_flat(tune: dict) -> dict:
    tune = _canonical_motion_tune(tune)
    feed = tune["feeder"]
    lm = tune["lmguide"]
    fs = tune["feed_stage"]
    flat = {
        "op": "set_tune",
        "feed_r_vel_pps": feed["R"]["profile_velocity_pps"],
        "feed_r_vel2_pps": feed["R"]["secondary_velocity_pps"],
        "feed_r_target_counts": feed["R"]["target_position_counts"],
        "feed_l_vel_pps": feed["L"]["profile_velocity_pps"],
        "feed_l_vel2_pps": feed["L"]["secondary_velocity_pps"],
        "feed_l_target_counts": feed["L"]["target_position_counts"],
        "lm_pos_puu": lm["pos_puu"],
        "feed_dual_speed_enable": fs["dual_speed_enable"],
        "feed_laser_confirm_enable": fs["laser_confirm_enable"],
        "feed_r_laser_debounce_ms": fs["R"]["laser_debounce_ms"],
        "feed_l_laser_debounce_ms": fs["L"]["laser_debounce_ms"],
        "feed_r_speed_switch_ms": feed["R"]["speed_switch_ms"],
        "feed_l_speed_switch_ms": feed["L"]["speed_switch_ms"],
        "lm_pr_speed_rpm": lm["pr_speed_rpm"],
        "lm_accel_ms": lm["accel_ms"],
        "lm_decel_ms": lm["decel_ms"],
        "lm_travel_pr_speed_rpm": lm["travel_pr_speed_rpm"],
        "lm_travel_accel_ms": lm["travel_accel_ms"],
        "lm_travel_decel_ms": lm["travel_decel_ms"],
    }
    return flat


def _compact(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def _clamp_lm_steps_per_mm(value, default=None) -> float:
    """Escala PUU/mm del LM Guide. Acotada ±50 % respecto al default de fábrica."""
    base = float(LMGUIDE_STEPS_PER_MM if default is None else default)
    try:
        x = float(value)
    except (TypeError, ValueError):
        return base
    if not math.isfinite(x) or x <= 0:
        return base
    lo = LMGUIDE_STEPS_PER_MM * 0.5
    hi = LMGUIDE_STEPS_PER_MM * 1.5
    return max(lo, min(hi, x))


def _lm_steps_per_mm(tune=None) -> float:
    """Escala activa (Motion.json) o default de fábrica."""
    if tune is None:
        try:
            tune = _load_motion_tune()
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return float(LMGUIDE_STEPS_PER_MM)
    if isinstance(tune, dict):
        lm = tune.get("lmguide")
        if isinstance(lm, dict) and lm.get("steps_per_mm") is not None:
            return _clamp_lm_steps_per_mm(lm.get("steps_per_mm"))
    return float(LMGUIDE_STEPS_PER_MM)


def _snap_lm_mm(mm) -> float:
    """Redondea mm a la resolución del LM Guide (0.10 mm = tol. de llegada)."""
    try:
        x = float(mm)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(x):
        return 0.0
    return round(round(x / LMGUIDE_MM_RES) * LMGUIDE_MM_RES, 1)


def _mm_to_puu(mm, tune=None) -> int:
    snapped = _snap_lm_mm(mm)
    return int(round(LMGUIDE_PUU_SIGN * snapped * _lm_steps_per_mm(tune)))


def _puu_to_mm(puu, tune=None) -> float:
    steps = _lm_steps_per_mm(tune)
    if steps == 0:
        return 0.0
    return _snap_lm_mm(float(puu) / (float(LMGUIDE_PUU_SIGN) * steps))


def _lm_note_mm(mm) -> None:
    _LM_POS["mm"] = abs(_snap_lm_mm(mm))
    _LM_POS["valid"] = True


def _lm_note_move_reply(msg: dict | None) -> None:
    if not isinstance(msg, dict) or msg.get("ok") is not True:
        return
    raw = msg.get("actual_puu")
    if raw is None:
        raw = msg.get("puu")
    try:
        puu = int(raw)
    except (TypeError, ValueError):
        if msg.get("lm_homed") is True:
            _lm_note_mm(0.0)
        return
    _lm_note_mm(_puu_to_mm(puu))


def _lm_pos_mm() -> float | None:
    if not _LM_POS.get("valid"):
        return None
    try:
        return float(_LM_POS.get("mm"))
    except (TypeError, ValueError):
        return None


def _mm_to_puu_scaled(mm, steps_per_mm: float) -> int:
    snapped = _snap_lm_mm(mm)
    return int(round(LMGUIDE_PUU_SIGN * snapped * float(steps_per_mm)))


def _lm_tol_puu(steps_per_mm: float) -> int:
    return int(round(LMGUIDE_MM_RES * float(steps_per_mm)))


_LM_MOVE_SEQ = 0
_LM_CUT_CONFIRM = {
    "valid": False,
    "move_id": 0,
    "target_puu": None,
    "actual_puu": None,
}
_LM_POS = {"valid": False, "mm": 0.0}
_CUT_PIECE = {
    "ready": False,
    "sides": "",
    "kind": "inicial",
    "plan": None,
    "cut_r": "",
    "cut_l": "",
    "apply_after": False,
}
_CUT_PENDING = None
_CUT_PATHS = {"valid": False, "r_puu": None, "l_puu": None}


def _cut_paths_invalidate() -> None:
    _CUT_PATHS["valid"] = False
    _CUT_PATHS["r_puu"] = None
    _CUT_PATHS["l_puu"] = None
    _lm_confirm_invalidate()


def _cut_path_for_side(side: str) -> int:
    return 3 if str(side).upper() == "L" else 1


def _release_cut_paths() -> None:
    _cut_paths_invalidate()
    try:
        _cycle_motion_send({"op": "lmguide_cut_release"}, timeout_s=2.0)
    except Exception:
        pass


def _ensure_cut_paths(cfg: dict | None = None) -> tuple[bool, str]:
    if cfg is None:
        if _LOT.get("active"):
            cfg = _lot_cut_cfg()
        elif isinstance(_CUT_PIECE.get("plan"), dict):
            plan = _CUT_PIECE["plan"]
            cfg = {"r_puu": plan.get("r_puu"), "l_puu": plan.get("l_puu")}
        else:
            cfg, err = _ensure_cut_cfg_for_piece()
            if err:
                return False, err
    if not isinstance(cfg, dict):
        return False, "Plan de corte incompleto."
    try:
        r_puu = int(cfg["r_puu"])
        l_puu = int(cfg["l_puu"])
    except (KeyError, TypeError, ValueError):
        return False, "Plan de corte incompleto."
    if (
        _CUT_PATHS.get("valid")
        and _CUT_PATHS.get("r_puu") == r_puu
        and _CUT_PATHS.get("l_puu") == l_puu
    ):
        return True, ""
    sent = _cycle_motion_send(
        {
            "op": "lmguide_cut_cfg",
            "r_puu": r_puu,
            "l_puu": l_puu,
            "verify": True,
        },
        timeout_s=4.0,
    )
    if not sent.get("sent"):
        _cut_paths_invalidate()
        return False, "No se configuraron las rutas de corte."
    msg = _motion_reply_op(sent, "lmguide_cut_cfg") or {}
    if not msg or not bool(msg.get("ok")):
        _cut_paths_invalidate()
        return False, "La configuración de PR1/PR3 no quedó verificada."
    try:
        if int(msg.get("r_read")) != r_puu or int(msg.get("l_read")) != l_puu:
            _cut_paths_invalidate()
            return False, "La lectura de PR1/PR3 no coincide con el plan."
    except (TypeError, ValueError):
        _cut_paths_invalidate()
        return False, "La lectura de PR1/PR3 no coincide con el plan."
    _CUT_PATHS["valid"] = True
    _CUT_PATHS["r_puu"] = r_puu
    _CUT_PATHS["l_puu"] = l_puu
    return True, ""


def _next_lm_move_id() -> int:
    global _LM_MOVE_SEQ
    _LM_MOVE_SEQ = (_LM_MOVE_SEQ + 1) & 0x7FFFFFFF
    if _LM_MOVE_SEQ == 0:
        _LM_MOVE_SEQ = 1
    return _LM_MOVE_SEQ


def _lm_confirm_invalidate() -> None:
    _LM_CUT_CONFIRM["valid"] = False
    _LM_CUT_CONFIRM["move_id"] = 0
    _LM_CUT_CONFIRM["target_puu"] = None
    _LM_CUT_CONFIRM["actual_puu"] = None


def _lm_reply_matches(msg: dict, move_id: int, puu: int | None) -> bool:
    if not isinstance(msg, dict) or msg.get("op") != "lmguide_move":
        return False
    try:
        if int(msg.get("move_id")) != int(move_id):
            return False
    except (TypeError, ValueError):
        return False
    if puu is None:
        return True
    try:
        return int(msg.get("puu")) == int(puu)
    except (TypeError, ValueError):
        return False


def _parse_cut_number(value, name: str) -> tuple[float | None, str]:
    if isinstance(value, bool) or value is None:
        return None, f"{name} no es un número válido."
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, f"{name} no es un número válido."
    if not math.isfinite(number):
        return None, f"{name} no es un número finito."
    return number, ""


def _validate_cut_comp_values(src: dict) -> tuple[dict | None, str]:
    out = {}
    for key, label in (
        ("cut_comp_dual_mm", "Compensación Dual"),
        ("cut_comp_r_mm", "Compensación R"),
        ("cut_comp_l_mm", "Compensación L"),
    ):
        raw = src.get(key, 0.0) if isinstance(src, dict) else None
        if raw is None:
            raw = 0.0
        number, err = _parse_cut_number(raw, label)
        if err:
            return None, err
        out[key] = _snap_lm_mm(number)
    return out, ""


def _build_frozen_cut_cfg(
    length, dual, comp_r, comp_l, steps_per_mm
) -> tuple[dict | None, str]:
    length_n, err = _parse_cut_number(length, "Longitud nominal")
    if err:
        return None, err
    if length_n <= 0:
        return None, "Longitud nominal inválida."
    steps_n, err = _parse_cut_number(steps_per_mm, "Escala PUU")
    if err:
        return None, err
    if steps_n <= 0:
        return None, "Escala de conversión a PUU inválida."
    comps, err = _validate_cut_comp_values(
        {
            "cut_comp_dual_mm": dual,
            "cut_comp_r_mm": comp_r,
            "cut_comp_l_mm": comp_l,
        }
    )
    if err:
        return None, err
    base = abs(length_n) - LMGUIDE_PIECE_OFFSET_MM
    dual_mm = float(comps["cut_comp_dual_mm"])
    comp_r_mm = float(comps["cut_comp_r_mm"])
    comp_l_mm = float(comps["cut_comp_l_mm"])
    r_mm = base + dual_mm + comp_r_mm
    l_mm = base + dual_mm + comp_l_mm
    if not math.isfinite(r_mm) or not math.isfinite(l_mm):
        return None, "Posición de corte no finita."
    travel = float(LMGUIDE_MAX_TRAVEL_MM)
    if abs(r_mm) > travel or abs(l_mm) > travel:
        return None, "Posición de corte fuera de la carrera del LM Guide."
    r_cmd = _snap_lm_mm(r_mm)
    l_cmd = _snap_lm_mm(l_mm)
    return {
        "valid": True,
        "length_mm": abs(length_n),
        "dual_mm": dual_mm,
        "comp_r_mm": comp_r_mm,
        "comp_l_mm": comp_l_mm,
        "base_mm": base,
        "r_mm": r_cmd,
        "l_mm": l_cmd,
        "r_puu": _mm_to_puu_scaled(r_cmd, steps_n),
        "l_puu": _mm_to_puu_scaled(l_cmd, steps_n),
        "steps_per_mm": steps_n,
    }, ""


def _freeze_lot_cut_cfg(params: dict, length: float) -> tuple[bool, str]:
    comps, err = _validate_cut_comp_values(params)
    if err:
        return False, err
    steps = _lm_steps_per_mm()
    cfg, err = _build_frozen_cut_cfg(
        length,
        comps["cut_comp_dual_mm"],
        comps["cut_comp_r_mm"],
        comps["cut_comp_l_mm"],
        steps,
    )
    if err or cfg is None:
        return False, err or "Plan de corte inválido."
    _LOT["cut_cfg"] = cfg
    _cut_paths_invalidate()
    _LOT["cut_comp_mode"] = True
    _LOT["cut_comp_dual_mm"] = cfg["dual_mm"]
    _LOT["cut_comp_r_mm"] = cfg["comp_r_mm"]
    _LOT["cut_comp_l_mm"] = cfg["comp_l_mm"]
    _LOT["length_mm"] = cfg["length_mm"]
    return True, ""


def _lot_cut_cfg() -> dict | None:
    cfg = _LOT.get("cut_cfg")
    if isinstance(cfg, dict) and cfg.get("valid"):
        return cfg
    return None


def _cut_piece_reset() -> None:
    _CUT_PIECE["ready"] = False
    _CUT_PIECE["sides"] = ""
    _CUT_PIECE["plan"] = None
    _CUT_PIECE["cut_r"] = ""
    _CUT_PIECE["cut_l"] = ""
    _lm_confirm_invalidate()


def _piece_sides_for_cut() -> str:
    if _MACHINE_STATE.get("rutina") == "checklist":
        return "LR"
    if _LOT.get("active"):
        return _lot_cycle_sides_now()
    return _feed_sides_of(_load_cycle_params())


def _plan_from_frozen(cfg: dict, sides: str) -> dict:
    sides = str(sides or "R").strip().upper()
    if sides not in ("R", "L", "LR"):
        sides = "R"
    r_mm = float(cfg["r_mm"])
    l_mm = float(cfg["l_mm"])
    r_puu = int(cfg["r_puu"])
    l_puu = int(cfg["l_puu"])
    comp_r = float(cfg["comp_r_mm"])
    comp_l = float(cfg["comp_l_mm"])

    def side_name(side: str) -> str:
        return {"R": "derecho", "L": "izquierdo", "LR": "L y R"}[side]

    def valve_of(side: str) -> str:
        return {"R": "cutter_r", "L": "cutter_l", "LR": "cutters"}[side]

    if sides == "R":
        order = [("R", r_mm, r_puu)]
    elif sides == "L":
        order = [("L", l_mm, l_puu)]
    elif r_puu == l_puu and comp_r == comp_l:
        order = [("LR", r_mm, r_puu)]
    elif r_puu == l_puu:
        order = [("R", r_mm, r_puu), ("L", l_mm, l_puu)]
    elif abs(r_puu) < abs(l_puu):
        order = [("R", r_mm, r_puu), ("L", l_mm, l_puu)]
    else:
        order = [("L", l_mm, l_puu), ("R", r_mm, r_puu)]

    first_side, first_mm, first_puu = order[0]
    if len(order) > 1:
        second_side, second_mm, second_puu = order[1]
    else:
        second_side, second_mm, second_puu = "", first_mm, first_puu
    last_mm = max(item[1] for item in order)
    return {
        "mode": True,
        "sequential": len(order) > 1,
        "base_mm": float(cfg["base_mm"]),
        "general_mm": float(cfg["dual_mm"]),
        "last_mm": last_mm,
        "first_side": first_side,
        "first_mm": first_mm,
        "first_puu": first_puu,
        "first_valve": valve_of(first_side),
        "first_label": side_name(first_side),
        "second_side": second_side,
        "second_mm": second_mm,
        "second_puu": second_puu,
        "second_valve": valve_of(second_side) if second_side else "",
        "second_label": side_name(second_side) if second_side else "",
        "comp_dual_mm": float(cfg["dual_mm"]),
        "comp_r_mm": float(cfg["comp_r_mm"]),
        "comp_l_mm": float(cfg["comp_l_mm"]),
        "r_mm": r_mm,
        "l_mm": l_mm,
        "r_puu": r_puu,
        "l_puu": l_puu,
        "same_puu": r_puu == l_puu,
        "length_mm": float(cfg["length_mm"]),
        "steps_per_mm": float(cfg["steps_per_mm"]),
        "sides": sides,
    }


def _ensure_cut_cfg_for_piece() -> tuple[dict | None, str]:
    if _LOT.get("active"):
        cfg = _lot_cut_cfg()
        if cfg is None:
            return None, "Plan de corte del lote incompleto."
        return cfg, ""
    params = _load_cycle_params()
    length = _target_length_mm()
    comps, err = _validate_cut_comp_values(params)
    if err:
        return None, err
    cfg, err = _build_frozen_cut_cfg(
        length,
        comps["cut_comp_dual_mm"],
        comps["cut_comp_r_mm"],
        comps["cut_comp_l_mm"],
        _lm_steps_per_mm(),
    )
    if err or cfg is None:
        return None, err or "Plan de corte inválido."
    return cfg, ""


def _capture_piece_cut_plan() -> tuple[dict | None, str]:
    if _CUT_PIECE.get("ready") and isinstance(_CUT_PIECE.get("plan"), dict):
        return _CUT_PIECE["plan"], ""
    cfg, err = _ensure_cut_cfg_for_piece()
    if err or cfg is None:
        return None, err or "Plan de corte inválido."
    sides = _piece_sides_for_cut()
    plan = _plan_from_frozen(cfg, sides)
    _CUT_PIECE["ready"] = True
    _CUT_PIECE["sides"] = sides
    _CUT_PIECE["plan"] = plan
    if _LOT.get("active"):
        _LOT["cut_mm"] = float(plan["last_mm"])
    return plan, ""


def _cut_sides_of_plan_side(side: str) -> tuple[str, ...]:
    raw = str(side or "").strip().upper()
    if raw == "LR":
        return ("R", "L")
    if raw in ("R", "L"):
        return (raw,)
    return ()


def _cut_route_side(side: str) -> str:
    """Motion solo admite ruta R o L. LR usa una de las rutas ya configuradas."""
    raw = str(side or "").strip().upper()
    if raw in ("L", "LR"):
        return "L" if raw == "L" else "R"
    return "R"


def _side_cut_state(side: str) -> str:
    sides = _cut_sides_of_plan_side(side)
    if not sides:
        return ""
    states = []
    for item in sides:
        if item == "R":
            states.append(str(_CUT_PIECE.get("cut_r") or ""))
        else:
            states.append(str(_CUT_PIECE.get("cut_l") or ""))
    if all(st == states[0] for st in states):
        return states[0]
    for want in ("uncertain", "started", "done"):
        if want in states:
            return want
    return ""


def _side_cut_mark(side: str, state: str) -> None:
    for item in _cut_sides_of_plan_side(side):
        if item == "R":
            _CUT_PIECE["cut_r"] = state
        elif item == "L":
            _CUT_PIECE["cut_l"] = state


def _piece_has_cut_progress() -> bool:
    return _side_cut_state("R") in ("done", "uncertain", "started") or _side_cut_state(
        "L"
    ) in ("done", "uncertain", "started")


def _prod_log_cut_side(
    side: str,
    plan: dict,
    *,
    target_mm: float,
    target_puu: int,
    actual_puu,
    move_id,
    position_ok: bool,
    cut_ok: bool | None,
) -> None:
    if cut_ok is not True:
        return
    for side_u in _cut_sides_of_plan_side(side):
        comp = plan["comp_r_mm"] if side_u == "R" else plan["comp_l_mm"]
        dim = (
            f"NOM={float(plan['length_mm']):.1f} | "
            f"DUAL={float(plan['comp_dual_mm']):+.1f} | "
            f"COMP_{side_u}={float(comp):+.1f} | "
            f"TARGET_MM={float(target_mm):.1f} | "
            f"TARGET_PUU={int(target_puu)}"
        )
        if _prod_defer_feed_logs():
            _PROD_CUT_LINES[side_u] = dim
            continue
        _prod_write(f"Feed {side_u}: /// Dimensionamiento: {dim}")


def _calibrate_lm_steps_per_mm(tune: dict, mm_cmd, mm_real) -> dict:
    """Recalcula steps_per_mm con un punto: pedido vs real medido."""
    try:
        cmd = abs(float(mm_cmd))
        real = abs(float(mm_real))
    except (TypeError, ValueError) as exc:
        raise ValueError("mm pedido y mm real tienen que ser números.") from exc
    if not math.isfinite(cmd) or not math.isfinite(real):
        raise ValueError("mm pedido y mm real tienen que ser números finitos.")
    if cmd < 1.0 or real < 1.0:
        raise ValueError("Usa al menos 1 mm de recorrido para calibrar.")
    old = _lm_steps_per_mm(tune)
    new = _clamp_lm_steps_per_mm(old * (cmd / real))
    out = _canonical_motion_tune(tune)
    out["lmguide"]["steps_per_mm"] = new
    return {
        "tune": out,
        "steps_per_mm_old": old,
        "steps_per_mm": new,
        "mm_cmd": _snap_lm_mm(cmd),
        "mm_real": _snap_lm_mm(real),
        "puu_cmd": _mm_to_puu(cmd, {**out, "lmguide": {**out["lmguide"], "steps_per_mm": old}}),
    }


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _feed_sides_of(params: dict) -> str:
    raw = str(params.get("feed_sides") or "R").strip().upper().replace(" ", "").replace("+", "")
    if raw in ("LR", "RL", "BOTH", "AMBOS"):
        return "LR"
    if raw == "L":
        return "L"
    return "R"


_PFEEDER_CODES_L = frozenset({"E093", "E094", "E095", "E099"})
_PFEEDER_CODES_R = frozenset({"E096", "E097", "E098", "E100"})
_PF_HOLGURA_LIMIT_CODES = frozenset({"E099", "E100"})


def _active_feed_sides(sides: str | None = None) -> tuple[str, ...]:
    """Lados que cuentan para Motion/PreFeeder según feed_sides."""
    raw = str(sides if sides is not None else _run_sides() or "R").strip().upper()
    if raw == "LR":
        return ("L", "R")
    if raw == "L":
        return ("L",)
    return ("R",)


def _piece_feed_lasers_confirmed(sides: str | None = None) -> bool:
    """True si _PIECE_FEED ya tiene láser ON en todos los lados activos (feed validado)."""
    for side in _active_feed_sides(sides):
        block = _PIECE_FEED.get(side) if isinstance(_PIECE_FEED, dict) else None
        if not isinstance(block, dict) or block.get("laser") is not True:
            return False
    return True


def _feed_stage_empty_error(feed: dict | None, sides: str | None = None) -> str:
    """Rechaza alimentación inválida del FeedStage.

    Láser ya ON al arrancar es material listo: Motion no alimenta ese lado y
    responde ok. El host no lo convierte en E035/E036.
    """
    for side in _active_feed_sides(sides):
        block = (feed or {}).get(side)
        if not isinstance(block, dict):
            return f"encoder_tolerance_{side.lower()}"
    return ""


def _parse_bool(value, default: bool = False) -> bool:
    """Convierte checkbox/JSON suelto a bool. No confundir con _as_bool(src, path, default)."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "si", "sí"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _cut_base_mm(length: float) -> float:
    """Posición base de corte: |largo| − 55 mm (sin compensación)."""
    return abs(length) - LMGUIDE_PIECE_OFFSET_MM


def _cut_comp_params_of(params: dict | None = None) -> dict:
    """Compensaciones de corte: dual sobre nominal, luego R/L independientes.

    Cada compensación se redondea a LMGUIDE_MM_RES (0.10 mm); valores como
    0.05 no aplican.
    """
    src = params if isinstance(params, dict) else _load_cycle_params()
    return {
        "cut_comp_mode": True,
        "cut_comp_dual_mm": _snap_lm_mm(src.get("cut_comp_dual_mm")),
        "cut_comp_r_mm": _snap_lm_mm(src.get("cut_comp_r_mm")),
        "cut_comp_l_mm": _snap_lm_mm(src.get("cut_comp_l_mm")),
        "cut_offset_mm": 0.0,
    }


def _build_cut_plan(length: float, params: dict | None, sides: str) -> dict:
    """
    Plan de corte LM Guide.
    - base = |largo| − 55
    - efectivo = base + cut_comp_dual_mm
    - Un lado: efectivo + compensación de ese lado.
    - LR: si las compensaciones R/L coinciden, un solo pulso simultáneo
      (cutters). Si difieren, un corte por lado. Orden: offset menor primero,
      mayor al final (despeje/depósito sobre last_mm).
    """
    base = _cut_base_mm(length)
    sides = str(sides or "R").strip().upper()
    if sides not in ("R", "L", "LR"):
        sides = "R"
    comps = _cut_comp_params_of(params)
    mode = True
    dual = float(comps["cut_comp_dual_mm"])
    efectivo = base + dual
    comp_r = float(comps["cut_comp_r_mm"])
    comp_l = float(comps["cut_comp_l_mm"])

    def side_name(side: str) -> str:
        return {"R": "derecho", "L": "izquierdo", "LR": "L y R"}[side]

    def valve_of(side: str) -> str:
        return {"R": "cutter_r", "L": "cutter_l", "LR": "cutters"}[side]

    def single(side: str, mm: float) -> dict:
        return {
            "mode": mode,
            "sequential": False,
            "base_mm": base,
            "general_mm": dual,
            "last_mm": mm,
            "first_side": side,
            "first_mm": mm,
            "first_valve": valve_of(side),
            "first_label": side_name(side),
            "second_side": "",
            "second_mm": mm,
            "second_valve": "",
            "second_label": "",
            "comp_dual_mm": dual,
            "comp_r_mm": comp_r,
            "comp_l_mm": comp_l,
        }

    if sides == "R":
        return single("R", efectivo + comp_r)
    if sides == "L":
        return single("L", efectivo + comp_l)

    if comp_r == comp_l:
        mm = efectivo + comp_r
        plan = single("LR", mm)
        plan["comp_r_mm"] = comp_r
        plan["comp_l_mm"] = comp_l
        return plan

    first_side, second_side = ("R", "L") if comp_r <= comp_l else ("L", "R")
    first_comp = comp_r if first_side == "R" else comp_l
    second_comp = comp_r if second_side == "R" else comp_l
    first_mm = efectivo + first_comp
    second_mm = efectivo + second_comp
    return {
        "mode": mode,
        "sequential": True,
        "base_mm": base,
        "general_mm": dual,
        "last_mm": second_mm,
        "first_side": first_side,
        "first_mm": first_mm,
        "first_valve": valve_of(first_side),
        "first_label": side_name(first_side),
        "second_side": second_side,
        "second_mm": second_mm,
        "second_valve": valve_of(second_side),
        "second_label": side_name(second_side),
        "comp_dual_mm": dual,
        "comp_r_mm": comp_r,
        "comp_l_mm": comp_l,
    }


def _cut_mm_of(length: float, params: dict | None = None) -> float:
    """Última posición de corte (referencia de depósito/despeje)."""
    src = params if isinstance(params, dict) else _load_cycle_params()
    sides = "LR" if _MACHINE_STATE.get("rutina") == "checklist" else _feed_sides_of(src)
    plan = _build_cut_plan(length, src, sides)
    return float(plan["last_mm"])


_CYCLE_LOT_PARAM_KEYS = (
    "ms_holder_enc_stable",
    "ms_after_feed",
    "ms_lm_at_cut",
    "ms_lm_at_discharge",
    "ms_cutter_on",
    "ms_after_cutter",
    "ms_after_grip_release",
    "ms_before_overlap_feed",
    "ms_at_home_end",
    "gripper_clearance_mm",
    "deposit_scrap_mm",
    "deposit_work_gap_mm",
    "deposit_stack_gap_mm",
    "deposit_batch_size",
)


def _lot_snapshot_cycle_params(params: dict | None = None) -> dict:
    """Copia los params UI de ciclo que el lote debe congelar."""
    src = params if isinstance(params, dict) else _load_cycle_params()
    out = {}
    for key in _CYCLE_LOT_PARAM_KEYS:
        default = _DEFAULT_CYCLE_PARAMS.get(key)
        if key.startswith("ms_") or key == "deposit_batch_size":
            out[key] = int(_num(src.get(key), default))
        else:
            out[key] = _num(src.get(key), default)
    out["gripper_clearance_mm"] = abs(float(out["gripper_clearance_mm"]))
    return out


def _lot_runtime_params() -> dict:
    """Params para el ciclo: snapshot del lote si activo; si no, cycle.json."""
    base = _load_cycle_params()
    if not _LOT.get("active"):
        return base
    snap = _LOT.get("cycle_params")
    if not isinstance(snap, dict) or not snap:
        return base
    out = dict(base)
    out.update(snap)
    out["gripper_clearance_mm"] = float(_LOT.get("clearance_mm") or 0.0)
    out["deposit_scrap_mm"] = float(_LOT.get("scrap_mm") or 0.0)
    out["deposit_work_gap_mm"] = float(_LOT.get("work_gap_mm") or 0.0)
    out["deposit_stack_gap_mm"] = float(_LOT.get("gap_mm") or 0.0)
    out["deposit_batch_size"] = int(_LOT.get("batch_size") or 50)
    out["cut_comp_dual_mm"] = float(_LOT.get("cut_comp_dual_mm") or 0.0)
    out["cut_comp_r_mm"] = float(_LOT.get("cut_comp_r_mm") or 0.0)
    out["cut_comp_l_mm"] = float(_LOT.get("cut_comp_l_mm") or 0.0)
    return out


def _apply_lot_ui_params(*, params: dict | None = None, reason: str = "apply") -> tuple[bool, str]:
    """Aplica params UI al lote (Iniciar/Reanudar). No reinicia progreso ni cut_mm."""
    if not _LOT.get("active"):
        return False, "No hay lote activo."
    src = params if isinstance(params, dict) else _load_cycle_params()
    length = float(_LOT.get("length_mm") or 0.0)
    if length <= 0:
        length = float(_target_length_mm() or 0.0)
    if length <= 0:
        return False, "Sin longitud de lote."
    plan_src = dict(src)
    plan_src["cut_comp_dual_mm"] = _LOT.get(
        "cut_comp_dual_mm", src.get("cut_comp_dual_mm")
    )
    plan_src["cut_comp_r_mm"] = _LOT.get("cut_comp_r_mm", src.get("cut_comp_r_mm"))
    plan_src["cut_comp_l_mm"] = _LOT.get("cut_comp_l_mm", src.get("cut_comp_l_mm"))
    plan, err = _tray_plan(length, plan_src)
    if err or not plan:
        return False, err or "Plan de montones inválido."
    _LOT["cycle_params"] = _lot_snapshot_cycle_params(src)
    _LOT["stacks"] = plan["stacks"]
    _LOT["deposits_per_tray"] = plan["deposits"]
    _LOT["batch_size"] = plan["batch_size"]
    _LOT["scrap_mm"] = plan["scrap_mm"]
    _LOT["work_gap_mm"] = plan["work_gap_mm"]
    _LOT["work_mm"] = plan["work_mm"]
    _LOT["gap_mm"] = plan["gap_mm"]
    _LOT["clearance_mm"] = plan["clearance_mm"]
    if plan.get("warn"):
        _push_event(str(plan["warn"]), "warn")
    _push_event(
        f"Params UI aplicados ({reason}): despeje {_LOT['clearance_mm']:.1f} mm, "
        f"scrap {_LOT['scrap_mm']:.1f} mm, "
        f"trabajo {_LOT['work_mm']:.1f} mm (+{_LOT['work_gap_mm']:.1f}), "
        f"sep {_LOT['gap_mm']:.1f} mm, batch {int(_LOT['batch_size'])}."
    )
    return True, ""


def _sync_active_lot_cut_comp(params: dict | None = None) -> bool:
    """Guarda compensaciones pendientes. El plan activo no cambia hasta Reanudar."""
    global _CUT_PENDING
    if not _LOT.get("active"):
        return False
    src = params if isinstance(params, dict) else _load_cycle_params()
    comps, err = _validate_cut_comp_values(src)
    if err or comps is None:
        return False
    dual = float(comps["cut_comp_dual_mm"])
    comp_r = float(comps["cut_comp_r_mm"])
    comp_l = float(comps["cut_comp_l_mm"])
    prev_dual = float(_LOT.get("cut_comp_dual_mm") or 0.0)
    prev_r = float(_LOT.get("cut_comp_r_mm") or 0.0)
    prev_l = float(_LOT.get("cut_comp_l_mm") or 0.0)
    changed = (
        abs(prev_dual - dual) >= LMGUIDE_MM_RES
        or abs(prev_r - comp_r) >= LMGUIDE_MM_RES
        or abs(prev_l - comp_l) >= LMGUIDE_MM_RES
    )
    _CUT_PENDING = {
        "cut_comp_dual_mm": dual,
        "cut_comp_r_mm": comp_r,
        "cut_comp_l_mm": comp_l,
    }
    return changed


def _apply_pending_cut_comp_on_resume() -> tuple[bool, str]:
    """Aplica compensaciones guardadas en pausa. Conserva cortes ya hechos."""
    global _CUT_PENDING
    if not _LOT.get("active") or not isinstance(_CUT_PENDING, dict):
        return True, ""
    pending = dict(_CUT_PENDING)
    length = float(_LOT.get("length_mm") or 0.0)
    cfg, err = _build_frozen_cut_cfg(
        length,
        pending.get("cut_comp_dual_mm"),
        pending.get("cut_comp_r_mm"),
        pending.get("cut_comp_l_mm"),
        float((_lot_cut_cfg() or {}).get("steps_per_mm") or _lm_steps_per_mm()),
    )
    if err or cfg is None:
        return False, err or "Compensaciones pendientes inválidas."
    if _piece_has_cut_progress():
        _CUT_PIECE["apply_after"] = True
        _CUT_PIECE["pending_cfg"] = cfg
        _CUT_PENDING = None
        return True, ""
    _LOT["cut_cfg"] = cfg
    _cut_paths_invalidate()
    _LOT["cut_comp_dual_mm"] = cfg["dual_mm"]
    _LOT["cut_comp_r_mm"] = cfg["comp_r_mm"]
    _LOT["cut_comp_l_mm"] = cfg["comp_l_mm"]
    _CUT_PENDING = None
    if _CUT_PIECE.get("ready"):
        sides = str(_CUT_PIECE.get("sides") or _piece_sides_for_cut())
        plan = _plan_from_frozen(cfg, sides)
        _CUT_PIECE["plan"] = plan
        _LOT["cut_mm"] = float(plan["last_mm"])
        _lm_confirm_invalidate()
    return True, ""


def _apply_deferred_cut_comp() -> None:
    global _CUT_PENDING
    if not _CUT_PIECE.get("apply_after"):
        return
    cfg = _CUT_PIECE.get("pending_cfg")
    _CUT_PIECE["apply_after"] = False
    _CUT_PIECE.pop("pending_cfg", None)
    if not isinstance(cfg, dict) or not cfg.get("valid"):
        return
    _LOT["cut_cfg"] = cfg
    _cut_paths_invalidate()
    _LOT["cut_comp_dual_mm"] = cfg["dual_mm"]
    _LOT["cut_comp_r_mm"] = cfg["comp_r_mm"]
    _LOT["cut_comp_l_mm"] = cfg["comp_l_mm"]
    _cut_piece_reset()


def _clear_of(deposit: float, clearance: float) -> float:
    clearance = abs(clearance)
    if deposit < 0:
        return deposit - clearance
    return deposit + clearance


def _scrap_deposit_mm(params: dict | None = None) -> float:
    """Depósito scrap/purga/checklist: posición fija absoluta (mm)."""
    src = params if isinstance(params, dict) else _load_cycle_params()
    return float(_num(src.get("deposit_scrap_mm"), PURGE_DEPOSIT_MM))


def _work_deposit_start_mm(length: float, params: dict | None = None) -> float:
    """Primer batch bueno: scrap fijo + largo de pieza + gap de trabajo."""
    src = params if isinstance(params, dict) else _load_cycle_params()
    scrap = _scrap_deposit_mm(src)
    work_gap = _num(src.get("deposit_work_gap_mm"), 50.0)
    return scrap + abs(length) + work_gap


def _uses_scrap_deposit() -> bool:
    """Checklist y purga dejan en zona scrap, no en el área de trabajo del lote."""
    rutina = str(_MACHINE_STATE.get("rutina") or "").strip().lower()
    return rutina in ("checklist", "purga")


def _stack_count(work: float, length: float, gap: float, clearance: float, travel: float) -> int:
    """Montones de trabajo que caben. 0 = sin tope de carrera."""
    if travel <= 0:
        return 0
    step = abs(length) + gap
    deposit1 = work
    if gap >= 0 and deposit1 >= 0 and step > 0:
        room = travel - abs(clearance) - deposit1
        if room < 0:
            return 0
        return 1 + int(room // step)
    if step == 0:
        return 1
    n = 0
    while n < 100000:
        deposit = work + n * step
        if abs(_clear_of(deposit, clearance)) > travel:
            break
        n += 1
    return n


def _tray_plan(length: float, params: dict):
    """Plan de charola para esta longitud. None si el corte o el primer montón no caben."""
    batch = int(_num(params.get("deposit_batch_size"), 50))
    if batch < 1:
        return None, "El tamaño del batch tiene que ser al menos 1."
    scrap = _scrap_deposit_mm(params)
    work_gap = _num(params.get("deposit_work_gap_mm"), 50.0)
    piece = abs(length)
    work = scrap + piece + work_gap
    gap = _num(params.get("deposit_stack_gap_mm"), 100.0)
    clearance = abs(_num(params.get("gripper_clearance_mm"), 20.0))
    travel = float(LMGUIDE_MAX_TRAVEL_MM)
    cut = _cut_mm_of(length, params)
    deposit1 = work
    clear1 = _clear_of(deposit1, clearance)
    if travel > 0:
        passed = []
        if abs(cut) > travel:
            passed.append(f"corte en {cut:.1f} mm")
        if abs(scrap) > travel:
            passed.append(f"scrap fijo en {scrap:.1f} mm")
        if abs(clear1) > travel:
            passed.append(
                f"primer montón de trabajo con despeje en {clear1:.1f} mm "
                f"(scrap {scrap:.1f} + largo {piece:.1f} + gap {work_gap:.1f} "
                f"+ despeje {clearance:.1f})"
            )
        if passed:
            return None, (
                f"No cabe en la carrera del LM Guide ({travel:.0f} mm): "
                + " y ".join(passed)
                + "."
            )
    stacks = _stack_count(work, length, gap, clearance, travel)
    if travel > 0 and stacks < 1:
        return None, (
            f"No cabe en la carrera del LM Guide ({travel:.0f} mm): "
            f"primer montón de trabajo con despeje en {clear1:.1f} mm "
            f"(depósito {deposit1:.1f} + despeje {clearance:.1f})."
        )
    max_deposit = deposit1
    max_clear = clear1
    if stacks > 0:
        max_deposit, _ = _deposit_at(work, length, gap, 1, stacks, stacks)
        max_clear = _clear_of(max_deposit, clearance)
    warn = ""
    if travel > 0 and stacks > 0:
        margin = travel - abs(max_clear)
        if margin < LMGUIDE_TRAVEL_WARN_MARGIN_MM:
            warn = (
                f"Último montón cerca del límite del LM Guide ({travel:.0f} mm): "
                f"depósito {max_deposit:.1f} mm"
                + (
                    f" + despeje {clearance:.1f} = {max_clear:.1f} mm"
                    if clearance > 0
                    else f" (despeje 0)"
                )
                + f", margen {margin:.1f} mm."
            )
    return {
        "batch_size": batch,
        "scrap_mm": scrap,
        "work_gap_mm": work_gap,
        "work_mm": work,
        "gap_mm": gap,
        "clearance_mm": clearance,
        "travel_mm": travel,
        "cut_mm": cut,
        "length_mm": abs(length),
        "stacks": stacks,
        "deposits": (stacks * batch) if stacks else 0,
        "max_deposit_mm": max_deposit,
        "max_clear_mm": max_clear,
        "warn": warn,
    }, ""


def _lm_within_travel(mm: float, *, label: str) -> tuple[bool, str]:
    """True si |mm| cabe en la carrera del LM Guide."""
    travel = float(LMGUIDE_MAX_TRAVEL_MM)
    if abs(mm) <= travel + 1e-9:
        return True, ""
    return False, (
        f"{label} en {mm:.1f} mm supera el límite del LM Guide ({travel:.0f} mm)."
    )


def _order_cycles(qty, sides: str):
    try:
        n = int(qty)
    except (TypeError, ValueError):
        n = 0
    if sides == "LR":
        if n < 2 or n % 2:
            return 0, "Con ambos lados la cantidad tiene que ser par y de al menos 2 piezas."
        return n // 2, ""
    if n < 1:
        return 0, "La cantidad es el número de ciclos y tiene que ser al menos 1."
    return n, ""


def _deposit_at(work: float, length: float, gap: float, batch: int, stacks: int, cycle: int):
    """Depósito de trabajo: área inicial + n × (largo + separación entre batches)."""
    idx0 = (max(cycle, 1) - 1) // max(batch, 1)
    if stacks:
        idx0 %= stacks
    deposit = work + idx0 * (abs(length) + gap)
    return deposit, idx0 + 1


def _active_cut_deposit():
    """Corte y depósito del ciclo que va a cortarse. None si no hay longitud."""
    if _uses_scrap_deposit():
        params = _lot_runtime_params() if _LOT.get("active") else _load_cycle_params()
        if _LOT.get("active") and float(_LOT.get("length_mm") or 0.0) > 0:
            cut = float(_LOT["cut_mm"])
        else:
            length = _target_length_mm()
            if length <= 0:
                # Purga/checklist sin modelo: igual se puede ir al scrap fijo.
                return 0.0, _scrap_deposit_mm(params), 1
            cut = _cut_mm_of(length, params)
        return cut, _scrap_deposit_mm(params), 1
    if _LOT["active"]:
        cycle = _LOT["cycles_done"] + 1
        work = float(_LOT.get("work_mm") or 0.0)
        deposit, stack = _deposit_at(
            work,
            _LOT["length_mm"],
            _LOT["gap_mm"],
            _LOT["batch_size"],
            _LOT["stacks"],
            cycle,
        )
        return _LOT["cut_mm"], deposit, stack
    params = _load_cycle_params()
    length = _target_length_mm()
    if length <= 0:
        return None
    cut = _cut_mm_of(length, params)
    work = _work_deposit_start_mm(length, params)
    gap = _num(params.get("deposit_stack_gap_mm"), 0.0)
    batch = int(_num(params.get("deposit_batch_size"), 50))
    deposit, stack = _deposit_at(work, length, gap, max(batch, 1), 0, 1)
    return cut, deposit, stack


def _checklist_dual_active() -> bool:
    """La revisión de arranque opera ambos lados (feed_sides también se fuerza a LR)."""
    routine = _MACHINE_STATE.get("rutina")
    if routine == "checklist" or (routine == "purga" and _ROUTINE.get("checklist_dual")):
        return True
    if (routine or _LOT.get("active") or _LOT.get("tray_wait") or _MACHINE_STATE.get("ciclo_en_curso")
        or (_MACHINE_STATE.get("recovery") or {}).get("active")):
        return False
    check = _MACHINE_STATE.get("checklist") or {}
    return bool(check.get("empleado") and not check.get("ok"))


def _run_sides() -> str:
    rec = _MACHINE_STATE.get("recovery") or {}
    if rec.get("active") and rec.get("kind") == "material" and rec.get("step") == "purga":
        selected = str(rec.get("selected_sides") or "").strip().upper()
        if selected in ("R", "L", "LR"):
            return selected
    if _checklist_dual_active():
        return "LR"
    if _LOT["active"]:
        sides = _lot_cycle_sides_now()
    else:
        sides = _feed_sides_of(_load_cycle_params())
    ready = _sides_ready_mask()
    if not ready:
        return ""
    if sides == "LR":
        return ready
    if sides == "R":
        return "R" if _side_ready("R") else ""
    if sides == "L":
        return "L" if _side_ready("L") else ""
    return ready


def _purge_uses_both_sides() -> bool:
    """True solo cuando la purga debe operar L+R a la fuerza.

    Checklist dual sí. En producción de un solo lado, Alimentar/Continuar
    siguen feed_sides / lados listos — no exigir L si solo R está activo.
    La recuperación de material elige lados con selected_sides.
    """
    return bool(_ROUTINE.get("checklist_dual"))


def _cycle_piece_prefix() -> str:
    if not _LOT["active"]:
        return ""
    r, l = _lot_display_pieces(preview=True)
    qty = int(_LOT.get("qty_total") or 0)
    sides = _lot_cycle_sides_now()
    return f"QTY {qty:03d} | R{r:03d}/L{l:03d} ({sides}). "


def _announce_trays(cycles: int, plan: dict) -> None:
    deposits = int(plan["deposits"] or 0)
    stacks = int(plan.get("stacks") or 0)
    travel = _num(plan.get("travel_mm"), LMGUIDE_MAX_TRAVEL_MM)
    max_dep = _num(plan.get("max_deposit_mm"), 0.0)
    max_clr = _num(plan.get("max_clear_mm"), 0.0)
    clearance = _num(plan.get("clearance_mm"), 0.0)
    if stacks > 0:
        reach = (
            f"Alcance máximo: depósito {max_dep:.1f} mm"
            + (
                f" + despeje {clearance:.1f} = {max_clr:.1f} mm"
                if clearance > 0
                else ""
            )
            + f" / límite {travel:.0f} mm."
        )
        _push_event(
            f"Caben {stacks} montones, {deposits} depósitos por charola. {reach}"
        )
    warn = str(plan.get("warn") or "").strip()
    if warn:
        _push_event(warn, "warn")
    if not deposits or cycles <= deposits:
        return
    trays = math.ceil(cycles / deposits)
    _push_event(
        f"El lote pide {trays} charolas y pausa cada {deposits} ciclos."
    )


def _motion_scale(tune=None) -> dict:
    return {
        "steps_per_mm": _lm_steps_per_mm(tune),
        "puu_sign": LMGUIDE_PUU_SIGN,
        "mm_res": LMGUIDE_MM_RES,
        "feed_shaft_inc_per_rev": FEED_SHAFT_INC_PER_REV,
        "steps_per_mm_default": LMGUIDE_STEPS_PER_MM,
    }


def _build_motion_lines(op: str, tune: dict, body: dict):
    """Líneas Serial compactas. El firmware busca \"op\":\"...\" sin espacios."""
    tune = _canonical_motion_tune(tune)
    tune_line = _compact(_motion_tune_flat(tune))

    if op == "set_tune":
        return tune, [tune_line]
    if op == "feeder_init":
        return tune, [tune_line, '{"op":"feeder_init","side":"both"}']
    if op == "motion_hw_init":
        return tune, [tune_line, '{"op":"motion_hw_init"}']
    if op == "lmguide_init":
        return tune, ['{"op":"lmguide_servo_on"}']
    if op == "lmguide_servo":
        _cut_paths_invalidate()
        if body.get("on"):
            return tune, ['{"op":"lmguide_servo_on"}']
        return tune, ['{"op":"lmguide_servo_off"}']
    if op == "lmguide_alarm_reset":
        _cut_paths_invalidate()
        return tune, ['{"op":"lmguide_alarm_reset"}']
    if op == "feeder_servo":
        side = str(body.get("side") or "").strip().upper()
        payload = {"op": "feeder_servo_on" if body.get("on") else "feeder_servo_off"}
        if side in ("R", "L"):
            payload["side"] = side
        return tune, [_compact(payload)]
    if op == "lmguide_home":
        return tune, ['{"op":"lmguide_home"}']
    if op == "lmguide_move_home":
        payload = {"op": "lmguide_move", "target": "home", "move_id": _next_lm_move_id()}
        payload.update(
            _lm_move_exec_fields(
                tune, for_cut=_parse_bool(body.get("for_cut"), False)
            )
        )
        return tune, [_compact(payload)]
    if op == "lmguide_move":
        if body.get("mm") is None or body.get("mm") == "":
            raise ValueError("Falta la posición en mm.")
        if _parse_bool(body.get("for_cut"), False) and (
            _LOT.get("active") or _CUT_PATHS.get("valid")
        ):
            raise ValueError(
                "Hay un lote o rutas de corte reservadas. El movimiento manual de corte no puede sobrescribir PR1/PR3."
            )
        puu = _mm_to_puu(body.get("mm"), tune)
        tune["lmguide"]["pos_puu"] = puu
        payload = {"op": "lmguide_move", "puu": puu, "move_id": _next_lm_move_id()}
        payload.update(
            _lm_move_exec_fields(
                tune, for_cut=_parse_bool(body.get("for_cut"), False)
            )
        )
        return tune, [_compact(payload)]
    if op == "lmguide_jog":
        if body.get("jog_mm") is None or body.get("jog_mm") == "":
            raise ValueError("Falta el jog en mm.")
        jog_mm = float(body.get("jog_mm"))
        if jog_mm == 0:
            raise ValueError("El jog en mm tiene que ser distinto de cero.")
        direction = 1 if int(body.get("dir") or 1) >= 0 else -1
        delta = _mm_to_puu(direction * abs(jog_mm), tune)
        payload = {"op": "lmguide_jog", "delta_puu": delta}
        payload.update(_lm_move_exec_fields(tune, for_cut=False))
        return tune, [_compact(payload)]
    if op == "lmguide_stop":
        return tune, ['{"op":"lmguide_stop"}']
    if op == "blower_on":
        raw = body.get("ms")
        ms = 2000 if raw is None or raw == "" else int(raw)
        if ms < 200:
            ms = 200
        if ms > 300000:
            ms = 300000
        return tune, [_compact({"op": "blower_on", "ms": ms})]
    if op == "blower_off":
        return tune, ['{"op":"blower_off"}']
    if op == "release_part":
        payload = {"op": "release_part", "profile": "travel"}
        if not _MOTION_CFG.get("ok"):
            payload.update(_lm_cmd_fields(tune, for_cut=False))
        if body.get("clear_puu") is not None:
            payload["clear_puu"] = int(body["clear_puu"])
        for key in ("blower_delay_ms", "blower_ms", "home_settle_ms"):
            if body.get(key) is not None:
                payload[key] = int(body[key])
        return tune, [_compact(payload)]
    raise ValueError("Orden Motion no reconocida.")


_MOTION_FEED_TIMEOUT_S = 5.0
_MOTION_FEED_OVERLAP_TIMEOUT_S = 5.0
_MOTION_LM_MOVE_TIMEOUT_S = 4.0
_MOTION_RELEASE_PART_TIMEOUT_S = 10.0
_MS_BLOWER_DELAY = 0
_MOTION_STATUS_TIMEOUT_S = 3.0
_MOTION_SIMPLE_CMD_TIMEOUT_S = 3.0
_PLC_CONFIRM_TIMEOUT_S = 4.0
_OVERLAP_HOLDER_WAIT_S = 4.0


def _reply_wait_s(line: str) -> float:
    if "release_part" in line:
        return _MOTION_RELEASE_PART_TIMEOUT_S
    if "motion_hw_init" in line:
        return 120.0
    if "lmguide_home" in line:
        return 120.0
    if "lmguide_move" in line:
        return _MOTION_LM_MOVE_TIMEOUT_S
    if "feed_stage" in line:
        return _MOTION_FEED_TIMEOUT_S
    if "feeder_init" in line or "lmguide_servo_on" in line:
        return 8.0
    if '"op":"status"' in line:
        return _MOTION_STATUS_TIMEOUT_S
    return _MOTION_SIMPLE_CMD_TIMEOUT_S


def _normalize_online_map(raw, motion: str, plc: str, andon: str, prefeeder: str) -> dict:
    """Conserva solo entradas online cuyo puerto sigue coincidiendo con la asignación."""
    src = raw if isinstance(raw, dict) else {}
    assigned = {
        "motion": motion,
        "plc": plc,
        "andon": andon,
        "prefeeder": prefeeder,
    }
    out = {}
    for which, port in assigned.items():
        item = src.get(which)
        if not isinstance(item, dict) or not port:
            continue
        saved_port = str(item.get("port") or "").strip()
        if not saved_port or _port_compare_key(saved_port) != _port_compare_key(port):
            continue
        out[which] = {
            "port": port,
            "ok": bool(item.get("ok")),
            "message": str(item.get("message") or "").strip(),
        }
    return out


def _usb_serial_map_from_saved(raw) -> dict:
    out = {"motion": "", "plc": "", "andon": "", "prefeeder": ""}
    if not isinstance(raw, dict):
        return out
    for which in out:
        out[which] = str(raw.get(which) or "").strip()
    return out


def _load_serial_cfg() -> None:
    motion = os.environ.get("MOTION_SERIAL", "").strip()
    plc = os.environ.get("PLC_SERIAL", "").strip()
    andon = os.environ.get("ANDON_SERIAL", "").strip()
    prefeeder = os.environ.get("PREFEEDER_SERIAL", "").strip()
    usb_serial = {"motion": "", "plc": "", "andon": "", "prefeeder": ""}
    online_raw = {}
    if SERIAL_PATH.exists():
        try:
            saved = json.loads(SERIAL_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            saved = None
        if isinstance(saved, dict):
            motion = str(saved.get("motion") or "").strip()
            plc = str(saved.get("plc") or "").strip()
            andon = str(saved.get("andon") or "").strip()
            prefeeder = str(saved.get("prefeeder") or "").strip()
            usb_serial = _usb_serial_map_from_saved(saved.get("usb_serial"))
    with _serial_cfg_lock:
        _serial_cfg["motion"] = motion
        _serial_cfg["plc"] = plc
        _serial_cfg["andon"] = andon
        _serial_cfg["prefeeder"] = prefeeder
        _serial_cfg["usb_serial"] = usb_serial
        _serial_cfg["online"] = {}
    try:
        _heal_serial_assignments(_list_com_ports(), persist=True)
    except Exception:
        pass


def _usb_serial_of(which: str) -> str:
    with _serial_cfg_lock:
        raw = _serial_cfg.get("usb_serial") or {}
        if not isinstance(raw, dict):
            return ""
        return str(raw.get(which) or "").strip()


def _serial_port(which: str) -> str:
    """Puerto asignado. En Linux re-enlaza por serial USB si ttyUSB cambió."""
    with _serial_cfg_lock:
        port = str(_serial_cfg.get(which) or "").strip()
        usb = ""
        raw = _serial_cfg.get("usb_serial") or {}
        if isinstance(raw, dict):
            usb = str(raw.get(which) or "").strip()
    if not usb or sys.platform.startswith("win"):
        return port
    listed = _listed_ports_cached()
    matched = _match_listed_port_by_usb(usb, listed)
    if matched and matched != port:
        try:
            _heal_serial_assignments(listed, persist=True)
        except Exception:
            pass
        return matched
    return matched or port


def _motion_rx_carry_clear() -> None:
    del _MOTION_RX_CARRY[:]


def _close_motion_serial() -> None:
    global _motion_serial, _MOTION_NEED_REOPEN
    with _serial_lock:
        if _motion_serial is not None:
            try:
                _motion_serial.close()
            except Exception:
                pass
            _motion_serial = None
        _MOTION_NEED_REOPEN = True
        _motion_rx_carry_clear()
    _MOTION_CFG["ok"] = False
    _MOTION_CFG["tune_fp"] = ""
    _MOTION_CFG["data_fp"] = ""


def _motion_settle_after_open(ser, budget_s: float = 2.0) -> None:
    """Tras open: si el CP210x reinició el ESP, espera boot; si no, sale pronto.

    Si el MCU está en bucle Guru Meditation o flash vacía/corrupta
    (invalid header 0xffffffff), falla con mensaje claro.
    """
    deadline = time.time() + max(0.3, float(budget_s))
    idle_deadline = time.time() + 0.2
    saw_boot = False
    panic_hits = 0
    bad_flash_hits = 0
    carry = bytearray()
    while time.time() < deadline:
        line = _read_serial_line(ser, 0.05, carry)
        if not line:
            if saw_boot and time.time() >= idle_deadline:
                break
            if not saw_boot and time.time() >= idle_deadline:
                break
            continue
        idle_deadline = time.time() + 0.2
        low = line.lower()
        if "guru meditation" in low or "storeprohibited" in low:
            panic_hits += 1
            if panic_hits >= 2:
                raise OSError(
                    "Motion en bucle de pánico (Guru Meditation). "
                    "Desconecta y vuelve a conectar el USB de Motion."
                )
            continue
        if "invalid header" in low or "0xffffffff" in low:
            bad_flash_hits += 1
            if bad_flash_hits >= 4:
                raise OSError(
                    "Motion sin firmware válido (flash vacía o corrupta). "
                    "Reflashea el MCU Motion por USB; Probar no lo recupera."
                )
            continue
        if '"op":"boot"' in line or (
            '"op":"status"' in line and ("motion" in line or "feeder_r_ready" in line)
        ):
            saw_boot = True
    _serial_rx_flush(ser)


def _open_motion_serial_unlocked(port: str):
    """Abre el COM de Motion. Caller debe tener _serial_lock.

    Tras Monitor Serial / otro proceso, Windows puede negar el open al instante.
    DTR/RTS se mantienen en False: True reinicia el ESP y puede dejar WDT en boot.
    """
    import serial

    global _motion_serial
    last_exc: Exception | None = None
    baud = int(os.environ.get("MOTION_SERIAL_BAUD", "115200"))
    _motion_rx_carry_clear()
    for attempt in range(5):
        _invalidate_serial_handle(_motion_serial)
        _motion_serial = None
        time.sleep(0.2 + 0.25 * attempt)
        ser = None
        try:
            ser = serial.Serial()
            ser.port = port
            ser.baudrate = baud
            ser.timeout = 0.05
            ser.write_timeout = 2
            ser.dtr = False
            ser.rts = False
            try:
                ser.exclusive = True
            except Exception:
                pass
            ser.open()
            try:
                ser.dtr = False
                ser.rts = False
            except Exception:
                pass
            _motion_settle_after_open(ser, budget_s=2.2 if attempt == 0 else 3.0)
            _motion_serial = ser
            return ser
        except Exception as exc:
            last_exc = exc
            _invalidate_serial_handle(ser)
            _motion_serial = None
            if "Guru Meditation" in str(exc):
                break
    if last_exc is not None:
        raise last_exc
    raise OSError(f"No se pudo abrir {port}")

def _plc_mirror_invalidate() -> None:
    with _PLC_MIRROR_LOCK:
        _PLC_MIRROR["known"] = False


def _plc_mirror_clear_outputs() -> None:
    """Tras all_off/reset ok: todas las salidas quedan apagadas."""
    with _PLC_MIRROR_LOCK:
        for key in ("holder", "encoder", "gripper", "cutter_r", "cutter_l"):
            _PLC_MIRROR[key] = False
        _PLC_MIRROR["known"] = True


def _plc_mirror_apply(msg: dict | None) -> None:
    """Actualiza banderas desde status/valve reply del PLC."""
    if not isinstance(msg, dict):
        return
    keys = (
        "holder",
        "encoder",
        "gripper",
        "cutter_r",
        "cutter_l",
        "fault_holder",
        "fault_encoder",
        "fault_gripper",
        "fault_cutter",
    )
    if not any(k in msg for k in keys):
        return
    with _PLC_MIRROR_LOCK:
        for key in keys:
            if key in msg:
                _PLC_MIRROR[key] = bool(msg[key])
        _PLC_MIRROR["known"] = True


def _plc_mirror_public() -> dict:
    """Copia del espejo para la HMI (sin consultar el PLC)."""
    with _PLC_MIRROR_LOCK:
        return {
            "known": bool(_PLC_MIRROR.get("known")),
            "holder": bool(_PLC_MIRROR.get("holder")),
            "encoder": bool(_PLC_MIRROR.get("encoder")),
            "gripper": bool(_PLC_MIRROR.get("gripper")),
            "cutter_r": bool(_PLC_MIRROR.get("cutter_r")),
            "cutter_l": bool(_PLC_MIRROR.get("cutter_l")),
            "fault_holder": bool(_PLC_MIRROR.get("fault_holder")),
            "fault_encoder": bool(_PLC_MIRROR.get("fault_encoder")),
            "fault_gripper": bool(_PLC_MIRROR.get("fault_gripper")),
            "fault_cutter": bool(_PLC_MIRROR.get("fault_cutter")),
        }


def _plc_mirror_check(expected: dict) -> tuple[bool, str | None]:
    """Valida salidas contra el espejo local (sin GET status)."""
    if not _plc_serial_configured():
        return False, "E017"
    with _PLC_MIRROR_LOCK:
        if not _PLC_MIRROR["known"]:
            return False, "E010"
        snap = {key: _PLC_MIRROR.get(key) for key in expected}
    return _plc_verify_logical(snap, expected)


def _plc_rx_seed_mirror(ser) -> None:
    """Tras abrir COM: consume boot/status push y alimenta el espejo."""
    t_end = time.time() + 0.2
    while time.time() < t_end:
        try:
            n = getattr(ser, "in_waiting", 0) or 0
        except Exception:
            break
        if not n:
            time.sleep(0.02)
            continue
        line = _read_serial_line(ser, 0.08)
        if not line:
            break
        try:
            msg = json.loads(line)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") in ("status", "valve"):
            _plc_mirror_apply(msg)


def _close_plc_serial() -> None:
    global _plc_serial
    with _plc_serial_lock:
        if _plc_serial is not None:
            try:
                _plc_serial.close()
            except Exception:
                pass
            _plc_serial = None
    _plc_mirror_invalidate()


def _close_andon_serial() -> None:
    global _andon_serial, _andon_state_sent, _andon_attempted
    with _andon_serial_lock:
        if _andon_serial is not None:
            try:
                _andon_serial.close()
            except Exception:
                pass
            _andon_serial = None
        _andon_state_sent = ""
        _andon_attempted = ""


def _close_prefeeder_serial() -> None:
    global _prefeeder_serial, _PF_NEED_REOPEN
    with _prefeeder_serial_lock:
        if _prefeeder_serial is not None:
            try:
                _prefeeder_serial.close()
            except Exception:
                pass
            _prefeeder_serial = None
        _PF_NEED_REOPEN = True


def _invalidate_serial_handle(ser) -> None:
    """Cierra un handle que Windows dejó zombie tras Monitor Serial / desconexión USB."""
    if ser is None:
        return
    try:
        ser.close()
    except Exception:
        pass


def _port_compare_key(device: str) -> str:
    """Compare serial ports on Windows and Linux."""
    text = str(device or "").strip()
    if text.upper().startswith("COM"):
        return text.upper()
    return text


def _linux_by_id_for_device(system_device: str) -> str:
    """Si existe, devuelve /dev/serial/by-id/... que apunta al mismo nodo."""
    if sys.platform.startswith("win"):
        return ""
    device = str(system_device or "").strip()
    if not device:
        return ""
    root = Path("/dev/serial/by-id")
    if not root.is_dir():
        return ""
    try:
        want = os.path.realpath(device)
    except OSError:
        want = device
    try:
        for link in root.iterdir():
            try:
                if os.path.realpath(str(link)) == want:
                    return str(link)
            except OSError:
                continue
    except OSError:
        return ""
    return ""


def _list_com_ports() -> list[dict]:
    """Lista puertos serie. En UI se muestra el nombre corto (COMx / ttyUSB*)."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    found = []
    seen = set()
    for port in list_ports.comports():
        system_device = str(port.device or "").strip()
        if not system_device:
            continue
        usb_serial = str(getattr(port, "serial_number", None) or "").strip()
        device = system_device
        by_id = _linux_by_id_for_device(system_device)
        key = _port_compare_key(device)
        if key in seen:
            continue
        seen.add(key)
        desc = str(port.description or "").strip()
        found.append(
            {
                "device": device,
                "description": desc,
                "serial": usb_serial,
                "system_device": system_device,
                "by_id": by_id,
            }
        )
    found.sort(key=lambda item: item["device"])
    _listed_ports_cache["ports"] = found
    _listed_ports_cache["at"] = time.monotonic()
    return found


def _listed_ports_cached(max_age_s: float = 1.0) -> list[dict]:
    now = time.monotonic()
    cached = _listed_ports_cache.get("ports")
    at = float(_listed_ports_cache.get("at") or 0.0)
    if cached is not None and (now - at) <= max_age_s:
        return cached
    return _list_com_ports()


def _match_listed_port_by_usb(usb_serial: str, ports: list[dict]) -> str:
    want = str(usb_serial or "").strip()
    if not want:
        return ""
    for port in ports:
        if str(port.get("serial") or "").strip() == want:
            return str(port.get("device") or "").strip()
    return ""


def _port_keys(port: dict) -> set[str]:
    keys = set()
    for field in ("device", "system_device", "by_id"):
        value = str(port.get(field) or "").strip()
        if value:
            keys.add(_port_compare_key(value))
            try:
                keys.add(_port_compare_key(os.path.realpath(value)))
            except OSError:
                pass
    return keys


def _match_listed_port(value: str, ports: list[dict]) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    want = _port_compare_key(text)
    want_real = want
    try:
        want_real = _port_compare_key(os.path.realpath(text))
    except OSError:
        pass
    for port in ports:
        keys = _port_keys(port)
        if want in keys or want_real in keys:
            return str(port.get("device") or "").strip()
        serial = str(port.get("serial") or "").strip()
        if serial and (text == serial or serial in text):
            return str(port.get("device") or "").strip()
    return ""


def _port_is_present(port: str, listed: list[dict]) -> bool:
    text = str(port or "").strip()
    if not text:
        return False
    if _match_listed_port(text, listed):
        return True
    return False


def _heal_serial_assignments(listed: list[dict], *, persist: bool = False) -> bool:
    """Reasigna motion/plc/andon/prefeeder al device actual según usb_serial."""
    changed = False
    updates = {}
    with _serial_cfg_lock:
        usb_map = dict(_serial_cfg.get("usb_serial") or {})
        for which in ("motion", "plc", "andon", "prefeeder"):
            usb = str(usb_map.get(which) or "").strip()
            if not usb:
                continue
            matched = _match_listed_port_by_usb(usb, listed)
            if not matched:
                continue
            cur = str(_serial_cfg.get(which) or "").strip()
            if _port_compare_key(cur) != _port_compare_key(matched):
                updates[which] = matched
        for which, device in updates.items():
            _serial_cfg[which] = device
            changed = True
        motion = str(_serial_cfg.get("motion") or "")
        plc = str(_serial_cfg.get("plc") or "")
        andon = str(_serial_cfg.get("andon") or "")
        prefeeder = str(_serial_cfg.get("prefeeder") or "")
        usb_serial = _usb_serial_map_from_saved(_serial_cfg.get("usb_serial"))
        online = _normalize_online_map(
            dict(_serial_cfg.get("online") or {}), motion, plc, andon, prefeeder
        )
        _serial_cfg["online"] = online
    if changed and persist:
        try:
            _write_serial_json(
                motion,
                plc,
                andon,
                prefeeder,
                usb_serial,
                online,
            )
        except OSError:
            pass
    return changed


def _write_serial_json(
    motion: str,
    plc: str,
    andon: str,
    prefeeder: str,
    usb_serial: dict,
    online: dict,
) -> None:
    SERIAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    SERIAL_PATH.write_text(
        json.dumps(
            {
                "motion": motion,
                "plc": plc,
                "andon": andon,
                "prefeeder": prefeeder,
                "usb_serial": _usb_serial_map_from_saved(usb_serial),
                "online": online,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _online_snapshot(listed: list[dict] | None = None) -> dict:
    """Estado online en memoria. COM ausente: conserva asignación y marca ok=False."""
    with _serial_cfg_lock:
        raw = dict(_serial_cfg.get("online") or {})
        if listed is not None:
            changed = False
            for which, item in list(raw.items()):
                if not isinstance(item, dict):
                    raw.pop(which, None)
                    changed = True
                    continue
                port = str(item.get("port") or "").strip()
                if not port:
                    raw.pop(which, None)
                    changed = True
                    continue
                if not _port_is_present(port, listed):
                    usb = ""
                    usb_map = _serial_cfg.get("usb_serial") or {}
                    if isinstance(usb_map, dict):
                        usb = str(usb_map.get(which) or "").strip()
                    if usb and _match_listed_port_by_usb(usb, listed):
                        continue
                    msg = f"{port} ausente."
                    if item.get("ok") or str(item.get("message") or "") != msg:
                        raw[which] = {
                            "port": port,
                            "ok": False,
                            "message": msg,
                        }
                        changed = True
            if changed:
                _serial_cfg["online"] = raw
        return {k: dict(v) for k, v in raw.items() if isinstance(v, dict)}


def _set_module_online(which: str, *, ok: bool, message: str) -> None:
    port = _serial_port(which)
    with _serial_cfg_lock:
        online = dict(_serial_cfg.get("online") or {})
        if not port:
            online.pop(which, None)
        else:
            online[which] = {
                "port": port,
                "ok": bool(ok),
                "message": str(message or "").strip(),
            }
        _serial_cfg["online"] = online
        motion = str(_serial_cfg.get("motion") or "")
        plc = str(_serial_cfg.get("plc") or "")
        andon = str(_serial_cfg.get("andon") or "")
        prefeeder = str(_serial_cfg.get("prefeeder") or "")
        usb_serial = _usb_serial_map_from_saved(_serial_cfg.get("usb_serial"))
        online_save = _normalize_online_map(online, motion, plc, andon, prefeeder)
        _serial_cfg["online"] = online_save
    _write_serial_json(
        motion,
        plc,
        andon,
        prefeeder,
        usb_serial,
        online_save,
    )


def _ports_for_ui() -> list[dict]:
    """COM detectados ahora. Re-enlaza asignaciones Linux por serial USB."""
    listed = _list_com_ports()
    _heal_serial_assignments(listed, persist=True)
    return listed


def _accept_assigned_port(raw: str, listed: list[dict], previous: str = "") -> str:
    """Acepta COM listado; si desapareció temporalmente, conserva la asignación previa."""
    text = str(raw or "").strip()
    if not text:
        return ""
    matched = _match_listed_port(text, listed)
    if matched:
        return matched
    prev = str(previous or "").strip()
    if prev and _port_compare_key(prev) == _port_compare_key(text):
        return prev
    return ""


def _usb_serial_for_device(device: str, listed: list[dict]) -> str:
    text = str(device or "").strip()
    if not text:
        return ""
    matched = _match_listed_port(text, listed)
    want = _port_compare_key(matched or text)
    for port in listed:
        keys = _port_keys(port)
        if want in keys or _port_compare_key(str(port.get("device") or "")) == want:
            return str(port.get("serial") or "").strip()
    return ""


def _prune_missing_serial_assignments(listed: list[dict]) -> bool:
    """Si un COM asignado no está detectado, marca ausente sin borrar la asignación."""
    _heal_serial_assignments(listed, persist=True)
    changed = False
    for which in ("motion", "plc", "andon", "prefeeder"):
        port = _serial_port(which)
        if not port:
            continue
        if _match_listed_port(port, listed) or _match_listed_port_by_usb(
            _usb_serial_of(which), listed
        ):
            continue
        msg = f"{port} ausente."
        with _serial_cfg_lock:
            online = dict(_serial_cfg.get("online") or {})
            cur = online.get(which) if isinstance(online.get(which), dict) else {}
            need = (
                bool(cur.get("ok"))
                or str(cur.get("port") or "") != port
                or str(cur.get("message") or "") != msg
            )
        if not need:
            continue
        try:
            _set_module_online(which, ok=False, message=msg)
            changed = True
        except OSError:
            pass
    return changed


def _save_serial_cfg(
    motion: str,
    plc: str,
    andon: str,
    prefeeder: str | None = None,
    listed: list[dict] | None = None,
) -> None:
    """Guarda serial.json."""
    motion = str(motion or "").strip()
    plc = str(plc or "").strip()
    andon = str(andon or "").strip()
    ports = listed if listed is not None else _list_com_ports()
    with _serial_cfg_lock:
        if prefeeder is None:
            prefeeder = str(_serial_cfg.get("prefeeder") or "").strip()
        else:
            prefeeder = str(prefeeder or "").strip()
        prev_motion = _serial_cfg["motion"]
        prev_plc = _serial_cfg["plc"]
        prev_andon = _serial_cfg["andon"]
        prev_pf = str(_serial_cfg.get("prefeeder") or "").strip()
        prev_online = dict(_serial_cfg.get("online") or {})
        usb_serial = _usb_serial_map_from_saved(_serial_cfg.get("usb_serial"))
        for which, device in (
            ("motion", motion),
            ("plc", plc),
            ("andon", andon),
            ("prefeeder", prefeeder),
        ):
            serial_id = _usb_serial_for_device(device, ports)
            if serial_id:
                usb_serial[which] = serial_id
            elif not device:
                usb_serial[which] = ""
        _serial_cfg["motion"] = motion
        _serial_cfg["plc"] = plc
        _serial_cfg["andon"] = andon
        _serial_cfg["prefeeder"] = prefeeder
        _serial_cfg["usb_serial"] = usb_serial
        online = _normalize_online_map(prev_online, motion, plc, andon, prefeeder)
        _serial_cfg["online"] = online
    _write_serial_json(
        motion,
        plc,
        andon,
        prefeeder,
        usb_serial,
        online,
    )
    if motion != prev_motion:
        _close_motion_serial()
    if plc != prev_plc:
        _close_plc_serial()
    if andon != prev_andon:
        _close_andon_serial()
    if prefeeder != prev_pf:
        _close_prefeeder_serial()
        _pf_pushed_signature["L"] = None
        _pf_pushed_signature["R"] = None


def _serial_rx_flush(ser) -> None:
    """Descarta datos ya en cola RX (boot/status al conectar) para no mezclar con la respuesta al comando."""
    if ser is _motion_serial:
        _motion_rx_carry_clear()
    try:
        ser.reset_input_buffer()
    except Exception:
        pass
    try:
        t_end = time.time() + 0.05
        while time.time() < t_end:
            n = getattr(ser, "in_waiting", 0) or 0
            if n:
                ser.read(n)
            else:
                time.sleep(0.01)
    except Exception:
        pass


def _read_serial_line(
    ser, timeout_s: float, carry: bytearray | None = None
) -> str:
    """Lee una línea terminada en \\n.

    Si se pasa carry, los bytes sin \\n se conservan entre llamadas (no se
    reportan como línea). Sin carry, al timeout se devuelve lo parcial — solo
    para lecturas one-shot con espera larga.
    """
    buf = carry if carry is not None else bytearray()
    deadline = time.time() + max(0.0, float(timeout_s))
    while time.time() < deadline:
        chunk = ser.read(1)
        if chunk:
            if chunk == b"\n":
                line = bytes(buf).decode("utf-8", "replace").strip()
                del buf[:]
                return line
            if chunk != b"\r":
                buf.extend(chunk)
        else:
            time.sleep(0.02)
    if carry is None and buf:
        return bytes(buf).decode("utf-8", "replace").strip()
    return ""


def _read_lines_until_op(
    ser,
    want_op: str,
    budget_s: float,
    max_lines: int = 800,
    trace_prefix: str | None = None,
    inject=None,
    on_line=None,
    expect_move_id: int | None = None,
    expect_puu: int | None = None,
    carry: bytearray | None = None,
) -> list[str]:
    """Lee líneas completas hasta la respuesta pedida, conservando las intermedias.

    inject() corre con el candado de escritura: None sigue esperando, [] no
    escribe, una lista se manda una sola vez. Con inject activo se usan
    rebanadas cortas de lectura; carry evita partir un JSON a mitad de línea
    (p. ej. `{` + resto) y colgar el paso 8 del solape.
    """
    out: list[str] = []
    seen: set[str] = set()
    injected = False
    carry = carry if isinstance(carry, bytearray) else bytearray()
    deadline = time.time() + max(0.05, budget_s)
    abort_drain_until = 0.0

    def _consume(line: str) -> bool:
        """True si ya tenemos la respuesta pedida (y no falta feed_stage del solape)."""
        if not line:
            return False
        out.append(line)
        if trace_prefix:
            print(f"{trace_prefix} {line}", flush=True)
        try:
            msg = json.loads(line)
        except (TypeError, json.JSONDecodeError):
            return False
        op = msg.get("op")
        if op:
            seen.add(op)
            if on_line is not None:
                on_line(msg)
        if expect_move_id is not None and want_op == "lmguide_move":
            return _lm_reply_matches(msg, expect_move_id, expect_puu)
        return want_op in seen

    while time.time() < deadline and len(out) < max_lines:
        if _serial_wait_abort():
            if abort_drain_until <= 0.0:
                abort_drain_until = time.time() + 0.4
            if time.time() >= abort_drain_until:
                break
        if inject is not None and not injected and not _serial_wait_abort():
            with _motion_write_lock:
                extra = inject()
                if extra is not None:
                    injected = True
                    if extra:
                        for line in extra:
                            print(f"[Motion TX] {line}", flush=True)
                            ser.write((line + "\n").encode("ascii", "replace"))
                        ser.flush()
            if injected and extra:
                for line in extra:
                    _push_event(f"[Motion] {line}")
        rem = deadline - time.time()
        if rem <= 0:
            break
        if abort_drain_until > 0.0:
            rem = min(rem, max(0.02, abort_drain_until - time.time()))
        if inject is not None and not injected and not carry:
            slice_s = 0.15
        else:
            slice_s = min(2.0, rem)
        line = _read_serial_line(ser, min(slice_s, rem), carry)
        if _consume(line):
            break
        if not line:
            time.sleep(0.02)
    return out


_plc_serial = None
_plc_serial_lock = threading.Lock()
_andon_serial = None
_andon_serial_lock = threading.Lock()
_andon_state_sent = ""
_andon_attempted = ""
_prefeeder_serial = None
_prefeeder_serial_lock = threading.Lock()
_pf_pushed_signature: dict[str, tuple | None] = {"L": None, "R": None}
_pf_last_fault_sig: tuple[str, ...] = ()
_PF_CACHED_STATUS: dict | None = None
_PF_CACHED_AT = 0.0
_PF_CACHE_STALE_S = 2.5
_PF_ERROR_LATCH = False
_PF_NEED_REOPEN = False
_PF_STABILIZE_TIMEOUT_S = 6.0
_PF_HOLGURA_WAIT_S = 6.0
_PF_SERIAL_REPLY_S = 6.0
_PF_SOFT_ERRORS = frozenset({"E090", "E091", "E092", "E094", "E097"})
_PF_FIELD_FAULTS = frozenset({"E093", "E095", "E096", "E098", "E099", "E100"})
_PF_CYLINDER_CODES = frozenset({"E093", "E096"})
_PF_WATCH_LOCK = threading.Lock()
_RESET_SECONDARY_FAULTS: set[str] = set()
_PF_MANUAL_HOLD = {"L": 0.0, "R": 0.0}
_PF_MANUAL_HOLD_S = 1.2
_PF_MANUAL_COMMAND_S = 1.2
_PF_MANUAL_HOLD_LOCK = threading.Lock()
_PF_MANUAL_REARMED: set[str] = set()
_PF_CONTROL_LOCK = threading.RLock()
_PF_STABILIZE_LOCK = threading.Lock()
_PF_STABILIZE_ACTIVE = False
_PF_STABILIZE_RESULT: tuple[bool, str] = (True, "")
_PF_HALT_THREAD: threading.Thread | None = None
_PF_OPERATOR_STOP = False
_PF_OPERATOR_STOP_ACK = False
_PF_UI_REFRESH_AT = 0.0
_PLC_VALVES = ("holder", "encoder", "cutter_r", "cutter_l", "gripper")
_load_serial_cfg()


def _send_plc_serial(lines):
    port = _serial_port("plc")
    if not port:
        return {
            "sent": False,
            "reason": "Sin puerto del PLC. Elígelo en Parámetros, pestaña Conexión.",
            "replies": [],
        }
    try:
        import serial
    except ImportError:
        return {
            "sent": False,
            "reason": "Falta pyserial para abrir el puerto.",
            "replies": [],
        }

    replies = []
    global _plc_serial
    try:
        with _plc_serial_lock:
            if (
                _plc_serial is None
                or not _plc_serial.is_open
                or getattr(_plc_serial, "port", None) != port
            ):
                if _plc_serial is not None:
                    try:
                        _plc_serial.close()
                    except Exception:
                        pass
                ser = serial.Serial()
                ser.port = port
                ser.baudrate = int(os.environ.get("PLC_SERIAL_BAUD", "115200"))
                ser.timeout = 0.05
                ser.write_timeout = 2
                ser.dtr = False
                ser.rts = False
                ser.open()
                time.sleep(0.05)
                _plc_rx_seed_mirror(ser)
                _plc_serial = ser
            ser = _plc_serial
            for line in lines:
                ser.write((line + "\n").encode("ascii", "replace"))
                ser.flush()
                try:
                    request = json.loads(line)
                    expected_op = str(request.get("op") or "")
                except (TypeError, json.JSONDecodeError):
                    request = {}
                    expected_op = ""
                if expected_op:
                    wait_s = _PLC_CONFIRM_TIMEOUT_S
                    if expected_op == "valve":
                        for key in ("ms", "settle_ms"):
                            if request.get(key):
                                wait_s = max(
                                    wait_s, float(request[key]) / 1000.0 + 0.5
                                )
                    replies.extend(_read_lines_until_op(ser, expected_op, wait_s))
                else:
                    reply = _read_serial_line(ser, _PLC_CONFIRM_TIMEOUT_S)
                    if reply:
                        replies.append(reply)
    except Exception as exc:
        with _plc_serial_lock:
            _invalidate_serial_handle(_plc_serial)
            _plc_serial = None
        _plc_mirror_invalidate()
        return {"sent": False, "reason": str(exc), "replies": replies}
    for raw in replies:
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        op = str(msg.get("op") or "")
        if op in ("status", "valve"):
            _plc_mirror_apply(msg)
        elif op in ("all_off", "reset") and bool(msg.get("ok", True)):
            _plc_mirror_clear_outputs()
    return {"sent": True, "reason": "", "replies": replies}


def _send_andon_serial(lines):
    port = _serial_port("andon")
    if not port:
        return {
            "sent": False,
            "reason": "Sin puerto del Andon. Elígelo en Parámetros, pestaña Conexión.",
            "replies": [],
        }
    try:
        import serial
    except ImportError:
        return {
            "sent": False,
            "reason": "Falta pyserial para abrir el puerto.",
            "replies": [],
        }

    replies = []
    global _andon_serial
    with _STATE_LOCK:
        mute_latched = bool(_MACHINE_STATE.get("andon_buzzer_muted"))
    try:
        with _andon_serial_lock:
            opened = False
            if (
                _andon_serial is None
                or not _andon_serial.is_open
                or getattr(_andon_serial, "port", None) != port
            ):
                if _andon_serial is not None:
                    try:
                        _andon_serial.close()
                    except Exception:
                        pass
                ser = serial.Serial()
                ser.port = port
                ser.baudrate = 115200
                ser.timeout = 0.05
                ser.write_timeout = 2
                ser.dtr = False
                ser.rts = False
                ser.open()
                time.sleep(0.05)
                _serial_rx_flush(ser)
                _andon_serial = ser
                opened = True
            ser = _andon_serial
            if opened and mute_latched:
                restore = _compact({"op": "mute_buzzer", "on": True})
                ser.write((restore + "\n").encode("ascii", "replace"))
                ser.flush()
                replies.extend(_read_lines_until_op(ser, "mute_buzzer", 2.0))
            for line in lines:
                ser.write((line + "\n").encode("ascii", "replace"))
                ser.flush()
                try:
                    expected_op = str(json.loads(line).get("op") or "")
                except (TypeError, json.JSONDecodeError):
                    expected_op = ""
                if expected_op:
                    replies.extend(_read_lines_until_op(ser, expected_op, 2.0))
                else:
                    reply = _read_serial_line(ser, 2.0)
                    if reply:
                        replies.append(reply)
    except Exception as exc:
        with _andon_serial_lock:
            _invalidate_serial_handle(_andon_serial)
            _andon_serial = None
        return {"sent": False, "reason": str(exc), "replies": replies}
    return {"sent": True, "reason": "", "replies": replies}


def _open_prefeeder_serial_unlocked(port: str):
    """Abre el COM del PreFeeder. Caller debe tener _prefeeder_serial_lock.

    Tras Monitor Serial / otro proceso, Windows puede tardar en liberar el COM:
    se cierra el handle previo, se espera y se reintenta el open.
    """
    import serial

    global _prefeeder_serial
    last_exc: Exception | None = None
    for attempt in range(5):
        _invalidate_serial_handle(_prefeeder_serial)
        _prefeeder_serial = None
        time.sleep(0.2 + 0.25 * attempt)
        ser = None
        try:
            ser = serial.Serial()
            ser.port = port
            ser.baudrate = 115200
            ser.timeout = 0.05
            ser.write_timeout = 2
            ser.dtr = False
            ser.rts = False
            try:
                ser.exclusive = True
            except Exception:
                pass
            ser.open()
            time.sleep(0.55 if attempt == 0 else 0.85)
            _serial_rx_flush(ser)
            _prefeeder_serial = ser
            return ser
        except Exception as exc:
            last_exc = exc
            _invalidate_serial_handle(ser)
            _prefeeder_serial = None
    if last_exc is not None:
        raise last_exc
    raise OSError(f"No se pudo abrir {port}")


def _send_prefeeder_serial(lines, *, force_reopen: bool = False, deadline: float | None = None):
    port = _serial_port("prefeeder")
    if not port:
        return {
            "sent": False,
            "reason": "Sin puerto del PreAlimentador. Elígelo en Parámetros, pestaña Conexión.",
            "replies": [],
        }
    try:
        import serial
    except ImportError:
        return {
            "sent": False,
            "reason": "Falta pyserial para abrir el puerto.",
            "replies": [],
        }

    replies = []
    global _prefeeder_serial, _PF_NEED_REOPEN
    try:
        with _prefeeder_serial_lock:
            if deadline is not None and time.monotonic() >= deadline:
                return {"sent": False, "replies": []}
            need_open = (
                force_reopen
                or _PF_NEED_REOPEN
                or _prefeeder_serial is None
                or not _prefeeder_serial.is_open
                or getattr(_prefeeder_serial, "port", None) != port
            )
            if need_open:
                ser = _open_prefeeder_serial_unlocked(port)
                _PF_NEED_REOPEN = False
            else:
                ser = _prefeeder_serial
            for line in lines:
                remaining = deadline - time.monotonic() if deadline is not None else _PF_SERIAL_REPLY_S
                if remaining <= 0:
                    return {"sent": False, "replies": []}
                ser.write((line + "\n").encode("ascii", "replace"))
                ser.flush()
                try:
                    expected_op = str(json.loads(line).get("op") or "")
                except (TypeError, json.JSONDecodeError):
                    expected_op = ""
                if expected_op:
                    got = _read_lines_until_op(ser, expected_op, remaining)
                    replies.extend(got)
                    if not got:
                        _PF_NEED_REOPEN = True
                        _invalidate_serial_handle(_prefeeder_serial)
                        _prefeeder_serial = None
                else:
                    reply = _read_serial_line(ser, _PF_SERIAL_REPLY_S)
                    if reply:
                        replies.append(reply)
                    else:
                        _PF_NEED_REOPEN = True
                        _invalidate_serial_handle(_prefeeder_serial)
                        _prefeeder_serial = None
    except Exception as exc:
        with _prefeeder_serial_lock:
            _invalidate_serial_handle(_prefeeder_serial)
            _prefeeder_serial = None
            _PF_NEED_REOPEN = True
        return {"sent": False, "reason": str(exc), "replies": replies}
    return {"sent": True, "reason": "", "replies": replies}


def _prefeeder_status_from_replies(replies):
    for raw in reversed(replies or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") == "status" and msg.get("mcu") == "prefeeder":
            return msg
    return None


def _prefeeder_status_get() -> dict | None:
    """Pide status; si el COM quedó mudo (p. ej. tras Monitor Serial), reabre el puerto."""
    global _PF_NEED_REOPEN
    for attempt in range(4):
        sent = _send_prefeeder_serial(
            ['{"op":"status"}'],
            force_reopen=(attempt > 0 or _PF_NEED_REOPEN),
        )
        if not sent.get("sent"):
            _PF_NEED_REOPEN = True
            if attempt < 3:
                time.sleep(0.45 + 0.2 * attempt)
            continue
        st = _prefeeder_status_from_replies(sent.get("replies"))
        if st:
            _PF_NEED_REOPEN = False
            return st
        _PF_NEED_REOPEN = True
        if attempt < 3:
            _close_prefeeder_serial()
            time.sleep(0.45 + 0.2 * attempt)
    return None


def _prefeeder_fault_codes_active(status: dict | None, sides: str | None = None) -> list[str]:
    """Fallas vigentes del PreAlimentador.

    Lado fuera de feed_sides (o de `sides` si se indica): se ignora por completo.
    """
    codes = error_codes.prefeeder_fault_codes(status)
    if not codes:
        return []
    if sides is None:
        watched = set(_active_feed_sides())
    else:
        watched = {s for s in ("R", "L") if s in str(sides).upper()}
    out: list[str] = []
    for code in codes:
        if code in _PFEEDER_CODES_L and "L" not in watched:
            continue
        if code in _PFEEDER_CODES_R and "R" not in watched:
            continue
        out.append(code)
    return out


def _prefeeder_active_errors(status: dict | None) -> list[dict]:
    if not status:
        return []
    items = []
    for code in _prefeeder_fault_codes_active(status):
        items.append({"code": code, "message": error_codes.format_message(code)})
    return items


def _prefeeder_cfg_from_status_side(st: dict | None, side: str) -> dict | None:
    if not isinstance(st, dict):
        return None
    block = st.get(side)
    if not isinstance(block, dict):
        return None
    cfg = block.get("cfg")
    if not isinstance(cfg, dict):
        return None
    return _canonical_prefeeder_side({side: cfg}, side)


def _prefeeder_reconcile_pushed_from_status(st: dict | None) -> None:
    """Alinea la caché de envío con el cfg real del maestro."""
    if not isinstance(st, dict):
        return
    for side in ("L", "R"):
        live = _prefeeder_cfg_from_status_side(st, side)
        if live is not None:
            _pf_pushed_signature[side] = _prefeeder_cfg_signature(live)


def _prefeeder_set_config_side(side: str, cfg: dict) -> tuple[bool, bool]:
    """Envía set_config al maestro solo si la firma cambió. Retorna (ok, changed)."""
    side = side.upper()
    if side not in ("L", "R"):
        return False, False
    canonical = _canonical_prefeeder_side({side: cfg}, side)
    sig = _prefeeder_cfg_signature(canonical)
    if _pf_pushed_signature.get(side) == sig:
        return True, False
    payload = {"op": "set_config", "side": side, **canonical}
    sent = _send_prefeeder_serial([_compact(payload)])
    if not sent.get("sent"):
        return False, False
    changed = False
    ok = False
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") == "set_config" and str(msg.get("side") or "").upper() == side:
            ok = bool(msg.get("ok", False))
            changed = bool(msg.get("changed", False))
            break
    if ok and (changed or _pf_pushed_signature.get(side) is None):
        _pf_pushed_signature[side] = sig
    return ok, changed


def _prefeeder_adopt_live_config() -> None:
    """Alinea archivo/firma con el cfg del maestro (NVS). No sobrescribe el ESP32."""
    if not _serial_port("prefeeder"):
        return
    st = _prefeeder_refresh_cache()
    if not st:
        return
    try:
        tune = _load_prefeeder_tune()
    except (OSError, json.JSONDecodeError):
        tune = _canonical_prefeeder_tune({})
    changed = False
    for side in ("L", "R"):
        live = _prefeeder_cfg_from_status_side(st, side)
        if live is None:
            continue
        if _prefeeder_cfg_signature(tune[side]) != _prefeeder_cfg_signature(live):
            tune[side] = live
            changed = True
    if changed:
        try:
            _save_prefeeder_tune(tune)
        except OSError:
            pass


def _prefeeder_required() -> bool:
    return bool(_serial_port("prefeeder"))


def _prefeeder_cmd(payload: dict) -> dict:
    return _send_prefeeder_serial([_compact(payload)])


def _prefeeder_reply_ok(sent: dict, op: str) -> bool:
    if not sent.get("sent"):
        return False
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") == op:
            return bool(msg.get("ok", True))
    return False


def _prefeeder_set_feed_lock(
    locked: bool, *, rearm_side: str = "", clear_empty_idle: bool = True
) -> bool:
    with _PF_CONTROL_LOCK:
        if not locked and _PF_OPERATOR_STOP:
            return False
        data = {"op": "set_feed_lock", "locked": bool(locked)}
        if not rearm_side:
            return _prefeeder_reply_ok(_prefeeder_cmd(data), "set_feed_lock")
        if rearm_side not in ("R", "L", "RL"):
            return False
        data.update(rearm=True, side=rearm_side, clear_empty_idle=bool(clear_empty_idle))
        sent = _send_prefeeder_serial([_compact(data)], deadline=time.monotonic() + 1.0)
        return _prefeeder_control_reply(
            sent, "set_feed_lock", side=rearm_side, rearm=True, locked=bool(locked)
        )


def _prefeeder_control_reply(sent: dict, op: str, **expected) -> bool:
    if sent.get("sent") is not True:
        return False
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(msg, dict) and msg.get("op") == op:
            return msg.get("ok") is True and all(
                type(msg.get(key)) is type(value) and msg.get(key) == value
                for key, value in expected.items()
            )
    return False


def _prefeeder_side_in_standby(side: str, status=None) -> bool:
    return False


def _prefeeder_wait_control_status(check, deadline: float) -> dict | None:
    global _PF_CACHED_STATUS, _PF_CACHED_AT
    while time.monotonic() < deadline:
        sent = _send_prefeeder_serial(['{"op":"status"}'], deadline=deadline)
        status = _prefeeder_status_from_replies(sent.get("replies"))
        if sent.get("sent") and status:
            _PF_CACHED_STATUS = status
            _PF_CACHED_AT = time.monotonic()
            _prefeeder_reconcile_pushed_from_status(status)
            _prefeeder_note_status(status)
            if check(status):
                return status
        time.sleep(0.05)
    return None


def _prefeeder_reported_stopped(status: dict, sides=("L", "R")) -> bool:
    if status.get("feed_lock") is not True:
        return False
    for side in sides:
        row = status.get(side)
        if not isinstance(row, dict) or row.get("online") is not True:
            return False
        if row.get("manual_stopped") is not True or row.get("moving") is not False:
            return False
    return True


def _prefeeder_stop_missing_sides(status: dict | None, sides=("L", "R")) -> list[str]:
    """Lados sin paro físico reportado. No usa el latch como prueba."""
    if not isinstance(status, dict):
        return list(sides)
    missing: list[str] = []
    for side in sides:
        row = status.get(side)
        if not isinstance(row, dict) or row.get("online") is not True:
            missing.append(side)
            continue
        if row.get("manual_stopped") is not True or row.get("moving") is not False:
            missing.append(side)
    if status.get("feed_lock") is not True and not missing:
        return list(sides)
    return missing


def _prefeeder_stop_has_reading(status: dict | None) -> bool:
    return isinstance(status, dict) and any(
        isinstance(status.get(side), dict) for side in ("L", "R")
    )


def _prefeeder_operator_stop_view(status: dict | None = None) -> dict:
    """Vista HMI del paro dedicado. El bloqueo preventivo no prueba el paro físico."""
    latched = bool(_PF_OPERATOR_STOP)
    st = _PF_CACHED_STATUS if status is None else status
    ack = bool(_PF_OPERATOR_STOP_ACK)
    reading = _prefeeder_stop_has_reading(st)
    missing = _prefeeder_stop_missing_sides(st) if reading else ["L", "R"]
    physical = bool(reading and _prefeeder_reported_stopped(st))
    confirmed = bool(latched and ack and physical)
    if not latched:
        label = ""
    elif confirmed:
        label = "Detenido"
    elif not reading:
        label = "Paro sin confirmar. Sin lectura."
    elif missing:
        label = f"Paro sin confirmar. Falta confirmar lado {'/'.join(missing)}."
    else:
        label = "Paro sin confirmar."
    return {
        "latched": latched,
        "ack": ack,
        "confirmed": confirmed,
        "reading": reading,
        "missing": missing if latched and not confirmed else [],
        "label": label,
    }


def _prefeeder_operator_stop() -> tuple[bool, str]:
    global _PF_OPERATOR_STOP, _PF_OPERATOR_STOP_ACK, _PF_CACHED_STATUS, _PF_CACHED_AT
    if not _prefeeder_required():
        return False, "Sin COM del PreAlimentador."
    with _CYCLE_SPAWN_LOCK:
        _CYCLE_CTRL["stop_epoch"] = _CYCLE_CTRL.get("stop_epoch", 0) + 1
        with _PF_CONTROL_LOCK:
            _PF_OPERATOR_STOP = True
            _PF_OPERATOR_STOP_ACK = False
        running = _cycle_thread_alive()
        if running:
            _CYCLE_CTRL["pause_after_step"].set()
    with _PF_CONTROL_LOCK:
        with _PF_MANUAL_HOLD_LOCK:
            _PF_MANUAL_HOLD.update(L=0.0, R=0.0)
        sent = _send_prefeeder_serial(
            ['{"op":"stop_feed","side":"RL"}'], deadline=time.monotonic() + 1.0
        )
        accepted = _prefeeder_control_reply(sent, "stop_feed", side="RL")
        _PF_OPERATOR_STOP_ACK = bool(accepted)
        final_status = None
        if accepted:
            final_status = _prefeeder_wait_control_status(
                _prefeeder_reported_stopped, time.monotonic() + 2.0
            )
            if final_status is None:
                final_status = _PF_CACHED_STATUS
        else:
            final_status = _prefeeder_wait_control_status(
                lambda st: isinstance(st, dict), time.monotonic() + 0.4
            ) or _PF_CACHED_STATUS
        if isinstance(final_status, dict):
            _PF_CACHED_STATUS = final_status
            _PF_CACHED_AT = time.monotonic()
        stopped = bool(
            accepted
            and isinstance(final_status, dict)
            and _prefeeder_reported_stopped(final_status)
        )
    if not stopped:
        msg = _prefeeder_operator_stop_view(final_status)["label"] or "Paro sin confirmar."
        _push_event(msg, "warn")
        return False, msg
    msg = "Detenido. El lote se conserva. Pulsa Iniciar o Reanudar para continuar."
    if running and _cycle_thread_alive():
        msg = "Detenido. El ciclo terminará el paso en curso y quedará en pausa."
    _push_event(msg, "warn")
    return True, msg


def _prefeeder_side_empty_idle(status: dict | None, side: str) -> bool | None:
    if not isinstance(status, dict):
        return None
    block = status.get(side)
    if not isinstance(block, dict) or block.get("online") is not True:
        return None
    value = block.get("empty_idle")
    if type(value) is not bool:
        return None
    return value


def _prefeeder_side_holgura_phase(status: dict | None, side: str) -> int | None:
    if not isinstance(status, dict):
        return None
    block = status.get(side)
    if not isinstance(block, dict) or block.get("online") is not True:
        return None
    try:
        phase = int(block.get("holgura_phase"))
    except (TypeError, ValueError):
        return None
    if phase < 0 or phase > 3:
        return None
    return phase


def _prefeeder_side_recovery_settled(status: dict | None, side: str) -> bool:
    if not isinstance(status, dict):
        return False
    block = status.get(side)
    if not isinstance(block, dict) or block.get("online") is not True:
        return False
    if block.get("moving") is True:
        return False
    phase = _prefeeder_side_holgura_phase(status, side)
    if phase in (1, 2, 3):
        return False
    return True


def _prefeeder_keep_recovery_now() -> bool:
    """Errores de producción compatibles: el PreFeeder puede terminar la recuperación."""
    if _PF_OPERATOR_STOP:
        return False
    if not _serial_port("prefeeder"):
        return False
    st = _PF_CACHED_STATUS if isinstance(_PF_CACHED_STATUS, dict) else None
    if not st:
        return False
    if _prefeeder_fault_sig(st) or _prefeeder_side_link_codes(st):
        return False
    if _serial_port("motion"):
        mst = _motion_status_get()
        if not isinstance(mst, dict) or mst.get("safety") is True:
            return False
    return True


def _prefeeder_prepare_operator_rearm(sides: str, *, resume: bool = False) -> tuple[bool, str]:
    """Iniciar/Reanudar: rearmar sin alimentar hasta superar el resto de interbloqueos.

    Ambos limpian gEmptyIdle para un nuevo intento de holgura al desbloquear.
    El remanente (holgura OFF + material ON) solo aplica tras agotar de nuevo
    ese intento en la espera de holgura.
    """
    global _PF_OPERATOR_STOP, _PF_OPERATOR_STOP_ACK
    if not _prefeeder_required():
        return True, ""
    with _PF_CONTROL_LOCK:
        targets = tuple(x for x in ("R", "L") if x in sides)
        if not targets:
            return False, "No hay un lado seleccionado para rearmar."
        if _cycle_thread_alive():
            return False, "Espera a que el ciclo termine de ponerse en pausa."
        _prefeeder_refresh_cache()
        if not _prefeeder_set_feed_lock(True):
            return False, "El PreAlimentador no confirmó el bloqueo."
        for side in targets:
            if not _prefeeder_set_feed_lock(
                True, rearm_side=side, clear_empty_idle=True
            ):
                return False, f"El PreAlimentador no confirmó el rearme del lado {side} (rearmando {'/'.join(targets)})."
        def ready(st_now):
            if st_now.get("feed_lock") is not True:
                return False
            return all(
                isinstance(st_now.get(side), dict)
                and st_now[side].get("online") is True
                and st_now[side].get("standby") is False
                and st_now[side].get("manual_stopped") is False
                and (
                    st_now[side].get("empty_idle") is False
                    or _prefeeder_side_holgura_on(st_now, side) is True
                )
                and st_now[side].get("moving") is False
                for side in targets
            )
        if not _prefeeder_wait_control_status(ready, time.monotonic() + 2.0):
            return False, "No se confirmó el rearme del PreAlimentador."
        for side in targets:
            _PF_MANUAL_REARMED.discard(side)
        _PF_OPERATOR_STOP = False
        _PF_OPERATOR_STOP_ACK = False
        return True, ""


def _prefeeder_clear_fault() -> bool:
    """Pide a los lados limpiar falla enclavada (solo si la causa física ya no está)."""
    if not _prefeeder_required():
        return True
    return _prefeeder_reply_ok(
        _prefeeder_cmd({"op": "clear_fault"}),
        "clear_fault",
    )


def _prefeeder_clear_fault_confirmed(
    sides: str | None = None, *, ignore: set[str] | frozenset[str] = frozenset()
) -> list[str]:
    """clear_fault y relectura hasta que el lado publique el resultado.

    El ok del maestro solo confirma que encoló la orden; el esclavo limpia en su
    siguiente poll y solo si la causa física ya no está. Devuelve las fallas que
    persisten (lista vacía si no hay lectura: sin status no es falla activa).
    """
    if not _prefeeder_required():
        return []

    def pending(status: dict | None) -> list[str]:
        return [c for c in _prefeeder_fault_codes_active(status, sides) if c not in ignore]

    if not pending(_prefeeder_refresh_cache()):
        return []
    for _ in range(2):
        if not _prefeeder_clear_fault():
            continue
        if _prefeeder_wait_control_status(
            lambda st: not pending(st), time.monotonic() + 0.8
        ):
            return []
    return pending(_PF_CACHED_STATUS)


def _prefeeder_set_force(
    side: str, on: bool, *, renew: bool = False, deadline: float | None = None
) -> bool:
    side = str(side or "").upper()
    if side not in ("L", "R"):
        return False
    op = "set_force_feed_lease" if on else "set_force_feed"
    payload = {"op": op, "side": side, "on": on}
    if renew:
        payload["renew"] = True
    sent = _send_prefeeder_serial([_compact(payload)], deadline=deadline)
    if sent.get("sent") is not True:
        return False
    for raw in reversed(sent.get("replies") or []):
        try:
            reply = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(reply, dict) and reply.get("op") == op:
            return (
                reply.get("ok") is True
                and reply.get("side") == side
                and reply.get("on") is on
            )
    return False


def _prefeeder_schedule_manual_rearm_guard(side: str) -> None:
    """Si la pantalla pierde foco/pestaña sin mandar on=False, repone stop_feed del lado inactivo."""
    def _guard() -> None:
        while True:
            time.sleep(0.25)
            with _PF_MANUAL_HOLD_LOCK:
                until = float(_PF_MANUAL_HOLD.get(side) or 0.0)
            if until > time.monotonic():
                continue
            with _PF_CONTROL_LOCK:
                with _PF_MANUAL_HOLD_LOCK:
                    if float(_PF_MANUAL_HOLD.get(side) or 0.0) > time.monotonic():
                        continue
                if side not in _PF_MANUAL_REARMED:
                    return
                _PF_MANUAL_REARMED.discard(side)
                if not _side_ready(side) and not _PF_OPERATOR_STOP:
                    _send_prefeeder_serial(
                        [_compact({"op": "stop_feed", "side": side})],
                        deadline=time.monotonic() + 0.8,
                    )
            return

    threading.Thread(target=_guard, daemon=True, name=f"pf-manual-guard-{side}").start()


def _prefeeder_manual_force_feed(
    side: str, on: bool, *, renew: bool = False, started: float | None = None
) -> tuple[bool, str, int]:
    """Alimentación manual desde pantalla por lado, sin bloqueo por autoStop de material.

    Conserva el bloqueo por paro explícito del operador, no bloquea el lado sano
    y no limpia fallas enclavadas (evita movimiento automático mientras persista
    una falla física o al soltar el botón en un lado deshabilitado).
    """
    global _PF_CACHED_STATUS, _PF_CACHED_AT
    side = str(side or "").upper()
    if side not in ("L", "R") or type(on) is not bool or type(renew) is not bool or (renew and not on):
        return False, "Orden de alimentación manual inválida.", 400
    if not _prefeeder_required():
        return False, "Sin COM del PreAlimentador.", 400
    t0 = time.monotonic() if started is None else float(started)
    cmd_deadline = t0 + _PF_MANUAL_COMMAND_S if on else None
    if not on:
        with _PF_MANUAL_HOLD_LOCK:
            _PF_MANUAL_HOLD[side] = 0.0
    with _PF_CONTROL_LOCK:
        if on and _PF_OPERATOR_STOP:
            return False, "PreAlimentador detenido. Usa Iniciar o Reanudar.", 409
        ok = _prefeeder_set_force(side, on, renew=renew, deadline=cmd_deadline)
        if not on:
            if side in _PF_MANUAL_REARMED:
                _PF_MANUAL_REARMED.discard(side)
                if not _side_ready(side) and not _PF_OPERATOR_STOP:
                    _send_prefeeder_serial(
                        [_compact({"op": "stop_feed", "side": side})],
                        deadline=time.monotonic() + 0.8,
                    )
        elif not ok and not renew:
            sent_st = _send_prefeeder_serial(['{"op":"status"}'], deadline=cmd_deadline)
            st = _prefeeder_status_from_replies(sent_st.get("replies"))
            if sent_st.get("sent") and isinstance(st, dict):
                _PF_CACHED_STATUS = st
                _PF_CACHED_AT = time.monotonic()
                _prefeeder_reconcile_pushed_from_status(st)
                _prefeeder_note_status(st)
            if not isinstance(st, dict):
                return False, error_codes.format_message("E092"), 503
            block = st.get(side)
            if not isinstance(block, dict) or block.get("online") is not True:
                return False, f"PreAlimentador {side}: sin enlace con el maestro.", 503
            keep_locked = False if _cycle_thread_alive() else bool(st.get("feed_lock", True))
            rearm_line = _compact(
                {
                    "op": "set_feed_lock",
                    "locked": keep_locked,
                    "rearm": True,
                    "side": side,
                    "clear_empty_idle": False,
                }
            )
            force_line = _compact(
                {"op": "set_force_feed_lease", "side": side, "on": True}
            )
            sent_pair = _send_prefeeder_serial([rearm_line, force_line], deadline=cmd_deadline)
            rearm_ok = _prefeeder_control_reply(
                sent_pair, "set_feed_lock", side=side, rearm=True, locked=keep_locked
            )
            ok = _prefeeder_control_reply(
                sent_pair, "set_force_feed_lease", side=side, on=True
            )
            if not rearm_ok:
                if not keep_locked and not _PF_OPERATOR_STOP:
                    _prefeeder_set_feed_lock(False)
            elif not ok:
                _send_prefeeder_serial(
                    [_compact({"op": "stop_feed", "side": side})],
                    deadline=time.monotonic() + 0.8,
                )
            elif not keep_locked and not _side_ready(side):
                _PF_MANUAL_REARMED.add(side)
    if not ok:
        with _PF_MANUAL_HOLD_LOCK:
            _PF_MANUAL_HOLD[side] = 0.0
        print(
            f"[PF] set_force_feed {side} on={on} renew={renew} sin confirmar "
            f"({time.monotonic() - t0:.2f} s)",
            flush=True,
        )
        return False, "El PreAlimentador no confirmó la orden.", 503
    guard_needed = False
    with _PF_MANUAL_HOLD_LOCK:
        if on:
            _PF_MANUAL_HOLD[side] = t0 + _PF_MANUAL_HOLD_S
            guard_needed = not renew and side in _PF_MANUAL_REARMED
        any_hold = any(until > time.monotonic() for until in _PF_MANUAL_HOLD.values())
    if guard_needed:
        _prefeeder_schedule_manual_rearm_guard(side)
    if not on and not any_hold:
        def after_release():
            with _PF_MANUAL_HOLD_LOCK:
                if any(until > time.monotonic() for until in _PF_MANUAL_HOLD.values()):
                    return
            with _STATE_LOCK:
                busy = (
                    bool(_MACHINE_STATE.get("ciclo_en_curso"))
                    or _MACHINE_STATE.get("estado") == "running"
                    or bool(_MACHINE_STATE.get("rutina"))
                )
            if not busy:
                _prefeeder_set_feed_lock(True)
            _prefeeder_watch_once()
        threading.Thread(target=after_release, daemon=True).start()
    return True, "", 200


def _prefeeder_side_idle_ok(block: dict | None, *, accept_standby: bool = False) -> bool:
    if not isinstance(block, dict) or not block.get("online"):
        return False
    try:
        fault = int(block.get("fault") or 0)
    except (TypeError, ValueError):
        fault = 0
    if fault:
        return False
    state = str(block.get("state") or "").strip().lower()
    if state == "standby":
        return block.get("moving") is False
    return state == "idle"


def _prefeeder_status_ready(
    status: dict | None, *, accept_standby: bool = False, sides: str = ""
) -> bool:
    """Listo según lados de feed_sides (el maestro viejo exige L+R siempre)."""
    if not status:
        return False
    if not status.get("feed_lock"):
        return False
    if _prefeeder_fault_codes_active(status):
        return False
    for side in tuple(sides) if sides else _active_feed_sides():
        if not _prefeeder_side_idle_ok(status.get(side), accept_standby=accept_standby):
            return False
    return True


def _prefeeder_offline_sides(
    status: dict | None, *, diagnostic: bool = False
) -> tuple[str, ...]:
    """Lados que el maestro no ve online.

    Producción: solo feed_sides. Diagnóstico de conexión: ambos esclavos.
    """
    watched = ("L", "R") if diagnostic else _active_feed_sides()
    if not isinstance(status, dict):
        return tuple(watched)
    offline: list[str] = []
    for side in watched:
        block = status.get(side)
        if not isinstance(block, dict) or not block.get("online"):
            offline.append(side)
    return tuple(offline)


def _prefeeder_side_link_codes(
    status: dict | None, *, diagnostic: bool = False
) -> list[str]:
    """Enlace WiFi L/R al maestro (no fallas de campo ni idle)."""
    codes: list[str] = []
    for side in _prefeeder_offline_sides(status, diagnostic=diagnostic):
        if side == "L":
            codes.append("E094")
        elif side == "R":
            codes.append("E097")
    return codes


def _prefeeder_not_ready_codes(status: dict | None) -> list[str]:
    """Códigos concretos: maestro / L / R / fallas. Sin comodín genérico."""
    if not status:
        return ["E092"]
    faults = _prefeeder_fault_codes_active(status)
    if faults:
        return list(faults)
    return _prefeeder_side_link_codes(status)


def _prefeeder_mark_com_result(ok: bool, message: str) -> None:
    """Alinea el badge de Conexión con el resultado real (maestro + lados)."""
    if not _serial_port("prefeeder"):
        return
    try:
        _set_module_online("prefeeder", ok=bool(ok), message=str(message or ""))
    except OSError:
        pass


def _prefeeder_not_ready_message(status: dict | None) -> str:
    """Mensaje concreto (E092 / L / R / fallas). Sin código si solo falta idle/lock."""
    codes = _prefeeder_not_ready_codes(status)
    if codes:
        return error_codes.format_messages(codes)
    if not status:
        return error_codes.format_message("E092")
    if not status.get("feed_lock"):
        return "PreAlimentador desbloqueado — pulsa Iniciar."
    busy: list[str] = []
    for side in _active_feed_sides():
        block = status.get(side)
        if not isinstance(block, dict) or not block.get("online"):
            continue
        state = str(block.get("state") or "").strip().lower()
        if state != "idle":
            busy.append(side)
    if busy:
        return f"PreAlimentador lado {'/'.join(busy)} aún no está en idle."
    return "PreAlimentador no confirmó listo."


def _prefeeder_stop_now(sides: str | None = None) -> None:
    """Frena PreFeeder. sides R|L = solo ese lado; None/RL = ambos + feed_lock."""
    if not _prefeeder_required():
        return
    raw = str(sides or "RL").strip().upper().replace(" ", "")
    if raw in ("R", "L"):
        targets = (raw,)
        full = False
    else:
        targets = ("L", "R")
        full = True
    with _PF_MANUAL_HOLD_LOCK:
        for s in targets:
            _PF_MANUAL_HOLD[s] = 0.0
    for s in targets:
        _prefeeder_set_force(s, False)
    if full:
        _prefeeder_set_feed_lock(True)
    else:
        try:
            _send_prefeeder_serial(
                [_compact({"op": "stop_feed", "side": targets[0]})],
                deadline=time.monotonic() + 1.0,
            )
        except Exception:
            pass
    _prefeeder_refresh_cache()


def _prefeeder_cache_fresh() -> bool:
    if not isinstance(_PF_CACHED_STATUS, dict):
        return False
    if _PF_CACHED_AT <= 0:
        return False
    return (time.monotonic() - _PF_CACHED_AT) <= _PF_CACHE_STALE_S


def _prefeeder_refresh_cache() -> dict | None:
    global _PF_CACHED_STATUS, _PF_CACHED_AT
    st = _prefeeder_status_get()
    if st:
        _PF_CACHED_STATUS = st
        _PF_CACHED_AT = time.monotonic()
        _prefeeder_reconcile_pushed_from_status(st)
        _prefeeder_note_status(st)
    return st


def _prefeeder_comm_active() -> bool:
    """Poll al maestro si hay COM (evita banner ‘sin enlace’ por no consultar en idle)."""
    if not _serial_port("prefeeder"):
        return False
    return True


def _prefeeder_fault_sig(st: dict | None) -> tuple[str, ...]:
    return tuple(sorted(_prefeeder_fault_codes_active(st)))


def _machine_fault_message(codes: tuple[str, ...]) -> tuple[str, str]:
    primary = codes[0]
    return primary, error_codes.format_messages(codes)


def _recovery_blank() -> dict:
    return {
        "active": False,
        "step": "",
        "code": "",
        "mensaje": "",
        "guide": "",
        "kind": "",
        "side": "",
        "origin": "",
        "healthy_side": "",
        "healthy_completed": False,
        "classifiable": "",
        "inspect_R": "",
        "inspect_L": "",
        "selected_sides": "",
        "credit_applied": "",
        "busy": False,
        "lm_at_park": False,
        "grippers_opened": False,
        "sensors_confirmed": False,
        "origin_code": "",
        "origin_side": "",
        "need_replenish": False,
    }


def _recovery_get() -> dict:
    with _STATE_LOCK:
        rec = dict(_MACHINE_STATE.get("recovery") or _recovery_blank())
    for key, default in _recovery_blank().items():
        rec.setdefault(key, default)
    return rec


def _recovery_set(**fields) -> None:
    with _STATE_LOCK:
        rec = dict(_MACHINE_STATE.get("recovery") or _recovery_blank())
        rec.update(fields)
        _MACHINE_STATE["recovery"] = rec


def _recovery_begin(code: str, msg: str, **extra) -> None:
    """Inicia recuperación: mensaje = solo el error; guide = apartado de instrucciones."""
    code_s = str(code or "").strip()
    msg_s = str(msg or "").strip()
    codes = error_codes.codes_from_text(msg_s) or (
        error_codes.codes_from_text(code_s) or ([code_s] if code_s else [])
    )
    kind0 = ""
    if any(c in _PF_HOLGURA_LIMIT_CODES for c in codes):
        kind0 = "holgura"
    fields = {
        "active": True,
        "step": "error",
        "kind": kind0,
        "side": "",
        "origin": "",
        "healthy_side": "",
        "healthy_completed": False,
        "classifiable": "",
        "inspect_R": "",
        "inspect_L": "",
        "selected_sides": "",
        "credit_applied": "",
        "busy": False,
        "lm_at_park": False,
        "grippers_opened": False,
        "sensors_confirmed": False,
        "origin_code": "",
        "origin_side": "",
        "need_replenish": False,
        "code": code_s,
        "mensaje": msg_s,
        "guide": error_codes.format_instructions(codes),
    }
    fields.update(extra)
    _recovery_set(**fields)


def _recovery_set_guide(msg: str) -> None:
    """Instrucciones del paso (popup). No pisa el error fijo (recovery.mensaje)."""
    _recovery_set(guide=str(msg or "").strip())


def _recovery_clear() -> None:
    with _STATE_LOCK:
        _MACHINE_STATE["recovery"] = _recovery_blank()
    _material_rec_reset()


def _material_code_for_side(side: str) -> str:
    if side == "RL":
        return "E055"
    if side == "L":
        return "E054"
    return "E053"


def _material_side_from_feed_error(error_name: str) -> str:
    err = (error_name or "").strip().lower()
    if err in ("material_rl",):
        return "RL"
    if err in ("material_l",):
        return "L"
    if err in ("material_r",):
        return "R"
    return ""


def _material_side_guess_from_sensors(mst: dict | None = None) -> str:
    """Lado(s) sin material / con flanco de terminado (para stopped→E053..055)."""
    status = mst
    if status is None:
        try:
            status = _motion_status_get()
        except Exception:
            status = None
    sides = [
        s
        for s in _poll_material_events_from_status(status)
        if _material_side_enabled_for_prod(s)
    ]
    if not sides and isinstance(status, dict):
        run = _run_sides() or _sides_ready_mask() or "LR"
        for s in ("R", "L"):
            if s not in run or not _material_side_enabled_for_prod(s):
                continue
            block = status.get("enc_" + s)
            if isinstance(block, dict) and block.get("material") is False:
                sides.append(s)
    out = ""
    for s in sides:
        out = _merge_side(out, s)
    return out


def _merge_side(a: str, b: str) -> str:
    sides = set()
    for s in (a, b):
        if s == "RL":
            sides.update(("R", "L"))
        elif s in ("R", "L"):
            sides.add(s)
    if "R" in sides and "L" in sides:
        return "RL"
    if "R" in sides:
        return "R"
    if "L" in sides:
        return "L"
    return ""


def _side_note_material_absent(side: str) -> None:
    """Registra ausencia física de material para exigir holgura real al reponer."""
    raw = str(side or "").strip().upper()
    targets = ("R", "L") if raw in ("RL", "LR") else ((raw,) if raw in ("R", "L") else ())
    for s in targets:
        _SIDE_READY["mat_absent_" + s] = True
        _SIDE_READY["require_holgura_" + s] = True


def _side_note_motion_material(mst: dict | None) -> None:
    """Actualiza evidencia de ausencia/reposición desde lecturas de Motion."""
    if not isinstance(mst, dict):
        return
    for s in ("R", "L"):
        block = mst.get("enc_" + s)
        if not isinstance(block, dict):
            continue
        mat = block.get("material")
        ev = block.get("material_event")
        if mat is False or ev is True:
            _SIDE_READY["mat_absent_" + s] = True
            _SIDE_READY["require_holgura_" + s] = True
        elif mat is True and _SIDE_READY.get("mat_absent_" + s):
            _SIDE_READY["mat_absent_" + s] = False
            _SIDE_READY["require_holgura_" + s] = True


def _side_requires_fresh_holgura(side: str) -> bool:
    """True si el lado repuso material y aún no confirma holgura asentada."""
    return bool(_SIDE_READY.get("require_holgura_" + str(side or "").strip().upper()))


def _prefeeder_note_status(status: dict | None) -> None:
    """Detecta carga en PreFeeder tras vacío y limpia exigencia al confirmar holgura."""
    if not isinstance(status, dict):
        return
    for s in ("R", "L"):
        block = status.get(s)
        if not isinstance(block, dict) or block.get("online") is not True:
            continue
        sensors = block.get("sensors") if isinstance(block.get("sensors"), dict) else {}
        if sensors.get("cylinder") is True and block.get("empty_idle") is True:
            _SIDE_READY["require_holgura_" + s] = True
        elif (
            _prefeeder_side_holgura_on(status, s) is True
            and _prefeeder_side_recovery_settled(status, s)
            and not _prefeeder_fault_codes_active(status, s)
            and not _SIDE_READY.get("mat_absent_" + s)
        ):
            _SIDE_READY["require_holgura_" + s] = False


def _poll_material_events_from_status(mst: dict | None) -> list[str]:
    """Lados con material terminado real: event latcheado y sensor aún ausente."""
    out: list[str] = []
    if not isinstance(mst, dict):
        return out
    _side_note_motion_material(mst)
    for side in ("R", "L"):
        block = mst.get("enc_" + side)
        if not isinstance(block, dict):
            continue
        if block.get("material_event") is True and block.get("material") is False:
            out.append(side)
    return out


def _side_mark_purge_ok(side: str) -> None:
    s = str(side or "").strip().upper()
    if s == "RL":
        _side_mark_purge_ok("R")
        _side_mark_purge_ok("L")
        return
    if s not in ("R", "L"):
        return
    if not _SIDE_READY.get("need_purge_" + s):
        return
    _SIDE_READY["purge_ok_" + s] = True


def _sides_refresh_ready(*, mark_purge_ok: bool = False) -> str:
    """Marca Purga_OK si se pide. Ya no reincorpora lados solos: eso es manual."""
    pending = bool(_SIDE_READY.get("need_purge_R") or _SIDE_READY.get("need_purge_L"))
    if not pending:
        if _SIDE_READY.get("both_empty_lock") and (
            _SIDE_READY.get("R") or _SIDE_READY.get("L")
        ):
            _SIDE_READY["both_empty_lock"] = False
        return _sides_ready_mask()
    if mark_purge_ok:
        for s in ("R", "L"):
            if _SIDE_READY.get("need_purge_" + s):
                _side_mark_purge_ok(s)
    return _sides_ready_mask()


def _sides_maybe_refresh_ready() -> None:
    """Reservado: la reincorporación de lados es manual (Habilitar lado)."""
    return


def _material_sides_validate_want(want: str) -> tuple[bool, str]:
    """Valida R|L|LR contra sensores de material (misma regla que recuperación)."""
    want_s = str(want or "").strip().upper()
    if want_s not in ("R", "L", "LR"):
        return False, "Elige Derecho, Izquierdo o Ambos."
    readings = _material_motion_sensor_readings()
    labels = {"R": "derecho (R)", "L": "izquierdo (L)"}
    unknown = [labels[side] for side in ("R", "L") if side in want_s and readings[side] is None]
    if unknown:
        return False, f"Sin lectura actual de material en {' y '.join(unknown)}. Reintenta."
    missing = [labels[side] for side in ("R", "L") if side in want_s and readings[side] is False]
    if len(missing) == 2:
        return False, "Falta material en ambos lados (R y L)."
    if missing:
        return False, f"Falta material en el lado {missing[0]}."
    return True, ""


def _force_sides_ambos_startup(*, reason: str = "") -> bool:
    """Arranque/checklist home: feed_sides=LR y limpia el latch de un solo lado.

    No exige material (a diferencia de Habilitar lado). Evita heredar R/L o
    both_empty_lock del turno anterior.
    """
    params = _load_cycle_params()
    sides_changed = _feed_sides_of(params) != "LR"
    ready_changed = (
        not _SIDE_READY.get("R")
        or not _SIDE_READY.get("L")
        or bool(_SIDE_READY.get("both_empty_lock"))
        or bool(_SIDE_READY.get("need_purge_R"))
        or bool(_SIDE_READY.get("need_purge_L"))
    )
    params["feed_sides"] = "LR"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CYCLE_PATH.write_text(
            json.dumps(params, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        return False
    for s in ("R", "L"):
        _SIDE_READY[s] = True
        _SIDE_READY["need_purge_" + s] = False
        _SIDE_READY["purge_ok_" + s] = False
        _SIDE_READY["mat_absent_" + s] = False
        _SIDE_READY["require_holgura_" + s] = False
    _SIDE_READY["both_empty_lock"] = False
    _PF_MANUAL_REARMED.clear()
    if sides_changed or ready_changed:
        note = reason.strip() if reason else "arranque"
        _push_event(f"Lados → Ambos ({note}).")
    return True


def _sides_enable_manual(sides: str) -> tuple[bool, str]:
    """Habilita lados elegidos (mismo criterio que feed_sides) y guarda el parámetro."""
    global _pf_last_fault_sig
    raw = str(sides or "").strip().upper().replace(" ", "").replace("+", "")
    if raw not in ("R", "L", "LR", "RL", "BOTH", "AMBOS"):
        return False, "Elige Derecho, Izquierdo o Ambos."
    want = _feed_sides_of({"feed_sides": raw})
    ok_mat, err_mat = _material_sides_validate_want(want)
    if not ok_mat:
        return False, err_mat
    if _serial_port("motion"):
        mst0 = _motion_status_get()
        if isinstance(mst0, dict):
            _side_note_motion_material(mst0)
            if mst0.get("safety") is True:
                return False, error_codes.format_message("E039")
    params = _load_cycle_params()
    prev_sides = _feed_sides_of(params)
    want_targets = tuple(s for s in ("R", "L") if s in want)
    was_active = {
        s for s in ("R", "L") if _SIDE_READY.get(s) and s in prev_sides
    }
    rejoining = tuple(s for s in want_targets if s not in was_active)
    if _prefeeder_required():
        if _PF_OPERATOR_STOP:
            return False, "El PreAlimentador está detenido. Usa Iniciar o Reanudar."
        st = _prefeeder_refresh_cache()
        if not isinstance(st, dict) or not _prefeeder_cache_fresh():
            return False, error_codes.format_message("E092")
        offline = [
            s for s in want_targets
            if not isinstance(st.get(s), dict) or st[s].get("online") is not True
        ]
        if offline:
            return False, " ".join(_prefeeder_side_block_reason(st, s) for s in offline)
        persisting = _prefeeder_clear_fault_confirmed(want)
        st = _PF_CACHED_STATUS
        if not isinstance(st, dict) or not _prefeeder_cache_fresh():
            return False, error_codes.format_message("E092")
        blocked = [
            s for s in want_targets
            if (
                not isinstance(st.get(s), dict)
                or st[s].get("online") is not True
                or bool(_prefeeder_fault_codes_active(st, s))
                or (
                    isinstance(st[s].get("sensors"), dict)
                    and (
                        st[s]["sensors"].get("tension") is True
                        or st[s]["sensors"].get("cylinder") is True
                    )
                )
            )
        ]
        if persisting or blocked:
            sides_msg = blocked or list(want_targets)
            return False, " ".join(_prefeeder_side_block_reason(st, s) for s in sides_msg)
        running_now = _cycle_thread_alive()
        keep_locked = False if running_now else bool(st.get("feed_lock", True))
        to_rearm = tuple(
            s for s in rejoining
            if _prefeeder_side_recovery_settled(st, s)
            and (st[s].get("manual_stopped") is True or st[s].get("empty_idle") is True)
        )
        if to_rearm:
            for s in to_rearm:
                if not _prefeeder_set_feed_lock(keep_locked, rearm_side=s, clear_empty_idle=True):
                    if not keep_locked and not _PF_OPERATOR_STOP:
                        _prefeeder_set_feed_lock(False)
                    return False, f"PreAlimentador {s}: no confirmó el rearme."

            def _rearmed_enable(status: dict) -> bool:
                return all(
                    isinstance(status.get(s), dict)
                    and status[s].get("online") is True
                    and status[s].get("manual_stopped") is False
                    and (
                        status[s].get("empty_idle") is False
                        or _prefeeder_side_holgura_on(status, s) is True
                    )
                    for s in to_rearm
                )

            if not _prefeeder_wait_control_status(_rearmed_enable, time.monotonic() + 2.0):
                if not keep_locked and not _PF_OPERATOR_STOP:
                    _prefeeder_set_feed_lock(False)
                st_now = _PF_CACHED_STATUS
                return False, (
                    " ".join(_prefeeder_side_block_reason(st_now, s) for s in to_rearm)
                    if isinstance(st_now, dict)
                    else f"PreAlimentador {'/'.join(to_rearm)}: no confirmó el rearme."
                )
            st = _PF_CACHED_STATUS or st
        if running_now and rejoining:
            if st.get("feed_lock") is True and not _PF_OPERATOR_STOP:
                _prefeeder_set_feed_lock(False)
            rejoin_mask = "".join(rejoining)
            wait_s = _prefeeder_holgura_wait_seconds(st, rejoin_mask, require_ready=False)
            deadline = time.monotonic() + wait_s
            mat_readings = {"R": True, "L": True}
            mst = _motion_status_get() if _serial_port("motion") else None
            if isinstance(mst, dict):
                _side_note_motion_material(mst)
                for s in ("R", "L"):
                    blk = mst.get("enc_" + s)
                    val = blk.get("material") if isinstance(blk, dict) else None
                    if type(val) is bool:
                        mat_readings[s] = val
            confirmed = False
            fail_msg = ""
            while time.monotonic() < deadline:
                if _PF_OPERATOR_STOP:
                    fail_msg = "El PreAlimentador está detenido. Usa Iniciar o Reanudar."
                    break
                if _CYCLE_CTRL["stop"].is_set():
                    fail_msg = "Detener solicitado."
                    break
                st = _prefeeder_refresh_cache()
                if not st:
                    time.sleep(0.1)
                    continue
                if _prefeeder_fault_codes_active(st, rejoin_mask):
                    fail_msg = " ".join(_prefeeder_side_block_reason(st, s) for s in rejoining)
                    break
                if _serial_port("motion"):
                    mst = _motion_status_get()
                    if isinstance(mst, dict):
                        _side_note_motion_material(mst)
                        if mst.get("safety") is True:
                            fail_msg = error_codes.format_message("E039")
                            break
                        for s in ("R", "L"):
                            blk = mst.get("enc_" + s)
                            val = blk.get("material") if isinstance(blk, dict) else None
                            if type(val) is bool:
                                mat_readings[s] = val
                if all(_prefeeder_side_recovery_settled(st, s) for s in rejoining):
                    ok_h, msg_h = _prefeeder_holgura_on_sides(
                        st,
                        rejoin_mask,
                        allow_remaining_material=True,
                        material_readings=mat_readings,
                        motion_status=mst,
                        require_ready=False,
                    )
                    if ok_h:
                        confirmed = True
                        break
                    msg_codes = set(error_codes.codes_from_text(msg_h) or [])
                    if msg_codes & _MATERIAL_CODES or any(
                        _side_requires_fresh_holgura(s)
                        and _prefeeder_side_holgura_on(st, s) is False
                        and _prefeeder_side_empty_idle(st, s) is True
                        for s in rejoining
                    ):
                        fail_msg = msg_h
                        break
                time.sleep(0.1)
            if not confirmed:
                for s in rejoining:
                    _prefeeder_stop_now(s)
                if not fail_msg:
                    st_end = _PF_CACHED_STATUS
                    if isinstance(st_end, dict) and _prefeeder_cache_fresh():
                        fail_msg = " ".join(
                            _prefeeder_side_block_reason(st_end, s) for s in rejoining
                        )
                    else:
                        fail_msg = error_codes.format_message("E092")
                return False, fail_msg
        for s in want_targets:
            _PF_MANUAL_REARMED.discard(s)
    params["feed_sides"] = want
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CYCLE_PATH.write_text(
            json.dumps(params, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        return False, "No se pudo guardar feed_sides."
    try:
        if prev_sides != want:
            _op_ui_log_param_changes(
                [f"Lados feed {_op_ui_fmt_val(prev_sides)}→{_op_ui_fmt_val(want)}"]
            )
    except Exception:
        pass
    for s in ("R", "L"):
        active = want == "LR" or want == s
        _SIDE_READY[s] = bool(active)
        if active:
            _SIDE_READY["need_purge_" + s] = False
            _SIDE_READY["purge_ok_" + s] = False
    if _SIDE_READY.get("R") or _SIDE_READY.get("L"):
        _SIDE_READY["both_empty_lock"] = False
    if _LOT.get("active") or _lot_resume_pending():
        _lot_retarget_for_sides(want)
        if _cycle_thread_alive():
            nxt = _lot_predict_next_cycle_sides()
            if nxt:
                if (
                    _OVERLAP.get("on")
                    and not _OVERLAP.get("feed_sent")
                    and not _OVERLAP.get("feed_task_started")
                ):
                    _OVERLAP["sides"] = nxt
                if nxt in ("R", "L") and want == "LR":
                    _push_event(
                        f"Lados Ambos: la pieza en curso sigue; "
                        f"después se repone el lado {nxt}.",
                        "warn",
                    )
                else:
                    _push_event(
                        f"Lados {want}: la pieza en curso sigue; "
                        f"siguiente ciclo → {nxt}.",
                        "warn",
                    )
        else:
            nxt = _lot_next_cycle_sides()
            _LOT["cycle_sides"] = nxt or want
    ready = _sides_ready_mask()
    low = ready in ("R", "L")
    catchup = _lot_catchup_side() if want == "LR" else ""
    if low:
        label, msg = "Poco material", f"Producción con un solo lado · {ready} activo"
    elif catchup:
        label, msg = "Reponiendo", _lot_catchup_notice(catchup)
    else:
        label, msg = "Listo", "Ambos lados habilitados."
    _set_machine_ui(estado_label=label, mensaje=msg)
    _push_event(f"Lados habilitados: {want}.")
    if catchup:
        _push_event(_lot_catchup_notice(catchup), "warn")
    return True, f"Lados: {want}."


def _sides_block_next_piece() -> bool:
    """True si no hay lado listo y el lote/ciclo sigue activo."""
    if not _sides_ready_mask() and (_LOT.get("active") or _MACHINE_STATE.get("ciclo_en_curso")):
        return True
    return False


def _valve_allowed_for_ready_sides(valve: str) -> str | None:
    """None = omitir. Puede reducir cutters al lado listo."""
    if _MACHINE_STATE.get("rutina") == "checklist" or _purge_uses_both_sides():
        ready = "LR"
    else:
        ready = _sides_ready_mask()
    valve = str(valve or "")
    if ready == "":
        return None
    if valve == "cutters":
        out = []
        if ready in ("R", "LR"):
            out.append("cutter_r")
        if ready in ("L", "LR"):
            out.append("cutter_l")
        if not out:
            return None
        if len(out) == 2:
            return "cutters"
        return out[0]
    if valve == "cutter_r" and ready not in ("R", "LR"):
        return None
    if valve == "cutter_l" and ready not in ("L", "LR"):
        return None
    return valve


def _material_rec_reset() -> None:
    _MATERIAL_REC["defer_finish"] = False
    _MATERIAL_REC["hold_grippers"] = False
    _MATERIAL_REC["healthy_already_credited"] = False
    _MATERIAL_REC["classifiable"] = ""
    _MATERIAL_REC["pending_sides"] = ""


def _material_side_label(side: str) -> str:
    s = str(side or "").strip().upper()
    if s == "R":
        return "R"
    if s == "L":
        return "L"
    if s == "RL":
        return "R y L"
    return s or "?"


def _material_healthy_side(affected: str) -> str:
    """Lado sano operativo tras marcar el afectado. '' si no hay."""
    aff = str(affected or "").strip().upper()
    if aff == "RL":
        return ""
    if aff == "R":
        return "L" if _side_ready("L") else ""
    if aff == "L":
        return "R" if _side_ready("R") else ""
    return ""


def _material_side_enabled_for_prod(side: str) -> bool:
    """True si el lado estaba habilitado para producción (ignorar eventos de deshabilitados)."""
    s = str(side or "").strip().upper()
    if s not in ("R", "L"):
        return False
    if _side_ready(s):
        return True
    run = str(_LOT.get("cycle_sides") or _run_sides() or "").strip().upper()
    if run == "LR" or run == "RL":
        return True
    return run == s


def _material_filter_enabled_side(side: str) -> str:
    """Filtra R|L|RL a solo lados habilitados. '' si ninguno aplica."""
    s = str(side or "").strip().upper()
    keep: list[str] = []
    for part in (("R", "L") if s == "RL" else ((s,) if s in ("R", "L") else ())):
        if _material_side_enabled_for_prod(part):
            keep.append(part)
    if "R" in keep and "L" in keep:
        return "RL"
    if keep:
        return keep[0]
    return ""


def _side_mark_material_down(side: str) -> None:
    """Inhabilita el lado afectado y exige purga antes de reincorporarlo."""
    s = str(side or "").strip().upper()
    targets = ("R", "L") if s == "RL" else ((s,) if s in ("R", "L") else ())
    _side_note_material_absent(s)
    for t in targets:
        _SIDE_READY[t] = False
        _SIDE_READY["need_purge_" + t] = True
        _SIDE_READY["purge_ok_" + t] = False
    if not _SIDE_READY.get("R") and not _SIDE_READY.get("L"):
        _SIDE_READY["both_empty_lock"] = True


def _material_clear_sensor_events(side: str) -> None:
    clear = {"op": "sensor_events_clear"}
    if side in ("R", "L"):
        clear["side"] = side
    try:
        _send_motion_urgent([json.dumps(clear, separators=(",", ":"))])
    except Exception:
        pass


def _material_in_pull_phase() -> bool:
    """True solo si las pinzas ya sujetan la pieza."""
    return bool(_gripper_holding())


def _material_block_next_feed(*, keep_side: str = "") -> None:
    """No armar solape del lado afectado. keep_side sano: deja que ese solape siga."""
    keep = str(keep_side or "").strip().upper()
    if keep in ("R", "L") and _OVERLAP.get("on") and not _OVERLAP.get("feed_done"):
        ov = str(_OVERLAP.get("sides") or "").strip().upper()
        if ov == keep or ov in ("LR", "RL", ""):
            _OVERLAP["sides"] = keep
            return
    if _OVERLAP.get("on") and not _OVERLAP.get("feed_done"):
        _OVERLAP["feed_error"] = True
        if not _OVERLAP.get("feed_error_name"):
            _OVERLAP["feed_error_name"] = "material_blocked"
    if _OVERLAP.get("feed_sent") and not _OVERLAP.get("feed_done"):
        try:
            _send_motion_urgent(['{"op":"feeder_stop"}'])
        except Exception:
            pass


def _material_guide_liberar(side: str) -> str:
    _ = side
    return (
        "1. Pulsa Liberar piezas. "
        "2. Los sensores láser se encuentran en la parte frontal del cortador. "
        "3. Retira el material hasta apagar ambos sensores láser. "
        "4. Pulsa Continuar para hacer la purga automática."
    )


def _material_guide_liberar_done(side: str) -> str:
    _ = side
    return (
        "1. Los sensores láser se encuentran en la parte frontal del cortador. "
        "2. Retira el material hasta apagar ambos sensores láser. "
        "3. Pulsa Continuar para hacer la purga automática."
    )


def _material_guide_reponer() -> str:
    return (
        "1. Los sensores de material se encuentran en la entrada de material. "
        "2. Coloca material en al menos un lado. "
        "3. Pulsa Continuar. La máquina detectará los lados con material y realizará la purga."
    )


def _material_guide_purga_error(cause: str = "") -> str:
    steps = [
        "Revisa la causa del error y verifica que la máquina está en condiciones seguras.",
        "Pulsa Reintentar para volver a comprobar el material y ejecutar la purga.",
    ]
    if cause:
        steps.insert(0, cause)
    return " ".join(f"{i}. {s}" for i, s in enumerate(steps, 1))


def _material_guide_for_step(step: str = "", rec: dict | None = None) -> str:
    r = rec or _recovery_get()
    st = str(step or r.get("step") or "").strip()
    if st == "reponer":
        return _material_guide_reponer()
    if st == "purga_error":
        return _material_guide_purga_error()
    if r.get("grippers_opened"):
        return _material_guide_liberar_done(str(r.get("side") or ""))
    return _material_guide_liberar(str(r.get("side") or ""))


def _material_guide_inspeccion(classifiable: str) -> str:
    pending = str(classifiable or "").strip().upper()
    # Misma prioridad que la UI de inspección: R antes que L.
    if pending == "RL":
        focus = "R"
    elif pending in ("R", "L"):
        focus = pending
    else:
        focus = pending or "?"
    lab = _material_side_label(focus)
    return (
        f"1. Revisa la pieza del lado {lab} (el que generó el error). "
        "2. Clasifica: Longitud correcta suma al lote; Longitud incorrecta no."
    )


def _material_guide_seleccionar() -> str:
    return (
        "Elige al menos un lado con material presente. "
        "Continuar ejecuta la purga automática; luego puedes Reanudar."
    )


def _material_motion_sensor_readings() -> dict[str, bool | None]:
    """None indica lectura ausente/inválida, no material físicamente ausente."""
    status = _motion_status_get()
    out: dict[str, bool | None] = {"R": None, "L": None}
    if isinstance(status, dict):
        _side_note_motion_material(status)
        for side in out:
            block = status.get("enc_" + side)
            value = block.get("material") if isinstance(block, dict) else None
            if type(value) is bool:
                out[side] = value
    return out


def _material_motion_sides_on() -> str:
    """Máscara de sensores de material ON: '', 'R', 'L' o 'LR'."""
    readings = _material_motion_sensor_readings()
    return "".join(side for side in ("L", "R") if readings[side] is True)


def _material_available_purge_choice() -> tuple[bool, str, str]:
    """Lectura actual de material. ok, lados R|L|LR|'', error.

    Lados vacíos con ok=True: ambos sensores OFF y lectura válida.
    """
    readings = _material_motion_sensor_readings()
    unknown = [side for side in ("R", "L") if type(readings.get(side)) is not bool]
    if unknown:
        labels = {"R": "derecho (R)", "L": "izquierdo (L)"}
        names = " y ".join(labels[side] for side in unknown)
        return False, "", f"Sin lectura actual de material en {names}. Reintenta."
    right = readings["R"] is True
    left = readings["L"] is True
    if right and left:
        return True, "LR", ""
    if right:
        return True, "R", ""
    if left:
        return True, "L", ""
    return True, "", ""


def _lot_credit_one_side(side: str) -> bool:
    """Acredita una pieza del lado si aún no llegó a su meta. True si sumó."""
    s = str(side or "").strip().upper()
    if s not in ("R", "L"):
        return False
    if s == "R":
        cur = int(_LOT.get("pieces_r") or 0)
        tgt = int(_LOT.get("target_r") or 0)
        if tgt > 0 and cur >= tgt:
            return False
        _LOT["pieces_r"] = cur + 1
        return True
    cur = int(_LOT.get("pieces_l") or 0)
    tgt = int(_LOT.get("target_l") or 0)
    if tgt > 0 and cur >= tgt:
        return False
    _LOT["pieces_l"] = cur + 1
    return True


def _material_compute_classifiable(affected: str) -> str:
    """Lados afectados con pieza clasificable: llegaron al láser en el feed de esta pieza."""
    aff = str(affected or "").strip().upper()
    out = ""
    for s in (("R", "L") if aff == "RL" else ((aff,) if aff in ("R", "L") else ())):
        block = _PIECE_FEED.get(s) if isinstance(_PIECE_FEED, dict) else None
        if isinstance(block, dict) and block.get("laser") is True:
            out = _merge_side(out, s)
    return out


def _material_credit_healthy_once() -> None:
    """Acredita la pieza sana terminada una sola vez (sin pasar por Good/NG)."""
    if _MATERIAL_REC.get("healthy_already_credited"):
        return
    rec = _recovery_get()
    if not rec.get("healthy_completed"):
        return
    healthy = str(rec.get("healthy_side") or "").strip().upper()
    if healthy not in ("R", "L"):
        return
    if _lot_credit_one_side(healthy):
        _push_event(
            f"Pieza sana {healthy} acreditada → "
            f"R{_LOT.get('pieces_r', 0)}/L{_LOT.get('pieces_l', 0)}."
        )
    _MATERIAL_REC["healthy_already_credited"] = True


def _material_settle_piece_counts() -> None:
    """Piezas del lado afectado: incorrectas, sin sumar. Lado sano: una sola vez."""
    rec = _recovery_get()
    clas = str(
        rec.get("classifiable")
        or _MATERIAL_REC.get("classifiable")
        or _material_compute_classifiable(str(rec.get("side") or ""))
    )
    _MATERIAL_REC["classifiable"] = clas
    fields = {"classifiable": clas}
    for side in (("R", "L") if clas == "RL" else ((clas,) if clas in ("R", "L") else ())):
        key = "inspect_" + side
        if not str(rec.get(key) or "").strip():
            fields[key] = "ng"
    if str(rec.get("credit_applied") or "") != "done":
        fields["credit_applied"] = "done"
    _recovery_set(**fields)
    _material_credit_healthy_once()


def _material_keep_origin() -> None:
    rec = _recovery_get()
    origin_code = str(rec.get("origin_code") or rec.get("code") or "").strip().upper()
    origin_side = str(rec.get("origin_side") or rec.get("side") or "").strip().upper()
    fields = {}
    if origin_code and not str(rec.get("origin_code") or "").strip():
        fields["origin_code"] = origin_code
    if origin_side and not str(rec.get("origin_side") or "").strip():
        fields["origin_side"] = origin_side
    if fields:
        _recovery_set(**fields)


def _material_enter_reponer() -> None:
    """Ambos sensores sin material: paso de reposición. Conserva error y lado original."""
    _material_keep_origin()
    _side_note_material_absent("RL")
    rec = _recovery_get()
    msg = error_codes.format_message("E055")
    _recovery_set(
        step="reponer",
        busy=False,
        need_replenish=True,
        sensors_confirmed=True,
        selected_sides="",
        code="E055",
        mensaje=msg,
        guide=_material_guide_reponer(),
        origin_code=str(rec.get("origin_code") or rec.get("code") or "E055"),
        origin_side=str(rec.get("origin_side") or rec.get("side") or ""),
    )
    _set_machine_ui(
        estado="paused",
        estado_label="Recuperación",
        ciclo_error="",
        mensaje=msg,
    )


def _material_resume_step(rec: dict | None = None) -> str:
    r = rec or _recovery_get()
    if r.get("need_replenish"):
        return "reponer"
    return "liberar"


def _material_inspect_pending(rec: dict | None = None) -> str:
    """Máscara de lados classifiable aún sin Good/NG/skip."""
    r = rec or _recovery_get()
    clas = str(r.get("classifiable") or _MATERIAL_REC.get("classifiable") or "")
    pending = ""
    for s in (("R", "L") if clas == "RL" else ((clas,) if clas in ("R", "L") else ())):
        key = "inspect_" + s
        if not str(r.get(key) or "").strip():
            pending = _merge_side(pending, s)
    return pending


def _material_apply_inspect_credit(mode: str, side: str = "") -> tuple[bool, str]:
    """Good/NG por lado clasificable. Good suma; NG no. Idempotente por lado."""
    rec = _recovery_get()
    mode_s = str(mode or "").strip().lower()
    if mode_s not in ("good", "ng"):
        return False, "Usa Longitud correcta o Longitud incorrecta."
    clas = str(rec.get("classifiable") or _MATERIAL_REC.get("classifiable") or "")
    pending = _material_inspect_pending(rec)
    side_s = str(side or "").strip().upper()
    if side_s not in ("R", "L"):
        if pending in ("R", "L"):
            side_s = pending
        else:
            return False, "Indica el lado a clasificar (R o L)."
    if side_s == "R" and clas not in ("R", "RL"):
        return False, "Ese lado no tiene pieza clasificable."
    if side_s == "L" and clas not in ("L", "RL"):
        return False, "Ese lado no tiene pieza clasificable."
    key = "inspect_" + side_s
    if str(rec.get(key) or "").strip():
        return True, "Ese lado ya fue clasificado."
    _material_credit_healthy_once()
    credited = False
    if mode_s == "good":
        credited = _lot_credit_one_side(side_s)
    _recovery_set(**{key: mode_s})
    if credited:
        _push_event(
            f"Inspección {side_s} {mode_s.upper()}: +{side_s} → "
            f"R{_LOT.get('pieces_r', 0)}/L{_LOT.get('pieces_l', 0)}."
        )
    else:
        _push_event(f"Inspección {side_s} {mode_s.upper()}: sin conteo.")
    left = _material_inspect_pending(_recovery_get())
    if not left:
        _recovery_set(credit_applied="done")
    return True, ""


def _material_enter_ui(*, step: str, healthy_completed: bool | None = None) -> None:
    """Entra al modal de recuperación material (tras diferir o de inmediato)."""
    existing = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
    if existing and not _material_error_code(existing):
        return
    rec = _recovery_get()
    side = str(rec.get("side") or "R")
    code = str(rec.get("code") or _material_code_for_side(side))
    msg = str(rec.get("mensaje") or error_codes.format_message(code))
    healthy = str(rec.get("healthy_side") or _material_healthy_side(side))
    hc = (
        bool(healthy_completed)
        if healthy_completed is not None
        else bool(rec.get("healthy_completed"))
    )
    clas = str(
        rec.get("classifiable")
        or _MATERIAL_REC.get("classifiable")
        or _material_compute_classifiable(side)
    )
    _MATERIAL_REC["classifiable"] = clas
    hold = bool(_MATERIAL_REC.get("hold_grippers") or _gripper_holding())
    current = str(rec.get("step") or "").strip()
    already_open = bool(
        rec.get("active")
        and rec.get("kind") == "material"
        and current in ("liberar", "reponer", "purga", "purga_error")
    )
    if already_open:
        step = current
    elif step in ("liberar", "inspeccion", "seleccionar", "reponer", "auto", "error", ""):
        step = "liberar"
    guide = ""
    if step == "liberar":
        guide = _material_guide_liberar(side)
    elif step == "reponer":
        guide = _material_guide_reponer()
        _material_settle_piece_counts()
    _MATERIAL_REC["defer_finish"] = False
    _MATERIAL_REC["hold_grippers"] = step == "liberar" and hold
    with _STATE_LOCK:
        _MACHINE_STATE["post_error_purga"] = True
        was_en_curso = bool(_MACHINE_STATE.get("ciclo_en_curso"))
        keep_lot = bool(_LOT.get("active") or _LOT.get("tray_wait") or was_en_curso)
    _recovery_set(
        active=True,
        kind="material",
        step=step,
        code=code,
        mensaje=msg,
        guide=guide,
        side=side,
        healthy_side=healthy,
        healthy_completed=hc,
        classifiable=clas,
        busy=False,
        grippers_opened=False,
        sensors_confirmed=False,
        selected_sides=str(rec.get("selected_sides") or ""),
        inspect_R=str(rec.get("inspect_R") or ""),
        inspect_L=str(rec.get("inspect_L") or ""),
        credit_applied=str(rec.get("credit_applied") or ""),
        origin_code=str(rec.get("origin_code") or code),
        origin_side=str(rec.get("origin_side") or side),
        need_replenish=bool(rec.get("need_replenish")),
    )
    _set_machine_ui(
        estado="error" if step == "liberar" else "paused",
        estado_label="Error" if step == "liberar" else "Recuperación",
        mensaje=msg,
        en_curso=True if keep_lot else was_en_curso,
        ciclo_error=code if step == "liberar" else "",
    )
    if step == "liberar" and hold:
        _push_event(
            "Piezas retenidas — usa Liberar piezas en el aviso y confirma láseres apagados.",
            "warn",
        )
    if step == "liberar":
        _material_request_park()


def _material_lm_hold_beyond_park() -> bool:
    """True si el eje ya está más allá de park, o no hay posición válida."""
    mm = _lm_pos_mm()
    if mm is None:
        return True
    return mm > float(PURGE_PARK_MM)


def _material_park_run() -> None:
    """Paso 1 material: park solo si el eje no está más allá de park."""
    rec = _recovery_get()
    try:
        if not (rec.get("active") and rec.get("kind") == "material"):
            return
        if str(rec.get("step") or "") not in ("error", "liberar", ""):
            return
        if _material_lm_hold_beyond_park():
            _recovery_set(busy=False)
            _recovery_set_guide(_material_guide_liberar(str(rec.get("side") or "")))
            _set_machine_ui(
                estado_label="Recuperación",
                mensaje=_recovery_banner_hint(),
            )
            return
        _recovery_set(busy=True)
        _set_machine_ui(
            estado_label="Recuperación",
            mensaje="Llevando el eje a park…",
        )
        ok = _routine_move_lm_mm(PURGE_PARK_MM)
        if _ROUTINE["stop"].is_set() or not ok:
            _recovery_set(busy=False, lm_at_park=False)
            _recovery_set_guide(
                _material_guide_liberar(str(rec.get("side") or ""))
                + " No se confirmó park. Usa Liberar o reintenta."
            )
            _set_machine_ui(
                estado_label="Recuperación",
                mensaje="No se confirmó park. Usa Liberar o reintenta.",
            )
            return
        _recovery_set(busy=False, lm_at_park=True)
        _recovery_set_guide(_material_guide_liberar(str(rec.get("side") or "")))
        _set_machine_ui(
            estado_label="Recuperación",
            mensaje=_recovery_banner_hint(),
        )
    finally:
        cur = _recovery_get()
        if cur.get("active") and cur.get("busy") and not cur.get("lm_at_park"):
            _recovery_set(busy=False)


def _material_request_park() -> None:
    """Arranca park al entrar al paso 1; si el ciclo aún vive, espera y reintenta."""
    rec = _recovery_get()
    if rec.get("lm_at_park"):
        return
    if not (rec.get("active") and rec.get("kind") == "material"):
        return
    if str(rec.get("step") or "") not in ("error", "liberar", ""):
        return
    if _material_lm_hold_beyond_park():
        return
    _recovery_set(busy=True)
    stop_epoch = int(_CYCLE_CTRL.get("stop_epoch") or 0)

    def _try_start() -> None:
        cur = _recovery_get()
        if cur.get("lm_at_park") or _material_lm_hold_beyond_park():
            _recovery_set(busy=False)
            return
        if not (cur.get("active") and cur.get("kind") == "material"):
            _recovery_set(busy=False)
            return
        if str(cur.get("step") or "") not in ("error", "liberar", ""):
            _recovery_set(busy=False)
            return
        if _cycle_should_stop() or int(_CYCLE_CTRL.get("stop_epoch") or 0) != stop_epoch:
            _recovery_set(busy=False)
            return
        if _motion_owner_busy():
            return
        ok, err = _start_routine(_material_park_run)
        if not ok:
            _recovery_set(busy=False)
            if err:
                _recovery_set_guide(
                    _material_guide_liberar(str(cur.get("side") or "")) + " " + err
                )

    if _cycle_thread_alive() or (
        _ROUTINE.get("thread") is not None and _ROUTINE["thread"].is_alive()
    ):
        def _wait_then_park() -> None:
            for _ in range(300):
                if _cycle_should_stop() or int(_CYCLE_CTRL.get("stop_epoch") or 0) != stop_epoch:
                    _recovery_set(busy=False)
                    return
                if not _cycle_thread_alive():
                    th = _ROUTINE.get("thread")
                    if th is None or not th.is_alive():
                        break
                time.sleep(0.05)
            _try_start()

        threading.Thread(target=_wait_then_park, daemon=True).start()
        return
    _try_start()


def _material_fail(side: str, *, origin: str = "current") -> None:
    """Material ausente (39/36). Diferir si se puede terminar la pieza / el Pull."""
    if _cycle_error_active() and not (
        _recovery_get().get("kind") == "material" and _MATERIAL_REC.get("defer_finish")
    ):
        return
    side_m = _material_filter_enabled_side(
        _merge_side(side, side) or (side if side in ("R", "L", "RL") else "")
    )
    if not side_m:
        return
    origin_s = str(origin or "current").strip().lower()
    if origin_s not in ("current", "overlap"):
        origin_s = "current"

    prev = _recovery_get()
    already = prev.get("kind") == "material" and prev.get("active")
    if already:
        side_m = _merge_side(str(prev.get("side") or ""), side_m) or side_m
        if prev.get("origin") == "overlap":
            origin_s = "overlap"

    _material_clear_sensor_events(side_m)
    _side_note_material_absent(side_m)
    if origin_s != "overlap":
        _side_mark_material_down(side_m)
    else:
        _MATERIAL_REC["pending_sides"] = side_m
    healthy = ""
    if side_m == "R" and _SIDE_READY.get("L"):
        healthy = "L"
    elif side_m == "L" and _SIDE_READY.get("R"):
        healthy = "R"

    code = _material_code_for_side(side_m)
    msg = error_codes.format_message(code)
    if origin_s != "overlap" and healthy and _LOT.get("active"):
        _LOT["cycle_sides"] = healthy
    _material_block_next_feed(keep_side=healthy)
    if _prefeeder_required():
        if healthy in ("R", "L") and side_m in ("R", "L"):
            _prefeeder_stop_now(side_m)
        elif healthy in ("R", "L") and side_m == "RL":
            _prefeeder_stop_now("R" if healthy == "L" else "L")
        elif not healthy:
            _prefeeder_stop_now("RL")
    clas = _material_compute_classifiable(side_m)
    _MATERIAL_REC["classifiable"] = clas

    _recovery_set(
        active=True,
        kind="material",
        side=side_m,
        origin=origin_s,
        healthy_side=healthy,
        code=code,
        mensaje=msg,
        guide=str(prev.get("guide") or "") if already else "",
        busy=False,
        classifiable=clas,
        credit_applied=str(prev.get("credit_applied") or ""),
        healthy_completed=bool(prev.get("healthy_completed")),
        inspect_R=str(prev.get("inspect_R") or ""),
        inspect_L=str(prev.get("inspect_L") or ""),
        selected_sides=str(prev.get("selected_sides") or ""),
        origin_code=str(prev.get("origin_code") or code),
        origin_side=str(prev.get("origin_side") or side_m),
        need_replenish=bool(prev.get("need_replenish")),
    )

    if origin_s == "overlap":
        _MATERIAL_REC["defer_finish"] = True
        _MATERIAL_REC["hold_grippers"] = False
        if not already:
            _push_event(
                f"Material terminado en alimentación solapada "
                f"(lado {_material_side_label(side_m)}). "
                "Se atiende al cerrar esta pieza.",
                "warn",
            )
        return

    if healthy or _material_in_pull_phase():
        _MATERIAL_REC["defer_finish"] = True
        _MATERIAL_REC["hold_grippers"] = bool(
            _gripper_holding() or _material_in_pull_phase() or bool(healthy)
        )
        if not already:
            if healthy:
                _push_event(
                    f"Material terminado en {_material_side_label(side_m)}. "
                    f"Se completa la pieza del lado {healthy}; "
                    "pinzas quedan cerradas al depósito. "
                    f"PreFeeder {healthy} sigue recuperándose.",
                    "warn",
                )
            else:
                _push_event(
                    f"Material terminado en {_material_side_label(side_m)}. "
                    "Se termina el Pull/depósito con pinzas retenidas.",
                    "warn",
                )
        return

    _MATERIAL_REC["defer_finish"] = False
    hold = bool(_gripper_holding())
    _MATERIAL_REC["hold_grippers"] = hold
    try:
        _send_motion_urgent(['{"op":"feeder_stop"}'])
    except Exception:
        pass
    _material_enter_ui(step="auto", healthy_completed=False)


def _material_check_during_cycle(step_id: str) -> bool:
    """
    True = continuar el ciclo.
    False = detener el worker (error latched o material terminado sin diferir).
    """
    _ = step_id
    if _cycle_error_active():
        return True
    rec = _recovery_get()
    if rec.get("kind") == "material" and rec.get("active"):
        if _MATERIAL_REC.get("defer_finish"):
            mst = _motion_status_get()
            sides = [
                s
                for s in _poll_material_events_from_status(mst)
                if _material_side_enabled_for_prod(s)
            ]
            if sides:
                merged = str(rec.get("side") or "")
                for s in sides:
                    merged = _merge_side(merged, s)
                if merged and merged != str(rec.get("side") or ""):
                    _material_fail(merged, origin=str(rec.get("origin") or "current"))
                    if not _MATERIAL_REC.get("defer_finish"):
                        return False
            return True
        if str(rec.get("step") or ""):
            return False
    mst = _motion_status_get()
    sides = [
        s
        for s in _poll_material_events_from_status(mst)
        if _material_side_enabled_for_prod(s)
    ]
    if not sides:
        return True
    side = ""
    for s in sides:
        side = _merge_side(side, s)
    if not side:
        return True
    _material_fail(side, origin="current")
    if _MATERIAL_REC.get("defer_finish"):
        return True
    return False


def _material_on_deposit_hold() -> bool:
    """Paso 7: True si hay que detener antes de abrir pinzas por material."""
    rec = _recovery_get()
    if rec.get("kind") != "material" or not rec.get("active"):
        return False
    if not _MATERIAL_REC.get("hold_grippers"):
        return False
    if str(rec.get("origin") or "") == "overlap":
        return False
    return True


def _material_finish_at_deposit() -> None:
    """Depósito alcanzado: entra siempre en Liberar piezas (paso 1)."""
    _MATERIAL_REC["defer_finish"] = False
    _recovery_set(healthy_completed=True)
    clas = _material_compute_classifiable(str(_recovery_get().get("side") or ""))
    _MATERIAL_REC["classifiable"] = clas
    _recovery_set(classifiable=clas)
    _material_enter_ui(step="auto", healthy_completed=True)


def _material_commit_sides() -> None:
    """Aplica restricciones de material tras acreditar la pieza actual."""
    side = str(_MATERIAL_REC.get("pending_sides") or "").strip().upper()
    if not side:
        rec = _recovery_get()
        if rec.get("kind") == "material" and rec.get("origin") == "overlap":
            side = str(rec.get("side") or "").strip().upper()
    if side not in ("R", "L", "RL"):
        return
    _side_mark_material_down(side)
    healthy = ""
    if side == "R" and _SIDE_READY.get("L"):
        healthy = "L"
    elif side == "L" and _SIDE_READY.get("R"):
        healthy = "R"
    if healthy and _LOT.get("active"):
        _LOT["cycle_sides"] = healthy
    _MATERIAL_REC["pending_sides"] = ""


def _material_after_overlap_piece() -> None:
    """Tras acreditar/cerrar pieza N con fallo material en solape N+1."""
    existing = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
    if existing and not _material_error_code(existing):
        return
    rec = _recovery_get()
    if rec.get("kind") != "material" or not rec.get("active"):
        return
    _material_commit_sides()
    _MATERIAL_REC["defer_finish"] = False
    _MATERIAL_REC["hold_grippers"] = False
    _MATERIAL_REC["healthy_already_credited"] = True
    _MATERIAL_REC["classifiable"] = ""
    _recovery_set(healthy_completed=True, origin="overlap", classifiable="")
    _material_enter_ui(step="liberar", healthy_completed=True)


def _recovery_lasers_clear_now() -> bool:
    """True si ambos láseres están apagados (sin detección)."""
    mst = _motion_status_get()
    if mst is None:
        return False
    for side in ("R", "L"):
        block = mst.get("enc_" + side)
        if not isinstance(block, dict):
            return False
        if block.get("laser") is not False:
            return False
    return True


def _material_error_code(code: str) -> bool:
    return str(code or "").strip().upper() in _MATERIAL_CODES


def _error_ui_locked() -> bool:
    """True si hay error/recuperación en curso: no mostrar ni reemplazar con fallas nuevas."""
    with _STATE_LOCK:
        if _MACHINE_STATE.get("estado") == "error":
            return True
        if str(_MACHINE_STATE.get("ciclo_error") or "").strip():
            return True
        if _MACHINE_STATE.get("post_error_purga"):
            return True
        rec = _MACHINE_STATE.get("recovery") or {}
        if isinstance(rec, dict) and rec.get("active"):
            return True
    return False


def _park_secondary_fault(*codes: str, mensaje: str = "") -> None:
    """Registra en log fallas nuevas sin mostrarlas ni encolar purgas.

    Las fallas de manipulación del PreFeeder no bloquean el Reset del error en curso.
    El código de la recuperación activa nunca cuenta como secundario.
    Al terminar la recuperación se limpian todas juntas y se relee el estado real.
    """
    cleaned = [str(c or "").strip().upper() for c in codes if str(c or "").strip()]
    if not cleaned:
        return
    with _STATE_LOCK:
        rec = _MACHINE_STATE.get("recovery") or {}
        primary = set(
            error_codes.codes_from_text(
                " ".join(
                    str(x or "")
                    for x in (
                        _MACHINE_STATE.get("ciclo_error"),
                        rec.get("code"),
                        rec.get("mensaje"),
                    )
                )
            )
        )
        cleaned = [c for c in cleaned if c not in primary]
        new_ones = [c for c in cleaned if c not in _RESET_SECONDARY_FAULTS]
        _RESET_SECONDARY_FAULTS.update(cleaned)
    if not new_ones:
        return
    text = str(mensaje or "").strip()
    if not text:
        try:
            text = error_codes.format_messages(new_ones)
        except Exception:
            text = ", ".join(new_ones)
    try:
        _op_ui_write(f"ERROR (secundario): {text}")
    except Exception:
        pass


def _enter_machine_error(primary: str, msg: str, *, en_curso: bool | None = None) -> None:
    """Un solo evento al entrar en error; el primer código queda congelado hasta Reset."""
    with _STATE_LOCK:
        in_error = _MACHINE_STATE.get("estado") == "error"
        existing_code = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
        existing_msg = str(_MACHINE_STATE.get("mensaje") or "")
        had_code = bool(existing_code)
        rec = _MACHINE_STATE.get("recovery") or {}
        recovering = bool(
            (isinstance(rec, dict) and rec.get("active"))
            or _MACHINE_STATE.get("post_error_purga")
        )
        locked = in_error or had_code or recovering
        if en_curso is None:
            en_curso = bool(_MACHINE_STATE.get("ciclo_en_curso"))
        if locked:
            park_codes = error_codes.codes_from_text(msg) or [primary]
            need_recovery = had_code and not bool(
                isinstance(rec, dict) and rec.get("active")
            )
            if had_code and not in_error:
                _MACHINE_STATE["estado"] = "error"
                _MACHINE_STATE["estado_label"] = "Error"
            is_new = False
        else:
            park_codes = []
            _RESET_SECONDARY_FAULTS.clear()
            need_recovery = True
            _MACHINE_STATE["post_error_purga"] = True
            _MACHINE_STATE["estado"] = "error"
            _MACHINE_STATE["estado_label"] = "Error"
            _MACHINE_STATE["mensaje"] = msg
            _MACHINE_STATE["ciclo_error"] = primary
            _MACHINE_STATE["ciclo_en_curso"] = bool(en_curso)
            is_new = True
    if park_codes:
        _park_secondary_fault(*park_codes, mensaje=msg)
    _andon_publish_from_state()
    if not is_new:
        if need_recovery:
            _recovery_begin(existing_code or primary, existing_msg or msg)
        return
    try:
        _op_ui_write(f"ERROR: {msg}")
    except Exception:
        pass
    _push_event(msg, "error")
    _recovery_begin(primary, msg)


def _prefeeder_maybe_clear_idle_error() -> None:
    """Cilindro en idle: si ya cerró, quita el error de máquina (sin Reset/purga)."""
    global _PF_ERROR_LATCH
    with _STATE_LOCK:
        if (
            _MACHINE_STATE.get("ciclo_en_curso")
            or _MACHINE_STATE.get("estado") == "running"
            or bool(_MACHINE_STATE.get("rutina"))
            or _LOT.get("active")
            or _LOT.get("tray_wait")
        ):
            return
        code = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
        rec = dict(_MACHINE_STATE.get("recovery") or {})
        rec_code = str(rec.get("code") or "").strip()
        in_error = _MACHINE_STATE.get("estado") == "error"
        if not in_error and not code and not (rec.get("active") and rec_code):
            return
        probe = code or rec_code
        codes = set(error_codes.codes_from_text(probe) or [])
        if not codes and probe:
            codes.add(probe.upper())
        if not codes or not codes <= _PF_CYLINDER_CODES:
            return
        _MACHINE_STATE["ciclo_error"] = ""
        _MACHINE_STATE["post_error_purga"] = False
        _MACHINE_STATE["estado"] = "idle"
        _MACHINE_STATE["estado_label"] = "En espera"
        _MACHINE_STATE["mensaje"] = ""
        _MACHINE_STATE["recovery"] = _recovery_blank()
        _RESET_SECONDARY_FAULTS.clear()
    _PF_ERROR_LATCH = False
    _andon_publish_from_state()


def _prefeeder_raise_fault(sig: tuple[str, ...]) -> None:
    if not sig:
        return
    if set(sig) <= _PF_CYLINDER_CODES:
        with _PF_MANUAL_HOLD_LOCK:
            if any(until > time.monotonic() for until in _PF_MANUAL_HOLD.values()):
                return
    primary, msg = _machine_fault_message(sig)
    with _STATE_LOCK:
        existing = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
        in_error = _MACHINE_STATE.get("estado") == "error"
        rec = _MACHINE_STATE.get("recovery") or {}
        recovering = bool(
            (isinstance(rec, dict) and rec.get("active"))
            or _MACHINE_STATE.get("post_error_purga")
        )
        if existing or in_error or recovering:
            if existing and not in_error and not recovering:
                _MACHINE_STATE["estado"] = "error"
                _MACHINE_STATE["estado_label"] = "Error"
            park = True
        else:
            park = False
            active = (
                bool(_MACHINE_STATE.get("ciclo_en_curso"))
                or _MACHINE_STATE.get("estado") == "running"
                or bool(_MACHINE_STATE.get("rutina"))
            )
    if park:
        _park_secondary_fault(*sig, mensaje=msg)
        return
    if _prefeeder_required():
        _prefeeder_stop_now()
    if active:
        _cycle_fail(primary, mensaje=msg)
        return
    _enter_machine_error(primary, msg, en_curso=False)


def _prefeeder_drain_pf_fault_lines() -> None:
    global _PF_ERROR_LATCH
    if not _serial_port("prefeeder"):
        return
    watched = set(_active_feed_sides())
    try:
        with _prefeeder_serial_lock:
            ser = _prefeeder_serial
            if ser is None or not ser.is_open:
                return
            for _ in range(12):
                line = _read_serial_line(ser, 0.04)
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except (TypeError, json.JSONDecodeError):
                    continue
                if msg.get("op") != "pf_fault":
                    continue
                side = str(msg.get("side") or "").strip().upper()
                if side and side not in watched:
                    continue
                try:
                    fault = int(msg.get("fault") or 0)
                except (TypeError, ValueError):
                    fault = 0
                if fault == 0:
                    continue
                _PF_ERROR_LATCH = True
    except Exception:
        pass


def _prefeeder_watch_once() -> None:
    global _pf_last_fault_sig, _PF_ERROR_LATCH
    if not _PF_WATCH_LOCK.acquire(blocking=False):
        return
    try:
        if not _serial_port("prefeeder"):
            _pf_last_fault_sig = ()
            _PF_ERROR_LATCH = False
            return
        st = _prefeeder_refresh_cache()
        _prefeeder_drain_pf_fault_lines()
        if not st:
            return
        sig = _prefeeder_fault_sig(st)
        with _STATE_LOCK:
            in_error = _MACHINE_STATE.get("estado") == "error"
            had_code = bool(str(_MACHINE_STATE.get("ciclo_error") or "").strip())
            rec_active = bool((_MACHINE_STATE.get("recovery") or {}).get("active"))
            rec_code = str(
                ((_MACHINE_STATE.get("recovery") or {}).get("code") or "")
            ).strip()
        if sig != _pf_last_fault_sig:
            if sig:
                _PF_ERROR_LATCH = True
                _prefeeder_raise_fault(sig)
            else:
                _PF_ERROR_LATCH = False
                if in_error or had_code or rec_active:
                    _prefeeder_maybe_clear_idle_error()
            _pf_last_fault_sig = sig
        elif sig and not in_error and not had_code and not rec_active:
            _PF_ERROR_LATCH = True
            _prefeeder_raise_fault(sig)
        elif (
            not sig
            and (in_error or had_code or (rec_active and rec_code))
        ):
            _prefeeder_maybe_clear_idle_error()
    finally:
        _PF_WATCH_LOCK.release()


def _prefeeder_watch_loop() -> None:
    while True:
        try:
            if _prefeeder_required():
                _prefeeder_watch_once()
        except Exception:
            pass
        time.sleep(0.2)


def _prefeeder_sides_online(status: dict | None) -> bool:
    """Lados activos (feed_sides) reportados online por el maestro."""
    if not isinstance(status, dict):
        return False
    for side in _active_feed_sides():
        block = status.get(side)
        if not isinstance(block, dict) or not block.get("online"):
            return False
    return True


def _prefeeder_priority_block_reason() -> str:
    """Detener, paro de operador o seguridad cortan la espera de holgura."""
    if _PF_OPERATOR_STOP:
        return "El PreAlimentador está detenido. Pulsa Iniciar o Reanudar de nuevo."
    if _cycle_should_stop() or bool(_ROUTINE.get("stop") and _ROUTINE["stop"].is_set()):
        return "Detener canceló la recuperación de holgura."
    if _serial_port("motion"):
        mst = _motion_status_get()
        if isinstance(mst, dict) and mst.get("safety") is True:
            return error_codes.format_message("E039")
    return ""


def _prefeeder_stabilize_busy() -> bool:
    th = _PF_HALT_THREAD
    return bool(_PF_STABILIZE_ACTIVE or (th is not None and th.is_alive()))


def _prefeeder_wait_halt_idle(timeout_s: float) -> tuple[bool, str]:
    """Espera el halt/estabilización en curso sin tocar feed_lock."""
    deadline = time.monotonic() + max(0.2, float(timeout_s))
    while time.monotonic() < deadline:
        reason = _prefeeder_priority_block_reason()
        if reason:
            return False, reason
        if not _prefeeder_stabilize_busy():
            return True, ""
        time.sleep(0.1)
    return False, "El PreAlimentador no terminó de estabilizar a tiempo."


def _prefeeder_stabilize_and_lock() -> tuple[bool, str]:
    """Desbloquea, espera condición segura y vuelve a bloquear listo.

    No hay que esperar solo stable=true del maestro (exige L+R): basta
    online + sin fallas activas de los lados en feed_sides, bloquear y
    confirmar ready. El lado contrario no bloquea.
    Si ya hay una estabilización en curso, espera su resultado.
    """
    global _PF_STABILIZE_ACTIVE, _PF_STABILIZE_RESULT
    if not _prefeeder_required():
        return True, ""
    with _PF_STABILIZE_LOCK:
        if _PF_STABILIZE_ACTIVE:
            waiting = True
        else:
            waiting = False
            _PF_STABILIZE_ACTIVE = True
    if waiting:
        stab_s = _prefeeder_holgura_wait_seconds(
            _PF_CACHED_STATUS, "".join(_active_feed_sides()), require_ready=True
        )
        ok_idle, err_idle = _prefeeder_wait_halt_idle(stab_s + 2.0)
        if not ok_idle:
            return False, err_idle
        return _PF_STABILIZE_RESULT
    try:
        ok, msg = _prefeeder_stabilize_and_lock_body()
        _PF_STABILIZE_RESULT = (ok, msg)
        return ok, msg
    finally:
        with _PF_STABILIZE_LOCK:
            _PF_STABILIZE_ACTIVE = False


def _prefeeder_stabilize_and_lock_body() -> tuple[bool, str]:
    st0 = _prefeeder_refresh_cache()
    if (
        st0
        and _prefeeder_status_ready(st0, accept_standby=True)
        and all(_prefeeder_side_holgura_on(st0, s) is True for s in _active_feed_sides())
    ):
        return True, ""
    _prefeeder_set_feed_lock(False)
    stab_wait = _prefeeder_holgura_wait_seconds(
        st0, "".join(_active_feed_sides()), require_ready=True
    )
    deadline = time.time() + max(_PF_STABILIZE_TIMEOUT_S, stab_wait)
    can_lock = False
    while time.time() < deadline:
        reason = _prefeeder_priority_block_reason()
        if reason:
            _prefeeder_stop_now()
            return False, reason
        st = _prefeeder_refresh_cache()
        if not st:
            time.sleep(0.3)
            continue
        sig = _prefeeder_fault_sig(st)
        if sig:
            _prefeeder_set_feed_lock(True)
            _, msg = _machine_fault_message(sig)
            return False, msg
        if _prefeeder_sides_online(st) and not _prefeeder_fault_codes_active(st):
            if all(_prefeeder_side_recovery_settled(st, side) for side in _active_feed_sides()):
                can_lock = True
                break
        time.sleep(0.3)
    _prefeeder_set_feed_lock(True)
    ready_deadline = time.time() + 2.5
    st = None
    while time.time() < ready_deadline:
        reason = _prefeeder_priority_block_reason()
        if reason:
            _prefeeder_stop_now()
            return False, reason
        st = _prefeeder_refresh_cache()
        if st and _prefeeder_status_ready(st, accept_standby=True):
            return True, ""
        time.sleep(0.25)
    if not st:
        return False, error_codes.format_message("E092")
    if not can_lock or not _prefeeder_status_ready(st, accept_standby=True):
        codes = _prefeeder_not_ready_codes(st)
        if codes:
            return False, error_codes.format_messages(codes)
        return False, _prefeeder_not_ready_message(st)
    return True, ""


def _prefeeder_unlock_for_cycle(*, stop_epoch: int | None = None) -> None:
    global _PF_ERROR_LATCH
    if _prefeeder_required():
        with _PF_CONTROL_LOCK:
            if _cycle_fence_error(stop_epoch):
                return
            _prefeeder_set_feed_lock(False)
            st = _PF_CACHED_STATUS
            if st and not _prefeeder_fault_sig(st):
                _PF_ERROR_LATCH = False


def _prefeeder_holgura_targets(sides: str, *, require_ready: bool = True) -> tuple[str, ...]:
    want = str(sides or "").strip().upper()
    if not require_ready:
        return tuple(s for s in ("R", "L") if s in want)
    targets = tuple(s for s in ("R", "L") if s in want and _side_ready(s))
    if not targets:
        targets = tuple(s for s in _active_feed_sides() if _side_ready(s))
    return targets


def _prefeeder_side_holgura_on(status: dict | None, side: str) -> bool | None:
    """True/False si la lectura es válida. None si es desconocida o ausente."""
    if not isinstance(status, dict):
        return None
    block = status.get(side)
    if not isinstance(block, dict) or block.get("online") is not True:
        return None
    sensors = block.get("sensors")
    if not isinstance(sensors, dict):
        return None
    value = sensors.get("holgura")
    if type(value) is not bool:
        return None
    return value


def _prefeeder_remaining_material_ok(
    status: dict | None,
    side: str,
    material: bool | None,
    motion_status: dict | None,
) -> bool:
    """Remanente: holgura OFF, material Motion ON y gEmptyIdle ya enclavado.

    El idle vacío no sustituye las condiciones físicas: tensión, cilindro,
    falla, seguridad o pérdida de enlace siguen bloqueando.
    """
    if material is not True:
        return False
    if not isinstance(status, dict):
        return False
    block = status.get(side)
    if not isinstance(block, dict) or block.get("online") is not True:
        return False
    if _prefeeder_side_empty_idle(status, side) is not True:
        return False
    if not _prefeeder_side_recovery_settled(status, side):
        return False
    if _prefeeder_fault_codes_active(status):
        return False
    sensors = block.get("sensors") if isinstance(block.get("sensors"), dict) else {}
    if type(sensors.get("tension")) is bool and sensors.get("tension") is True:
        return False
    if type(sensors.get("cylinder")) is bool and sensors.get("cylinder") is True:
        return False
    try:
        fault = int(block.get("fault") or 0)
    except (TypeError, ValueError):
        fault = 0
    if fault:
        return False
    if not isinstance(motion_status, dict):
        return False
    if motion_status.get("safety") is True:
        return False
    enc = motion_status.get("enc_" + side)
    if not isinstance(enc, dict) or enc.get("material") is not True:
        return False
    return True


def _prefeeder_holgura_wait_seconds(
    status: dict | None, sides: str, *, require_ready: bool = True
) -> float:
    """Límite de espera coherente con empty_idle_ms + settle_ms + on_s configurados."""
    wait_s = float(_PF_HOLGURA_WAIT_S)
    targets = _prefeeder_holgura_targets(sides, require_ready=require_ready)
    tune_fallback = None
    for side in targets:
        cfg = _prefeeder_cfg_from_status_side(status, side)
        if cfg is None:
            if tune_fallback is None:
                try:
                    tune_fallback = _load_prefeeder_tune()
                except Exception:
                    tune_fallback = {}
            raw_cfg = tune_fallback.get(side) if isinstance(tune_fallback, dict) else None
            cfg = (
                _canonical_prefeeder_side({side: raw_cfg}, side)
                if isinstance(raw_cfg, dict)
                else {}
            )
        empty_ms = min(20000.0, max(1000.0, float(cfg.get("empty_idle_ms") or 5000)))
        settle_ms = min(500.0, max(10.0, float(cfg.get("settle_ms") or 150)))
        on_s = min(120.0, max(0.1, float(cfg.get("on_s") or 2.0)))
        budget = (empty_ms / 1000.0) + (settle_ms / 1000.0) + on_s + 1.5
        if budget > wait_s:
            wait_s = budget
    return wait_s


def _prefeeder_holgura_on_sides(
    status: dict | None,
    sides: str,
    *,
    allow_remaining_material: bool = False,
    material_readings: dict | None = None,
    motion_status: dict | None = None,
    require_ready: bool = True,
) -> tuple[bool, str]:
    """True si holgura ON en cada lado pedido. Producción omite lados no listos."""
    if not isinstance(status, dict):
        return False, "Sin estado del Prealimentador. Revisa la conexión."
    targets = _prefeeder_holgura_targets(sides, require_ready=require_ready)
    if not targets:
        return False, "Sin lados activos para holgura."
    missing: list[str] = []
    material_off: list[str] = []
    replenish_no_holgura: list[str] = []
    for side in targets:
        holgura = _prefeeder_side_holgura_on(status, side)
        material = None
        if isinstance(material_readings, dict):
            raw_mat = material_readings.get(side)
            material = raw_mat if type(raw_mat) is bool else None
        needs_fresh = _side_requires_fresh_holgura(side)
        side_remnant_allowed = allow_remaining_material and not needs_fresh
        if holgura is True and (not allow_remaining_material or material is True or material is None):
            if allow_remaining_material and material is False:
                material_off.append(side)
                continue
            if (allow_remaining_material or needs_fresh) and not _prefeeder_side_recovery_settled(status, side):
                missing.append(side)
                continue
            if _prefeeder_side_recovery_settled(status, side) and material is not False:
                _SIDE_READY["require_holgura_" + side] = False
            continue
        if (
            side_remnant_allowed
            and holgura is False
            and material is True
            and _prefeeder_remaining_material_ok(status, side, material, motion_status)
        ):
            continue
        if allow_remaining_material and material is False:
            material_off.append(side)
            continue
        if (
            needs_fresh
            and holgura is False
            and material is True
            and _prefeeder_side_empty_idle(status, side) is True
        ):
            replenish_no_holgura.append(side)
            continue
        missing.append(side)
    if material_off:
        sides_off = "".join(material_off)
        if sides_off == "RL" or sides_off == "LR" or len(material_off) == 2:
            return False, error_codes.format_message("E055")
        return False, error_codes.format_message(_material_code_for_side(material_off[0]))
    if replenish_no_holgura:
        parts = [
            f"PreAlimentador {s}: material repuesto sin recuperar holgura."
            for s in replenish_no_holgura
        ]
        if missing:
            parts.append("Holgura sin detección en " + "/".join(missing) + ".")
        return False, " ".join(parts)
    if missing:
        return False, "Holgura sin detección en " + "/".join(missing) + "."
    return True, ""


def _prefeeder_unlock_and_wait_holgura(
    sides: str,
    *,
    stop_epoch: int | None = None,
    allow_remaining_material: bool = False,
) -> tuple[bool, str]:
    """Iniciar/Reanudar: abre feed (alimenta si OFF) y espera holgura ON o remanente."""
    if not _prefeeder_required():
        return True, ""
    if error := _cycle_fence_error(stop_epoch):
        return False, error
    if _PF_OPERATOR_STOP:
        return False, "El PreAlimentador está detenido. Pulsa Iniciar o Reanudar de nuevo."
    _prefeeder_unlock_for_cycle(stop_epoch=stop_epoch)
    st = _prefeeder_refresh_cache()
    targets = _prefeeder_holgura_targets(sides, require_ready=True)
    saw_fresh_attempt = {
        s: (_prefeeder_side_empty_idle(st, s) is False) if isinstance(st, dict) else False
        for s in targets
    }
    material_readings = None
    motion_status = None
    if allow_remaining_material or any(_side_requires_fresh_holgura(s) for s in targets):
        motion_status = _motion_status_get()
        material_readings = {"R": None, "L": None}
        if isinstance(motion_status, dict):
            _side_note_motion_material(motion_status)
            for side in ("R", "L"):
                block = motion_status.get("enc_" + side)
                value = block.get("material") if isinstance(block, dict) else None
                if type(value) is bool:
                    material_readings[side] = value
    ok, _msg = _prefeeder_holgura_on_sides(
        st,
        sides,
        allow_remaining_material=allow_remaining_material,
        material_readings=material_readings,
        motion_status=motion_status,
    )
    if ok:
        return True, ""
    material_codes = set(error_codes.codes_from_text(_msg) or [])
    if allow_remaining_material and (material_codes & _MATERIAL_CODES or _msg == "Sin material"):
        _prefeeder_set_feed_lock(True)
        return False, _msg
    _set_machine_ui(mensaje="Esperando holgura…")
    wait_s = _prefeeder_holgura_wait_seconds(st, sides, require_ready=True)
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if error := _cycle_fence_error(stop_epoch):
            _prefeeder_set_feed_lock(True)
            return False, error
        if _PF_OPERATOR_STOP:
            _prefeeder_set_feed_lock(True)
            return False, "El PreAlimentador está detenido. Pulsa Iniciar o Reanudar de nuevo."
        st = _prefeeder_refresh_cache()
        if not st:
            time.sleep(0.1)
            continue
        for s in targets:
            if _prefeeder_side_empty_idle(st, s) is False or (
                isinstance(st.get(s), dict) and st[s].get("moving") is True
            ):
                saw_fresh_attempt[s] = True
        faults = _prefeeder_fault_codes_active(st)
        if faults:
            _prefeeder_set_feed_lock(True)
            return False, error_codes.format_messages(faults)
        if allow_remaining_material or any(_side_requires_fresh_holgura(s) for s in targets):
            motion_status = _motion_status_get()
            material_readings = {"R": None, "L": None}
            if isinstance(motion_status, dict):
                _side_note_motion_material(motion_status)
                if motion_status.get("safety") is True:
                    _prefeeder_set_feed_lock(True)
                    return False, error_codes.format_message("E039")
                for side in ("R", "L"):
                    block = motion_status.get("enc_" + side)
                    value = block.get("material") if isinstance(block, dict) else None
                    if type(value) is bool:
                        material_readings[side] = value
        ok, msg = _prefeeder_holgura_on_sides(
            st,
            sides,
            allow_remaining_material=allow_remaining_material,
            material_readings=material_readings,
            motion_status=motion_status,
        )
        if ok:
            return True, ""
        msg_codes = set(error_codes.codes_from_text(msg) or [])
        if allow_remaining_material and (msg_codes & _MATERIAL_CODES or msg == "Sin material"):
            _prefeeder_set_feed_lock(True)
            return False, msg
        if (
            targets
            and all(_prefeeder_side_recovery_settled(st, s) for s in targets)
            and any(
                saw_fresh_attempt.get(s)
                and _side_requires_fresh_holgura(s)
                and _prefeeder_side_holgura_on(st, s) is False
                and _prefeeder_side_empty_idle(st, s) is True
                for s in targets
            )
        ):
            _prefeeder_set_feed_lock(True)
            return False, msg
        time.sleep(0.1)
    _prefeeder_set_feed_lock(True)
    ok, msg = _prefeeder_holgura_on_sides(
        _PF_CACHED_STATUS,
        sides,
        allow_remaining_material=allow_remaining_material,
        material_readings=material_readings,
        motion_status=motion_status,
    )
    return False, msg or "Holgura no confirmada a tiempo."


def _prefeeder_lock_after_cycle_async() -> None:
    _prefeeder_process_halt_async()


def _prefeeder_process_halt(*, stabilize: bool = True, keep_recovery: bool = False) -> None:
    """Bloquea alimentación; opcionalmente corre estabilización (misma lógica que Iniciar).

    Ante un error de producción compatible deja terminar la recuperación
    en curso, incluido asentamiento y alimentación adicional.
    """
    if not _prefeeder_required():
        return
    keep = bool(keep_recovery) and _prefeeder_keep_recovery_now()
    if not keep:
        _prefeeder_stop_now()
    if not stabilize or _PF_OPERATOR_STOP:
        return
    st = _PF_CACHED_STATUS
    if st and _prefeeder_fault_sig(st):
        if keep:
            _prefeeder_stop_now()
        return
    if keep and not _prefeeder_keep_recovery_now():
        _prefeeder_stop_now()
    ok, msg = _prefeeder_stabilize_and_lock()
    _prefeeder_refresh_cache()
    if not ok:
        codes = _prefeeder_not_ready_codes(_PF_CACHED_STATUS)
        _push_event(msg, "error" if codes else "info")


def _prefeeder_process_halt_async(*, stabilize: bool = True, keep_recovery: bool = False) -> None:
    global _PF_HALT_THREAD
    th = threading.Thread(
        target=_prefeeder_process_halt,
        kwargs={"stabilize": stabilize, "keep_recovery": keep_recovery},
        daemon=True,
        name="prefeeder-halt",
    )
    _PF_HALT_THREAD = th
    th.start()


def _prefeeder_purge_sides(sides: str | None) -> str:
    raw = str(sides or "").strip().upper().replace(" ", "")
    if raw in ("R", "L"):
        return raw
    return "LR"


def _prefeeder_side_needs_purge_rearm(status: dict | None, side: str) -> bool:
    """Lado que requiere rearme en purga: manual_stopped por material (con holgura ON u OFF) o empty_idle sin holgura.

    No toca paro explícito del operador, lados ya operativos ni recuperaciones en curso.
    """
    if _PF_OPERATOR_STOP:
        return False
    block = status.get(side) if isinstance(status, dict) else None
    if not isinstance(block, dict) or block.get("online") is not True:
        return False
    if not _prefeeder_side_recovery_settled(status, side):
        return False
    if block.get("manual_stopped") is True:
        return True
    if _prefeeder_side_holgura_on(status, side) is not False:
        return False
    return block.get("empty_idle") is True


def _prefeeder_side_block_reason(status: dict | None, side: str) -> str:
    """Condición concreta que impide al lado recuperar holgura (texto de operador)."""
    block = status.get(side) if isinstance(status, dict) else None
    if not isinstance(block, dict) or block.get("online") is not True:
        return f"PreAlimentador {side}: sin enlace con el maestro."
    sensors = block.get("sensors") if isinstance(block.get("sensors"), dict) else {}
    codes = _prefeeder_fault_codes_active(status, side)
    if codes:
        if sensors.get("tension") is True:
            cond = "el sensor de tensión sigue activo"
        elif sensors.get("cylinder") is True:
            cond = "el cilindro sigue abierto"
        else:
            cond = "el lado no confirmó la limpieza de la falla"
        return f"{error_codes.format_messages(codes)} Persiste: {cond}."
    if sensors.get("tension") is True:
        reason = "sensor de tensión activo"
    elif sensors.get("cylinder") is True:
        reason = "cilindro abierto"
    elif block.get("manual_stopped") is True:
        reason = "detenido; no se rearmó"
    elif status.get("feed_lock") is True:
        reason = "alimentación bloqueada"
    elif not _prefeeder_side_recovery_settled(status, side):
        reason = "recuperando holgura; no terminó a tiempo"
    elif block.get("empty_idle") is True:
        reason = (
            "material repuesto sin recuperar holgura"
            if _side_requires_fresh_holgura(side)
            else "sin material; no recuperó holgura"
        )
    elif _side_requires_fresh_holgura(side) and _prefeeder_side_holgura_on(status, side) is False:
        reason = "material repuesto sin recuperar holgura"
    else:
        reason = "holgura sin detección"
    return f"PreAlimentador {side}: {reason}."


def _prefeeder_purge_block_message(
    status: dict | None,
    sides: tuple[str, ...],
    material_readings: dict | None = None,
    motion_status: dict | None = None,
) -> str:
    """Purga bloqueada: lado y condición de cada lado sin holgura ni remanente válido."""
    if not isinstance(status, dict) or not _prefeeder_cache_fresh():
        return "Purga detenida. " + error_codes.format_message("E092")
    parts: list[str] = []
    for side in sides:
        ok, _ = _prefeeder_holgura_on_sides(
            status,
            side,
            allow_remaining_material=True,
            material_readings=material_readings,
            motion_status=motion_status,
            require_ready=False,
        )
        if ok and not _prefeeder_fault_codes_active(status, side):
            continue
        parts.append(_prefeeder_side_block_reason(status, side))
    return ("Purga detenida. " + " ".join(parts)) if parts else ""


def _prefeeder_wait_recovery_for_purge(sides: str | None) -> tuple[bool, str]:
    """Antes de alimentar en purga de recuperación: confirma holgura o remanente.

    Fallas enclavadas de los lados de la purga: clear_fault confirmado; si la
    causa sigue, la purga no avanza. Lados detenidos o con vacío previo se
    rearman (sin bloquear al otro lado); así el remanente solo vale si el lado
    vuelve a agotar un intento nuevo. Si ya hay holgura avanza al instante.
    """
    if not _prefeeder_required():
        return True, ""
    reason0 = _prefeeder_priority_block_reason()
    if reason0:
        _prefeeder_stop_now()
        return False, reason0
    want = _prefeeder_purge_sides(sides)
    targets = _prefeeder_holgura_targets(want, require_ready=False)
    st = _prefeeder_refresh_cache()
    if _prefeeder_fault_codes_active(st, want):
        if _prefeeder_clear_fault_confirmed(want):
            return False, _prefeeder_purge_block_message(_PF_CACHED_STATUS, targets)
        st = _PF_CACHED_STATUS
    motion_status = _motion_status_get() if _serial_port("motion") else None
    material_readings = {"R": None, "L": None}
    if isinstance(motion_status, dict):
        _side_note_motion_material(motion_status)
        for side in ("R", "L"):
            block = motion_status.get("enc_" + side)
            value = block.get("material") if isinstance(block, dict) else None
            if type(value) is bool:
                material_readings[side] = value
    rearm = tuple(side for side in targets if _prefeeder_side_needs_purge_rearm(st, side))
    if st and not rearm:
        ok0, _ = _prefeeder_holgura_on_sides(
            st,
            want,
            allow_remaining_material=True,
            material_readings=material_readings,
            motion_status=motion_status,
            require_ready=False,
        )
        if ok0:
            return True, ""
    originally_locked = isinstance(st, dict) and st.get("feed_lock") is True
    need_unlock = any(_prefeeder_side_holgura_on(st, s) is not True for s in targets)
    rearm_locked = True if (originally_locked and not need_unlock) else False
    unlocked = False
    try:
        if rearm:
            if originally_locked and not rearm_locked:
                unlocked = True
            for side in rearm:
                if not _prefeeder_set_feed_lock(
                    rearm_locked, rearm_side=side, clear_empty_idle=True
                ):
                    if not originally_locked and not _PF_OPERATOR_STOP:
                        _prefeeder_set_feed_lock(False)
                    return False, (
                        f"Purga detenida. PreAlimentador {side}: no confirmó el rearme "
                        "para recuperar holgura."
                    )

            def rearmed(status: dict) -> bool:
                return all(
                    isinstance(status.get(side), dict)
                    and status[side].get("online") is True
                    and status[side].get("manual_stopped") is False
                    and (
                        status[side].get("empty_idle") is False
                        or _prefeeder_side_holgura_on(status, side) is True
                    )
                    for side in rearm
                )

            if not _prefeeder_wait_control_status(rearmed, time.monotonic() + 2.0):
                if not originally_locked and not _PF_OPERATOR_STOP:
                    _prefeeder_set_feed_lock(False)
                return False, _prefeeder_purge_block_message(_PF_CACHED_STATUS, rearm) or (
                    f"Purga detenida. PreAlimentador {'/'.join(rearm)}: no confirmó el rearme "
                    "para recuperar holgura."
                )
            for side in rearm:
                _PF_MANUAL_REARMED.discard(side)
            st = _PF_CACHED_STATUS or st
            if st and targets and all(_prefeeder_side_recovery_settled(st, s) for s in targets):
                ok_rearm, _ = _prefeeder_holgura_on_sides(
                    st,
                    want,
                    allow_remaining_material=True,
                    material_readings=material_readings,
                    motion_status=motion_status,
                    require_ready=False,
                )
                if ok_rearm:
                    return True, ""
        elif originally_locked:
            _prefeeder_unlock_for_cycle()
            unlocked = True
        wait_s = _prefeeder_holgura_wait_seconds(st, want, require_ready=False)
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            reason = _prefeeder_priority_block_reason()
            if reason:
                _prefeeder_stop_now()
                return False, reason
            st = _prefeeder_refresh_cache()
            if not st:
                time.sleep(0.1)
                continue
            if _prefeeder_fault_codes_active(st, want):
                _prefeeder_stop_now()
                return False, _prefeeder_purge_block_message(st, targets)
            motion_status = _motion_status_get() if _serial_port("motion") else None
            if isinstance(motion_status, dict):
                _side_note_motion_material(motion_status)
                for side in ("R", "L"):
                    block = motion_status.get("enc_" + side)
                    value = block.get("material") if isinstance(block, dict) else None
                    if type(value) is bool:
                        material_readings[side] = value
            if targets and all(_prefeeder_side_recovery_settled(st, side) for side in targets):
                ok, msg = _prefeeder_holgura_on_sides(
                    st,
                    want,
                    allow_remaining_material=True,
                    material_readings=material_readings,
                    motion_status=motion_status,
                    require_ready=False,
                )
                if ok:
                    return True, ""
                msg_codes = set(error_codes.codes_from_text(msg) or [])
                if msg_codes & _MATERIAL_CODES or msg == "Sin material":
                    return False, msg
                if any(
                    _side_requires_fresh_holgura(s)
                    and _prefeeder_side_holgura_on(st, s) is False
                    and _prefeeder_side_empty_idle(st, s) is True
                    for s in targets
                ):
                    return False, (
                        _prefeeder_purge_block_message(st, targets, material_readings, motion_status)
                        or msg
                    )
            time.sleep(0.1)
        st = _PF_CACHED_STATUS
        ok, msg = _prefeeder_holgura_on_sides(
            st,
            want,
            allow_remaining_material=True,
            material_readings=material_readings,
            motion_status=motion_status,
            require_ready=False,
        )
        if ok:
            return True, ""
        if set(error_codes.codes_from_text(msg) or []) & _MATERIAL_CODES:
            return False, msg
        return False, (
            _prefeeder_purge_block_message(st, targets, material_readings, motion_status)
            or msg
            or "Holgura no confirmada a tiempo."
        )
    finally:
        if unlocked:
            _prefeeder_set_feed_lock(True)


def _prefeeder_fault_clear_now(*, ignore_codes: set[str] | None = None) -> bool:
    """Fallas de campo (cilindro/holgura). Sin status ≠ falla activa."""
    if not _prefeeder_required():
        return True
    st = _prefeeder_refresh_cache() or _PF_CACHED_STATUS
    if not st:
        return True
    ignore = {str(c or "").strip().upper() for c in (ignore_codes or set()) if c}
    faults = [
        c for c in _prefeeder_fault_codes_active(st) if c not in ignore
    ]
    return not faults


def _error_reset_blocked_message(*, ignore_codes: set[str] | None = None) -> str:
    """Motivo concreto si el reset no puede validar condiciones físicas."""
    ignore = {str(c or "").strip().upper() for c in (ignore_codes or set()) if c}
    if _serial_port("plc"):
        st = _plc_status_get()
        if st is None:
            return error_codes.format_message("E019")
        faults = _plc_fault_codes_ops(st)
        if faults:
            return error_codes.format_message(faults[0])
    if _serial_port("motion"):
        mst = _motion_status_get()
        if mst is None:
            return error_codes.format_message("E043")
        if mst.get("safety") is True:
            return error_codes.format_message("E039")
    if _prefeeder_required():
        st = _prefeeder_refresh_cache() or _PF_CACHED_STATUS
        if st:
            faults = [
                c for c in _prefeeder_fault_codes_active(st) if c not in ignore
            ]
            if faults:
                return error_codes.format_message(faults[0])
    return error_codes.format_message("E046")


def _prefeeder_public_summary() -> dict:
    """Resumen para el HMI (sin consultar COM si no hay caché)."""
    stop_view = _prefeeder_operator_stop_view()
    if not _prefeeder_required():
        return {
            "com": False,
            "ready": None,
            "stable": None,
            "feed_lock": None,
            "label": "Sin puerto",
            "tone": "muted",
            "operator_stop": stop_view["latched"],
            "stop_confirmed": stop_view["confirmed"],
            "stop_label": stop_view["label"],
            "stop_missing": list(stop_view["missing"]),
        }
    st = _PF_CACHED_STATUS if _prefeeder_cache_fresh() else None
    if not st:
        stop_view = _prefeeder_operator_stop_view(None)
        return {
            "com": True,
            "ready": False,
            "stable": False,
            "feed_lock": True,
            "label": "Sin enlace al maestro",
            "tone": "warn",
            "operator_stop": stop_view["latched"],
            "stop_confirmed": stop_view["confirmed"],
            "stop_label": stop_view["label"],
            "stop_missing": list(stop_view["missing"]),
        }
    stop_view = _prefeeder_operator_stop_view(st)
    faults = _prefeeder_fault_codes_active(st)
    feed_lock = bool(st.get("feed_lock"))
    ready = _prefeeder_status_ready(st)
    offline = _prefeeder_offline_sides(st)
    stable = _prefeeder_sides_online(st) and not faults
    if stop_view["latched"] and stop_view["confirmed"]:
        tone = "warn"
        label = "Detenido"
    elif stop_view["latched"]:
        tone = "warn"
        label = stop_view["label"] or "Paro sin confirmar"
    elif faults:
        tone = "warn"
        label = "Bloqueado"
    elif offline:
        tone = "warn"
        label = f"Sin enlace lado {'/'.join(offline)}"
    elif any(_prefeeder_side_in_standby(x, st) for x in ("R", "L")):
        tone = "warn"
        names = "/".join(x for x in ("R", "L") if _prefeeder_side_in_standby(x, st))
        label = f"Lado {names} en espera"
    elif ready:
        tone = "ok"
        label = "Listo (bloqueado)"
    elif not feed_lock:
        tone = "active"
        label = "Desbloqueado — alimentación activa"
    elif not stable:
        tone = "warn"
        label = "Estabilizando…"
    else:
        tone = "warn"
        label = "Bloqueado — pulsa Iniciar"
    return {
        "com": True,
        "ready": ready,
        "stable": stable,
        "feed_lock": feed_lock,
        "label": label,
        "tone": tone,
        "operator_stop": stop_view["latched"],
        "stop_confirmed": stop_view["confirmed"],
        "stop_label": stop_view["label"],
        "stop_missing": list(stop_view["missing"]),
    }


def _prefeeder_maybe_refresh_ui() -> None:
    """/api/state usa el espejo del watch loop. Sin consulta serial bloqueante."""
    return


def _prefeeder_boot_lock() -> None:
    time.sleep(0.5)
    if _prefeeder_required():
        _prefeeder_set_feed_lock(True)
        _prefeeder_adopt_live_config()


def _build_plc_line(op: str, body: dict) -> dict:
    if op == "valve":
        name = str(body.get("name") or "")
        allowed = _PLC_VALVES + ("holder_encoder", "cutters")
        if name not in allowed:
            raise ValueError("Salida manual no reconocida.")
        if not isinstance(body.get("on"), bool):
            raise ValueError("Falta el estado on de la salida.")
        command = {"op": "valve", "name": name, "on": body["on"]}
        if body.get("ms") is not None:
            if not body["on"] or name not in ("cutter_r", "cutter_l", "cutters"):
                raise ValueError("La duración solo aplica al encendido de cortadores.")
            ms = int(body["ms"])
            if ms < 1 or ms > 5000:
                raise ValueError("La duración del cortador debe estar entre 1 y 5000 ms.")
            command["ms"] = ms
        if body.get("settle_ms") is not None:
            if "ms" in command:
                raise ValueError("No combines ms de cortador con settle_ms.")
            settle = int(body["settle_ms"])
            if settle < 0 or settle > 5000:
                raise ValueError("settle_ms debe estar entre 0 y 5000.")
            if settle > 0:
                command["settle_ms"] = settle
        return command
    if op == "blower_on" or op == "blower_off":
        raise ValueError("El blower está en MCU Motion; usa /api/motion/cmd.")
    if op == "all_off":
        return {"op": "all_off"}
    if op == "reset":
        return {"op": "reset"}
    raise ValueError("Orden PLC no reconocida.")


def _plc_status_from_replies(replies):
    for raw in reversed(replies or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") == "status":
            return msg
        if msg.get("op") == "valve" and "holder" in msg:
            return msg
    return None


def _plc_valve_reply(sent: dict) -> dict | None:
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") == "valve":
            return msg
    return None


def _plc_accept_valve(
    sent: dict, expected: dict | None = None
) -> tuple[bool, str | None]:
    """Acepta valve ok (+ estado/fallas en la misma reply). Sin status extra."""
    if not sent.get("sent"):
        return False, sent.get("code") or (
            "E019" if _plc_serial_configured() else "E017"
        )
    if _cycle_error_active():
        return False, ""
    reply = _plc_valve_reply(sent)
    if reply is None:
        if _cycle_should_abort():
            return False, ""
        return False, "E010"
    _plc_mirror_apply(reply)
    if not bool(reply.get("ok", True)):
        return False, "E019"
    faults = _plc_fault_codes_ops(reply)
    if faults:
        return False, faults[0]
    if expected:
        return _plc_verify_logical(reply, expected)
    return True, None


def _status_module(replies) -> str:
    """Qué MCU contestó, según los campos de su status."""
    for raw in reversed(replies or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") != "status":
            continue
        if msg.get("mcu") == "motion":
            return "motion"
        if msg.get("mcu") == "prefeeder":
            return "prefeeder"
        if msg.get("mcu") == "andon" or (
            "state" in msg and "cutter_r" not in msg and "feeder_r_ready" not in msg
        ):
            return "andon"
        if "cutter_r" in msg:
            return "plc"
        if "feeder_r_ready" in msg or "lm_servo_on" in msg or "enc_r" in msg:
            return "motion"
    return ""


def _motion_replies_look_like_bad_flash(replies) -> bool:
    """True si el RX es bucle de bootloader (flash vacía), no app Motion."""
    hits = 0
    for raw in replies or []:
        low = str(raw or "").lower()
        if "invalid header" in low or "0xffffffff" in low:
            hits += 1
            if hits >= 3:
                return True
        if "spifast_flash_boot" in low.replace(" ", "") or "spi_fast_flash_boot" in low:
            hits += 1
            if hits >= 3:
                return True
    return False


def _motion_link_classify_open_fail(reason: str) -> str:
    """Clasifica fallo de apertura/envío Motion para el diagnóstico de Probar."""
    low = str(reason or "").lower()
    if "guru meditation" in low or "storeprohibited" in low:
        return "open_error"
    if "flash" in low or "invalid header" in low or "0xffffffff" in low or "reflashea" in low:
        return "open_error"
    if "ocupado" in low or "busy" in low:
        return "busy"
    if (
        "access is denied" in low
        or "permission" in low
        or "could not open port" in low
        or "file not found" in low
        or "no such file" in low
        or "cannot find the file" in low
        or "el sistema no puede encontrar" in low
    ):
        if "file not found" in low or "no such file" in low or "cannot find" in low:
            return "absent"
        return "open_error"
    if not str(reason or "").strip():
        return "timeout"
    return "open_error"


def _check_module_link(which: str, *, status_timeout_s: float | None = None) -> tuple[bool, str]:
    """True si el COM elegido responde y es el módulo pedido.

    Con status_timeout_s (Probar/checklist): diagnóstico acotado, sin colgarse en
    ciclo activo; un reintento con reapertura solo si la máquina está inactiva.
    Sin status_timeout_s (arranque de ciclo): una sola consulta larga; sin reintentos.
    """
    global _LAST_MODULE_LINK_DIAG
    _LAST_MODULE_LINK_DIAG = {"module": which, "diag": "", "detail": ""}

    if which == "motion":
        missing_port, wrong, silent = "E041", "E042", "E043"
        port = _serial_port("motion")
        if not port:
            _LAST_MODULE_LINK_DIAG.update(
                diag="missing_port",
                detail="No hay puerto seleccionado.",
            )
            return False, missing_port
        listed = _list_com_ports()
        if not _match_listed_port(port, listed):
            _LAST_MODULE_LINK_DIAG.update(
                diag="absent",
                detail=f"{port} ausente. Se conserva la asignación; reconecta el USB.",
            )
            return False, silent

        if status_timeout_s is None:
            sent = _send_motion_serial(
                ['{"op":"status"}'],
                line_timeout_s=8.0,
                reply_until_op="status",
            )
        else:
            budget = max(1.0, float(status_timeout_s))
            owner = _motion_owner_busy()
            if owner:
                _LAST_MODULE_LINK_DIAG.update(diag="busy", detail=owner)
                return False, silent

            def _diag_status(*, force_reopen: bool, wait_s: float) -> dict:
                return _send_motion_serial(
                    ['{"op":"status"}'],
                    line_timeout_s=min(wait_s, budget),
                    reply_until_op="status",
                    force_reopen=force_reopen,
                    lock_timeout_s=_MOTION_DIAG_LOCK_WAIT_S,
                )

            sent = _diag_status(force_reopen=False, wait_s=_MOTION_DIAG_STATUS_S)
            if sent.get("busy"):
                _LAST_MODULE_LINK_DIAG.update(
                    diag="busy",
                    detail=str(sent.get("reason") or "Motion ocupado."),
                )
                return False, silent

            found = _status_module(sent.get("replies"))
            if found == "motion":
                _LAST_MODULE_LINK_DIAG.update(diag="ok", detail="")
                return True, ""
            if found:
                _LAST_MODULE_LINK_DIAG.update(
                    diag="wrong_mcu",
                    detail=f"El puerto respondió como {found}.",
                )
                return False, wrong

            if not sent.get("sent"):
                reason = str(sent.get("reason") or _MOTION_LAST_SEND_REASON or "")
                diag = _motion_link_classify_open_fail(reason)
                if diag in ("absent", "busy"):
                    _LAST_MODULE_LINK_DIAG.update(
                        diag=diag,
                        detail=reason or "No se pudo usar el puerto de Motion.",
                    )
                    return False, silent
                _LAST_MODULE_LINK_DIAG.update(
                    diag=diag,
                    detail=reason or "Error al abrir el puerto de Motion.",
                )

            sent = _diag_status(force_reopen=True, wait_s=_MOTION_DIAG_REOPEN_STATUS_S)
            if sent.get("busy"):
                _LAST_MODULE_LINK_DIAG.update(
                    diag="busy",
                    detail=str(sent.get("reason") or "Motion ocupado."),
                )
                return False, silent
            if not sent.get("sent"):
                reason = str(sent.get("reason") or _MOTION_LAST_SEND_REASON or "")
                diag = _motion_link_classify_open_fail(reason)
                if "Guru Meditation" in reason:
                    _LAST_MODULE_LINK_DIAG.update(diag="open_error", detail=reason)
                else:
                    _LAST_MODULE_LINK_DIAG.update(
                        diag=diag,
                        detail=reason or "Error al reabrir el puerto de Motion.",
                    )
                return False, silent

            found = _status_module(sent.get("replies"))
            if found == "motion":
                _LAST_MODULE_LINK_DIAG.update(diag="ok", detail="")
                return True, ""
            if found:
                _LAST_MODULE_LINK_DIAG.update(
                    diag="wrong_mcu",
                    detail=f"El puerto respondió como {found}.",
                )
                return False, wrong
            if _motion_replies_look_like_bad_flash(sent.get("replies")):
                _LAST_MODULE_LINK_DIAG.update(
                    diag="open_error",
                    detail=(
                        "Motion sin firmware válido (flash vacía o corrupta). "
                        "Reflashea el MCU Motion por USB; Probar no lo recupera."
                    ),
                )
                return False, silent
            _LAST_MODULE_LINK_DIAG.update(
                diag="timeout",
                detail="El puerto abrió pero no llegó un status válido de Motion.",
            )
            return False, silent

    elif which == "plc":
        missing_port, wrong, silent = "E017", "E018", "E019"
        if not _serial_port("plc"):
            _LAST_MODULE_LINK_DIAG.update(diag="missing_port", detail="")
            return False, missing_port
        sent = _send_plc_serial(['{"op":"status"}'])
    elif which == "andon":
        missing_port, wrong, silent = "E070", "E071", "E072"
        if not _serial_port("andon"):
            _LAST_MODULE_LINK_DIAG.update(diag="missing_port", detail="")
            return False, missing_port
        sent = _send_andon_serial(['{"op":"status"}'])
    elif which == "prefeeder":
        missing_port, wrong, silent = "E090", "E091", "E092"
        if not _serial_port("prefeeder"):
            _LAST_MODULE_LINK_DIAG.update(diag="missing_port", detail="")
            return False, missing_port
        st = _prefeeder_refresh_cache()
        if not st:
            _LAST_MODULE_LINK_DIAG.update(diag="timeout", detail="")
            return False, silent
        if st.get("mcu") != "prefeeder":
            _LAST_MODULE_LINK_DIAG.update(diag="wrong_mcu", detail="")
            return False, wrong
        side_codes = _prefeeder_side_link_codes(st, diagnostic=bool(status_timeout_s is not None))
        if side_codes:
            _LAST_MODULE_LINK_DIAG.update(diag="timeout", detail="")
            return False, side_codes[0]
        _LAST_MODULE_LINK_DIAG.update(diag="ok", detail="")
        return True, ""
    else:
        return False, "E070"

    if not sent.get("sent"):
        if which == "motion" and "Guru Meditation" in _MOTION_LAST_SEND_REASON:
            _LAST_MODULE_LINK_DIAG.update(
                diag="open_error",
                detail=_MOTION_LAST_SEND_REASON,
            )
        elif not _LAST_MODULE_LINK_DIAG.get("diag"):
            _LAST_MODULE_LINK_DIAG.update(diag="timeout", detail=str(sent.get("reason") or ""))
        return False, silent
    found = _status_module(sent.get("replies"))
    if found == which:
        _LAST_MODULE_LINK_DIAG.update(diag="ok", detail="")
        return True, ""
    if found:
        _LAST_MODULE_LINK_DIAG.update(
            diag="wrong_mcu",
            detail=f"El puerto respondió como {found}.",
        )
        return False, wrong
    if not _LAST_MODULE_LINK_DIAG.get("diag"):
        _LAST_MODULE_LINK_DIAG.update(diag="timeout", detail="")
    return False, silent

def _links_ready_for_cycle() -> tuple[bool, str]:
    modules: tuple[str, ...] = ("motion", "plc", "andon")
    codes: list[str] = []
    for which in modules:
        ok, code = _check_module_link(which)
        if not ok:
            codes.append(code)
    if codes:
        _primary, msg = _machine_fault_message(tuple(codes))
        return False, msg
    return True, ""


def _plc_serial_configured() -> bool:
    return bool(_serial_port("plc"))


def _plc_status_get() -> dict | None:
    """GET status al MCU PLC (una consulta, sin polling en la UI)."""
    sent = _send_plc_serial(['{"op":"status"}'])
    if not sent.get("sent"):
        return None
    status = _plc_status_from_replies(sent.get("replies"))
    _plc_mirror_apply(status)
    return status


def _plc_status_after_command(sent: dict) -> dict | None:
    """Tras POST al PLC: status en la reply o GET adicional."""
    status = _plc_status_from_replies(sent.get("replies"))
    if status is not None:
        return status
    if not sent.get("sent"):
        return None
    return _plc_status_get()


def _plc_wait_ready(timeout_s: float = _PLC_CONFIRM_TIMEOUT_S) -> dict | None:
    """Obtiene el estado actual; las salidas por nivel no tienen cola pendiente."""
    return _plc_status_get()


def _motion_blower_send(payload: dict, *, push_log: bool = False) -> dict:
    """Blower Dual: MCU Motion (GPIO)."""
    global _MOTION_BLOWER_ON
    op = str(payload.get("op") or "")
    try:
        tune = _load_motion_tune()
        _tune, lines = _build_motion_lines(op, tune, payload)
        line = lines[0]
    except (TypeError, ValueError, OSError, json.JSONDecodeError):
        line = _compact(payload)
    sent = _send_motion_serial([line], line_timeout_s=2.0)
    sent["last_payload"] = payload
    if not sent.get("sent"):
        sent["code"] = "E043" if _serial_port("motion") else "E041"
        if push_log:
            _push_event(error_codes.format_message(sent["code"]), "error")
    else:
        if push_log:
            _push_event(f"[Motion] {line}")
        for raw in sent.get("replies") or []:
            try:
                msg = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            if msg.get("op") in ("blower_on", "blower_off", "status", "release_part"):
                if "blower" in msg:
                    _MOTION_BLOWER_ON = bool(msg["blower"])
                elif msg.get("op") == "blower_on":
                    _MOTION_BLOWER_ON = True
                elif msg.get("op") == "blower_off":
                    _MOTION_BLOWER_ON = False
    return sent


def _plc_send_payload(payload: dict, *, push_log: bool = False) -> dict:
    """Envía una orden al MCU PLC."""
    op = str(payload.get("op") or "")
    if op in ("blower_on", "blower_off"):
        return _motion_blower_send(payload, push_log=push_log)
    try:
        if op in ("valve", "all_off", "reset"):
            line = _compact(_build_plc_line(op, payload))
        else:
            line = _compact(payload)
    except (TypeError, ValueError):
        line = _compact(payload)
    sent = _send_plc_serial([line])
    sent["last_payload"] = payload
    if not sent.get("sent"):
        sent["code"] = "E019" if _serial_port("plc") else "E017"
        if push_log:
            _push_event(error_codes.format_message(sent["code"]), "error")
    elif push_log:
        _push_event(f"[PLC] {line}")
    return sent


def _plc_verify_logical(st: dict, expected: dict) -> tuple[bool, str | None]:
    for key, want in expected.items():
        if st.get(key) is not want:
            if key == "holder":
                return False, "E011" if want else "E014"
            if key == "encoder":
                return False, "E012" if want else "E015"
            if key == "gripper":
                return False, "E013"
            return False, "E010"
    return True, None


def _plc_fault_codes_ops(status: dict | None) -> list[str]:
    """Fallos PLC que bloquean operación."""
    return error_codes.plc_fault_codes(status)


def _plc_active_errors(status: dict | None) -> list[dict]:
    if not status:
        return []
    items = []
    for code in _plc_fault_codes_ops(status):
        items.append({"code": code, "message": error_codes.format_message(code)})
    return items


def _send_motion_serial(
    lines,
    line_timeout_s=None,
    reply_until_op: str | None = None,
    nonblocking: bool = False,
    inject=None,
    on_line=None,
    *,
    force_reopen: bool = False,
    lock_timeout_s: float | None = None,
):
    port = _serial_port("motion")
    if not port:
        return {
            "sent": False,
            "reason": "Sin puerto de Motion. Elígelo en Parámetros, pestaña Conexión.",
            "replies": [],
        }
    try:
        import serial
    except ImportError:
        return {
            "sent": False,
            "reason": "Falta pyserial para abrir el puerto.",
            "replies": [],
        }

    replies = []
    global _motion_serial, _MOTION_NEED_REOPEN, _MOTION_LAST_SEND_REASON
    _MOTION_LAST_SEND_REASON = ""
    if nonblocking:
        acquired = _serial_lock.acquire(blocking=False)
    elif lock_timeout_s is not None:
        acquired = _serial_lock.acquire(timeout=max(0.0, float(lock_timeout_s)))
    else:
        acquired = _serial_lock.acquire(blocking=True)
    if not acquired:
        _MOTION_LAST_SEND_REASON = "Motion ocupado."
        return {"sent": False, "reason": "Motion ocupado.", "replies": [], "busy": True}
    try:
        need_open = (
            force_reopen
            or _MOTION_NEED_REOPEN
            or _motion_serial is None
            or not _motion_serial.is_open
            or getattr(_motion_serial, "port", None) != port
        )
        if need_open:
            ser = _open_motion_serial_unlocked(port)
            _MOTION_NEED_REOPEN = False
        else:
            ser = _motion_serial
        for index, line in enumerate(lines):
            trace_motion = '"op":"status"' not in line
            if trace_motion:
                print(f"[Motion TX] {line}", flush=True)
            with _motion_write_lock:
                ser.write((line + "\n").encode("ascii", "replace"))
                ser.flush()
            try:
                request_obj = json.loads(line)
                expected_op = str(request_obj.get("op") or "")
            except (TypeError, json.JSONDecodeError):
                request_obj = {}
                expected_op = ""
            if reply_until_op and index == len(lines) - 1:
                expected_op = reply_until_op
            expect_move_id = None
            expect_puu = None
            if expected_op == "lmguide_move" and isinstance(request_obj, dict):
                if request_obj.get("move_id") is not None:
                    try:
                        expect_move_id = int(request_obj.get("move_id"))
                    except (TypeError, ValueError):
                        expect_move_id = None
                if request_obj.get("puu") is not None:
                    try:
                        expect_puu = int(request_obj.get("puu"))
                    except (TypeError, ValueError):
                        expect_puu = None
            wait_s = line_timeout_s if line_timeout_s is not None else _reply_wait_s(line)
            if expected_op:
                got = _read_lines_until_op(
                    ser,
                    expected_op,
                    wait_s,
                    trace_prefix="[Motion RX]" if trace_motion else None,
                    inject=inject if index == len(lines) - 1 else None,
                    on_line=on_line if index == len(lines) - 1 else None,
                    expect_move_id=expect_move_id,
                    expect_puu=expect_puu,
                    carry=_MOTION_RX_CARRY,
                )
                replies.extend(got)
                if expected_op == "status" and _status_module(got) != "motion":
                    _MOTION_NEED_REOPEN = True
                    _invalidate_serial_handle(_motion_serial)
                    _motion_serial = None
                    _motion_rx_carry_clear()
            else:
                reply = _read_serial_line(ser, wait_s, _MOTION_RX_CARRY)
                if reply:
                    replies.append(reply)
                    if trace_motion:
                        print(f"[Motion RX] {reply}", flush=True)
    except Exception as exc:
        try:
            _invalidate_serial_handle(_motion_serial)
        except Exception:
            pass
        _motion_serial = None
        _MOTION_NEED_REOPEN = True
        _motion_rx_carry_clear()
        _MOTION_LAST_SEND_REASON = str(exc)
        _motion_keep_async_lines(replies)
        return {"sent": False, "reason": str(exc), "replies": replies}
    finally:
        if _serial_lock.locked():
            _serial_lock.release()
    _motion_keep_async_lines(replies)
    return {"sent": True, "reason": "", "replies": replies}


def _send_motion_fire(lines, peek_s: float = 0.25, on_line=None, *, nonblocking: bool = False):
    """Escribe órdenes y asoma respuestas inmediatas; no espera ops largas (feed async)."""
    port = _serial_port("motion")
    if not port:
        return {
            "sent": False,
            "reason": "Sin puerto de Motion. Elígelo en Parámetros, pestaña Conexión.",
            "replies": [],
        }
    try:
        import serial
    except ImportError:
        return {
            "sent": False,
            "reason": "Falta pyserial para abrir el puerto.",
            "replies": [],
        }
    replies: list[str] = []
    global _motion_serial, _MOTION_NEED_REOPEN
    acquired = _serial_lock.acquire(blocking=not nonblocking)
    if not acquired:
        return {"sent": False, "reason": "Motion ocupado.", "replies": [], "busy": True}
    try:
        need_open = (
            _MOTION_NEED_REOPEN
            or _motion_serial is None
            or not _motion_serial.is_open
            or getattr(_motion_serial, "port", None) != port
        )
        if need_open:
            ser = _open_motion_serial_unlocked(port)
            _MOTION_NEED_REOPEN = False
        else:
            ser = _motion_serial
        for line in lines:
            print(f"[Motion TX] {line}", flush=True)
            with _motion_write_lock:
                ser.write((line + "\n").encode("ascii", "replace"))
                ser.flush()
            _push_event(f"[Motion] {line}")
        deadline = time.time() + max(0.05, float(peek_s))
        while time.time() < deadline:
            rem = deadline - time.time()
            if rem <= 0:
                break
            line = _read_serial_line(ser, min(0.05, rem), _MOTION_RX_CARRY)
            if not line:
                time.sleep(0.01)
                continue
            replies.append(line)
            print(f"[Motion RX] {line}", flush=True)
            if on_line is not None:
                try:
                    on_line(json.loads(line))
                except (TypeError, json.JSONDecodeError):
                    pass
    except Exception as exc:
        try:
            _invalidate_serial_handle(_motion_serial)
        except Exception:
            pass
        _motion_serial = None
        _MOTION_NEED_REOPEN = True
        _motion_rx_carry_clear()
        _motion_keep_async_lines(replies)
        return {"sent": False, "reason": str(exc), "replies": replies}
    finally:
        if _serial_lock.locked():
            _serial_lock.release()
    _motion_keep_async_lines(replies)
    return {"sent": True, "reason": "", "replies": replies}


def _send_motion_urgent(lines):
    """Escribe paros sin esperar el lock ocupado por una orden larga."""
    global _motion_serial
    if not _serial_lock.locked():
        return _send_motion_serial(lines, line_timeout_s=2.0)
    ser = _motion_serial
    if ser is None or not ser.is_open:
        return {"sent": False, "reason": "Motion ocupado sin puerto abierto.", "replies": []}
    try:
        with _motion_write_lock:
            for line in lines:
                ser.write((line + "\n").encode("ascii", "replace"))
            ser.flush()
    except Exception as exc:
        return {"sent": False, "reason": str(exc), "replies": []}
    return {"sent": True, "reason": "", "replies": [], "urgent": True}


def _motion_data_flat(data: dict) -> dict:
    return {
        "op": "set_data",
        "target_length_mm": data.get("target_length_mm"),
        "modelo_id": data.get("modelo_id") or "",
        "measure_comp_mm": data.get("measure_comp_mm", 0.0),
    }


def _deep_merge_motion_tune(base: dict, patch: dict) -> None:
    for key, val in patch.items():
        if isinstance(val, dict) and isinstance(base.get(key), dict):
            _deep_merge_motion_tune(base[key], val)
        else:
            base[key] = val


_BOM_COLOR_HEX = {
    "BLACK": "#343C49",
    "GRAY": "#627985",
    "GREY": "#627985",
    "WHITE": "#E8E5DC",
    "GREEN": "#3BA36A",
    "BROWN": "#AF704C",
    "CYAN": "#4CBADC",
    "PURPLE": "#8D6CC0",
    "BLUE": "#3558A8",
    "RED": "#D64052",
    "YELLOW": "#E7B53D",
    "ORANGE": "#fb8c00",
    "PINK": "#ec407a",
    "CLEAR": "#cfd8dc",
    "NATURAL": "#d7ccc8",
    "SILVER": "#b0bec5",
}
_BOM_HEX_COLOR = {hex_v: name for name, hex_v in _BOM_COLOR_HEX.items() if name != "GREY"}

_WORK_ORDER_STATUS_LABEL = {
    "sin_orden": "Sin orden",
    "cargada": "Orden cargada",
    "error": "Error",
    "terminada": "Lote terminado",
}


def _resolve_bom_color(raw_color) -> tuple[str | None, str | None]:
    """Devuelve (nombre, hex). Acepta nombre de catálogo o #RRGGBB."""
    if not isinstance(raw_color, str):
        return None, None
    token = raw_color.strip().upper()
    if not token:
        return None, None
    if token in _BOM_COLOR_HEX:
        return token, _BOM_COLOR_HEX[token]
    if (
        len(token) == 7
        and token.startswith("#")
        and all(c in "0123456789ABCDEF" for c in token[1:])
    ):
        return _BOM_HEX_COLOR.get(token), token
    return None, None


def _normalize_modelo_entry(raw) -> dict | None:
    """Unifica API/BOM {item, desc, length|longitud, color, qty} y legado {modelo, longitud_mm}."""
    if not isinstance(raw, dict):
        return None
    modelo = str(raw.get("item") or raw.get("modelo") or "").strip()
    if not modelo:
        return None
    desc = str(raw.get("desc") or "").strip()
    longitud = raw.get("longitud")
    if longitud is None:
        longitud = raw.get("longitud_mm")
    if longitud is None:
        longitud = raw.get("length")
    try:
        longitud_mm = float(longitud) if longitud is not None else None
    except (TypeError, ValueError):
        longitud_mm = None
    color_name, color_hex = _resolve_bom_color(raw.get("color"))
    qty = raw.get("qty")
    try:
        qty_n = int(qty) if qty is not None and str(qty).strip() != "" else None
    except (TypeError, ValueError):
        qty_n = None
    if qty_n is not None and qty_n < 1:
        qty_n = None
    return {
        "modelo": modelo,
        "desc": desc,
        "longitud_mm": longitud_mm,
        "color": color_name,
        "color_hex": color_hex,
        "qty": qty_n,
    }


def _app_mode() -> str:
    return "develop" if str(_APP_MODE or "").strip().lower() == "develop" else "produccion"


def _is_develop() -> bool:
    return _app_mode() == "develop"


def _work_order_public() -> dict:
    status = str(_WORK_ORDER.get("status") or "sin_orden")
    if status not in _WORK_ORDER_STATUS_LABEL:
        status = "sin_orden"
    develop = _is_develop()
    qty_locked = (not develop) and status in ("cargada", "terminada")
    label = "Develop / trial" if develop else _WORK_ORDER_STATUS_LABEL[status]
    return {
        "status": "develop" if develop else status,
        "label": label,
        "error": "" if develop else str(_WORK_ORDER.get("error") or ""),
        "item": str(_WORK_ORDER.get("item") or ""),
        "desc": str(_WORK_ORDER.get("desc") or ""),
        "length_mm": _WORK_ORDER.get("length_mm"),
        "color": _WORK_ORDER.get("color"),
        "qty": _WORK_ORDER.get("qty"),
        "updated_at": _WORK_ORDER.get("updated_at"),
        "qty_readonly": qty_locked,
        "setup_locked": qty_locked,
        "length_editable": develop,
        "mode": _app_mode(),
        "consultando": bool(_WORK_ORDER_FETCHING),
    }


def _capture_prod_snapshot() -> dict:
    """Copia local del setup de producción (sin llamar a la API)."""
    length = _MACHINE_STATE.get("longitud_modelo_mm")
    try:
        length_f = float(length) if length is not None else None
    except (TypeError, ValueError):
        length_f = None
    try:
        qty_n = max(1, int(_MACHINE_STATE.get("cantidad") or 1))
    except (TypeError, ValueError):
        qty_n = 1
    color_name, _ = _resolve_bom_color(_MACHINE_STATE.get("modelo_color"))
    return {
        "numero_modelo": str(_MACHINE_STATE.get("numero_modelo") or "").strip(),
        "modelo_desc": str(_MACHINE_STATE.get("modelo_desc") or "").strip(),
        "modelo_color": color_name,
        "longitud_modelo_mm": length_f,
        "cantidad": qty_n,
        "orden": {
            "status": str(_WORK_ORDER.get("status") or "sin_orden"),
            "error": str(_WORK_ORDER.get("error") or ""),
            "item": str(_WORK_ORDER.get("item") or ""),
            "desc": str(_WORK_ORDER.get("desc") or ""),
            "length_mm": _WORK_ORDER.get("length_mm"),
            "color": _WORK_ORDER.get("color"),
            "qty": _WORK_ORDER.get("qty"),
            "updated_at": _WORK_ORDER.get("updated_at"),
        },
    }


def _apply_setup_local(
    *,
    modelo_id: str,
    length_mm,
    desc: str,
    color,
    qty: int,
) -> tuple[bool, str]:
    """Aplica modelo/qty en memoria. Caller debe sostener _CYCLE_SPAWN_LOCK si aplica."""
    ok, err = _apply_modelo_selection(
        str(modelo_id or "").strip(),
        length_mm,
        str(desc or ""),
        apply_qty=False,
    )
    if not ok:
        return False, err
    color_name, _ = _resolve_bom_color(color)
    if color_name:
        _MACHINE_STATE["modelo_color"] = color_name
    try:
        qty_n = max(1, int(qty))
    except (TypeError, ValueError):
        qty_n = 1
    _MACHINE_STATE["cantidad"] = qty_n
    return True, ""


def _apply_trial_model_locked() -> tuple[bool, str]:
    """Carga el modelo trial. Requiere _CYCLE_SPAWN_LOCK."""
    trial = dict(TRIAL_MODEL)
    return _apply_setup_local(
        modelo_id=str(trial.get("item") or "TRIAL-TUBE"),
        length_mm=float(trial.get("longitud_mm") or 575.0),
        desc=str(trial.get("desc") or "Modelo trial (develop)"),
        color=trial.get("color"),
        qty=int(trial.get("qty") or 10),
    )


def _restore_prod_snapshot_locked(snap: dict | None) -> None:
    """Restaura producción desde snapshot local. Requiere _CYCLE_SPAWN_LOCK."""
    global _WORK_ORDER
    if not isinstance(snap, dict):
        _apply_modelo_selection("", None)
        _MACHINE_STATE["cantidad"] = 1
        _work_order_clear_fields()
        _WORK_ORDER["status"] = "sin_orden"
        _WORK_ORDER["error"] = ""
        return
    mid = str(snap.get("numero_modelo") or "").strip()
    length = snap.get("longitud_modelo_mm")
    if mid and length is not None:
        _apply_setup_local(
            modelo_id=mid,
            length_mm=length,
            desc=str(snap.get("modelo_desc") or ""),
            color=snap.get("modelo_color"),
            qty=snap.get("cantidad") or 1,
        )
    else:
        _apply_modelo_selection("", None)
        try:
            _MACHINE_STATE["cantidad"] = max(1, int(snap.get("cantidad") or 1))
        except (TypeError, ValueError):
            _MACHINE_STATE["cantidad"] = 1
    orden = snap.get("orden") if isinstance(snap.get("orden"), dict) else {}
    status = str(orden.get("status") or "sin_orden")
    if status not in _WORK_ORDER_STATUS_LABEL:
        status = "sin_orden"
    if status == "develop":
        status = "sin_orden"
    _WORK_ORDER["status"] = status
    _WORK_ORDER["error"] = str(orden.get("error") or "")
    _WORK_ORDER["item"] = str(orden.get("item") or "")
    _WORK_ORDER["desc"] = str(orden.get("desc") or "")
    _WORK_ORDER["length_mm"] = orden.get("length_mm")
    _WORK_ORDER["color"] = orden.get("color")
    _WORK_ORDER["qty"] = orden.get("qty")
    _WORK_ORDER["updated_at"] = orden.get("updated_at")


def _set_app_mode(mode: str) -> tuple[bool, str]:
    """Cambia produccion ↔ develop en local (sin API). Develop = trial."""
    global _APP_MODE, _PROD_SNAPSHOT, _WORK_ORDER_SEQ
    want = str(mode or "").strip().lower()
    if want not in ("produccion", "develop"):
        return False, "Modo no válido."
    if want == _app_mode():
        return True, ""
    if _WORK_ORDER_FETCHING:
        return False, "Espera a que termine la consulta de la orden."
    if _lote_terminado_active():
        return False, "Espera a que termine el aviso de lote terminado."
    with _CYCLE_SPAWN_LOCK:
        if _LOT["active"] or _LOT["tray_wait"]:
            return False, "No se cambia el modo con un lote en curso."
        if _WORK_ORDER_FETCHING:
            return False, "Espera a que termine la consulta de la orden."
        _WORK_ORDER_SEQ += 1
        if want == "develop":
            _PROD_SNAPSHOT = _capture_prod_snapshot()
            ok, err = _apply_trial_model_locked()
            if not ok:
                _PROD_SNAPSHOT = None
                return False, err
            _APP_MODE = "develop"
            _work_order_clear_fields()
            _WORK_ORDER["status"] = "sin_orden"
            _WORK_ORDER["error"] = ""
        else:
            snap = _PROD_SNAPSHOT
            _PROD_SNAPSHOT = None
            _APP_MODE = "produccion"
            _restore_prod_snapshot_locked(snap)
    _save_hmi_cycle_extras()
    return True, ""


def _work_order_clear_fields() -> None:
    _WORK_ORDER["item"] = ""
    _WORK_ORDER["desc"] = ""
    _WORK_ORDER["length_mm"] = None
    _WORK_ORDER["color"] = None
    _WORK_ORDER["qty"] = None


def _work_order_clear_visible(*, status: str, error: str = "") -> None:
    """Quita datos visibles de la orden y deja el estado indicado."""
    _work_order_clear_fields()
    _WORK_ORDER["status"] = status
    _WORK_ORDER["error"] = error
    _WORK_ORDER["updated_at"] = datetime.now().strftime("%H:%M:%S")
    _apply_modelo_selection("", None)
    with _CYCLE_SPAWN_LOCK:
        if not (_LOT["active"] or _LOT["tray_wait"]):
            _MACHINE_STATE["cantidad"] = 1
    _save_hmi_cycle_extras()


def _orden_log(elapsed_s: float, http_code, detail: str) -> None:
    print(
        f"[ORDEN] {elapsed_s:.2f}s HTTP {http_code if http_code else '-'} {detail}",
        flush=True,
    )


def _fetch_inprocess_slots() -> tuple[list, int]:
    """Una consulta HTTP. Solo una lista JSON es respuesta válida."""
    req = urllib.request.Request(INPROCESS_API_URL, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=INPROCESS_TIMEOUT_S) as resp:
        code = int(getattr(resp, "status", None) or resp.getcode() or 0)
        raw = resp.read().decode("utf-8").strip()
    if not raw:
        raise ValueError("Respuesta vacía")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON inválido: {exc}") from exc
    if not isinstance(payload, list):
        raise ValueError("La respuesta no es una lista")
    return payload, code


def _apply_work_order_entry(entry: dict, seq: int) -> tuple[bool, str]:
    """Aplica item/desc/longitud/color/qty de la API al estado de máquina."""
    mid = str(entry.get("modelo") or "").strip()
    length = entry.get("longitud_mm")
    if not mid:
        return False, "La orden no trae número de parte."
    if length is None:
        return False, "La orden no trae longitud."
    try:
        length_f = float(length)
    except (TypeError, ValueError):
        return False, "La longitud de la orden no es válida."
    if length_f <= 0:
        return False, "La longitud de la orden tiene que ser mayor que 0."
    qty = entry.get("qty")
    if qty is None:
        return False, "La orden no trae cantidad."
    try:
        qty_n = int(qty)
    except (TypeError, ValueError):
        return False, "La cantidad de la orden no es válida."
    if qty_n < 1:
        return False, "La cantidad de la orden tiene que ser al menos 1."

    with _CYCLE_SPAWN_LOCK:
        if seq != _WORK_ORDER_SEQ or _is_develop():
            return False, "La consulta quedó invalidada."
        if _LOT["active"] or _LOT["tray_wait"]:
            return False, "No se actualiza la orden con un lote en curso."
        if _lote_terminado_active():
            return False, "Espera a que termine el aviso de lote terminado."
        ok, err = _apply_modelo_selection(
            mid,
            length_f,
            entry.get("desc") or "",
            apply_qty=False,
        )
        if not ok:
            return False, err
        color_name = entry.get("color")
        _MACHINE_STATE["modelo_color"] = color_name or None
        _MACHINE_STATE["cantidad"] = qty_n
        _WORK_ORDER["status"] = "cargada"
        _WORK_ORDER["error"] = ""
        _WORK_ORDER["item"] = mid
        _WORK_ORDER["desc"] = str(entry.get("desc") or "").strip()
        _WORK_ORDER["length_mm"] = length_f
        _WORK_ORDER["color"] = color_name
        _WORK_ORDER["qty"] = qty_n
        _WORK_ORDER["updated_at"] = datetime.now().strftime("%H:%M:%S")
    _save_hmi_cycle_extras()
    return True, ""


def _refresh_work_order() -> tuple[bool, str]:
    """Consulta WorkstationSlots y carga la primera orden válida."""
    global _WORK_ORDER_FETCHING, _WORK_ORDER_SEQ
    if _is_develop():
        return False, "En develop no se usa la API de orden. Cambia a Producción."
    if _lote_terminado_active():
        return False, "Espera a que termine el aviso de lote terminado."
    with _CYCLE_SPAWN_LOCK:
        if _LOT["active"] or _LOT["tray_wait"]:
            return False, "No se actualiza la orden con un lote en curso."
    if not _WORK_ORDER_FETCH_LOCK.acquire(blocking=False):
        return False, "Ya hay una consulta de orden en curso."
    _WORK_ORDER_FETCHING = True
    _WORK_ORDER_SEQ += 1
    seq = _WORK_ORDER_SEQ
    t0 = time.monotonic()
    http_code = 0
    try:
        try:
            slots, http_code = _fetch_inprocess_slots()
        except (TimeoutError, socket.timeout):
            msg = "Timeout sin respuesta"
            _orden_log(time.monotonic() - t0, http_code, msg)
            if seq == _WORK_ORDER_SEQ and not _is_develop():
                _work_order_clear_visible(status="error", error=msg)
            _push_event(f"Orden: {msg}", "error")
            return False, msg
        except urllib.error.HTTPError as exc:
            http_code = int(exc.code or 0)
            msg = f"HTTP {exc.code}"
            _orden_log(time.monotonic() - t0, http_code, msg)
            if seq == _WORK_ORDER_SEQ and not _is_develop():
                _work_order_clear_visible(status="error", error=msg)
            _push_event(f"Orden: {msg}", "error")
            return False, msg
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", None)
            text = str(reason or exc).replace("\n", " ").strip()
            if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in text.lower() or "timeout" in text.lower():
                text = "Timeout sin respuesta"
            msg = text[:120] or "Sin respuesta"
            _orden_log(time.monotonic() - t0, http_code, msg)
            if seq == _WORK_ORDER_SEQ and not _is_develop():
                _work_order_clear_visible(status="error", error=msg)
            _push_event(f"Orden: {msg}", "error")
            return False, msg
        except (OSError, ValueError) as exc:
            text = str(exc).replace("\n", " ").strip()
            if "timed out" in text.lower() or "timeout" in text.lower():
                text = "Timeout sin respuesta"
            msg = (text[:120] if text else "Error de consulta")
            _orden_log(time.monotonic() - t0, http_code, msg)
            if seq == _WORK_ORDER_SEQ and not _is_develop():
                _work_order_clear_visible(status="error", error=msg)
            _push_event(f"Orden: {msg}", "error")
            return False, msg

        if seq != _WORK_ORDER_SEQ or _is_develop():
            _orden_log(time.monotonic() - t0, http_code, "Consulta invalidada")
            return False, "La consulta quedó invalidada."

        if not slots:
            _work_order_clear_visible(status="sin_orden")
            _orden_log(time.monotonic() - t0, http_code, "Sin orden")
            return True, ""

        entry = None
        for raw in slots:
            if isinstance(raw, dict) and (raw.get("item") or raw.get("modelo")):
                entry = _normalize_modelo_entry(raw)
                break
        if not entry:
            msg = "Respuesta inválida"
            _orden_log(time.monotonic() - t0, http_code, msg)
            _work_order_clear_visible(status="error", error=msg)
            _push_event(f"Orden: {msg}", "error")
            return False, msg

        ok, err = _apply_work_order_entry(entry, seq)
        if not ok:
            if err == "La consulta quedó invalidada.":
                _orden_log(time.monotonic() - t0, http_code, err)
                return False, err
            if err in (
                "No se actualiza la orden con un lote en curso.",
                "Espera a que termine el aviso de lote terminado.",
            ):
                _orden_log(time.monotonic() - t0, http_code, err)
                return False, err
            _orden_log(time.monotonic() - t0, http_code, err)
            _work_order_clear_visible(status="error", error=err)
            _push_event(f"Orden: {err}", "error")
            return False, err
        _orden_log(
            time.monotonic() - t0,
            http_code,
            f"cargada {entry.get('modelo')}",
        )
        return True, ""
    finally:
        _WORK_ORDER_FETCHING = False
        _WORK_ORDER_FETCH_LOCK.release()


def _mark_work_order_finished() -> None:
    """Cierra el registro del lote. El borrado visual espera el fin del Andon."""
    _gross_time_close(kind="CLOSE")
    if _is_develop():
        return
    if str(_WORK_ORDER.get("status") or "") != "cargada" and not _WORK_ORDER.get("item"):
        return
    _WORK_ORDER["status"] = "terminada"
    _WORK_ORDER["error"] = ""
    _WORK_ORDER["updated_at"] = datetime.now().strftime("%H:%M:%S")
    _save_hmi_cycle_extras()


def _gross_stamp(moment: datetime | None = None) -> str:
    return (moment or datetime.now()).strftime("%d/%m/%y %H:%M:%S")


def _gross_format_duration(sec: int | float | None) -> str:
    """Duración legible: s / min+s / h+min según magnitud."""
    try:
        total = max(0, int(sec))
    except (TypeError, ValueError):
        return "—"
    if total < 60:
        return f"{total} s"
    if total < 3600:
        minutes, seconds = divmod(total, 60)
        return f"{minutes} min {seconds:02d} s"
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    return f"{hours} h {minutes:02d} min"


def _gross_format_ct(sec: float | None) -> str:
    """CT promedio del lote (cadencia), en segundos."""
    try:
        val = float(sec)
    except (TypeError, ValueError):
        return "—"
    if val <= 0:
        return "—"
    return f"{val:.3f} s"


def _gross_load_open() -> dict:
    try:
        data = json.loads(GROSS_TIME_OPEN_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data:
            return data
    except Exception:
        pass
    return {}


def _gross_save_open(state: dict | None) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = state if isinstance(state, dict) else {}
    GROSS_TIME_OPEN_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _gross_append(line: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with GROSS_TIME_LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _gross_read_tail_lines(path: Path, limit: int, *, chunk: int = 8192) -> list[str]:
    """Últimas `limit` líneas sin cargar el archivo completo en memoria."""
    want = max(1, int(limit))
    try:
        size = path.stat().st_size
    except OSError:
        return []
    if size <= 0:
        return []
    if size <= chunk * 4:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return lines[-want:]
    buf = bytearray()
    try:
        with path.open("rb") as handle:
            pos = size
            while pos > 0 and buf.count(b"\n") <= want:
                step = min(chunk, pos)
                pos -= step
                handle.seek(pos)
                buf[:0] = handle.read(step)
    except OSError:
        return []
    text = bytes(buf).decode("utf-8", errors="replace")
    lines = text.splitlines()
    return lines[-want:]


def _gross_parse_line(line: str) -> dict | None:
    """Convierte una línea de gross.log en fila de tabla."""
    text = str(line or "").strip()
    if not text:
        return None
    parts = [p.strip() for p in text.split("|")]
    if len(parts) < 5:
        return None
    stamp = parts[0]
    status = parts[1].upper()
    item = ""
    length = ""
    qty = ""
    target = ""
    pieces_r = ""
    pieces_l = ""
    pending = ""
    tiempo = ""
    ct = ""
    for part in parts[2:]:
        token = part.strip()
        upper = token.upper()
        if upper.startswith("ITEM "):
            item = token[5:].strip()
        elif upper.startswith("LEN "):
            length = token[4:].strip()
        elif upper.startswith("QTY "):
            qty = token[4:].strip()
        elif upper.startswith("TARGET "):
            target = token[7:].strip()
        elif upper.startswith("R "):
            pieces_r = token[2:].strip()
        elif upper.startswith("L "):
            pieces_l = token[2:].strip()
        elif upper.startswith("PENDING "):
            pending = token[8:].strip()
        elif upper.startswith("SEC "):
            try:
                tiempo = _gross_format_duration(int(float(token[4:].strip())))
            except (TypeError, ValueError):
                tiempo = ""
        elif upper.startswith("TIME "):
            tiempo = token[5:].strip()
        elif upper.startswith("CT "):
            ct = token[3:].strip()
    if not tiempo:
        tiempo = "—"
    if not ct:
        ct = "—"
    if status.startswith("OPEN"):
        status_out = "OPEN"
    elif status.startswith("ABORT"):
        status_out = "ABORT"
    elif status.startswith("CLOSE"):
        status_out = "CLOSE"
    else:
        status_out = status
    qty_txt = qty or "—"
    if qty and target:
        qty_txt = f"{qty} / {target}"
    return {
        "fecha": stamp,
        "item": item or "—",
        "longitud": length or "—",
        "qty": qty_txt,
        "qty_produced": qty or "",
        "qty_target": target or "",
        "pieces_r": pieces_r or "",
        "pieces_l": pieces_l or "",
        "pending": pending or "",
        "status": status_out,
        "tiempo": tiempo,
        "ct": ct,
        "minutos": tiempo,
    }


def _gross_time_open() -> None:
    """OPEN del lote productivo (no paso a paso)."""
    if _CYCLE_CTRL.get("step_mode"):
        return
    item = str(
        _WORK_ORDER.get("item")
        or _MACHINE_STATE.get("numero_modelo")
        or ""
    ).strip()
    length = _WORK_ORDER.get("length_mm")
    if length is None:
        length = _MACHINE_STATE.get("longitud_modelo_mm")
    if length is None:
        length = _LOT.get("length_mm")
    try:
        length_n = float(length) if length is not None else None
        if length_n is not None and length_n == int(length_n):
            length_n = int(length_n)
    except (TypeError, ValueError):
        length_n = length
    qty = int(_LOT.get("qty_total") or _MACHINE_STATE.get("cantidad") or 0)
    when = datetime.now()
    _gross_save_open({
        "item": item,
        "length": length_n,
        "qty_open": qty,
        "opened": when.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    _gross_append(
        f"{_gross_stamp(when)} | OPEN  | ITEM {item or '—'} | LEN {length_n} | QTY {qty}"
    )


def _gross_format_hms(sec: int | float | None) -> str:
    try:
        total = max(0, int(sec))
    except (TypeError, ValueError):
        total = 0
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _gross_time_close(
    *,
    produced: int | None = None,
    kind: str = "CLOSE",
    snapshot: dict | None = None,
) -> None:
    """Cierra el lote abierto. CLOSE = terminado; ABORT = cancelado."""
    state = _gross_load_open()
    if not state:
        return
    kind_u = str(kind or "CLOSE").strip().upper()
    if kind_u not in ("CLOSE", "ABORT"):
        kind_u = "CLOSE"
    snap = snapshot if isinstance(snapshot, dict) else {}
    when = datetime.now()
    pieces_r = int(snap.get("pieces_r") if "pieces_r" in snap else (_LOT.get("pieces_r") or 0))
    pieces_l = int(snap.get("pieces_l") if "pieces_l" in snap else (_LOT.get("pieces_l") or 0))
    if produced is None:
        produced = int(snap.get("produced") if "produced" in snap else (pieces_r + pieces_l))
    try:
        target = int(snap.get("target") if "target" in snap else (state.get("qty_open") or 0))
    except (TypeError, ValueError):
        target = 0
    pending = snap.get("pending")
    if pending is None:
        pending = max(0, target - produced) if target else 0
    item = str(state.get("item") or "").strip() or "—"
    length = state.get("length")
    sec = 0
    try:
        opened = datetime.strptime(str(state.get("opened") or ""), "%Y-%m-%dT%H:%M:%S")
        sec = max(0, int((when - opened).total_seconds()))
    except (TypeError, ValueError):
        pass
    avg_ct = snap.get("ct")
    if avg_ct is None:
        avg_ct = (
            sum(_PROD_CADENCE_SAMPLES) / len(_PROD_CADENCE_SAMPLES)
            if _PROD_CADENCE_SAMPLES
            else None
        )
    if kind_u == "ABORT":
        try:
            ct_num = float(avg_ct) if avg_ct is not None else 0.0
        except (TypeError, ValueError):
            ct_num = 0.0
        ct_txt = f"{ct_num:.2f}" if ct_num > 0 else "—"
        _gross_append(
            f"{_gross_stamp(when)} | ABORT | ITEM {item} | LEN {length} | "
            f"QTY {produced} | TARGET {target} | R {pieces_r} | L {pieces_l} | "
            f"PENDING {pending} | TIME {_gross_format_hms(sec)} | CT {ct_txt}"
        )
    else:
        ct_txt = _gross_format_ct(avg_ct)
        _gross_append(
            f"{_gross_stamp(when)} | CLOSE | ITEM {item} | LEN {length} | "
            f"QTY {produced} | TIME {_gross_format_duration(sec)} | CT {ct_txt}"
        )
    _gross_save_open({})


def _load_modelos():
    """Sin catálogo local: la orden viene de la API o del trial develop."""
    return []


def _find_modelo(modelo_id: str):
    """Compat: ya no hay catálogo BOM. None salvo coincidencia con trial/orden activa."""
    mid = str(modelo_id or "").strip()
    if not mid:
        return None
    if mid == str(TRIAL_MODEL.get("item") or "").strip():
        color_name, color_hex = _resolve_bom_color(TRIAL_MODEL.get("color"))
        return {
            "modelo": mid,
            "desc": str(TRIAL_MODEL.get("desc") or ""),
            "longitud_mm": float(TRIAL_MODEL.get("longitud_mm") or 0) or None,
            "color": color_name,
            "color_hex": color_hex,
            "qty": int(TRIAL_MODEL.get("qty") or 0) or None,
        }
    if mid == str(_WORK_ORDER.get("item") or "").strip():
        color_name, color_hex = _resolve_bom_color(_WORK_ORDER.get("color"))
        return {
            "modelo": mid,
            "desc": str(_WORK_ORDER.get("desc") or ""),
            "longitud_mm": _WORK_ORDER.get("length_mm"),
            "color": color_name,
            "color_hex": color_hex,
            "qty": _WORK_ORDER.get("qty"),
        }
    return None


def _apply_modelo_selection(
    modelo_id: str,
    longitud_mm=None,
    desc: str | None = None,
    apply_qty: bool = False,
) -> tuple[bool, str]:
    """Aplica modelo/longitud al estado (API, trial o override manual)."""
    mid = str(modelo_id or "").strip()
    entry = _find_modelo(mid) if mid else None

    length = None
    if longitud_mm is not None and str(longitud_mm).strip() != "":
        try:
            length = float(longitud_mm)
        except (TypeError, ValueError):
            return False, "La longitud tiene que ser un número."
        if length <= 0:
            return False, "La longitud tiene que ser mayor que 0."

    if entry:
        if length is None:
            length = entry.get("longitud_mm")
        use_desc = desc if desc is not None else (entry.get("desc") or "")
        _MACHINE_STATE["numero_modelo"] = entry["modelo"]
        _MACHINE_STATE["modelo_desc"] = str(use_desc or "").strip()
        _MACHINE_STATE["longitud_modelo_mm"] = length
        _MACHINE_STATE["modelo_color"] = entry.get("color")
        _MOTION_DATA["modelo_id"] = entry["modelo"]
        _MOTION_DATA["target_length_mm"] = length
        if apply_qty and entry.get("qty") is not None:
            with _CYCLE_SPAWN_LOCK:
                if not (_LOT["active"] or _LOT["tray_wait"]):
                    _MACHINE_STATE["cantidad"] = int(entry["qty"])
        if _MOTION_CFG.get("data_fp") != _motion_data_fingerprint():
            _MOTION_CFG["data_fp"] = ""
        return True, ""

    if not mid and length is None:
        _MACHINE_STATE["numero_modelo"] = ""
        _MACHINE_STATE["modelo_desc"] = ""
        _MACHINE_STATE["longitud_modelo_mm"] = None
        _MACHINE_STATE["modelo_color"] = None
        _MOTION_DATA["modelo_id"] = ""
        _MOTION_DATA["target_length_mm"] = None
        _MOTION_CFG["data_fp"] = ""
        return True, ""

    if length is None:
        return False, "Falta la longitud del modelo."

    _MACHINE_STATE["numero_modelo"] = mid
    _MACHINE_STATE["modelo_desc"] = str(desc or "").strip()
    _MACHINE_STATE["longitud_modelo_mm"] = length
    _MACHINE_STATE["modelo_color"] = None
    _MOTION_DATA["modelo_id"] = mid or f"L{length:g}"
    _MOTION_DATA["target_length_mm"] = length
    if _MOTION_CFG.get("data_fp") != _motion_data_fingerprint():
        _MOTION_CFG["data_fp"] = ""
    return True, ""


def _load_cycle_params():
    params = dict(_DEFAULT_CYCLE_PARAMS)
    if not CYCLE_PATH.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CYCLE_PATH.write_text(
            json.dumps(params, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return params
    try:
        with CYCLE_PATH.open(encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, json.JSONDecodeError):
        return params
    if isinstance(raw, dict):
        for key in params:
            if key in raw:
                params[key] = raw[key]
        for key in _HMI_CYCLE_EXTRA_KEYS:
            if key in raw:
                params[key] = raw[key]
        # Migración: scrap fijo absoluto; trabajo = scrap + gap.
        if "deposit_scrap_mm" not in raw and "deposit_scrap_gap_mm" in raw:
            params["deposit_scrap_mm"] = _num(
                raw.get("deposit_scrap_gap_mm"), PURGE_DEPOSIT_MM
            )
        if "deposit_work_gap_mm" not in raw and "deposit_work_mm" in raw:
            old_work = _num(raw.get("deposit_work_mm"), 0.0)
            scrap = _num(params.get("deposit_scrap_mm"), PURGE_DEPOSIT_MM)
            # Si el valor viejo era absoluto y queda después del scrap, conviértelo a gap.
            if old_work > scrap:
                params["deposit_work_gap_mm"] = old_work - scrap
    params["deposit_max_travel_mm"] = float(LMGUIDE_MAX_TRAVEL_MM)
    params.pop("blower_ms_per_mm", None)
    params.pop("blower_ms_min", None)
    params.pop("ms_blower_delay", None)
    params.pop("tolerance_mm", None)
    params.pop("holder_before_cut", None)
    params.pop("encoder_before_cut", None)
    params.pop("deposit_scrap_gap_mm", None)
    params.pop("deposit_work_mm", None)
    return params


def _save_hmi_cycle_extras() -> None:
    """Cantidad, modelo y compensaciones R/L en cycle.json."""
    try:
        params = _load_cycle_params()
        comps = _cut_comp_params_of(params)
        params["cut_comp_mode"] = True
        params["cut_comp_dual_mm"] = comps["cut_comp_dual_mm"]
        params["cut_comp_r_mm"] = comps["cut_comp_r_mm"]
        params["cut_comp_l_mm"] = comps["cut_comp_l_mm"]
        params["cut_offset_mm"] = 0.0
        try:
            params["cantidad"] = max(1, int(_MACHINE_STATE.get("cantidad") or 1))
        except (TypeError, ValueError):
            params["cantidad"] = 1
        params["numero_modelo"] = str(_MACHINE_STATE.get("numero_modelo") or "").strip()
        params["modelo_desc"] = str(_MACHINE_STATE.get("modelo_desc") or "").strip()
        color_name, _color_hex = _resolve_bom_color(_MACHINE_STATE.get("modelo_color"))
        params["modelo_color"] = color_name
        length = _MACHINE_STATE.get("longitud_modelo_mm")
        try:
            params["longitud_modelo_mm"] = float(length) if length is not None else None
        except (TypeError, ValueError):
            params["longitud_modelo_mm"] = None
        params["app_mode"] = _app_mode()
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CYCLE_PATH.write_text(
            json.dumps(params, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def _hydrate_hmi_from_cycle() -> None:
    """Restaura pantalla principal desde cycle.json al arrancar app.py."""
    global _APP_MODE
    params = _load_cycle_params()
    saved_mode = str(params.get("app_mode") or "produccion").strip().lower()
    _APP_MODE = "develop" if saved_mode == "develop" else "produccion"
    try:
        qty = int(params.get("cantidad", 1))
    except (TypeError, ValueError):
        qty = 1
    _MACHINE_STATE["cantidad"] = max(1, qty)
    comps = _cut_comp_params_of(params)
    params["cut_comp_mode"] = True
    params["cut_comp_dual_mm"] = comps["cut_comp_dual_mm"]
    params["cut_comp_r_mm"] = comps["cut_comp_r_mm"]
    params["cut_comp_l_mm"] = comps["cut_comp_l_mm"]
    params["cut_offset_mm"] = 0.0
    _MACHINE_STATE["compensacion_medicion_mm"] = 0.0
    _MOTION_DATA["measure_comp_mm"] = 0.0
    if _is_develop():
        with _CYCLE_SPAWN_LOCK:
            _apply_trial_model_locked()
        return
    _apply_modelo_selection("", None)
    _MACHINE_STATE["cantidad"] = 1
    _work_order_clear_fields()
    _WORK_ORDER["status"] = "sin_orden"
    _WORK_ORDER["error"] = ""
    _WORK_ORDER["updated_at"] = None


def _cycle_step_meta(step_id: str):
    for i, step in enumerate(CYCLE_STEPS):
        if step["id"] == step_id:
            return i, step
    return -1, None


def _cycle_progress_pct(step_index: int) -> int:
    n = len(CYCLE_STEPS)
    if n <= 0:
        return 0
    return int(round(min(100, max(0, (step_index / n) * 100))))


def _lot_progress_pct(step_index: int | None = None) -> int:
    """Avance del lote por piezas R+L / qty_total. Fracción del paso actual si hay pieza en curso."""
    total = int(_LOT.get("qty_total") or 0)
    if total <= 0:
        total = int(_LOT.get("cycles_total") or 0) * _lot_piece_mult()
    if total <= 0:
        if step_index is not None:
            return _cycle_progress_pct(int(step_index))
        return 0
    done = _lot_pieces_done_total()
    if done >= total or _lot_targets_met():
        return 100
    frac = 0.0
    if (_LOT.get("active") or _LOT.get("tray_wait")) and step_index is not None:
        n = len(CYCLE_STEPS)
        if n > 0:
            credit_n = len(_lot_credit_sides_now())
            frac = min(1.0, max(0.0, float(step_index) / float(n))) * max(credit_n, 1)
    return int(round(min(100, max(0, ((done + frac) / total) * 100))))


def _push_event(texto: str, tipo: str = "info") -> None:
    """Desactivado: el panel operador solo muestra cycle.log.
    Si hace falta de nuevo un stream de avisos internos, reactivar aquí."""
    return


_ANDON_CALLS = frozenset({"materialista", "jefe", "tecnico"})
_ANDON_TERMINADO_S = 10.0


def _lote_terminado_active(machine: dict | None = None) -> bool:
    src = machine if isinstance(machine, dict) else _MACHINE_STATE
    until = float(src.get("lote_terminado_until") or 0)
    return until > 0 and time.time() < until


def _clear_lote_terminado_banner_if_due() -> bool:
    """Al apagarse el Andon (fin de ventana), quita el banner y limpia la orden."""
    clear_order = False
    with _STATE_LOCK:
        until = float(_MACHINE_STATE.get("lote_terminado_until") or 0)
        if until <= 0 or time.time() < until:
            return False
        _MACHINE_STATE["lote_terminado_until"] = 0
        if str(_MACHINE_STATE.get("estado_label") or "") == "Lote terminado":
            _MACHINE_STATE["estado_label"] = "En espera"
        msg = str(_MACHINE_STATE.get("mensaje") or "")
        if msg.startswith("Lote terminado"):
            _MACHINE_STATE["mensaje"] = ""
        if str(_WORK_ORDER.get("status") or "") == "terminada":
            clear_order = True
    if clear_order:
        _work_order_clear_visible(status="sin_orden")
        _LOT["pieces_r"] = 0
        _LOT["pieces_l"] = 0
        _LOT["qty_total"] = 0
        _LOT["cycles_done"] = 0
        _LOT["cycles_total"] = 0
        _LOT["target_r"] = 0
        _LOT["target_l"] = 0
        _MACHINE_STATE["progreso_pct"] = 0
    return True


def _andon_desired(machine: dict) -> str:
    """Estado torre Andon. Prioridad: error > materialista (E053..E055) > llamada > kanban > ciclo > idle."""
    code = str(machine.get("ciclo_error") or "").strip()
    call = str(machine.get("andon_call") or "").strip()
    rec = machine.get("recovery") if isinstance(machine.get("recovery"), dict) else {}
    recovery_open = bool(rec.get("active")) or bool(machine.get("post_error_purga"))
    codes = set(error_codes.codes_from_text(code)) or ({code.upper()} if code else set())
    material = (codes <= _MATERIAL_CODES) and (
        bool(codes) or (bool(rec.get("active")) and rec.get("kind") == "material")
    )

    if material:
        return "materialista"
    if code or machine.get("estado") == "error" or recovery_open:
        return "error"
    if call in _ANDON_CALLS:
        return call
    if _lote_terminado_active(machine):
        return "terminado"
    if machine.get("estado") == "running":
        return "trabajando"
    return "simple"


def _andon_publish_from_state() -> None:
    global _andon_state_sent, _andon_attempted
    if not _serial_port("andon"):
        return
    with _STATE_LOCK:
        desired = _andon_desired(_MACHINE_STATE)
    with _andon_serial_lock:
        if desired == _andon_state_sent or desired == _andon_attempted:
            return
        _andon_attempted = desired
    with _STATE_LOCK:
        mute_latched = bool(_MACHINE_STATE.get("andon_buzzer_muted"))
    lines = [_compact({"op": "set_state", "state": desired})]
    if mute_latched:
        lines.append(_compact({"op": "mute_buzzer", "on": True}))
    sent = _send_andon_serial(lines)
    accepted = False
    if sent.get("sent"):
        for raw in sent.get("replies") or []:
            try:
                msg = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            if (
                msg.get("op") == "set_state"
                and msg.get("ok") is True
                and msg.get("state") == desired
            ):
                accepted = True
                break
    if accepted:
        _andon_state_sent = desired
        return
    _push_event(error_codes.format_message("E072"), "error")


def _andon_call_toggle(name: str) -> str:
    """Activa o apaga una llamada Andon. Devuelve el valor latched."""
    name = str(name or "").strip().lower()
    if name not in _ANDON_CALLS:
        with _STATE_LOCK:
            return str(_MACHINE_STATE.get("andon_call") or "")
    with _STATE_LOCK:
        cur = str(_MACHINE_STATE.get("andon_call") or "")
        nxt = "" if cur == name else name
        _MACHINE_STATE["andon_call"] = nxt
    global _andon_state_sent, _andon_attempted
    with _andon_serial_lock:
        _andon_state_sent = ""
        _andon_attempted = ""
    _andon_publish_from_state()
    return nxt


def _andon_mute_buzzer_toggle() -> bool:
    """Silencia o reactiva el buzzer del MCU Andon. Devuelve muted latched."""
    if not _serial_port("andon"):
        raise RuntimeError(error_codes.format_message("E070"))
    with _STATE_LOCK:
        muted = not bool(_MACHINE_STATE.get("andon_buzzer_muted"))
        _MACHINE_STATE["andon_buzzer_muted"] = muted
    sent = _send_andon_serial([_compact({"op": "mute_buzzer", "on": muted})])
    accepted = False
    if sent.get("sent"):
        for raw in sent.get("replies") or []:
            try:
                msg = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            if msg.get("op") == "mute_buzzer" and msg.get("ok") is True:
                accepted = True
                if "buzzer_muted" in msg:
                    muted = bool(msg.get("buzzer_muted"))
                    with _STATE_LOCK:
                        _MACHINE_STATE["andon_buzzer_muted"] = muted
                break
    if not accepted:
        with _STATE_LOCK:
            _MACHINE_STATE["andon_buzzer_muted"] = not muted
        raise RuntimeError(error_codes.format_message("E072"))
    return muted


def _public_machine_state() -> dict:
    if _clear_lote_terminado_banner_if_due():
        _andon_publish_from_state()
    estimado_s, corriendo_s = _lot_times_now()
    prod_lines, prod_rev = _prod_ui_snapshot()
    with _STATE_LOCK:
        state = dict(_MACHINE_STATE)
        state["checklist"] = dict(_MACHINE_STATE.get("checklist") or {})
        state["prod_log"] = prod_lines
        state["prod_log_rev"] = prod_rev
        state["ciclo_feed"] = dict(_MACHINE_STATE.get("ciclo_feed") or {})
        state["charola_llena"] = bool(_LOT["tray_wait"])
        state["charola_ciclos"] = int(_LOT["deposits_per_tray"] or 0) if _LOT["tray_wait"] else 0
        state["lote_batch_size"] = int(_LOT.get("batch_size") or 0)
        state["lote_activo"] = bool(_LOT["active"] or _LOT["tray_wait"])
        state["lote_terminado"] = _lote_terminado_active(state)
        done_c = int(_LOT["cycles_done"] or 0)
        total_c = int(_LOT["cycles_total"] or 0)
        state["lote_ciclos_hechos"] = done_c
        state["lote_ciclos_total"] = total_c
        state["lote_lados"] = _LOT["sides"]
        state["lote_cycle_sides"] = _lot_cycle_sides_now() if _LOT.get("active") else _LOT.get("sides")
        ready_mask = _sides_ready_mask()
        state["side_ready_r"] = _side_ready("R")
        state["side_ready_l"] = _side_ready("L")
        state["side_ready_mask"] = ready_mask
        state["both_empty_lock"] = bool(_SIDE_READY.get("both_empty_lock"))
        state["poco_material"] = ready_mask in ("R", "L")
        single_side = ""
        if ready_mask in ("R", "L"):
            cyc = str(
                _LOT.get("cycle_sides") if _LOT.get("active") else ready_mask
            ).strip().upper()
            if cyc in ("R", "L"):
                single_side = cyc
            else:
                single_side = ready_mask
        state["single_side_active"] = single_side
        catchup = _lot_catchup_side()
        state["catchup_side"] = catchup
        state["catchup_notice"] = _lot_catchup_notice(catchup) if catchup else ""
        state["sin_material"] = ready_mask == "" and (
            bool(_LOT.get("active") or _LOT.get("tray_wait") or state.get("ciclo_en_curso"))
            or bool(_SIDE_READY.get("both_empty_lock"))
            or (not _SIDE_READY.get("R") and not _SIDE_READY.get("L"))
        )
        state["piezas_r"] = int(_LOT.get("pieces_r") or 0)
        state["piezas_l"] = int(_LOT.get("pieces_l") or 0)
        state["ciclos_mant_r"] = int(_MACHINE_STATE.get("ciclos_mant_r") or 0)
        state["ciclos_mant_l"] = int(_MACHINE_STATE.get("ciclos_mant_l") or 0)
        state["piezas_target_r"] = int(_LOT.get("target_r") or 0)
        state["piezas_target_l"] = int(_LOT.get("target_l") or 0)
        qty_total = int(_LOT.get("qty_total") or 0)
        lote_vivo = bool(_LOT["active"] or _LOT["tray_wait"])
        pieces_done = _lot_pieces_done_total()
        lote_terminado = (
            (not lote_vivo)
            and qty_total > 0
            and pieces_done >= qty_total
            and int(_LOT.get("pieces_r") or 0) >= int(_LOT.get("target_r") or 0)
            and int(_LOT.get("pieces_l") or 0) >= int(_LOT.get("target_l") or 0)
        )
        if lote_vivo or lote_terminado:
            state["piezas_producidas"] = pieces_done
            state["piezas_total"] = qty_total or int(state.get("cantidad") or 0)
        else:
            state["piezas_producidas"] = 0
            state["piezas_total"] = int(state.get("cantidad") or 0)
        if qty_total > 0 or total_c > 0:
            state["progreso_pct"] = _lot_progress_pct(state.get("ciclo_paso_indice"))
        if estimado_s is not None:
            state["tiempo_estimado_s"] = estimado_s
        elif lote_terminado:
            state["tiempo_estimado_s"] = 0
        elif not (lote_vivo or state.get("ciclo_en_curso")):
            state["tiempo_estimado_s"] = None
        if lote_vivo or state.get("ciclo_en_curso"):
            state["tiempo_corriendo_s"] = corriendo_s
        params = _load_cycle_params()
        params = dict(params)
        comps = _cut_comp_params_of(params)
        state["feed_sides"] = _feed_sides_of(params)
        state["checklist_dual"] = _checklist_dual_active()
        state["cut_comp_mode"] = True
        state["cut_comp_dual_mm"] = comps["cut_comp_dual_mm"]
        state["cut_comp_r_mm"] = comps["cut_comp_r_mm"]
        state["cut_comp_l_mm"] = comps["cut_comp_l_mm"]
        length = _num(state.get("longitud_modelo_mm"), 0.0)
        if length > 0:
            plan = _build_cut_plan(length, params, "LR" if state["checklist_dual"] else state["feed_sides"])
            dual = float(comps["cut_comp_dual_mm"])
            state["cut_base_mm"] = plan["base_mm"]
            state["cut_mm_r"] = plan["base_mm"] + dual + comps["cut_comp_r_mm"]
            state["cut_mm_l"] = plan["base_mm"] + dual + comps["cut_comp_l_mm"]
            state["cut_mm_last"] = plan["last_mm"]
            state["cut_comp_sequential"] = bool(plan["sequential"])
        else:
            state["cut_base_mm"] = None
            state["cut_mm_r"] = None
            state["cut_mm_l"] = None
            state["cut_mm_last"] = None
            state["cut_comp_sequential"] = False
        state["ciclo_paso_a_paso"] = bool(_CYCLE_CTRL.get("step_mode"))
        state["stop_epoch"] = _CYCLE_CTRL.get("stop_epoch", 0)
        state["process_session"] = _PROCESS_SESSION
        state["recovery"] = dict(_MACHINE_STATE.get("recovery") or _recovery_blank())
        act = _MACHINE_STATE.get("actuators") or {}
        state["actuators"] = {
            "state": str(act.get("state") or "offline"),
            "stage": str(act.get("stage") or ""),
        }
    if state.get("rutina") == "purga":
        state["purga_sides"] = _purga_sides_mask()
    else:
        state["purga_sides"] = ""
    state["checklist_log"] = _checklist_log_read()
    state["checklist_meta"] = {
        "holgura_ref": CHECKLIST_HOLGURA_REF,
        "holgura_limit_cm": CHECKLIST_HOLGURA_LIMIT_CM,
        "piezas_mm": CHECKLIST_PIEZAS_MM,
        "piezas_tol_mm": CHECKLIST_PIEZAS_TOL_MM,
        "max_cycles": CHECKLIST_MAX_CYCLES,
        "pasos": 6,
    }
    state["mantenimiento_log"] = _mant_log_read()
    state["error_history"] = _error_hist_read()
    state["error_counts"] = _error_counts_read()
    state["prefeeder"] = _prefeeder_public_summary()
    state["plc_outputs"] = _plc_mirror_public()
    color_name, color_hex = _resolve_bom_color(state.get("modelo_color"))
    state["modelo_color"] = color_name
    state["modelo_color_hex"] = color_hex
    state["orden"] = _work_order_public()
    state["app_mode"] = _app_mode()
    return state


def _set_machine_ui(
    *,
    estado=None,
    estado_label=None,
    mensaje=None,
    step_id=None,
    step_index=None,
    paralelo_id=None,
    en_curso=None,
    ciclo_error=None,
    progreso_pct=None,
    tiempo_corriendo_s=None,
    tiempo_ciclo_s=None,
    feed=None,
    publish_andon=True,
) -> None:
    with _STATE_LOCK:
        if estado is not None:
            _MACHINE_STATE["estado"] = estado
        if estado_label is not None:
            _MACHINE_STATE["estado_label"] = estado_label
        if mensaje is not None:
            _MACHINE_STATE["mensaje"] = mensaje
        if step_id is not None:
            _MACHINE_STATE["ciclo_paso_id"] = step_id
            _, meta = _cycle_step_meta(step_id)
            _MACHINE_STATE["ciclo_paso_label"] = meta["label"] if meta else step_id
        if step_index is not None:
            _MACHINE_STATE["ciclo_paso_indice"] = step_index
            if progreso_pct is None:
                if int(_LOT.get("cycles_total") or 0) > 0:
                    _MACHINE_STATE["progreso_pct"] = _lot_progress_pct(step_index)
                else:
                    _MACHINE_STATE["progreso_pct"] = _cycle_progress_pct(step_index)
        if paralelo_id is not None:
            _MACHINE_STATE["ciclo_paralelo_id"] = paralelo_id
        if progreso_pct is not None:
            _MACHINE_STATE["progreso_pct"] = progreso_pct
        if en_curso is not None:
            _MACHINE_STATE["ciclo_en_curso"] = en_curso
        if ciclo_error is not None:
            _MACHINE_STATE["ciclo_error"] = ciclo_error
        if tiempo_corriendo_s is not None:
            _MACHINE_STATE["tiempo_corriendo_s"] = tiempo_corriendo_s
        if tiempo_ciclo_s is not None:
            _MACHINE_STATE["tiempo_ciclo_s"] = tiempo_ciclo_s
        if feed is not None:
            _MACHINE_STATE["ciclo_feed"] = feed
    if publish_andon:
        _andon_publish_from_state()


def _cycle_should_stop() -> bool:
    return _CYCLE_CTRL["stop"].is_set()


def _cycle_error_active() -> bool:
    """Error de ciclo latched. Sigue activo aunque el hilo ya haya muerto tras el fallo."""
    with _STATE_LOCK:
        has_err = bool(str(_MACHINE_STATE.get("ciclo_error") or "").strip())
        en_curso = bool(_MACHINE_STATE.get("ciclo_en_curso"))
    if not has_err:
        return False
    return en_curso or bool(_LOT.get("active") or _LOT.get("tray_wait")) or _cycle_thread_alive()


def _lot_piece_mult(sides: str | None = None) -> int:
    s = (sides if sides is not None else _LOT.get("sides") or "R").upper()
    return 2 if s in ("LR", "RL", "BOTH", "AMBOS") else 1


def _lot_avg_cycle_s() -> float | None:
    if _PROD_CADENCE_SAMPLES:
        return sum(_PROD_CADENCE_SAMPLES) / len(_PROD_CADENCE_SAMPLES)
    if _LAST_PIECE_S and _LAST_PIECE_S > 0:
        return float(_LAST_PIECE_S)
    return None


def _lot_times_now() -> tuple[float | None, float]:
    """(tiempo_estimado_s restante del lote, tiempo_corriendo_s del lote o de la pieza)."""
    now = time.time()
    with _STATE_LOCK:
        estado = _MACHINE_STATE.get("estado")
        en_curso = bool(_MACHINE_STATE.get("ciclo_en_curso"))
        frozen = float(_MACHINE_STATE.get("tiempo_corriendo_s") or 0)
    lote_vivo = bool(_LOT.get("active") or _LOT.get("tray_wait"))
    corriendo = 0.0
    if lote_vivo and _LOT_T0 is not None:
        corriendo = max(0.0, now - _LOT_T0)
    elif en_curso:
        if estado in ("paused", "error"):
            if _PIECE_TICK0 is not None and frozen <= 0:
                corriendo = max(0.0, now - _PIECE_TICK0)
            else:
                corriendo = max(0.0, frozen)
        elif _PIECE_TICK0 is not None:
            corriendo = max(0.0, now - _PIECE_TICK0)
    estimado = None
    if lote_vivo:
        done = _lot_pieces_done_total()
        qty = int(_LOT.get("qty_total") or 0)
        need_r = max(0, int(_LOT.get("target_r") or 0) - int(_LOT.get("pieces_r") or 0))
        need_l = max(0, int(_LOT.get("target_l") or 0) - int(_LOT.get("pieces_l") or 0))
        remaining_pcs = max(0, qty - done) if qty > 0 else (need_r + need_l)
        if remaining_pcs <= 0 or (need_r <= 0 and need_l <= 0):
            estimado = 0.0
        else:
            avg = _lot_avg_cycle_s()
            if avg is not None and avg > 0:
                mult = max(1, _lot_piece_mult())
                piece_s = avg / float(mult)
                estimado = remaining_pcs * piece_s
    return (
        round(estimado, 1) if estimado is not None else None,
        round(corriendo, 1),
    )


def _cycle_worker_is_current(gen: int) -> bool:
    """False si este hilo ya no es el worker oficial (Stop / nuevo Start / huérfano)."""
    return int(_CYCLE_CTRL.get("gen") or 0) == int(gen)


def _cycle_should_abort() -> bool:
    if _cycle_should_stop() or _cycle_error_active():
        return True
    my_gen = getattr(_CYCLE_WORKER_TLS, "gen", None)
    if my_gen is not None and not _cycle_worker_is_current(my_gen):
        return True
    return False


def _serial_wait_abort() -> bool:
    """Aborto de espera serial: Detener, error nuevo o ciclo. Park autorizado no corta a 400 ms."""
    if _cycle_should_stop():
        return True
    routine = _ROUTINE.get("thread")
    in_routine = routine is threading.current_thread()
    if in_routine and _ROUTINE["stop"].is_set():
        return True
    rec = _recovery_get()
    if in_routine and rec.get("active") and rec.get("kind") == "material":
        code = str(_MACHINE_STATE.get("ciclo_error") or "").strip().upper()
        if code and code not in _MATERIAL_CODES:
            return True
        return False
    return _cycle_should_abort()


def _cycle_motion_halt_for_error() -> None:
    """Para Motion y blower. No toca pinzas: si hay pieza sujeta, se retiene."""
    if _serial_port("motion"):
        _send_motion_urgent(
            ['{"op":"feeder_stop"}', '{"op":"lmguide_stop"}', '{"op":"blower_off"}']
        )


def _gripper_holding_set(holding: bool) -> None:
    global _GRIPPER_HOLDING
    _GRIPPER_HOLDING = bool(holding)


def _gripper_holding() -> bool:
    return bool(_GRIPPER_HOLDING)


def _cycle_thread_alive() -> bool:
    thread = _CYCLE_CTRL["thread"]
    return thread is not None and thread.is_alive()


def _cycle_spawn_worker(start_index: int, *, locked: bool = False) -> tuple[bool, str]:
    """Arranca exactamente un worker. Rechaza si ya hay uno vivo."""

    def _do() -> tuple[bool, str]:
        if _cycle_thread_alive():
            return False, "Hay un ciclo en ejecución."
        _CYCLE_CTRL["gen"] = int(_CYCLE_CTRL.get("gen") or 0) + 1
        gen = int(_CYCLE_CTRL["gen"])
        th = threading.Thread(
            target=_cycle_worker,
            args=(start_index, gen),
            daemon=True,
            name=f"cycle-worker-{gen}",
        )
        _CYCLE_CTRL["thread"] = th
        th.start()
        return True, ""

    if locked:
        return _do()
    with _CYCLE_SPAWN_LOCK:
        return _do()


def _motion_owner_busy() -> str:
    cycle = _CYCLE_CTRL["thread"]
    if cycle is not None and cycle.is_alive():
        return "Hay un ciclo en ejecución."
    routine = _ROUTINE["thread"]
    if routine is not None and routine.is_alive():
        return "Hay una rutina en curso."
    return ""


def _cycle_wait_if_paused() -> bool:
    """True si hay Stop brusco o error de ciclo (abortar de inmediato)."""
    return _cycle_should_abort()


def _cycle_sleep_ms(ms: int) -> bool:
    """True si se completó la espera; False si hubo Stop o error."""
    deadline = time.time() + (max(0, int(ms)) / 1000.0)
    while time.time() < deadline:
        if _cycle_wait_if_paused():
            return False
        time.sleep(0.02)
    return not _cycle_should_abort()


def _cycle_gripper_off_overlap_wait(params: dict) -> bool:
    """Depósito: manda gripper OFF y cuenta ms_after_grip_release en paralelo.

    PLC con settle_ms=0 (ack al aplicar GPIO). El orquestador no bloquea el
    paso 8 a esa confirmación: cuenta el tiempo de UI y sigue. Si el ack llega
    en falso durante la espera, aborta antes de home.
    """
    wait_ms = int(params["ms_after_grip_release"])
    box: dict = {"done": False, "ok": False, "code": None}
    worker_gen = getattr(_CYCLE_WORKER_TLS, "gen", None)

    def run() -> None:
        if worker_gen is not None:
            _CYCLE_WORKER_TLS.gen = worker_gen
        ok_g, code_g = _plc_accept_valve(
            _cycle_plc_send(
                {
                    "op": "valve",
                    "name": "gripper",
                    "on": False,
                    "settle_ms": 0,
                }
            ),
            {"gripper": False},
        )
        box["ok"] = bool(ok_g)
        box["code"] = code_g
        box["done"] = True

    threading.Thread(target=run, daemon=True).start()
    if not _cycle_sleep_ms(wait_ms):
        return False
    if box["done"] and not box["ok"]:
        if box["code"]:
            _cycle_fail(box["code"])
        if _cycle_should_stop():
            _overlap_reset()
        return False
    return True


def _cycle_plc_send(payload: dict):
    return _plc_send_payload(payload, push_log=True)


def _cycle_motion_send(
    payload: dict, timeout_s: float = _MOTION_SIMPLE_CMD_TIMEOUT_S, inject=None, on_line=None
):
    line = _compact(payload)
    sent = _send_motion_serial(
        [line], line_timeout_s=timeout_s, inject=inject, on_line=on_line
    )
    sent["last_payload"] = payload
    if sent.get("sent"):
        _push_event(f"[Motion] {line}")
    else:
        sent["code"] = "E043" if _serial_port("motion") else "E041"
        _push_event(error_codes.format_message(sent["code"]), "error")
    return sent


def _lm_alarm_from_msg(msg: dict | None) -> int:
    """Código ASDA P0.001 si el reply reporta alarma; 0 si no."""
    if not isinstance(msg, dict):
        return 0
    try:
        alarm = int(msg.get("alarm") or 0)
    except (TypeError, ValueError):
        alarm = 0
    if alarm:
        return alarm
    if str(msg.get("error") or "") == "lmguide_alarm":
        return 1
    return 0


def _lm_position_fail_code(msg: dict | None) -> str:
    """E047 si el drive reportó alarma; E044 si solo falló la confirmación de posición."""
    return "E047" if _lm_alarm_from_msg(msg) else "E044"


def _lmguide_alarm_reset_now() -> tuple[bool, str]:
    """ARST del drive (P0.001=0). True solo si el ack ok y alarm restante = 0."""
    if not _serial_port("motion"):
        return False, error_codes.format_message("E041")
    sent = _cycle_motion_send({"op": "lmguide_alarm_reset"}, timeout_s=2.0)
    if not sent.get("sent"):
        return False, error_codes.format_message(str(sent.get("code") or "E043"))
    msg = _motion_reply_op(sent, "lmguide_alarm_reset") or {}
    if not bool(msg.get("ok", False)):
        return False, error_codes.format_message("E047")
    if _lm_alarm_from_msg(msg):
        return False, (
            "Alarma del LM Guide sigue activa. "
            "Revisa el drive y vuelve a pulsar Reset."
        )
    return True, ""


def _sent_lm_alarm_msg(sent: dict, op: str) -> dict | None:
    """Respuesta LM con alarma de drive, si el reply real la reporta."""
    if op not in ("lmguide_move", "lmguide_home", "release_part"):
        return None
    if not sent.get("sent"):
        return None
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(msg, dict) or msg.get("op") != op:
            continue
        if op == "lmguide_move":
            payload = sent.get("last_payload") or {}
            if payload.get("move_id") is not None:
                try:
                    want_puu = (
                        int(payload.get("puu"))
                        if payload.get("puu") is not None
                        else None
                    )
                except (TypeError, ValueError):
                    want_puu = None
                if not _lm_reply_matches(msg, int(payload.get("move_id")), want_puu):
                    continue
        if _lm_alarm_from_msg(msg):
            return msg
    return None


def _serial_reply_ok(sent: dict, op: str, fallback: str) -> bool:
    """True si hubo envío y la última respuesta JSON con ese op tiene ok (por defecto True)."""
    if _cycle_error_active():
        existing = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
        if _material_error_code(existing) and _sent_lm_alarm_msg(sent, op):
            alarm = _lm_alarm_from_msg(_sent_lm_alarm_msg(sent, op))
            if alarm:
                _push_event(f"E047 LM Guide alarm ASDA=0x{alarm:04X}", "error")
            _cycle_fail("E047")
        return False
    if not sent.get("sent"):
        if sent.get("busy"):
            return False
        _cycle_fail(sent.get("code") or fallback)
        return False
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") == op:
            if op == "lmguide_move":
                payload = sent.get("last_payload") or {}
                if payload.get("move_id") is not None:
                    try:
                        want_puu = (
                            int(payload.get("puu"))
                            if payload.get("puu") is not None
                            else None
                        )
                    except (TypeError, ValueError):
                        want_puu = None
                    if not _lm_reply_matches(msg, int(payload.get("move_id")), want_puu):
                        continue
            if not bool(msg.get("ok", True)):
                if op in ("lmguide_move", "lmguide_home", "release_part"):
                    fail = _lm_position_fail_code(msg)
                    alarm = _lm_alarm_from_msg(msg)
                    if alarm:
                        _push_event(f"E047 LM Guide alarm ASDA=0x{alarm:04X}", "error")
                    _cycle_fail(fail)
                elif op in ("set_tune", "set_data"):
                    _cycle_fail("E044")
                else:
                    _cycle_fail(fallback)
                return False
            if op == "lmguide_move":
                _lm_note_move_reply(msg)
            elif op == "release_part" and msg.get("lm_homed") is True:
                _lm_note_mm(0.0)
            return True
    if _cycle_should_abort():
        return False
    _cycle_fail(fallback)
    return False


def _motion_status_get() -> dict | None:
    sent = _send_motion_serial(
        ['{"op":"status"}'],
        line_timeout_s=_MOTION_STATUS_TIMEOUT_S,
        reply_until_op="status",
    )
    if not sent.get("sent"):
        return None
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(msg, dict) and msg.get("op") == "status":
            _side_note_motion_material(msg)
            return msg
    return None


def _motion_ready_for_cycle() -> tuple[bool, str]:
    status = _motion_status_get()
    if status is None:
        return False, error_codes.format_message("E043")
    if status.get("safety") is True:
        return False, error_codes.format_message("E039")
    if status.get("feeder_r_ready") is not True or status.get("feeder_l_ready") is not True:
        return False, error_codes.format_message("E032")
    _actuators_sync_from_motion_status(status)
    return True, ""


def _motion_cmd_serial_ok(sent: dict, fallback: str) -> bool:
    op = str((sent.get("last_payload") or {}).get("op") or "")
    if not op:
        return _sent_ok(sent, fallback)
    return _serial_reply_ok(sent, op, fallback)


def _sent_ok(sent: dict, fallback: str) -> bool:
    if sent.get("sent"):
        return True
    _cycle_fail(sent.get("code") or fallback)
    return False


def _cycle_enter_step(step_id: str, step_index: int) -> None:
    labels = {
        "1": ("running", "Ciclo en marcha", "Secuencia automática iniciada."),
        "2": ("running", "Ciclo en marcha", "Activando holder y encoder."),
        "3": ("running", "Ciclo en marcha", "Alimentación L/R — láser."),
        "4": ("running", "Ciclo en marcha", "Pinzas y antes de jalar."),
        "5": ("running", "Ciclo en marcha", "LM Guide hacia corte."),
        "6": ("running", "Ciclo en marcha", "Corte neumático R/L."),
        "7": ("running", "Ciclo en marcha", "Descarga de pieza."),
        "8": ("running", "Ciclo en marcha", "Regreso a home y blower."),
    }
    estado, elabel, msg = labels.get(step_id, ("running", "Ciclo en marcha", step_id))
    msg = _cycle_piece_prefix() + msg
    global _STEP4_CLOSES
    if step_id == "4" and _STEP4_CLOSES:
        _STEP4_CLOSES = False
        msg = _cycle_piece_prefix() + "Home con pinzas abiertas. Cierra pinzas y sigue."
    elif step_id == "8" and _OVERLAP["feed_done"] and _LOT["active"]:
        msg = _cycle_piece_prefix() + "Pasos 1 a 3 listos. Esperando home con pinzas abiertas para cerrar."
    if step_id == "8" and _OVERLAP["on"] and not _OVERLAP["feed_done"] and _LOT["active"]:
        nxt = int(_LOT["cycles_done"]) + 2
        total = int(_LOT["cycles_total"])
        msg = msg + f" Ciclo {nxt} de {total} alimenta en paralelo."
    with _STATE_LOCK:
        keep_error = bool(str(_MACHINE_STATE.get("ciclo_error") or "").strip())
        err_estado = _MACHINE_STATE.get("estado") == "error"
    if keep_error:
        _set_machine_ui(
            step_id=step_id,
            step_index=step_index,
            en_curso=True,
            estado="error" if err_estado or keep_error else estado,
            estado_label="Error",
        )
        return
    _set_machine_ui(
        estado=estado,
        estado_label=elabel,
        mensaje=msg,
        step_id=step_id,
        step_index=step_index,
        en_curso=True,
        ciclo_error="",
    )


def _cycle_fail(code: str, *, mensaje: str | None = None, **fmt) -> None:
    msg = mensaje if mensaje is not None else error_codes.format_message(code, **fmt)
    with _STATE_LOCK:
        in_error = _MACHINE_STATE.get("estado") == "error"
        existing_code = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
        had_code = bool(existing_code)
        rec_now = _MACHINE_STATE.get("recovery") or {}
        recovering = bool(
            (isinstance(rec_now, dict) and rec_now.get("active"))
            or _MACHINE_STATE.get("post_error_purga")
        )
        locked = in_error or had_code or recovering
        was_en_curso = bool(_MACHINE_STATE.get("ciclo_en_curso"))
        need_recovery = had_code and not bool(
            isinstance(rec_now, dict) and rec_now.get("active")
        )
        if locked:
            park_codes = error_codes.codes_from_text(msg) or [code]
            if had_code and not in_error and not recovering:
                _MACHINE_STATE["estado"] = "error"
                _MACHINE_STATE["estado_label"] = "Error"
                _MACHINE_STATE["ciclo_en_curso"] = True
            keep_existing = existing_code
        else:
            park_codes = []
            _RESET_SECONDARY_FAULTS.clear()
            keep_lot = bool(_LOT.get("active") or _LOT.get("tray_wait") or was_en_curso)
            freeze_s = None
            if keep_lot and _PIECE_TICK0 is not None:
                freeze_s = round(max(0.0, time.time() - _PIECE_TICK0), 1)
            _MACHINE_STATE["post_error_purga"] = str(code).strip().upper() != "E047"
            _MACHINE_STATE["estado"] = "error"
            _MACHINE_STATE["estado_label"] = "Error"
            _MACHINE_STATE["mensaje"] = msg
            _MACHINE_STATE["ciclo_en_curso"] = True if keep_lot else was_en_curso
            _MACHINE_STATE["ciclo_error"] = code
            if freeze_s is not None:
                _MACHINE_STATE["tiempo_corriendo_s"] = freeze_s
            keep_existing = ""
    if park_codes:
        _park_secondary_fault(*park_codes, mensaje=msg)
    _andon_publish_from_state()
    if locked:
        if need_recovery:
            fixed = msg
            try:
                if keep_existing:
                    fixed = error_codes.format_message(keep_existing)
            except Exception:
                fixed = msg
            _recovery_begin(keep_existing or code, fixed)
        return
    _push_event(msg, "error")
    _cadence_mark_interrupted()
    _feed_prime_clear()
    _recovery_begin(code, msg)
    if _MACHINE_STATE.get("ciclo_en_curso") or _cycle_thread_alive():
        try:
            _prod_log_error(code, msg)
        except Exception:
            pass
    else:
        try:
            _op_ui_write(f"ERROR: {msg}")
        except Exception:
            pass
    _lm_confirm_invalidate()
    _cycle_motion_halt_for_error()
    if _gripper_holding():
        _push_event(
            "Pinzas retenidas — pieza sujeta hasta Reset o Posición inicial.",
            "warn",
        )
    if _OVERLAP.get("on"):
        _OVERLAP["feed_error"] = True
    if _prefeeder_required() and (
        _MACHINE_STATE.get("ciclo_en_curso")
        or _MACHINE_STATE.get("estado") in ("running", "error")
    ):
        _prefeeder_process_halt_async(keep_recovery=_prefeeder_keep_recovery_now())


def _cycle_latch_reset() -> None:
    """Limpia enclavamientos. No borra una posición de corte aún confirmada."""
    _gripper_holding_set(False)
    with _STATE_LOCK:
        for key in _CYCLE_LATCH:
            _CYCLE_LATCH[key] = False


def _cycle_latch_after_completed_index(completed_idx: int) -> None:
    """Reconstruye interlocks según pasos ya terminados (índice en CYCLE_STEPS, -1 = ninguno)."""
    _cycle_latch_reset()
    if completed_idx >= 1:
        _CYCLE_LATCH["holder_encoder_active"] = True
    if completed_idx >= 2:
        _CYCLE_LATCH["feed_validated"] = True
    if completed_idx >= 3:
        # Paso 4: pinzas ON
        _CYCLE_LATCH["holder_encoder_active"] = False
        _CYCLE_LATCH["gripper_active"] = True
    if completed_idx >= 4:
        _CYCLE_LATCH["lm_at_cut"] = True
    if completed_idx >= 5:
        _CYCLE_LATCH["holder_encoder_active"] = True
        _CYCLE_LATCH["cut_done"] = True
    if completed_idx >= 6:
        _CYCLE_LATCH["discharge_done"] = True


def _cycle_assert_preconditions(step_index: int) -> bool:
    """False → pausa con error; no avanzar sin la secuencia lógica previa."""
    _cycle_latch_after_completed_index(step_index - 1)
    step_id = CYCLE_STEPS[step_index]["id"]

    if step_id == "3":
        if not _CYCLE_LATCH["holder_encoder_active"]:
            _cycle_fail("E001")
            return False
        ok_hw, code = _plc_mirror_check({"holder": True, "encoder": True})
        if not ok_hw:
            if code:
                _cycle_fail(code)
            return False

    if step_id == "4":
        if not _CYCLE_LATCH["feed_validated"]:
            _cycle_fail("E002")
            return False

    if step_id == "5":
        # Paso 4: pinzas ON / holder+encoder OFF
        if not _CYCLE_LATCH["gripper_active"]:
            _cycle_fail("E003")
            return False
        ok_hw, code = _plc_mirror_check(
            {"gripper": True, "holder": False, "encoder": False}
        )
        if not ok_hw:
            if code:
                _cycle_fail(code)
            return False

    if step_id == "6":
        if not _CYCLE_LATCH["lm_at_cut"]:
            _cycle_fail("E004")
            return False

    if step_id == "7":
        if not _CYCLE_LATCH["cut_done"]:
            _cycle_fail("E005")
            return False

    if step_id == "8":
        if not _CYCLE_LATCH["discharge_done"]:
            _cycle_fail("E006")
            return False

    return True


def _cycle_latch_mark_step_done(step_index: int) -> None:
    _cycle_latch_after_completed_index(step_index)


_LASER_LOG_PENDING: list[str] = []
# Cierre de pieza en lote: un Feed por lado y pieza (FIFO; el solape queda para la siguiente).
_PROD_FEED_QUEUE: dict[str, list[str]] = {"R": [], "L": []}
_PROD_CUT_LINES: dict[str, str] = {}
# Lados ya encolados en la ronda de feed actual (evita hueco y duplicado FIFO).
_PROD_FEED_SIDES_ROUND: set[str] = set()


def _prod_begin_feed_log_round() -> None:
    """Nueva ronda de Feed: limpia marcas de lados ya registrados."""
    _PROD_FEED_SIDES_ROUND.clear()


def _prod_clear_piece_close_buffers() -> None:
    global _PROD_COMPLETE_PENDING
    _PROD_FEED_QUEUE["R"].clear()
    _PROD_FEED_QUEUE["L"].clear()
    _PROD_CUT_LINES.clear()
    _PROD_FEED_SIDES_ROUND.clear()
    _PROD_COMPLETE_PENDING = None


def _format_feed_stage_side_line(side: str, block) -> str | None:
    """Línea Feed legible desde bloque R/L de feed_stage o _PIECE_FEED."""
    if not isinstance(block, dict):
        return None
    side_u = str(side or "?").upper()
    enc_delta = block.get("enc_delta")
    servo_delta = block.get("servo_delta")
    laser_on = block.get("laser") is True
    enc_txt = (
        f"OM Δ={int(enc_delta)}"
        if isinstance(enc_delta, (int, float))
        else "OM n/d"
    )
    servo_txt = (
        f"servo Δ={int(servo_delta)}"
        if isinstance(servo_delta, (int, float))
        else "servo n/d"
    )
    deltas = f"{enc_txt} | {servo_txt}"
    moved = (
        isinstance(enc_delta, (int, float)) and int(enc_delta) != 0
    ) or (isinstance(servo_delta, (int, float)) and int(servo_delta) != 0)
    if laser_on and not moved:
        return f"Feed {side_u}: láser ya ON (sin mover) | {deltas}"
    if laser_on and moved:
        return f"Feed {side_u}: láser ON → paro motor | {deltas}"
    return f"Feed {side_u}: láser sin paro | {deltas}"


def _prod_ensure_feed_lines_from_stage(feed: dict | None, sides: str | None = None) -> None:
    """Rellena cola cycle.log si faltó laser_log de algún lado activo."""
    if not _prod_defer_feed_logs():
        return
    for side in _active_feed_sides(sides):
        if side in _PROD_FEED_SIDES_ROUND:
            continue
        label = _format_feed_stage_side_line(side, (feed or {}).get(side))
        if not label:
            continue
        _PROD_FEED_SIDES_ROUND.add(side)
        _prod_enqueue_feed_line(side, label)
        _push_event(label)


def _prod_flush_piece_close_lines() -> None:
    """Una línea por lado: Feed de esa pieza + Dimensionamiento (R luego L)."""
    cuts = dict(_PROD_CUT_LINES)
    _PROD_CUT_LINES.clear()
    if not cuts and not _PROD_FEED_QUEUE["R"] and not _PROD_FEED_QUEUE["L"]:
        return
    for side in ("R", "L"):
        dim = cuts.pop(side, None)
        queue = _PROD_FEED_QUEUE.get(side) or []
        feed = queue.pop(0) if queue else None
        if not feed and dim:
            piece_block = (
                _PIECE_FEED.get(side) if isinstance(_PIECE_FEED, dict) else None
            )
            feed = _format_feed_stage_side_line(side, piece_block)
        if feed and dim:
            _prod_write(f"{feed} /// Dimensionamiento: {dim}")
        elif feed:
            _prod_write(feed)
        elif dim:
            _prod_write(f"Feed {side}: /// Dimensionamiento: {dim}")
    for side in sorted(cuts.keys()):
        _prod_write(f"Feed {side}: /// Dimensionamiento: {cuts[side]}")


def _prod_in_purge_feed_log() -> bool:
    """Purga (inicial o rutina): no cuenta como Feed de pieza en cycle.log."""
    if _LOT.get("purge_before"):
        return True
    return str(_MACHINE_STATE.get("rutina") or "") == "purga"


def _prod_defer_feed_logs() -> bool:
    """True = encolar Feed/Dim al COMPLETE de la pieza (no purga)."""
    if not _LOT.get("active"):
        return False
    if _prod_in_purge_feed_log():
        return False
    return True


def _prod_enqueue_feed_line(side: str, label: str) -> None:
    """Guarda el Feed de pieza; el solape se queda en cola para la siguiente."""
    side_u = str(side or "?").upper()
    if side_u not in _PROD_FEED_QUEUE:
        _PROD_FEED_QUEUE[side_u] = []
    _PROD_FEED_QUEUE[side_u].append(label)


def _format_laser_log_event(msg: dict) -> str | None:
    """Texto legible: paro por láser + lectura de encoder (solo laser_log)."""
    if not isinstance(msg, dict) or str(msg.get("op") or "") != "laser_log":
        return None
    side = str(msg.get("side") or "?").upper()
    mark = msg.get("mark") is True
    stop_on = msg.get("stop_on")
    stopped = stop_on is True or (
        stop_on is not None and msg.get("stop_raw") not in (None, -1)
    )
    enc_delta = msg.get("enc_delta")
    servo_delta = msg.get("servo_delta")
    stop_ms = msg.get("stop_ms")
    enc_txt = (
        f"OM Δ={int(enc_delta)}"
        if isinstance(enc_delta, (int, float))
        else "OM n/d"
    )
    servo_txt = (
        f"servo Δ={int(servo_delta)}"
        if isinstance(servo_delta, (int, float))
        else "servo n/d"
    )
    deltas = f"{enc_txt} | {servo_txt}"
    if stopped:
        ms_txt = (
            f" @ {int(stop_ms)} ms"
            if isinstance(stop_ms, (int, float)) and int(stop_ms) > 0
            else ""
        )
        return f"Feed {side}: láser ON → paro motor{ms_txt} | {deltas}"
    if mark:
        return f"Feed {side}: láser ya ON (sin mover) | {deltas}"
    return f"Feed {side}: láser sin paro | {deltas}"


def _note_laser_logs(replies) -> None:
    for raw in replies or []:
        text = str(raw or "")
        if '"op":"laser_log"' not in text:
            continue
        if text not in _LASER_LOG_PENDING:
            _LASER_LOG_PENDING.append(text)


def _flush_laser_logs() -> None:
    if not _LASER_LOG_PENDING:
        return
    lines = list(_LASER_LOG_PENDING)
    _LASER_LOG_PENDING.clear()
    for raw in lines:
        try:
            msg = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            msg = None
        label = _format_laser_log_event(msg) if isinstance(msg, dict) else None
        try:
            if label:
                _push_event(label)
                if _prod_defer_feed_logs():
                    side = (
                        str(msg.get("side") or "?").upper()
                        if isinstance(msg, dict)
                        else "?"
                    )
                    # Ya hay línea de esta ronda (p. ej. backfill): solo UI.
                    if side in _PROD_FEED_SIDES_ROUND:
                        continue
                    if side in ("R", "L"):
                        _PROD_FEED_SIDES_ROUND.add(side)
                    _prod_enqueue_feed_line(side, label)
                else:
                    # Purga o feed fuera de pieza: se registra con (X) = lectura omitida.
                    _prod_write(label + " (X)")
            else:
                _prod_write("LASER | " + raw)
        except Exception:
            pass


def _read_feed_stage(sent: dict):
    """Respuesta de feed_stage: encontrada, ok, nombre de error, lectura L/R, warn."""
    feed = {"R": None, "L": None}
    found = False
    ok = False
    error_name = ""
    warn_name = ""
    _note_laser_logs(sent.get("replies") or [])
    for raw in sent.get("replies") or []:
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(msg, dict) or msg.get("op") != "feed_stage":
            continue
        found = True
        feed = {"R": None, "L": None}
        ok = msg.get("ok") is True
        error_name = str(msg.get("error") or "")
        warn_name = str(msg.get("warn") or "")
        for side in ("R", "L"):
            block = msg.get(side)
            if isinstance(block, dict):
                feed[side] = {
                    "laser": block.get("laser"),
                    "warn": str(block.get("warn") or ""),
                    "enc_delta": block.get("enc_delta"),
                    "servo_delta": block.get("servo_delta"),
                }
    # Encolar laser_log ya (con o sin ack); no depender del flush solo al ver feed_stage.
    _flush_laser_logs()
    return found, ok, error_name, feed, warn_name


# Fallos de feed compatibles con tubo terminado. No incluye seguridad,
# servo, encoder, drive ni ausencia de respuesta.
_FEED_ERR_HARD = frozenset(
    {
        "safety",
        "feeder_not_ready",
        "busy",
        "no_target",
        "encoder_tolerance_r",
        "encoder_tolerance_l",
        "comp_move",
        "feed_no_reply",
        "feeder_servo",
        "lmguide_alarm",
    }
)
_FEED_ERR_MAYBE_MATERIAL = frozenset(
    {
        "stopped",
        "laser_lost_r",
        "laser_lost_l",
        "laser_timeout_r",
        "laser_timeout_l",
        "feed_overlap_timeout",
        "unknown",
        "laser_both_sides",
    }
)


def _feed_hard_error(error_name: str) -> bool:
    return (error_name or "").strip().lower() in _FEED_ERR_HARD


def _feed_material_side(
    error_name: str,
    *,
    warn: str = "",
    feed: dict | None = None,
    sides: str = "LR",
    allow_sensors: bool = True,
) -> str:
    """Lado material solo si el error es compatible y hay evidencia de firmware o sensor."""
    err = (error_name or "").strip().lower()
    if _feed_hard_error(err):
        return ""
    mat_side = (
        _material_side_from_feed_error(warn)
        or _material_side_from_feed_error(err)
        or _feed_stage_material_side(feed, sides)
    )
    if mat_side:
        return _material_filter_enabled_side(mat_side) or mat_side
    if allow_sensors and err in _FEED_ERR_MAYBE_MATERIAL:
        return _material_side_guess_from_sensors()
    return ""


def _fail_feed_stage(error_name: str, *, warn: str = "", feed: dict | None = None) -> None:
    if _OVERLAP.get("feed_done"):
        return
    if _cycle_should_stop():
        return
    err = (error_name or "").strip() or "feed_no_reply"
    if err == "ok":
        err = "unknown"
    warn_key = (warn or "").strip().lower()
    rec = _recovery_get()
    if _feed_hard_error(err):
        code = error_codes.feed_stage_code(err)
        if code == "E038":
            _cycle_fail("E038", detail=err)
        else:
            _cycle_fail(code)
        return
    mat_side = _feed_material_side(err, warn=warn_key, feed=feed, sides="LR")
    if mat_side:
        origin = (
            "overlap"
            if _OVERLAP.get("on") and not _OVERLAP.get("feed_done")
            else "current"
        )
        _material_fail(mat_side, origin=origin)
        return
    if (
        rec.get("kind") == "material"
        and rec.get("active")
        and _material_side_from_feed_error(err)
    ):
        return
    if err in ("laser_lost_r", "laser_lost_l"):
        _cycle_fail(
            "E038",
            mensaje=f"E038 Motion: Láser {err[-1].upper()} sin confirmar al cerrar alimentación.",
        )
        return
    code = error_codes.feed_stage_code(err)
    if code == "E038":
        _cycle_fail("E038", detail=err)
    else:
        _cycle_fail(code)


def _feed_stage_material_side(feed: dict | None, sides: str) -> str:
    """Devuelve lado afectado a partir de warn material por lado en la reply."""
    if not isinstance(feed, dict):
        return ""
    side = ""
    for s in ("R", "L"):
        if sides in ("R", "L") and s != sides:
            continue
        block = feed.get(s)
        if not isinstance(block, dict):
            continue
        w = str(block.get("warn") or "").strip().lower()
        if w == "material":
            side = _merge_side(side, s)
    return side


def _motion_reply_op(sent: dict, op: str) -> dict | None:
    payload = sent.get("last_payload") or {}
    want_id = payload.get("move_id") if op == "lmguide_move" else None
    want_puu = payload.get("puu") if op == "lmguide_move" else None
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") != op:
            continue
        if want_id is not None:
            try:
                puu = int(want_puu) if want_puu is not None else None
            except (TypeError, ValueError):
                puu = None
            if not _lm_reply_matches(msg, int(want_id), puu):
                continue
        return msg if isinstance(msg, dict) else None
    return None


def _cycle_sync_motion_config(*, reason: str = "sync") -> bool:
    """Publica set_tune (cut+travel+feed) y aplica a drives. Start/Resume/Kanban."""
    t0 = time.perf_counter()
    tune = _load_motion_tune()
    flat = _motion_tune_flat(tune)
    sent = _cycle_motion_send(flat, timeout_s=4.0)
    dt = time.perf_counter() - t0
    _MOTION_CFG["last_sync_s"] = dt
    if not sent.get("sent"):
        _MOTION_CFG["ok"] = False
        _cycle_fail(sent.get("code") or "E043")
        return False
    msg = _motion_reply_op(sent, "set_tune")
    applied = bool(msg and (msg.get("applied") is True or msg.get("ok") is True))
    if msg and "applied" in msg:
        applied = bool(msg.get("applied"))
    _MOTION_CFG["ok"] = applied
    _MOTION_CFG["tune_fp"] = _motion_tune_fingerprint(tune)
    _prod_log_op(
        "0",
        dt,
        status="OK" if applied else "ERROR",
        detail=f"cfg_sync:{reason}|applied={applied}",
    )
    if not applied:
        _push_event(f"set_tune no aplicado ({reason}).", "error")
        _cycle_fail("E043", mensaje="Config Motion no aplicada a los drives.")
        return False
    _push_event(f"Config Motion sincronizada ({reason}, {dt:.3f} s).")
    return True


def _cycle_push_set_data_if_needed(*, force: bool = False) -> bool:
    """Envía set_data solo si cambió (o force). Actualiza fingerprint."""
    fp = _motion_data_fingerprint()
    if not force and fp == _MOTION_CFG.get("data_fp") and _MOTION_CFG.get("data_fp"):
        return True
    sent = _cycle_motion_send(_motion_data_flat(_MOTION_DATA), timeout_s=2.0)
    if not _motion_cmd_serial_ok(sent, "E043"):
        return False
    if not _motion_cmd_ok(sent, "set_data"):
        _cycle_fail("E043")
        return False
    _MOTION_CFG["data_fp"] = fp
    return True


def _cycle_move_lm_send(
    mm: float,
    inject=None,
    on_line=None,
    *,
    for_cut: bool = False,
    puu: int | None = None,
    cut_side: str | None = None,
) -> dict:
    tune = _load_motion_tune()
    if puu is None:
        puu = _mm_to_puu(mm)
    _lm_confirm_invalidate()
    payload = {"op": "lmguide_move", "puu": int(puu), "move_id": _next_lm_move_id()}
    payload.update(_lm_move_exec_fields(tune, for_cut=for_cut))
    if for_cut:
        route = _cut_route_side(cut_side) if cut_side else ""
        if route in ("R", "L") and str(cut_side or "").strip().upper() in ("R", "L", "LR"):
            payload["cut_side"] = route
            payload["cut_path"] = _cut_path_for_side(route)
    sent = _cycle_motion_send(
        payload,
        timeout_s=_MOTION_LM_MOVE_TIMEOUT_S,
        inject=inject,
        on_line=on_line,
    )
    route = str((payload.get("cut_side") or "")).strip().upper()
    if for_cut and route in ("R", "L"):
        msg = _motion_reply_op(sent, "lmguide_move") or {}
        if str(msg.get("error") or "") == "cut_paths":
            _cut_paths_invalidate()
            ok_paths, _err = _ensure_cut_paths()
            if ok_paths:
                _lm_confirm_invalidate()
                payload["move_id"] = _next_lm_move_id()
                sent = _cycle_motion_send(
                    payload,
                    timeout_s=_MOTION_LM_MOVE_TIMEOUT_S,
                    inject=inject,
                    on_line=on_line,
                )
    return sent


def _lm_cut_reply_confirmed(sent: dict, target_puu: int, steps_per_mm: float) -> tuple[bool, dict]:
    msg = _motion_reply_op(sent, "lmguide_move") or {}
    if not msg or not bool(msg.get("ok")):
        return False, msg
    try:
        actual = int(msg.get("actual_puu"))
        reached = int(msg.get("puu"))
    except (TypeError, ValueError):
        return False, msg
    if reached != int(target_puu):
        return False, msg
    if abs(actual - int(target_puu)) > _lm_tol_puu(steps_per_mm):
        return False, msg
    want_path = (sent.get("last_payload") or {}).get("cut_path")
    if want_path in (1, 3) and "cut_path" in msg:
        try:
            got_path = int(msg.get("cut_path") or 0)
        except (TypeError, ValueError):
            return False, msg
        if got_path not in (0, int(want_path)):
            return False, msg
    _LM_CUT_CONFIRM["valid"] = True
    _LM_CUT_CONFIRM["move_id"] = int(msg.get("move_id") or 0)
    _LM_CUT_CONFIRM["target_puu"] = int(target_puu)
    _LM_CUT_CONFIRM["actual_puu"] = actual
    return True, msg


def _lm_cut_position_ready(target_puu: int) -> bool:
    return bool(
        _LM_CUT_CONFIRM.get("valid")
        and _LM_CUT_CONFIRM.get("target_puu") == int(target_puu)
    )


def _cycle_lm_home_absolute(*, with_set_data: bool = False) -> bool:
    """Mueve el LM Guide a PUU 0 absoluto (no homing mecánico).

    with_set_data: embebe campos de ciclo en la misma orden (arranque fresco).
    """
    global _CYCLE_SET_DATA_ON_HOME
    tune = _load_motion_tune()
    _lm_confirm_invalidate()
    payload = {"op": "lmguide_move", "target": "home", "move_id": _next_lm_move_id()}
    payload.update(_lm_move_exec_fields(tune, for_cut=False))
    if with_set_data:
        flat = _motion_data_flat(_MOTION_DATA)
        payload["target_length_mm"] = flat.get("target_length_mm")
        payload["modelo_id"] = flat.get("modelo_id") or ""
        payload["measure_comp_mm"] = flat.get("measure_comp_mm", 0.0)
    sent = _cycle_motion_send(payload, timeout_s=_MOTION_LM_MOVE_TIMEOUT_S)
    if not _motion_cmd_serial_ok(sent, "E043"):
        return False
    if with_set_data:
        msg = _motion_reply_op(sent, "lmguide_move")
        _CYCLE_SET_DATA_ON_HOME = bool(msg and msg.get("set_data") is True)
        if _CYCLE_SET_DATA_ON_HOME:
            _MOTION_CFG["data_fp"] = _motion_data_fingerprint()
        if not _CYCLE_SET_DATA_ON_HOME:
            _CYCLE_SET_DATA_ON_HOME = False
    return True


def _feeder_servo_target_side(side: str | None = None) -> str:
    """Lado R/L, '' = ambos."""
    raw = str(side or "").strip().upper()
    if raw in ("R", "L"):
        return raw
    return ""


def _cycle_feeder_servo(on: bool, side: str | None = None) -> bool:
    """Enable/Disable ServoCAN. side R|L o None (ambos)."""
    target = _feeder_servo_target_side(side)
    payload = {"op": "feeder_servo_on" if on else "feeder_servo_off"}
    if target in ("R", "L"):
        payload["side"] = target
    return _motion_cmd_serial_ok(
        _cycle_motion_send(payload, timeout_s=3.0),
        "E043",
    )


def _enable_feeder_for_purga(side: str | None = None) -> None:
    """Antes de purgar/alimentar: Enable del lado pedido o de los feed_sides activos."""
    default = (
        "RL"
        if side is None and (_checklist_dual_active() or _purge_uses_both_sides())
        else ""
    )
    s = str(side or default or _recovery_get().get("side") or "").strip().upper()
    if s in ("RL", "LR"):
        _enable_feeder_for_purga("R")
        _enable_feeder_for_purga("L")
        return
    if s not in ("R", "L"):
        active = _active_feed_sides()
        if not active:
            if not _cycle_feeder_servo(True):
                _push_event("ServoCAN Enable (antes de purga) no confirmó.", "warn")
            return
        for fs in active:
            _enable_feeder_for_purga(fs)
        return
    if not _cycle_feeder_servo(True, s):
        _push_event(
            f"ServoCAN {s} Enable (antes de purga) no confirmó.",
            "warn",
        )


def _cycle_set_holder_encoder(
    holder: bool,
    encoder: bool,
    settle_ms: int,
    *,
    expected_extra: dict | None = None,
    cycle_fail: bool = True,
) -> tuple[bool, str | None]:
    """Aplica holder/encoder en una sola orden (mismo patrón que pinzas en paso 4)."""
    expected = {"holder": bool(holder), "encoder": bool(encoder)}
    if expected_extra:
        expected.update(expected_extra)
    mirror = _plc_mirror_public()
    if (
        mirror.get("known")
        and not any(mirror.get(key) for key in ("fault_holder", "fault_encoder", "fault_gripper", "fault_cutter"))
        and all(mirror.get(key) is want for key, want in expected.items())
    ):
        return True, None
    settle = max(0, int(settle_ms))
    ok_hw, code = _plc_accept_valve(
        _cycle_plc_send(
            {
                "op": "valve",
                "holder": bool(holder),
                "encoder": bool(encoder),
                "settle_ms": settle,
            }
        ),
        expected,
    )
    if not ok_hw:
        if cycle_fail and code:
            _cycle_fail(code)
        return False, code
    return True, None


def _cycle_close_holder_encoder_for_feed(
    params: dict, *, cycle_fail: bool = True, mark_latch: bool = False
) -> bool:
    """Paso 2 / priming / solape: cerrar holder+encoder para alimentar."""
    _push_event("Holder y encoder cerrados para alimentar.")
    ok, _code = _cycle_set_holder_encoder(
        True,
        True,
        int(params["ms_holder_enc_stable"]),
        cycle_fail=cycle_fail,
    )
    if not ok:
        return False
    if mark_latch:
        _CYCLE_LATCH["holder_encoder_active"] = True
    return True


def _cycle_grip_apply_before_pull(params: dict) -> bool:
    """Paso 4: pinzas ON + holder/encoder OFF (antes de jalar) en una sola orden PLC."""
    _push_event("Pinzas ON; antes de jalar: holder=OFF encoder=OFF.")
    ok_hw, code = _plc_accept_valve(
        _cycle_plc_send(
            {
                "op": "valve",
                "gripper": True,
                "holder": False,
                "encoder": False,
                "settle_ms": int(params["ms_after_grip_release"]),
            }
        ),
        {"gripper": True, "holder": False, "encoder": False},
    )
    if not ok_hw:
        if code:
            _cycle_fail(code)
        return False
    return True


def _cycle_apply_before_cut(params: dict) -> bool:
    """Antes de cortar: holder ON, encoder OFF."""
    _push_event("Antes de cortar: holder=ON encoder=OFF.")
    ok_he, _code_he = _cycle_set_holder_encoder(
        True,
        False,
        int(params["ms_holder_enc_stable"]),
        expected_extra={"gripper": True},
    )
    if not ok_he:
        return False
    _CYCLE_LATCH["holder_encoder_active"] = True
    return True


def _cycle_run_step(step_id: str, params: dict) -> bool:
    global _CYCLE_SET_DATA_ON_HOME, _FEED_EDGE_NEXT
    # Step 1. Start — set_data
    if step_id == "1":
        if _CYCLE_SET_DATA_ON_HOME:
            _CYCLE_SET_DATA_ON_HOME = False
            return True
        return _cycle_push_set_data_if_needed(force=True)

    # Step 2. Cerrar holder+encoder para alimentar
    if step_id == "2":
        return _cycle_close_holder_encoder_for_feed(params, mark_latch=True)

    # Step 3. Alimentar
    if step_id == "3":
        sides = _run_sides()
        if not sides:
            if _SIDE_READY.get("both_empty_lock") or (
                not _SIDE_READY.get("R") and not _SIDE_READY.get("L")
            ):
                msg = (
                    "Lados inhabilitados. Usa «Seleccionar lado» con material presente."
                )
            else:
                msg = "Se requiere material en ambos lados"
            _set_machine_ui(
                estado="paused",
                estado_label="Sin material",
                mensaje=msg,
                en_curso=bool(_LOT.get("active")),
            )
            return False
        use_edge = bool(_FEED_EDGE_NEXT)
        _FEED_EDGE_NEXT = False
        payload = _feed_stage_payload(
            sides if sides in ("R", "L") else None,
            with_tune=not bool(_MOTION_CFG.get("ok")),
            edge=use_edge,
        )
        side_name = {"R": "derecho", "L": "izquierdo", "LR": "L y R"}.get(sides, sides)
        _set_machine_ui(mensaje=_cycle_piece_prefix() + f"Alimentación {side_name}.")
        _prod_begin_feed_log_round()
        sent = _cycle_motion_send(payload, timeout_s=_MOTION_FEED_TIMEOUT_S)
        found, ok, error_name, feed, warn_name = _read_feed_stage(sent)
        if not sent.get("sent"):
            _cycle_fail(sent.get("code") or "E043")
            return False
        mat_side = _feed_stage_material_side(feed, sides)
        if not mat_side and warn_name:
            mat_side = _material_side_from_feed_error(warn_name)
        if not found or not ok:
            _fail_feed_stage(
                error_name if found else "feed_no_reply",
                warn=warn_name,
                feed=feed,
            )
            return False
        err_now = str(error_name or "").strip().lower()
        if mat_side and _feed_hard_error(err_now):
            _fail_feed_stage(err_now, warn=warn_name, feed=feed)
            return False
        if mat_side:
            _material_fail(mat_side, origin="current")
            healthy = str(_recovery_get().get("healthy_side") or "")
            if not (
                _MATERIAL_REC.get("defer_finish")
                and healthy in ("R", "L")
                and isinstance((feed or {}).get(healthy), dict)
                and (feed or {}).get(healthy, {}).get("laser") is True
            ):
                return False
            if _LOT.get("active"):
                _LOT["cycle_sides"] = healthy
            sides = healthy
        if sides == "LR":
            missing = [
                s
                for s in ("R", "L")
                if (
                    not isinstance((feed or {}).get(s), dict)
                    or (feed or {}).get(s, {}).get("laser") is not True
                )
            ]
            if missing:
                mat_miss = _feed_material_side(
                    "laser_both_sides",
                    warn=warn_name,
                    feed=feed,
                    sides=sides,
                )
                if mat_miss:
                    _material_fail(mat_miss, origin="current")
                    return False
                _push_event(
                    "Para trabajar R y L el láser de ambos lados tiene que estar ON.",
                    "error",
                )
                _cycle_fail("E038", detail="laser_both_sides")
                return False
        empty = _feed_stage_empty_error(feed, sides)
        if empty:
            _fail_feed_stage(empty, warn=warn_name, feed=feed)
            return False
        _prod_ensure_feed_lines_from_stage(feed, sides)
        _set_machine_ui(feed=feed)
        global _PIECE_BLOWER_MM, _PIECE_FEED
        prog = _target_length_mm()
        _PIECE_BLOWER_MM = prog if prog > 0 else None
        _PIECE_FEED = {"R": feed.get("R"), "L": feed.get("L")}
        return True

    # Step 4. Pinzas ON / holder+encoder OFF
    if step_id == "4":
        sides = _run_sides()
        status = _motion_status_get()
        if _cycle_should_abort():
            return False
        if status is None:
            _cycle_fail("E043")
            return False
        if status.get("safety") is True:
            _cycle_fail("E039")
            return False
        # Sin segunda validación de láser si el feed de esta pieza ya lo confirmó.
        # Solo se relee status cuando no hay _PIECE_FEED válido (p.ej. salto raro).
        if not _piece_feed_lasers_confirmed(sides):
            live = {s: status.get("enc_" + s) for s in ("R", "L")}
            for side in _active_feed_sides(sides):
                block = live.get(side)
                if not isinstance(block, dict) or block.get("laser") is not True:
                    mat_miss = _feed_material_side(
                        "laser_lost_" + side.lower(),
                        sides=sides,
                    )
                    if mat_miss and isinstance(block, dict) and block.get("material") is False:
                        _material_fail(mat_miss, origin="current")
                        if not _MATERIAL_REC.get("defer_finish"):
                            _material_enter_ui(step="auto", healthy_completed=False)
                        return False
                    _cycle_fail(
                        "E038",
                        mensaje=f"E038 Motion: Revisar láser ({side}) antes de cerrar pinzas.",
                    )
                    return False
        if not _cycle_grip_apply_before_pull(params):
            return False
        _gripper_holding_set(True)
        if CYCLE_FEEDER_SOFT_AFTER_GRIP:
            if not _cycle_feeder_servo(False):
                return False
        return True

    # Step 5. LM Guide a corte
    if step_id == "5":
        if not _piece_has_cut_progress():
            _CUT_PIECE["cut_r"] = ""
            _CUT_PIECE["cut_l"] = ""
        plan, plan_err = _capture_piece_cut_plan()
        if plan is None:
            _cycle_fail("E007", mensaje=plan_err or None)
            return False
        cut_mm = float(plan["first_mm"])
        cut_puu = int(plan["first_puu"])
        if plan.get("sequential"):
            _push_event(
                f"LM Guide a corte 1/{plan['first_label']}: {cut_mm:.2f} mm "
                f"(comp R {plan['comp_r_mm']:+.2f} / L {plan['comp_l_mm']:+.2f})."
            )
        else:
            _push_event(f"LM Guide a corte: {cut_mm:.2f} mm.")
        ok_paths, path_err = _ensure_cut_paths()
        if not ok_paths:
            _cycle_fail("E037", mensaje=path_err or None)
            return False
        move_sent = _cycle_move_lm_send(
            cut_mm,
            for_cut=True,
            puu=cut_puu,
            cut_side=_cut_route_side(str(plan["first_side"])),
        )
        if not _motion_cmd_serial_ok(move_sent, "E043"):
            _lm_confirm_invalidate()
            return False
        confirmed, mv = _lm_cut_reply_confirmed(
            move_sent, cut_puu, float(plan["steps_per_mm"])
        )
        if not confirmed:
            _lm_confirm_invalidate()
            _prod_log_cut_side(
                str(plan["first_side"]),
                plan,
                target_mm=cut_mm,
                target_puu=cut_puu,
                actual_puu=mv.get("actual_puu"),
                move_id=mv.get("move_id"),
                position_ok=False,
                cut_ok=False,
            )
            _cycle_fail("E037")
            return False
        _prod_log_cut_side(
            str(plan["first_side"]),
            plan,
            target_mm=cut_mm,
            target_puu=cut_puu,
            actual_puu=mv.get("actual_puu"),
            move_id=mv.get("move_id"),
            position_ok=True,
            cut_ok=None,
        )
        if not _cycle_sleep_ms(int(params["ms_lm_at_cut"])):
            _lm_confirm_invalidate()
            return False
        return True

    # Step 6. Corte
    if step_id == "6":
        plan, plan_err = _capture_piece_cut_plan()
        if plan is None:
            _cycle_fail("E007", mensaje=plan_err or None)
            return False

        if not _cycle_apply_before_cut(params):
            return False

        def pulse_cutter(valve: str, label: str) -> bool:
            _set_machine_ui(mensaje=_cycle_piece_prefix() + f"Corte {label}.")
            ok_c, code_c = _plc_accept_valve(
                _cycle_plc_send(
                    {
                        "op": "valve",
                        "name": valve,
                        "on": True,
                        "ms": int(params["ms_cutter_on"]),
                    }
                )
            )
            if not ok_c:
                if code_c:
                    _cycle_fail(code_c)
                return False
            return True

        def finish_after_cutters_off(*, pulsed: bool) -> bool:
            """Tras cortadores OFF: arma el bloque paralelo de la siguiente pieza.

            No espera STEP 07/08. Con compensaciones R/L, se llama tras el último corte.
            """
            if (
                _next_piece_follows()
                and not _OVERLAP["on"]
                and not _OVERLAP["feed_done"]
                and not _CYCLE_CTRL["pause_after_step"].is_set()
                and not _cycle_should_stop()
                and not _cycle_error_active()
            ):
                if not _overlap_arm(params):
                    return False
            if not pulsed:
                return True
            deadline = time.time() + (max(0, int(params["ms_after_cutter"])) / 1000.0)
            while time.time() < deadline:
                if _cycle_wait_if_paused():
                    return False
                _overlap_try_start_feed()
                time.sleep(0.02)
            return not _cycle_should_abort()

        def ensure_cut_position(mm: float, puu: int, side: str, label: str) -> bool:
            if _lm_cut_position_ready(int(puu)):
                return True
            _push_event(
                f"LM Guide a corte/{label}: {float(mm):.2f} mm "
                f"(comp R {plan['comp_r_mm']:+.2f} / L {plan['comp_l_mm']:+.2f})."
            )
            ok_paths, path_err = _ensure_cut_paths()
            if not ok_paths:
                _cycle_fail("E037", mensaje=path_err or None)
                return False
            sent_pos = _cycle_move_lm_send(
                float(mm), for_cut=True, puu=int(puu), cut_side=_cut_route_side(side)
            )
            if not _motion_cmd_serial_ok(sent_pos, "E043"):
                _lm_confirm_invalidate()
                return False
            ok_pos, mv_pos = _lm_cut_reply_confirmed(
                sent_pos, int(puu), float(plan["steps_per_mm"])
            )
            _prod_log_cut_side(
                side,
                plan,
                target_mm=float(mm),
                target_puu=int(puu),
                actual_puu=mv_pos.get("actual_puu"),
                move_id=mv_pos.get("move_id"),
                position_ok=ok_pos,
                cut_ok=None if ok_pos else False,
            )
            if not ok_pos:
                _lm_confirm_invalidate()
                _cycle_fail("E037")
                return False
            return _cycle_sleep_ms(int(params["ms_lm_at_cut"]))

        def pulse_side(side: str, valve: str, label: str, mm: float, puu: int) -> bool:
            mark_sides = _cut_sides_of_plan_side(side)
            if valve == "cutter_r":
                mark_sides = ("R",)
            elif valve == "cutter_l":
                mark_sides = ("L",)
            pending = [
                item for item in mark_sides if _side_cut_state(item) not in ("done", "uncertain", "started")
            ]
            if not pending:
                _push_event(
                    f"Corte {label} ya ejecutado o incierto; no se repite.",
                    "warn",
                )
                return True
            mark_key = "LR" if pending == ["R", "L"] or pending == ("R", "L") else pending[0]
            if isinstance(pending, list) and len(pending) == 2:
                mark_key = "LR"
            elif pending:
                mark_key = pending[0]
            if not ensure_cut_position(mm, puu, _cut_route_side(side), label):
                return False
            if not _lm_cut_position_ready(int(puu)):
                _cycle_fail("E037")
                return False
            _side_cut_mark(mark_key, "started")
            if not pulse_cutter(valve, label):
                _side_cut_mark(mark_key, "uncertain")
                _prod_log_cut_side(
                    mark_key,
                    plan,
                    target_mm=float(mm),
                    target_puu=int(puu),
                    actual_puu=_LM_CUT_CONFIRM.get("actual_puu"),
                    move_id=_LM_CUT_CONFIRM.get("move_id"),
                    position_ok=True,
                    cut_ok=False,
                )
                return False
            _side_cut_mark(mark_key, "done")
            _prod_log_cut_side(
                mark_key,
                plan,
                target_mm=float(mm),
                target_puu=int(puu),
                actual_puu=_LM_CUT_CONFIRM.get("actual_puu"),
                move_id=_LM_CUT_CONFIRM.get("move_id"),
                position_ok=True,
                cut_ok=True,
            )
            return True

        first_side = str(plan["first_side"])
        first_valve = _valve_allowed_for_ready_sides(str(plan["first_valve"]))
        first_done = False
        if first_valve:
            pulse_label = str(plan["first_label"])
            pulse_side_id = first_side
            if first_side == "LR" and first_valve == "cutter_r":
                pulse_side_id = "R"
                pulse_label = "derecho"
            elif first_side == "LR" and first_valve == "cutter_l":
                pulse_side_id = "L"
                pulse_label = "izquierdo"
            if not pulse_side(
                pulse_side_id,
                first_valve,
                pulse_label,
                float(plan["first_mm"]),
                int(plan["first_puu"]),
            ):
                return False
            first_done = all(
                _side_cut_state(item) == "done"
                for item in _cut_sides_of_plan_side(pulse_side_id)
            ) or _side_cut_state(pulse_side_id) == "done"
            if not plan.get("sequential"):
                return finish_after_cutters_off(pulsed=first_done)
            if first_done and not _cycle_sleep_ms(int(params["ms_after_cutter"])):
                return False
        else:
            _push_event(
                f"Corte omitido (lado no listo): {plan['first_label']}.",
                "warn",
            )
            if not plan.get("sequential"):
                _cycle_fail("E038", detail="cut_no_ready_side")
                return False

        second_side = str(plan["second_side"])
        second_valve = _valve_allowed_for_ready_sides(str(plan["second_valve"]))
        second_puu = int(plan["second_puu"])
        first_puu = int(plan["first_puu"])
        need_move = second_puu != first_puu
        if need_move:
            if not ensure_cut_position(
                float(plan["second_mm"]),
                second_puu,
                second_side,
                str(plan["second_label"]),
            ):
                return False
        elif second_valve:
            _push_event(
                f"Corte 2/{plan['second_label']} en {float(plan['second_mm']):.2f} mm "
                f"(misma posición; comp R {plan['comp_r_mm']:+.2f} / "
                f"L {plan['comp_l_mm']:+.2f})."
            )
            if not _lm_cut_position_ready(second_puu):
                if not ensure_cut_position(
                    float(plan["second_mm"]),
                    second_puu,
                    second_side,
                    str(plan["second_label"]),
                ):
                    return False

        if not second_valve:
            _push_event(
                f"Segundo corte omitido (lado no listo): {plan['second_label']}.",
                "warn",
            )
            if not first_valve and not first_done:
                _cycle_fail("E038", detail="cut_no_ready_side")
                return False
            return finish_after_cutters_off(pulsed=bool(first_done))
        if not pulse_side(
            second_side,
            second_valve,
            str(plan["second_label"]),
            float(plan["second_mm"]),
            second_puu,
        ):
            return False
        return finish_after_cutters_off(pulsed=True)

    # Step 7. Depósito + soltar pinzas
    if step_id == "7":
        pos = _active_cut_deposit()
        if pos is None:
            _cycle_fail("E007")
            return False
        _cut_mm, disc_mm, stack = pos
        ok_travel, travel_err = _lm_within_travel(disc_mm, label="Depósito")
        if not ok_travel:
            _cycle_fail("E007", mensaje=travel_err)
            _push_event(travel_err, "error")
            return False
        kind = "scrap" if _uses_scrap_deposit() else f"montón {stack}"
        _push_event(f"Depósito {kind}: {disc_mm:.2f} mm.")
        if (
            _next_piece_follows()
            and not _OVERLAP["on"]
            and not _OVERLAP["feed_done"]
            and not _CYCLE_CTRL["pause_after_step"].is_set()
            and not _cycle_should_stop()
            and not _cycle_error_active()
        ):
            if not _overlap_arm(params):
                return False
        _overlap_try_start_feed()
        feed_inject, feed_line = _overlap_feed_hook()
        sent_dep = _cycle_move_lm_send(
            disc_mm, inject=feed_inject, on_line=feed_line, for_cut=False
        )
        _overlap_try_accept_from_replies(sent_dep.get("replies") or [])
        if not _motion_cmd_serial_ok(sent_dep, "E043"):
            return False
        if not _cycle_sleep_ms(int(params["ms_lm_at_discharge"])):
            return False
        _overlap_try_start_feed()
        _overlap_poll_feed(0.05)
        if _cycle_should_abort():
            return False
        if _material_on_deposit_hold():
            _CYCLE_LATCH["discharge_done"] = True
            _material_finish_at_deposit()
            return False
        if not _cycle_gripper_off_overlap_wait(params):
            return False
        _gripper_holding_set(False)
        _cadence_on_gripper_off()
        return True

    # Step 8. ReleasePart
    if step_id == "8":
        pos = _active_cut_deposit()
        if pos is None:
            _cycle_fail("E007")
            return False
        _cut_mm, deposit, _stack = pos
        clearance = (
            _LOT["clearance_mm"]
            if _LOT["active"]
            else abs(_num(params.get("gripper_clearance_mm"), 0.0))
        )
        clear_at = _clear_of(deposit, clearance)
        if abs(clear_at - deposit) >= 0.05:
            ok_clear, clear_err = _lm_within_travel(
                clear_at,
                label=(
                    f"Despeje (depósito {deposit:.1f} + "
                    f"{clearance:.1f} mm)"
                ),
            )
            if not ok_clear:
                _cycle_fail("E007", mensaje=clear_err)
                _push_event(clear_err, "error")
                return False
        if (
            _next_piece_follows()
            and not _OVERLAP["on"]
            and not _OVERLAP["feed_done"]
            and not _cycle_should_stop()
            and not _cycle_error_active()
        ):
            if not _overlap_arm(params):
                return False

        payload = {
            "op": "release_part",
            "blower_delay_ms": _MS_BLOWER_DELAY,
            "blower_ms": 1,
            "home_settle_ms": int(params["ms_at_home_end"]),
            "profile": "travel",
        }
        if not _MOTION_CFG.get("ok"):
            payload.update(_lm_cmd_fields(_load_motion_tune(), for_cut=False))
        if abs(clear_at - deposit) >= 0.05:
            payload["clear_puu"] = _mm_to_puu(clear_at)
            _push_event(
                f"ReleasePart: despeje {clear_at:.2f} mm → home + blower "
                f"(hasta home)."
            )
        else:
            _push_event("ReleasePart: home + blower (hasta home).")

        _overlap_try_start_feed()
        feed_inject, feed_line = _overlap_feed_hook()
        sent = _cycle_motion_send(
            payload,
            timeout_s=_MOTION_RELEASE_PART_TIMEOUT_S,
            inject=feed_inject,
            on_line=feed_line,
        )
        if _cycle_should_stop():
            _send_motion_urgent(
                ['{"op":"feeder_stop"}', '{"op":"lmguide_stop"}', '{"op":"blower_off"}']
            )
            return False
        replies = sent.get("replies") or []
        _overlap_try_accept_from_replies(replies)
        if not _motion_cmd_serial_ok(sent, "E043"):
            return False
        rp = _motion_reply_op(sent, "release_part")
        if not (rp and rp.get("lm_homed") is True):
            fail = _lm_position_fail_code(rp)
            alarm = _lm_alarm_from_msg(rp)
            if alarm:
                _push_event(f"E047 LM Guide alarm ASDA=0x{alarm:04X}", "error")
            _cycle_fail(fail)
            return False
        if _OVERLAP["on"] and not _OVERLAP["feed_done"] and not _OVERLAP["feed_sent"]:
            _overlap_start_feed_task()
        t_end = time.time() + 0.05
        while time.time() < t_end:
            if _cycle_wait_if_paused():
                _send_motion_urgent(['{"op":"blower_off"}'])
                return False
            _overlap_poll_feed(0.05)
            time.sleep(0.02)
        return True

    return True


def _next_piece_follows() -> bool:
    """Hay otra pieza del lote después de la que se está cerrando."""
    if _sides_block_next_piece():
        return False
    rec = _recovery_get()
    if rec.get("kind") == "material" and rec.get("active"):
        return False
    if _CYCLE_CTRL.get("step_mode"):
        return False
    if _CYCLE_CTRL["pause_after_step"].is_set():
        return False
    if not _LOT["active"] or _LOT["tray_wait"]:
        return False
    if not _lot_would_need_another_after_credit():
        return False
    done_after = int(_LOT["cycles_done"]) + 1
    deposits = int(_LOT["deposits_per_tray"] or 0)
    if deposits and done_after % deposits == 0:
        return False
    return True


def _overlap_reset() -> None:
    _OVERLAP["gen"] += 1
    _OVERLAP["on"] = False
    _OVERLAP["feed_sent"] = False
    _OVERLAP["feed_done"] = False
    _OVERLAP["holder_error"] = ""
    _OVERLAP["feed_after_t"] = 0.0
    _OVERLAP["feed"] = None
    _OVERLAP["blower_mm"] = None
    _OVERLAP["t0"] = None
    _OVERLAP["feed_error"] = False
    _OVERLAP["feed_error_name"] = ""
    _OVERLAP["feed_line"] = None
    _OVERLAP["feed_task_started"] = False
    _OVERLAP["sides"] = ""
    _OVERLAP["holder_ready"].clear()
    global _STEP4_CLOSES
    _STEP4_CLOSES = False
    if _MACHINE_STATE.get("ciclo_paralelo_id"):
        _set_machine_ui(paralelo_id="")


def _overlap_apply_feed_error() -> None:
    """Latchea el fallo del solape (tras cerrar la pieza actual)."""
    if not _OVERLAP.get("feed_error"):
        return
    err = str(_OVERLAP.get("feed_error_name") or "").strip() or "feed_no_reply"
    existing = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
    if existing and not _material_error_code(existing):
        return
    if _feed_hard_error(err):
        _fail_feed_stage(err)
        return
    mat_side = _material_side_from_feed_error(err)
    rec = _recovery_get()
    if mat_side:
        if not (rec.get("kind") == "material" and rec.get("active")):
            _material_fail(mat_side, origin="overlap")
        _material_after_overlap_piece()
        return
    if (
        rec.get("kind") == "material"
        and rec.get("origin") == "overlap"
        and rec.get("active")
        and not err
    ):
        _material_after_overlap_piece()
        return
    _fail_feed_stage(err)


def _feed_prime_clear() -> None:
    _FEED_PRIME["ready"] = False
    _FEED_PRIME["feed"] = None
    _FEED_PRIME["sides"] = ""
    _FEED_PRIME["blower_mm"] = None


def _feed_prime_ready() -> bool:
    return bool(_FEED_PRIME.get("ready") and _FEED_PRIME.get("feed") is not None)


def _feed_prime_lasers_present(sides: str | None = None) -> bool:
    """True si los láseres de los lados del prime siguen ON (material aún en borde)."""
    mst = _motion_status_get()
    if mst is None:
        return False
    raw = str(
        sides
        if sides is not None
        else (_FEED_PRIME.get("sides") or _run_sides() or "R")
    ).strip().upper()
    if raw == "LR":
        check = ("R", "L")
    elif raw in ("R", "L"):
        check = (raw,)
    else:
        check = ("R", "L")
    for side in check:
        block = mst.get("enc_" + side)
        if not isinstance(block, dict):
            return False
        if block.get("laser") is not True:
            return False
    return True


def _feed_prime_run(params: dict) -> bool:
    """Alimenta hasta el láser sin contar tiempo de ciclo. No latchea error de ciclo."""
    _feed_prime_clear()
    sides = _lot_cycle_sides_now() or _feed_sides_of(params)
    _set_machine_ui(
        mensaje="Adelantando alimentación para el siguiente arranque…",
        paralelo_id="",
    )
    _push_event(f"Priming alimentación ({sides}) — fuera de tiempo de ciclo.")
    if not _cycle_close_holder_encoder_for_feed(params, cycle_fail=False):
        return False
    payload = _feed_stage_payload(
        sides if sides in ("R", "L") else None,
        with_tune=not bool(_MOTION_CFG.get("ok")),
    )
    sent = _cycle_motion_send(payload, timeout_s=_MOTION_FEED_TIMEOUT_S)
    if _cycle_should_stop():
        return False
    found, ok, _err, feed, _warn = _read_feed_stage(sent)
    if not sent.get("sent") or not found or not ok:
        return False
    if _feed_stage_empty_error(feed, sides):
        return False
    prog = _target_length_mm()
    _FEED_PRIME["ready"] = True
    _FEED_PRIME["feed"] = {"R": feed.get("R"), "L": feed.get("L")}
    _FEED_PRIME["sides"] = sides
    _FEED_PRIME["blower_mm"] = prog if prog > 0 else None
    _set_machine_ui(feed=feed)
    _push_event("Material en láser. Siguiente arranque desde pinzas.")
    return True


def _feed_prime_prepare_after_segment() -> None:
    """Tras última pieza de lote/charola: dejar material listo (no cuenta en cadencia)."""
    if _CYCLE_CTRL.get("step_mode"):
        return
    if _cycle_should_stop() or _cycle_error_active():
        return
    params = _lot_runtime_params()
    if _feed_prime_run(params):
        return
    _feed_prime_clear()
    _push_event(
        "No se pudo adelantar la alimentación. El siguiente Start hará ciclo completo.",
        "warn",
    )


def _feed_prime_consume() -> bool:
    """Si hay prime válido: publica modelo actual, carga feed y arranca en paso 4."""
    global _PIECE_BLOWER_MM, _PIECE_FEED, _STEP4_CLOSES
    if not _feed_prime_ready():
        return False
    sides = str(_FEED_PRIME.get("sides") or "").strip().upper()
    if not _feed_prime_lasers_present(sides or None):
        _feed_prime_clear()
        _push_event(
            "Prime descartado: láser(es) apagados — se hará ciclo completo.",
            "warn",
        )
        return False
    sent_data = _cycle_motion_send(_motion_data_flat(_MOTION_DATA), timeout_s=2.0)
    if not sent_data.get("sent") or not _motion_cmd_ok(sent_data, "set_data"):
        _feed_prime_clear()
        _push_event("Prime descartado: no se pudo publicar set_data.", "warn")
        return False
    feed = _FEED_PRIME.get("feed") or {"R": None, "L": None}
    mm = _FEED_PRIME.get("blower_mm")
    _feed_prime_clear()
    _STEP4_CLOSES = True
    _PIECE_FEED = {"R": feed.get("R"), "L": feed.get("L")}
    if mm is not None:
        _PIECE_BLOWER_MM = mm
    _set_machine_ui(feed=_PIECE_FEED)
    _push_event("Arranque con material ya alimentado — desde paso 4.")
    return True


def _overlap_fail_holder(code: str) -> None:
    """Falla del holder en solape: aborta el ciclo al instante (no espera al paso 8)."""
    if not code or code == "stop":
        _OVERLAP["holder_error"] = "stop"
        return
    _OVERLAP["holder_error"] = code
    _OVERLAP["feed_error"] = True
    _cycle_fail(code)


def _overlap_start_holder(params: dict) -> None:
    gen = int(_OVERLAP["gen"])
    worker_gen = getattr(_CYCLE_WORKER_TLS, "gen", None)

    def run() -> None:
        if worker_gen is not None:
            _CYCLE_WORKER_TLS.gen = worker_gen
        if _OVERLAP["gen"] != gen or _cycle_should_abort():
            return
        t_holder = time.perf_counter()
        nxt = int(_LOT["cycles_done"]) + 2
        _set_machine_ui(paralelo_id="2")
        if not _cycle_close_holder_encoder_for_feed(params, cycle_fail=False):
            if _OVERLAP["gen"] != gen:
                return
            if _cycle_should_stop() or _cycle_should_abort():
                _OVERLAP["holder_error"] = "stop"
                return
            _overlap_fail_holder("E010")
            return
        if _OVERLAP["gen"] != gen:
            return
        delay_ms = max(0, int(params.get("ms_before_overlap_feed") or 0))
        _OVERLAP["feed_after_t"] = time.perf_counter() + (delay_ms / 1000.0)
        _OVERLAP["holder_ready"].set()
        _prod_log_op(
            "2",
            time.perf_counter() - t_holder,
            piece=nxt,
            parallel=True,
        )

    threading.Thread(target=run, daemon=True).start()


def _overlap_arm(params: dict) -> bool:
    """Tras cortadores OFF: set_data si cambió + holder; feed al tener holder listo."""
    if _OVERLAP["on"] or _OVERLAP["feed_done"]:
        return True
    t_arm = time.perf_counter()
    if not _cycle_push_set_data_if_needed():
        _cycle_fail("E043")
        return False
    _OVERLAP["on"] = True
    _OVERLAP["t0"] = time.time()
    _OVERLAP["feed_sent"] = False
    _OVERLAP["feed_done"] = False
    _OVERLAP["holder_error"] = ""
    _OVERLAP["feed_after_t"] = 0.0
    _OVERLAP["feed"] = None
    _OVERLAP["blower_mm"] = None
    _OVERLAP["feed_error"] = False
    _OVERLAP["feed_line"] = None
    _OVERLAP["feed_task_started"] = False
    _OVERLAP["sides"] = _lot_predict_next_cycle_sides()
    _OVERLAP["holder_ready"].clear()
    nxt = int(_LOT["cycles_done"]) + 2
    total = int(_LOT["cycles_total"])
    next_sides = _OVERLAP["sides"] or "LR"
    _set_machine_ui(
        paralelo_id="1",
        mensaje=(
            _cycle_piece_prefix()
            + f"Cortadores apagados. Ciclo {nxt} de {total} ({next_sides}) alimenta en paralelo."
        ),
    )
    _push_event(
        f"Ciclo {nxt} de {total}: bloque paralelo tras apagar cortadores ({next_sides})."
    )
    _prod_log_op(
        "1",
        time.perf_counter() - t_arm,
        piece=nxt,
        parallel=True,
    )
    _overlap_start_holder(params)
    _overlap_start_feed_task()
    return True


def _overlap_feed_hook():
    """Inyecta feed async durante lmguide_move/release_part si aún no salió.

    Si ya se disparó (try_start / hilo), solo on_line para no perder el ack.
    """
    if not _OVERLAP["on"] or _OVERLAP["feed_done"] or _OVERLAP.get("feed_error"):
        return None, None
    if _OVERLAP.get("feed_sent"):
        return None, _overlap_on_feed_line
    return _overlap_feed_inject, _overlap_on_feed_line


def _overlap_on_feed_line(msg: dict) -> None:
    if msg.get("op") == "laser_log":
        _note_laser_logs([_compact(msg)])
        return
    if msg.get("op") != "feed_stage" or _OVERLAP["feed_done"] or _OVERLAP.get("feed_error"):
        return
    _OVERLAP["feed_line"] = _compact(msg)


def _overlap_claim_feed_send(next_sides: str) -> bool:
    """True si este caller debe enviar feed_stage (evita doble disparo)."""
    with _OVERLAP_FEED_LOCK:
        if (
            not _OVERLAP["on"]
            or _OVERLAP["feed_done"]
            or _OVERLAP["feed_sent"]
            or _OVERLAP.get("feed_error")
        ):
            return False
        if not next_sides or _sides_block_next_piece():
            return False
        _OVERLAP["sides"] = next_sides
        _OVERLAP["feed_sent"] = True
        _OVERLAP["feed_t0"] = time.perf_counter()
        _prod_begin_feed_log_round()
        return True


def _overlap_unclaim_feed_send() -> None:
    with _OVERLAP_FEED_LOCK:
        if not _OVERLAP["feed_done"]:
            _OVERLAP["feed_sent"] = False


def _overlap_feed_delay_pending() -> bool:
    """True si aún no vence ms_before_overlap_feed tras holder listo."""
    t_after = float(_OVERLAP.get("feed_after_t") or 0.0)
    return bool(t_after and time.perf_counter() < t_after)


def _overlap_feed_inject():
    """None sigue esperando al holder/retardo. [] no escribe. Una lista se manda una vez."""
    if (
        not _OVERLAP["on"]
        or _OVERLAP["feed_done"]
        or _OVERLAP["feed_sent"]
        or _OVERLAP.get("feed_error")
    ):
        return []
    if _cycle_should_abort() or _OVERLAP["holder_error"]:
        return []
    if not _OVERLAP["holder_ready"].is_set():
        return None
    if _overlap_feed_delay_pending():
        return None
    next_sides = _lot_predict_next_cycle_sides()
    if not _overlap_claim_feed_send(next_sides):
        return []
    nxt = int(_LOT["cycles_done"]) + 2
    total = int(_LOT["cycles_total"])
    _set_machine_ui(
        paralelo_id="3",
        mensaje=_cycle_piece_prefix() + f"Ciclo {nxt} de {total} alimenta en paralelo ({next_sides}).",
    )
    _push_event(
        f"Ciclo {nxt} de {total}: alimentación {next_sides} en paralelo."
    )
    payload = _feed_stage_payload(
        next_sides if next_sides in ("R", "L") else None,
        with_tune=not bool(_MOTION_CFG.get("ok")),
        edge=True,
    )
    payload["async"] = True
    return [_compact(payload)]


def _overlap_fire_feed_async(next_sides: str) -> bool:
    """Dispara feed_stage async sin retener el puerto hasta el flanco."""
    if _OVERLAP.get("feed_sent") or _OVERLAP.get("feed_done"):
        return True
    if not _overlap_claim_feed_send(next_sides):
        return bool(_OVERLAP.get("feed_sent") or _OVERLAP.get("feed_done"))
    nxt = int(_LOT["cycles_done"]) + 2
    total = int(_LOT["cycles_total"])
    _set_machine_ui(
        paralelo_id="3",
        mensaje=_cycle_piece_prefix()
        + f"Ciclo {nxt} de {total} alimenta en paralelo ({next_sides}).",
    )
    _push_event(f"Ciclo {nxt} de {total}: alimentación {next_sides} en paralelo.")
    payload = _feed_stage_payload(
        next_sides if next_sides in ("R", "L") else None,
        with_tune=not bool(_MOTION_CFG.get("ok")),
        edge=True,
    )
    payload["async"] = True
    sent = _send_motion_fire(
        [_compact(payload)], peek_s=0.25, on_line=_overlap_on_feed_line, nonblocking=True
    )
    if not sent.get("sent"):
        _overlap_unclaim_feed_send()
        if sent.get("busy"):
            return False
        _OVERLAP["feed_error"] = True
        _OVERLAP["feed_error_name"] = "feed_no_reply"
        return False
    _overlap_try_accept_from_replies(sent.get("replies") or [])
    return True


def _overlap_try_start_feed() -> bool:
    """Si holder listo, retardo vencido y feed aún no salió: ServoCAN (soft) + feed async."""
    if not _OVERLAP["on"] or _OVERLAP["feed_done"] or _OVERLAP.get("feed_error"):
        return bool(_OVERLAP.get("feed_done"))
    if _OVERLAP.get("feed_sent"):
        return True
    if _cycle_should_abort() or _OVERLAP.get("holder_error"):
        return False
    if not _OVERLAP["holder_ready"].is_set():
        return False
    if _overlap_feed_delay_pending():
        return False
    next_sides = str(_OVERLAP.get("sides") or "") or _lot_predict_next_cycle_sides()
    if not next_sides or _sides_block_next_piece():
        return False
    nxt = int(_LOT["cycles_done"]) + 2
    if CYCLE_FEEDER_SOFT_AFTER_GRIP:
        t_srv = time.perf_counter()
        if not _cycle_feeder_servo(True):
            _push_event(
                "ServoCAN ON (bloque alimentación paralelo) no confirmó.",
                "warn",
            )
            _OVERLAP["feed_error"] = True
            _OVERLAP["feed_error_name"] = "feeder_servo"
            return False
        _prod_log_op(
            "SRV",
            time.perf_counter() - t_srv,
            piece=nxt,
            parallel=True,
        )
    return _overlap_fire_feed_async(next_sides)


def _replies_have_op(replies, op: str) -> bool:
    for raw in replies or []:
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") == op:
            return True
    return False


def _overlap_accept_feed(replies) -> bool:
    if _OVERLAP.get("feed_error"):
        return False
    if _OVERLAP["feed_done"]:
        return True
    found, ok, error_name, feed, warn_name = _read_feed_stage({"replies": replies})
    if not found:
        return False
    if _cycle_should_stop() and not ok:
        return False
    next_sides = str(_OVERLAP.get("sides") or "") or _lot_predict_next_cycle_sides()
    err_now = str(error_name or "").strip().lower()
    if not ok and _feed_hard_error(err_now or "feed_no_reply"):
        _OVERLAP["feed_error"] = True
        _OVERLAP["feed_error_name"] = err_now or "feed_no_reply"
        return False
    mat_side = _feed_material_side(
        err_now if not ok else "ok",
        warn=warn_name,
        feed=feed,
        sides=next_sides,
        allow_sensors=bool(not ok),
    )
    if not mat_side and ok:
        mat_side = _feed_stage_material_side(feed, next_sides) or _material_side_from_feed_error(
            warn_name
        )
    if mat_side:
        err_mat = _material_side_from_feed_error(error_name)
        _OVERLAP["feed_error"] = True
        _OVERLAP["feed_error_name"] = (
            warn_name
            or (error_name if err_mat else "")
            or f"material_{mat_side.lower()}"
        )
        _material_fail(mat_side, origin="overlap")
        return False
    empty = _feed_stage_empty_error(feed, next_sides) if ok else ""
    if not ok or empty:
        _OVERLAP["feed_error"] = True
        _OVERLAP["feed_error_name"] = empty or (error_name or "feed_no_reply")
        if empty:
            _push_event(
                "Alimentación solapada sin avance de encoder. "
                "Se pausa al cerrar esta pieza.",
                "warn",
            )
        return False
    _prod_ensure_feed_lines_from_stage(feed, next_sides)
    _OVERLAP["feed_done"] = True
    _OVERLAP["feed"] = feed
    prog = _target_length_mm()
    _OVERLAP["blower_mm"] = prog if prog > 0 else None
    _set_machine_ui(feed=feed, paralelo_id="")
    nxt = int(_LOT["cycles_done"]) + 2
    total = int(_LOT["cycles_total"])
    _push_event(f"Ciclo {nxt} de {total}: pasos 1 a 3 listos.")
    t0 = _OVERLAP.get("feed_t0")
    if t0 is not None:
        _prod_log_op(
            "3",
            time.perf_counter() - float(t0),
            piece=nxt,
            parallel=True,
            feed=feed,
        )
    return True


def _motion_drain_replies(
    want_op: str, budget_s: float, *, blocking: bool = True
) -> list[str]:
    """Lee respuestas pendientes en Motion sin enviar órdenes nuevas."""
    port = _serial_port("motion")
    if not port:
        return []
    try:
        import serial
    except ImportError:
        return []
    global _motion_serial
    wait_s = max(0.05, min(budget_s, 5.0))
    if blocking:
        if not _serial_lock.acquire(timeout=wait_s):
            return []
    elif not _serial_lock.acquire(blocking=False):
        return []
    try:
        ser = _motion_serial
        if ser is None or not ser.is_open or getattr(ser, "port", None) != port:
            return []
        return _read_lines_until_op(
            ser, want_op, budget_s, trace_prefix=None, carry=_MOTION_RX_CARRY
        )
    finally:
        _serial_lock.release()


def _motion_keep_async_lines(replies) -> None:
    """Conserva feed_stage/laser_log si otra lectura (status) los sacó del COM."""
    if not replies:
        return
    for raw in replies:
        if not isinstance(raw, str) or "sensor_event" not in raw:
            continue
        try:
            ev = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if (
            isinstance(ev, dict)
            and ev.get("op") == "sensor_event"
            and ev.get("kind") == "material"
            and ev.get("active") is False
        ):
            _side_note_material_absent(str(ev.get("side") or ""))
    if _OVERLAP.get("on"):
        _overlap_try_accept_from_replies(replies)
        return
    _note_laser_logs(replies)


def _overlap_try_accept_from_replies(replies) -> None:
    if _OVERLAP["feed_done"] or _OVERLAP.get("feed_error"):
        return
    pending = _OVERLAP.get("feed_line")
    if not replies and not pending:
        return
    _note_laser_logs(replies or [])
    pending = _OVERLAP.pop("feed_line", None)
    accept_from = list(replies or [])
    if pending and pending not in accept_from:
        accept_from.append(pending)
    if _replies_have_op(accept_from, "feed_stage"):
        if _overlap_accept_feed(accept_from) and _OVERLAP.get("feed_done"):
            _set_machine_ui(
                mensaje=(
                    _cycle_piece_prefix()
                    + "Pasos 1 a 3 listos. Esperando ReleasePart para sincronizar."
                ),
            )
    else:
        # Sin ack aún: encolar laser_log ya (no esperar feed_stage).
        _flush_laser_logs()


def _overlap_poll_feed(budget_s: float = 0.35) -> None:
    if not _OVERLAP["on"] or _OVERLAP["feed_done"] or not _OVERLAP["feed_sent"]:
        return
    lines = _motion_drain_replies("feed_stage", budget_s, blocking=budget_s >= 0.35)
    if not lines:
        return
    _note_laser_logs(lines)
    pending = _OVERLAP.pop("feed_line", None)
    accept_from = list(lines or [])
    if pending and pending not in accept_from:
        accept_from.append(pending)
    if _replies_have_op(accept_from, "feed_stage"):
        _overlap_accept_feed(accept_from)
    else:
        _flush_laser_logs()


def _overlap_send_feed_blocking() -> bool:
    """Asegura feed disparado y, si ya corrió, recoge el ack (sync / fallback)."""
    if _OVERLAP["feed_done"]:
        return True
    if _cycle_should_stop():
        return False
    if _OVERLAP["holder_error"] and not _OVERLAP["holder_ready"].is_set():
        _cycle_fail(_OVERLAP["holder_error"] if _OVERLAP["holder_error"] != "stop" else "E010")
        return False
    if not _OVERLAP["holder_ready"].wait(_OVERLAP_HOLDER_WAIT_S):
        if _cycle_should_stop():
            return False
        _cycle_fail(_OVERLAP["holder_error"] or "E010")
        return False
    while _overlap_feed_delay_pending():
        if _cycle_should_stop() or _cycle_should_abort():
            return False
        time.sleep(0.01)
    if not _OVERLAP["feed_sent"]:
        if not _overlap_try_start_feed():
            if _OVERLAP.get("feed_error"):
                return False
            next_sides = str(_OVERLAP.get("sides") or "") or _lot_predict_next_cycle_sides()
            if CYCLE_FEEDER_SOFT_AFTER_GRIP:
                nxt = int(_LOT["cycles_done"]) + 2
                t_srv = time.perf_counter()
                if not _cycle_feeder_servo(True):
                    _OVERLAP["feed_error"] = True
                    _OVERLAP["feed_error_name"] = "feeder_servo"
                    return False
                _prod_log_op(
                    "SRV",
                    time.perf_counter() - t_srv,
                    piece=nxt,
                    parallel=True,
                )
            if not _overlap_fire_feed_async(next_sides):
                if not _overlap_claim_feed_send(next_sides):
                    _overlap_poll_feed(2.0)
                    return bool(_OVERLAP["feed_done"]) or not _OVERLAP.get("feed_error")
                payload = _feed_stage_payload(
                    next_sides if next_sides in ("R", "L") else None,
                    with_tune=not bool(_MOTION_CFG.get("ok")),
                    edge=True,
                )
                sent = _cycle_motion_send(payload, timeout_s=_MOTION_FEED_TIMEOUT_S)
                if _cycle_should_stop():
                    return False
                if not sent.get("sent"):
                    _overlap_unclaim_feed_send()
                    _cycle_fail(sent.get("code") or "E043")
                    return False
                return _overlap_accept_feed(sent.get("replies") or [])
    _overlap_poll_feed(2.0)
    return bool(_OVERLAP["feed_done"]) or not _OVERLAP.get("feed_error")


def _overlap_start_feed_task() -> None:
    """Arranca alimentación N+1 sin bloquear descarga/ReleasePart."""
    if (
        not _OVERLAP["on"]
        or _OVERLAP["feed_done"]
        or _OVERLAP["feed_sent"]
        or _OVERLAP["feed_task_started"]
    ):
        return
    _OVERLAP["feed_task_started"] = True
    gen = int(_OVERLAP["gen"])
    worker_gen = getattr(_CYCLE_WORKER_TLS, "gen", None)

    def run() -> None:
        if worker_gen is not None:
            _CYCLE_WORKER_TLS.gen = worker_gen
        try:
            if _OVERLAP["gen"] != gen or _cycle_should_abort():
                return
            if not _OVERLAP["holder_ready"].wait(_OVERLAP_HOLDER_WAIT_S):
                return
            deadline = time.time() + 6.0
            while time.time() < deadline:
                if _OVERLAP["gen"] != gen or _cycle_should_abort():
                    return
                if _OVERLAP["feed_sent"] or _OVERLAP["feed_done"]:
                    return
                if _OVERLAP.get("feed_error") or _OVERLAP.get("holder_error"):
                    return
                if _overlap_try_start_feed():
                    return
                time.sleep(0.05)
        finally:
            if not _OVERLAP["feed_sent"] and not _OVERLAP["feed_done"]:
                _OVERLAP["feed_task_started"] = False

    threading.Thread(target=run, daemon=True).start()


def _overlap_wait_feed_done(timeout_s: float = _MOTION_FEED_OVERLAP_TIMEOUT_S) -> bool:
    """Punto único de sync: ReleasePart ya OK; espera FeedStage antes del STEP 04.

    Tope Python = firmware FeedStage (5 s) + margen COM; el MCU reporta E033/E034.
    """
    if not _OVERLAP["on"]:
        return True
    if _OVERLAP["feed_error"]:
        _overlap_apply_feed_error()
        return False
    if _OVERLAP["feed_done"]:
        return True
    t_sync = time.perf_counter()
    total = int(_LOT["cycles_total"])
    nxt = int(_LOT["cycles_done"]) + 1
    sync_piece = int(_LOT["cycles_done"]) + 2
    _set_machine_ui(
        estado="running",
        estado_label="Ciclo en marcha",
        mensaje=(
            _cycle_piece_prefix()
            + f"Pieza {nxt} de {total}: sync ReleasePart∩Feed (paso 3 en paralelo)…"
        ),
        en_curso=True,
    )
    if not _OVERLAP["feed_sent"] and not _OVERLAP["feed_task_started"]:
        _overlap_start_feed_task()
    deadline = time.time() + timeout_s
    blocking_after = time.time() + 0.75
    while time.time() < deadline:
        if _cycle_should_stop():
            return False
        if _OVERLAP["feed_error"]:
            _overlap_apply_feed_error()
            return False
        if _OVERLAP["feed_done"]:
            _prod_log_op(
                "SYNC",
                time.perf_counter() - t_sync,
                piece=sync_piece,
                parallel=True,
            )
            return True
        existing = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
        if _cycle_should_abort() and not _material_error_code(existing):
            return False
        _overlap_poll_feed(1.0)
        if not _OVERLAP["feed_done"] and not _OVERLAP["feed_sent"]:
            if not _OVERLAP["feed_task_started"]:
                _overlap_start_feed_task()
            elif time.time() >= blocking_after:
                if not _overlap_send_feed_blocking():
                    if _OVERLAP["feed_error"]:
                        _overlap_apply_feed_error()
                        return False
                    if _MACHINE_STATE.get("ciclo_error") or _cycle_should_abort():
                        return False
                blocking_after = time.time() + 2.0
        time.sleep(0.05)
    _overlap_poll_feed(2.0)
    if _OVERLAP["feed_done"]:
        _prod_log_op(
            "SYNC",
            time.perf_counter() - t_sync,
            piece=sync_piece,
            parallel=True,
        )
        return True
    if _OVERLAP["feed_error"]:
        _overlap_apply_feed_error()
        return False
    mat_miss = _feed_material_side("feed_overlap_timeout")
    if mat_miss:
        _OVERLAP["feed_error"] = True
        _OVERLAP["feed_error_name"] = f"material_{mat_miss.lower()}"
        _material_fail(mat_miss, origin="overlap")
        _overlap_apply_feed_error()
        return False
    _cycle_fail("E038", detail="feed_overlap_timeout")
    return False


def _overlap_handoff() -> tuple[int, float | None]:
    """Paso 8 ya acabó (home, pinzas abiertas) y los pasos 1 a 3 también."""
    if not _OVERLAP["feed_done"]:
        return 0, None
    global _PIECE_BLOWER_MM, _PIECE_FEED, _STEP4_CLOSES
    mm = _OVERLAP["blower_mm"]
    t0 = _OVERLAP["t0"]
    feed = _OVERLAP["feed"]
    next_sides = str(_OVERLAP.get("sides") or "") or _lot_next_cycle_sides()
    _overlap_reset()
    if _LOT.get("active") and next_sides:
        _LOT["cycle_sides"] = next_sides
    _STEP4_CLOSES = True
    if mm is not None:
        _PIECE_BLOWER_MM = mm
    if feed is not None:
        _PIECE_FEED = {"R": feed.get("R"), "L": feed.get("L")}
        _set_machine_ui(feed=feed)
    _push_event("Home con pinzas abiertas. El paso 4 cierra y sigue.")
    return 3, t0


def _finish_piece_idle(mensaje: str) -> None:
    global _LAST_PIECE_S, _PIECE_TICK0, _LOT_T0, _FEED_EDGE_NEXT
    lot_elapsed = 0.0
    if _LOT_T0 is not None:
        lot_elapsed = max(0.0, time.time() - _LOT_T0)
    elif _LAST_PIECE_S:
        lot_elapsed = float(_LAST_PIECE_S)
    lot_done = _lot_targets_met() or (
        int(_LOT.get("qty_total") or 0) > 0
        and _lot_pieces_done_total() >= int(_LOT.get("qty_total") or 0)
    )
    _release_cut_paths()
    _LOT["active"] = False
    _LOT["tray_wait"] = False
    _LOT["home_before"] = False
    _LOT["purge_before"] = False
    _FEED_EDGE_NEXT = False
    _CYCLE_CTRL["step_mode"] = False
    _PIECE_TICK0 = None
    _LOT_T0 = None
    lote_banner = lot_done and str(mensaje or "").startswith("Lote terminado")
    label = "Lote terminado" if lote_banner else "En espera"
    _set_machine_ui(
        estado="idle",
        estado_label=label,
        mensaje=mensaje,
        en_curso=False,
        ciclo_error="",
        step_id="",
        step_index=len(CYCLE_STEPS) if lot_done else 0,
        progreso_pct=100 if lot_done else _lot_progress_pct(0),
        tiempo_ciclo_s=round(_LAST_PIECE_S, 1),
        tiempo_corriendo_s=round(lot_elapsed, 1) if lot_done else 0,
        paralelo_id="",
    )
    with _STATE_LOCK:
        _MACHINE_STATE["tiempo_estimado_s"] = 0 if lot_done else None
        if lote_banner:
            _MACHINE_STATE["lote_terminado_until"] = time.time() + _ANDON_TERMINADO_S
            _mark_work_order_finished()
        else:
            _MACHINE_STATE["lote_terminado_until"] = 0.0
    if lote_banner:
        _andon_publish_from_state()
    _overlap_reset()
    _cycle_latch_reset()
    _lm_confirm_invalidate()
    _prefeeder_lock_after_cycle_async()


def _enter_tray_wait(deposits: int) -> None:
    _LOT["tray_wait"] = True
    _cadence_mark_interrupted()
    lot_elapsed = 0.0
    if _LOT_T0 is not None:
        lot_elapsed = max(0.0, time.time() - _LOT_T0)
    _set_machine_ui(
        estado="paused",
        estado_label="Charola llena",
        mensaje=f"Charola llena — {deposits} ciclos. Vacía la charola y confirma.",
        en_curso=True,
        step_id="",
        step_index=0,
        progreso_pct=_lot_progress_pct(0),
        tiempo_ciclo_s=round(_LAST_PIECE_S, 1),
        tiempo_corriendo_s=round(lot_elapsed, 1),
        paralelo_id="",
    )
    _push_event(f"Charola llena — {deposits} ciclos.", "warn")
    _overlap_reset()
    _cycle_latch_reset()
    _lm_confirm_invalidate()


def _home_after_tray() -> bool:
    _LOT["home_before"] = False
    _set_machine_ui(
        estado="running",
        estado_label="Ciclo en marcha",
        mensaje="Charola vacía. Regresando el eje a cero.",
        en_curso=True,
    )
    home = {
        "op": "lmguide_move",
        "target": "home",
        "move_id": _next_lm_move_id(),
        **_lm_move_exec_fields(_load_motion_tune(), for_cut=False),
    }
    sent = _cycle_motion_send(home, timeout_s=_MOTION_LM_MOVE_TIMEOUT_S)
    if _motion_cmd_serial_ok(sent, "E043"):
        return True
    _LOT["tray_wait"] = True
    _push_event("El eje no volvió a cero. Confirma otra vez cuando pueda moverse.", "error")
    _set_machine_ui(
        estado="paused",
        estado_label="Charola llena",
        mensaje="El eje no volvió a cero. Vacía la charola y confirma otra vez.",
        en_curso=True,
    )
    return False


def _piece_log_name() -> str:
    if _LOT["active"]:
        r, l = _lot_display_pieces(preview=True)
        qty = int(_LOT.get("qty_total") or 0)
        sides = _lot_cycle_sides_now()
        return f"Pieza QTY {qty:03d} | R{r:03d}/L{l:03d} ({sides})"
    msg = str(_MACHINE_STATE.get("mensaje") or "").rstrip(".")
    if msg.startswith("Pieza de prueba"):
        return msg
    return "Pieza"


def _run_one_piece(start_index: int, started_at: float | None = None) -> bool:
    global _PIECE_TICK0, _CADENCE_RECORDED
    global _PIECE_FEED, _CYCLE_SET_DATA_ON_HOME
    params = _lot_runtime_params()
    _CYCLE_SET_DATA_ON_HOME = False
    regime = bool(started_at is not None and start_index > 0 and _PREV_PIECE_END_T is not None)
    fresh = start_index <= 0 and not regime
    if start_index <= 6:
        _CADENCE_RECORDED = False
    if not regime:
        if _PIECE_TICK0 is None:
            _PIECE_TICK0 = time.time()
    piece_wall0 = _PIECE_TICK0 if _PIECE_TICK0 is not None else time.time()
    piece_num = int(_LOT["cycles_done"]) + 1 if _LOT.get("active") else 1
    name = _piece_log_name()
    if _LOT.get("active"):
        _prod_note_piece_segment()
    if fresh:
        _PIECE_FEED = {"R": None, "L": None}
        _push_event(f"{name} inicia.")
        _set_machine_ui(
            estado="running",
            estado_label="Ciclo en marcha",
            mensaje=_cycle_piece_prefix() + "LM Guide a home (absoluto).",
            en_curso=True,
            step_id="1",
            step_index=0,
        )
        if not _cycle_sync_motion_config(reason="start"):
            return False
        if not _cycle_lm_home_absolute(with_set_data=True):
            return False
        if not _CYCLE_CTRL.get("step_mode") and _feed_prime_consume():
            start_index = 3
            _push_event("Home listo. Material ya alimentado: sigue en pinzas.")
    for idx in range(start_index, len(CYCLE_STEPS)):
        step = CYCLE_STEPS[idx]
        step_id = step["id"]
        t_step = time.perf_counter()
        if _cycle_should_abort():
            return False
        if not _material_check_during_cycle(step_id):
            return False
        _cycle_enter_step(step_id, idx)
        if not _cycle_assert_preconditions(idx):
            return False
        ok = _cycle_run_step(step_id, params)
        if _cycle_error_active():
            return False
        step_s = time.perf_counter() - t_step
        if ok:
            _prod_log_op(step_id, step_s, piece=piece_num, parallel=False)
        elif not _MACHINE_STATE.get("ciclo_error"):
            global _PROD_LAST_ERROR
            if not _PROD_LAST_ERROR:
                _PROD_LAST_ERROR = str(
                    _MACHINE_STATE.get("mensaje") or "falló"
                ).strip()
            _prod_emit_pending_piece_close()
        if not ok:
            if _MACHINE_STATE.get("ciclo_error"):
                return False
            return False
        _cycle_latch_mark_step_done(idx)
        elapsed = time.time() - piece_wall0
        _set_machine_ui(tiempo_corriendo_s=round(elapsed, 1))
        if _CYCLE_CTRL["pause_after_step"].is_set():
            next_idx = idx + 1
            step_mode = bool(_CYCLE_CTRL.get("step_mode"))
            if step_mode and next_idx >= len(CYCLE_STEPS):
                _CYCLE_CTRL["pause_after_step"].clear()
                _cadence_mark_interrupted()
            elif next_idx < len(CYCLE_STEPS):
                _CYCLE_CTRL["pause_after_step"].clear()
                _cadence_mark_interrupted()
                next_step = CYCLE_STEPS[next_idx]["id"]
                if step_mode:
                    nxt = CYCLE_STEPS[next_idx]
                    msg = (
                        f"Paso {step_id} listo. Siguiente: {nxt['id']} — {nxt['label']}. "
                        "Pulsa «Siguiente paso»."
                    )
                    label = "Paso a paso"
                    event = f"Paso a paso — paso {step_id} completado."
                else:
                    msg = ""
                    label = "Pausa"
                    event = "Pausa — paso actual completado."
                pause_elapsed = round(max(0.0, elapsed), 1)
                _set_machine_ui(
                    estado="paused",
                    estado_label=label,
                    mensaje=msg,
                    en_curso=True,
                    step_id=next_step,
                    step_index=next_idx,
                    tiempo_corriendo_s=pause_elapsed,
                )
                _push_event(event, "warn")
                _prefeeder_process_halt_async()
                return False
    _prod_emit_pending_piece_close()
    credited = ()
    if _LOT.get("active"):
        credited = _lot_credit_completed_piece()
    if credited:
        _push_event(
            f"{name} cuenta "
            + ("+".join(credited) if credited else "0")
            + f" → R{_LOT.get('pieces_r', 0)}/L{_LOT.get('pieces_l', 0)}."
        )
    if _MATERIAL_REC.get("pending_sides") and not _MATERIAL_REC.get("defer_finish"):
        _material_commit_sides()
    if _CADENCE_RECORDED and _LAST_PIECE_S > 0:
        tag = " (régimen)" if regime else (" (primera)" if fresh else "")
        _push_event(f"{name} termina en {_LAST_PIECE_S:.1f} s{tag}.")
    else:
        _push_event(f"{name} termina.")
    return True


def _cycle_worker(start_index: int = 0, gen: int = 0) -> None:
    _CYCLE_WORKER_TLS.gen = int(gen)
    lot_mode = bool(_LOT["active"])
    index = start_index
    started_at = None
    try:
        while True:
            if not _cycle_worker_is_current(gen) or _cycle_should_abort():
                return
            if (
                lot_mode
                and index == 0
                and int(_LOT.get("cycles_done") or 0) == 0
                and _LOT.get("purge_before")
            ):
                _ROUTINE["stop"].clear()
                dual = str(_LOT.get("sides") or _lot_cycle_sides_now() or "").upper() in (
                    "LR",
                    "RL",
                    "BOTH",
                    "AMBOS",
                )
                _set_machine_ui(
                    estado_label="Ciclo en marcha",
                    mensaje="Purga inicial…",
                )
                _prod_write("PURGA | START")
                _op_ui_log_action("purga_start")
                ok_purge = _auto_purge_core(dual=dual)
                _prod_write("PURGA | END" if ok_purge else "PURGA | ABORTADA")
                _op_ui_log_action("purga_end" if ok_purge else "purga_abort")
                if not _cycle_worker_is_current(gen) or _cycle_should_abort():
                    return
                if not ok_purge or _ROUTINE["stop"].is_set():
                    _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
                    if _ROUTINE["stop"].is_set() or _cycle_should_stop():
                        return
                    _set_machine_ui(
                        estado="paused",
                        estado_label="Purga pendiente",
                        mensaje="La purga inicial no se completó. Pulsa Reanudar.",
                        en_curso=True,
                        step_id="1",
                        step_index=0,
                    )
                    return
                _LOT["purge_before"] = False
                _sides_refresh_ready(mark_purge_ok=True)
                _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
                _set_machine_ui(
                    estado="running",
                    estado_label=(
                        "Paso a paso"
                        if _CYCLE_CTRL.get("step_mode")
                        else "Ciclo en marcha"
                    ),
                    mensaje="Secuencia automática iniciada.",
                )
            if lot_mode and index == 0 and any(_prefeeder_side_in_standby(s) for s in ("R", "L")):
                next_sides = _lot_next_cycle_sides()
                if not next_sides:
                    _set_machine_ui(
                        estado="paused", estado_label="PreAlimentador en espera",
                        mensaje="PreAlimentador en espera. Pulsa Reanudar cuando haya material.",
                        en_curso=True, step_id="1", step_index=0,
                    )
                    _prefeeder_process_halt_async(stabilize=False)
                    return
                _LOT["cycle_sides"] = next_sides
            if _LOT["home_before"] and not _home_after_tray():
                return
            if not _run_one_piece(index, started_at):
                if (
                    _OVERLAP.get("on")
                    and _OVERLAP.get("feed_error")
                    and not _cycle_should_stop()
                ):
                    _overlap_apply_feed_error()
                return
            _mant_add_cycle()
            if not lot_mode:
                if _cycle_worker_is_current(gen):
                    _finish_piece_idle("Ciclo completado.")
                    if str(_MACHINE_STATE.get("rutina") or "") == "checklist":
                        _ROUTINE["checklist_cut_ok"] = True
                return
            if not _cycle_worker_is_current(gen) or _cycle_should_abort() or not _LOT["active"]:
                return
            _apply_deferred_cut_comp()
            _cut_piece_reset()
            _LOT["cycles_done"] += 1
            done = _LOT["cycles_done"]
            total = _LOT["cycles_total"]
            deposits = int(_LOT["deposits_per_tray"] or 0)
            _cycle_latch_reset()
            _lm_confirm_invalidate()
            if not _overlap_wait_feed_done():
                rec_wait = _recovery_get()
                if (
                    rec_wait.get("active")
                    and rec_wait.get("kind") == "material"
                    and not str(rec_wait.get("step") or "")
                ):
                    _material_after_overlap_piece()
                return
            rec_wait = _recovery_get()
            if rec_wait.get("active") and rec_wait.get("kind") == "material" and rec_wait.get("origin") == "overlap":
                _material_commit_sides()
            nxt = _lot_next_cycle_sides()
            if not nxt and not _lot_targets_met():
                if (not _SIDE_READY.get("R")) and (not _SIDE_READY.get("L")):
                    _SIDE_READY["both_empty_lock"] = True
                rec_end = _recovery_get()
                if rec_end.get("active") and rec_end.get("kind") == "material":
                    if not str(rec_end.get("step") or ""):
                        _material_after_overlap_piece()
                    return
                _set_machine_ui(
                    estado="paused",
                    estado_label="Sin material",
                    mensaje="Se requiere material en ambos lados"
                    if not _sides_ready_mask()
                    else "Esperando material del lado pendiente",
                    en_curso=True,
                    progreso_pct=_lot_progress_pct(0),
                    tiempo_ciclo_s=round(_LAST_PIECE_S, 1),
                )
                return
            if nxt:
                _LOT["cycle_sides"] = nxt
            catchup = _lot_catchup_side()
            ui_kw = {
                "progreso_pct": _lot_progress_pct(0),
                "tiempo_ciclo_s": round(_LAST_PIECE_S, 1),
            }
            if catchup:
                ui_kw["estado_label"] = "Reponiendo"
                ui_kw["mensaje"] = _lot_catchup_notice(catchup)
            elif nxt == "LR" and str(_LOT.get("sides") or "").upper() in (
                "LR",
                "RL",
                "BOTH",
                "AMBOS",
            ):
                if (_MACHINE_STATE.get("estado_label") or "") == "Reponiendo":
                    ui_kw["estado_label"] = (
                        "Paso a paso"
                        if _CYCLE_CTRL.get("step_mode")
                        else "Ciclo en marcha"
                    )
            _set_machine_ui(**ui_kw)
            if _lot_targets_met():
                avg_cadence = (
                    sum(_PROD_CADENCE_SAMPLES) / len(_PROD_CADENCE_SAMPLES)
                    if _PROD_CADENCE_SAMPLES
                    else 0.0
                )
                _prod_log_summary(done, total, avg_cadence)
                pr = int(_LOT.get("pieces_r") or 0)
                pl = int(_LOT.get("pieces_l") or 0)
                qty = int(_LOT.get("qty_total") or 0)
                if _CYCLE_CTRL.get("step_mode"):
                    _push_event("Prueba paso a paso terminada.")
                    _finish_piece_idle("Prueba paso a paso terminada.")
                else:
                    _feed_prime_prepare_after_segment()
                    _push_event(f"Lote terminado. QTY {qty} | R{pr}/L{pl}.")
                    _finish_piece_idle("Lote terminado")
                return
            batch = int(_LOT.get("batch_size") or 0)
            if batch and done % batch == 0 and _serial_port("andon"):
                _send_andon_serial([_compact({"op": "batch_terminado"})])
            if deposits and done % deposits == 0:
                _feed_prime_prepare_after_segment()
                _enter_tray_wait(deposits)
                return
            if not _cycle_worker_is_current(gen) or _cycle_should_abort():
                return
            index, started_at = _overlap_handoff()
            if _CYCLE_CTRL["pause_after_step"].is_set():
                _CYCLE_CTRL["pause_after_step"].clear()
                _cadence_mark_interrupted()
                step = (
                    CYCLE_STEPS[index]
                    if 0 <= index < len(CYCLE_STEPS)
                    else CYCLE_STEPS[0]
                )
                _set_machine_ui(
                    estado="paused",
                    estado_label="Pausa",
                    mensaje="",
                    en_curso=True,
                    step_id=step["id"],
                    step_index=index,
                    progreso_pct=_lot_progress_pct(0),
                    tiempo_ciclo_s=round(_LAST_PIECE_S, 1),
                    tiempo_corriendo_s=0,
                    paralelo_id="",
                )
                _push_event("Pausa — pieza completada.", "warn")
                _prefeeder_process_halt_async()
                return
            catchup_now = _lot_catchup_side()
            if catchup_now:
                notice = _lot_catchup_notice(catchup_now)
                _push_event(notice, "warn")
                _set_machine_ui(estado_label="Reponiendo", mensaje=notice)
            if index == 0:
                _set_machine_ui(
                    feed={"R": None, "L": None},
                    tiempo_ciclo_s=round(_LAST_PIECE_S, 1),
                    tiempo_corriendo_s=0,
                    paralelo_id="",
                )
            else:
                _set_machine_ui(
                    tiempo_ciclo_s=round(_LAST_PIECE_S, 1),
                    tiempo_corriendo_s=0,
                    paralelo_id="",
                )
    except Exception as exc:
        if _cycle_worker_is_current(gen):
            _cycle_motion_halt_for_error()
            if not _cycle_error_active():
                _cycle_fail(
                    "E000",
                    mensaje=f"Ciclo abortado por excepción interna: {exc}",
                )
    finally:
        with _CYCLE_SPAWN_LOCK:
            is_self = _CYCLE_CTRL.get("thread") is threading.current_thread()
            is_owner = _cycle_worker_is_current(gen) and is_self
            if is_self:
                _CYCLE_CTRL["thread"] = None
                _CYCLE_CTRL["pause_after_step"].clear()
            if not is_owner:
                return
            stop_req = _CYCLE_CTRL["stop"].is_set()
            if stop_req:
                _CYCLE_CTRL["stop"].clear()
                _CYCLE_CTRL["step_mode"] = False
        if stop_req:
            _cycle_stop_idle()
        else:
            with _STATE_LOCK:
                stuck_running = (
                    bool(_MACHINE_STATE.get("ciclo_en_curso") or _LOT.get("active"))
                    and _MACHINE_STATE.get("estado") == "running"
                    and not str(_MACHINE_STATE.get("ciclo_error") or "").strip()
                )
            rec_end = _recovery_get()
            if (
                rec_end.get("active")
                and rec_end.get("kind") == "material"
                and not str(rec_end.get("step") or "")
            ):
                if rec_end.get("origin") == "overlap" or _MATERIAL_REC.get("defer_finish"):
                    _material_after_overlap_piece()
                else:
                    _material_enter_ui(step="auto", healthy_completed=False)
            elif stuck_running and _cycle_worker_is_current(gen):
                _cycle_fail(
                    "E043",
                    mensaje="Ciclo detenido sin respuesta del Motion. Revisa COM o el firmware.",
                )


def _active_fault_message(*, safety: bool = True) -> str:
    """Falla vigente de PLC (y seguridad Motion si safety) en lectura puntual; "" si no hay."""
    codes: list[str] = []
    if _serial_port("plc"):
        codes.extend(_plc_fault_codes_ops(_plc_status_get()))
    if safety and _serial_port("motion"):
        mst = _motion_status_get()
        if isinstance(mst, dict) and mst.get("safety") is True:
            codes.append("E039")
    return error_codes.format_messages(codes) if codes else ""


def _cycle_blocked_by_routine() -> str:
    if not (_MACHINE_STATE.get("checklist") or {}).get("ok"):
        return "Completa la revisión de arranque antes de Iniciar."
    if _MACHINE_STATE.get("post_error_purga"):
        return "Tras un error: Reset y completa la purga antes de Iniciar o Reanudar."
    if _MACHINE_STATE.get("rutina") == "purga":
        return "Hay una purga en curso."
    return _motion_owner_busy()


def _cycle_fence_error(stop_epoch: int | None) -> str:
    if (_CYCLE_CTRL.get("stopping") or
        (stop_epoch is not None and stop_epoch != _CYCLE_CTRL.get("stop_epoch", 0))):
        return "Detener canceló la solicitud anterior. Verifica el estado y vuelve a iniciar."
    return ""


def _cycle_start(
    *, step_mode: bool = False, confirm_single_side: str = "",
    stop_epoch: int | None = None, expected_cantidad: int | None = None,
) -> tuple[bool, str]:
    global _CUT_PENDING
    with _CYCLE_SPAWN_LOCK:
        stop_epoch = _CYCLE_CTRL.get("stop_epoch", 0) if stop_epoch is None else stop_epoch
        if error := _cycle_fence_error(stop_epoch):
            return False, error
    blocked = _cycle_blocked_by_routine()
    if blocked:
        return False, blocked
    if _MACHINE_STATE.get("ciclo_error"):
        return False, "Hay un error activo. Usa Reset cuando la condición se haya corregido."
    if _LOT["tray_wait"]:
        return False, "La charola está llena. Vacía y confirma, o pulsa Detener."
    rec_block = _recovery_get()
    if rec_block.get("active") and rec_block.get("kind") == "material":
        if str(rec_block.get("step") or "") != "listo":
            return False, "Termina la recuperación de material antes de Iniciar."
    if _WORK_ORDER_FETCHING:
        return False, "Espera a que termine la consulta de la orden."
    if _lote_terminado_active():
        return False, "Espera a que termine el aviso de lote terminado."
    if not _is_develop() and str(_WORK_ORDER.get("status") or "") != "cargada":
        return False, "Carga una orden válida antes de Iniciar."
    modelo_id = str(_MOTION_DATA.get("modelo_id") or _MACHINE_STATE.get("numero_modelo") or "").strip()
    length = _target_length_mm()
    if not modelo_id or length <= 0:
        return False, "Carga una orden o activa Develop antes de Start."
    params = _load_cycle_params()
    sides = _feed_sides_of(params)
    mat_on = _material_motion_sides_on()
    conf = str(confirm_single_side or "").strip().upper()
    if mat_on == "":
        _set_machine_ui(
            estado="paused" if (_LOT.get("active") or _MACHINE_STATE.get("ciclo_en_curso")) else "idle",
            estado_label="Sin material",
            mensaje="Sin material",
        )
        return False, "Sin material"
    if mat_on in ("R", "L"):
        if conf not in (mat_on, "OK", "1", "YES", "SI", "SÍ"):
            return (
                False,
                f"CONFIRM_SIDE:{mat_on}",
            )
        sides = mat_on
        _SIDE_READY[mat_on] = True
        _SIDE_READY["need_purge_" + mat_on] = False
        _SIDE_READY["purge_ok_" + mat_on] = False
        other = "L" if mat_on == "R" else "R"
        _SIDE_READY[other] = False
        _SIDE_READY["both_empty_lock"] = False
    elif mat_on == "LR":
        if sides not in ("R", "L", "LR"):
            sides = "LR"
        for s in ("R", "L"):
            _SIDE_READY[s] = True
            _SIDE_READY["need_purge_" + s] = False
            _SIDE_READY["purge_ok_" + s] = False
        _SIDE_READY["both_empty_lock"] = False
    if not any(_SIDE_READY.get(side) for side in sides):
        _set_machine_ui(
            estado="paused" if (_LOT.get("active") or _MACHINE_STATE.get("ciclo_en_curso")) else "idle",
            estado_label="Sin material",
            mensaje="Lados inhabilitados. Usa «Habilitar lado» con material presente.",
        )
        return False, "Lados inhabilitados. Usa «Habilitar lado» con material presente."
    if step_mode:
        qty = 2 if sides == "LR" else 1
        cycles, qty_err = _order_cycles(qty, sides)
    else:
        try:
            qty = int(_MACHINE_STATE.get("cantidad") or 0)
        except (TypeError, ValueError):
            qty = 0
        if expected_cantidad is not None and qty != expected_cantidad:
            return False, "La cantidad no coincide con la guardada. Vuelve a guardar antes de Iniciar."
        cycles, qty_err = _order_cycles(qty, sides)
    if qty_err:
        return False, qty_err
    if step_mode:
        cycles = 1
    plan, plan_err = _tray_plan(length, params)
    if plan_err:
        return False, plan_err
    ready, link_err = _links_ready_for_cycle()
    if not ready:
        return False, link_err
    plc_fault = _active_fault_message(safety=False)
    if plc_fault:
        return False, plc_fault
    ready, motion_err = _motion_ready_for_cycle()
    if not ready:
        return False, motion_err
    if _prefeeder_required():
        st = _prefeeder_refresh_cache()
        if st and not _prefeeder_fault_codes_active(st):
            armed, msg = _prefeeder_prepare_operator_rearm(sides)
            if not armed:
                return False, msg
            st = _PF_CACHED_STATUS or st
        if not st:
            msg = error_codes.format_message("E092")
            _prefeeder_mark_com_result(False, msg)
            return False, msg
        if not _prefeeder_status_ready(st, sides=sides):
            msg = _prefeeder_not_ready_message(st)
            link_codes = _prefeeder_side_link_codes(st)
            if not st or link_codes:
                _prefeeder_mark_com_result(False, msg)
            return False, msg
        ok_h, err_h = _prefeeder_unlock_and_wait_holgura(
            sides, stop_epoch=stop_epoch, allow_remaining_material=True
        )
        if not ok_h:
            return False, err_h
    try:
        _send_motion_urgent(['{"op":"sensor_events_clear"}'])
    except Exception:
        pass
    _sides_refresh_ready(mark_purge_ok=True)
    if not step_mode:
        _announce_trays(cycles, plan)
    global _LOT_SEQ, _PROD_CADENCE_SAMPLES, _PREV_PIECE_END_T, _PIECE_TICK0, _LOT_T0
    global _CADENCE_T0, _CADENCE_INTERRUPTED, _CADENCE_RECORDED
    global _PROD_PIECE_SEG_KEY, _PROD_LAST_ERROR
    def _abort_after_holgura_wait(err: str) -> tuple[bool, str]:
        if _prefeeder_required():
            _prefeeder_set_feed_lock(True)
        return False, err

    with _CYCLE_SPAWN_LOCK:
        if error := _cycle_fence_error(stop_epoch):
            return _abort_after_holgura_wait(error)
        if not step_mode and _MACHINE_STATE.get("cantidad") != qty:
            return _abort_after_holgura_wait(
                "La cantidad cambió durante Iniciar. Vuelve a intentarlo."
            )
        if _cycle_thread_alive():
            return _abort_after_holgura_wait("Hay un ciclo en ejecución.")
        if _PF_OPERATOR_STOP:
            return _abort_after_holgura_wait(
                "El PreAlimentador está detenido. Pulsa Iniciar o Reanudar de nuevo."
            )
        if _LOT["active"]:
            return _abort_after_holgura_wait(
                "Hay un lote en curso. Reanuda o pulsa Detener."
            )
        _LOT_SEQ += 1
        _PROD_CADENCE_SAMPLES = []
        _CADENCE_INTERRUPTED = False
        _CADENCE_RECORDED = False
        _CADENCE_T0 = time.perf_counter()
        _PROD_PIECE_SEG_KEY = None
        _PROD_LAST_ERROR = ""
        _prod_clear_piece_close_buffers()
        _LOT["active"] = True
        _LOT["log_id"] = _LOT_SEQ
        _LOT["tray_wait"] = False
        _LOT["home_before"] = False
        _MACHINE_STATE["lote_terminado_until"] = 0.0
        _LOT["purge_before"] = not bool(step_mode)
        _LOT["cycles_total"] = cycles
        _LOT["cycles_done"] = 0
        _lot_init_piece_targets(qty, sides)
        if not step_mode:
            _gross_time_open()
        _LOT["stacks"] = plan["stacks"]
        _LOT["deposits_per_tray"] = plan["deposits"]
        _LOT["batch_size"] = plan["batch_size"]
        _LOT["cut_mm"] = plan["cut_mm"]
        _LOT["cut_offset_mm"] = 0.0
        _LOT["length_mm"] = plan["length_mm"]
        ok_cfg, err_cfg = _freeze_lot_cut_cfg(params, float(plan["length_mm"]))
        if not ok_cfg:
            _LOT["active"] = False
            return _abort_after_holgura_wait(err_cfg or "Plan de corte inválido.")
        ok_paths, path_err = _ensure_cut_paths(_LOT.get("cut_cfg"))
        if not ok_paths:
            _release_cut_paths()
            _LOT["active"] = False
            return _abort_after_holgura_wait(path_err or "No se configuraron las rutas de corte.")
        _CUT_PENDING = None
        _cut_piece_reset()
        _CUT_PIECE["kind"] = "inicial"
        _LOT["scrap_mm"] = plan["scrap_mm"]
        _LOT["work_gap_mm"] = plan["work_gap_mm"]
        _LOT["work_mm"] = plan["work_mm"]
        _LOT["gap_mm"] = plan["gap_mm"]
        _LOT["clearance_mm"] = plan["clearance_mm"]
        _LOT["cycle_params"] = _lot_snapshot_cycle_params(params)
        _CYCLE_CTRL["stop"].clear()
        _CYCLE_CTRL["step_mode"] = bool(step_mode)
        if step_mode:
            _CYCLE_CTRL["pause_after_step"].set()
        else:
            _CYCLE_CTRL["pause_after_step"].clear()
        _overlap_reset()
        _cycle_latch_reset()
        _lm_confirm_invalidate()
        _PREV_PIECE_END_T = None
        _LOT_T0 = time.time()
        _PIECE_TICK0 = _LOT_T0
        _prod_log_lot_qty_header()
        start_idx = 0
        if step_mode:
            ui_estado = "running"
            ui_label = "Paso a paso"
            ui_msg = "Prueba paso a paso — ejecutando paso 1."
            event_msg = "Prueba paso a paso iniciada."
        else:
            ui_estado = "running"
            ui_label = "Ciclo en marcha"
            ui_msg = "Secuencia automática iniciada."
            event_msg = None
        est0 = None
        avg0 = _lot_avg_cycle_s()
        if avg0 is not None and cycles > 0:
            est0 = round(cycles * avg0, 1)
        feed_ui = {"R": None, "L": None}
        _set_machine_ui(
            estado=ui_estado,
            estado_label=ui_label,
            mensaje=ui_msg,
            en_curso=True,
            ciclo_error="",
            feed=feed_ui,
            step_id="1",
            step_index=start_idx,
            progreso_pct=0,
            tiempo_ciclo_s=None,
            publish_andon=False,
            tiempo_corriendo_s=0,
        )
        with _STATE_LOCK:
            _MACHINE_STATE["tiempo_estimado_s"] = est0
        ok, err = _cycle_spawn_worker(start_idx, locked=True)
        if not ok:
            _LOT["active"] = False
            _PIECE_TICK0 = None
            _LOT_T0 = None
            if _prefeeder_required():
                _prefeeder_set_feed_lock(True)
            return False, err
    if _recovery_get().get("step") == "listo":
        _recovery_clear()
    _prefeeder_unlock_for_cycle(stop_epoch=stop_epoch)
    _andon_publish_from_state()
    if event_msg:
        _push_event(event_msg)
    return True, ""


def _cycle_pause() -> None:
    if _MACHINE_STATE.get("rutina"):
        _push_event("No se puede pausar durante una rutina.", "warn")
        return
    if not (_CYCLE_CTRL["thread"] and _CYCLE_CTRL["thread"].is_alive()):
        _push_event("No hay ciclo en marcha para pausar.", "warn")
        return
    _CYCLE_CTRL["pause_after_step"].set()
    _lm_confirm_invalidate()
    _set_machine_ui(
        estado="running",
        estado_label="Paso a paso" if _CYCLE_CTRL.get("step_mode") else "Ciclo en marcha",
        mensaje="Pausa solicitada. Terminando el paso en curso…",
    )
    _push_event("Pausa solicitada — se detendrá al completar el paso.", "warn")


def _cycle_resume(
    *, confirm_single_side: str = "", stop_epoch: int | None = None, auto_recovery: bool = False,
) -> tuple[bool, str]:
    with _CYCLE_SPAWN_LOCK:
        stop_epoch = _CYCLE_CTRL.get("stop_epoch", 0) if stop_epoch is None else stop_epoch
        if error := _cycle_fence_error(stop_epoch):
            return False, error
    if _LOT["tray_wait"]:
        return False, "La charola está llena. Vacía y confirma."
    if _MACHINE_STATE.get("ciclo_error"):
        return False, "Hay un error activo. Usa Reset cuando la condición se haya corregido."
    rec_now = _recovery_get()
    if (
        rec_now.get("active")
        and rec_now.get("kind") == "material"
        and str(rec_now.get("step") or "") != "listo"
    ):
        return False, "Termina la recuperación de material antes de Reanudar."
    if _MACHINE_STATE.get("post_error_purga") and not (
        rec_now.get("kind") == "material" and str(rec_now.get("step") or "") == "listo"
    ):
        return False, "Tras un error debes completar la purga antes de Reanudar."
    if _MACHINE_STATE.get("rutina") == "purga":
        return False, "Hay una purga en curso."
    _sides_refresh_ready(mark_purge_ok=False)
    mat_on = _material_motion_sides_on()
    conf = str(confirm_single_side or "").strip().upper()
    if mat_on == "":
        _set_machine_ui(estado_label="Sin material", mensaje="Sin material")
        return False, "Sin material"
    if mat_on in ("R", "L") and conf not in (mat_on, "OK", "1", "YES", "SI", "SÍ"):
        ready = _sides_ready_mask()
        if ready != mat_on:
            return False, f"CONFIRM_SIDE:{mat_on}"
    # Los lados habilitados al Continuar/Purgar (según sensores en ese momento) mandan:
    # el PreAlimentador solo rearma esos, aunque el otro sensor marque material después.
    selected = _sides_ready_mask()
    rearm_sides = "".join(s for s in mat_on if s in selected) or mat_on
    armed, arm_msg = _prefeeder_prepare_operator_rearm(rearm_sides, resume=True)
    if not armed:
        return False, arm_msg
    if mat_on in ("R", "L") and (
        conf in (mat_on, "OK", "1", "YES", "SI", "SÍ") or _sides_ready_mask() == mat_on
    ):
        # Igual que Iniciar: un solo lado activo; el otro queda omitido.
        _SIDE_READY[mat_on] = True
        _SIDE_READY["need_purge_" + mat_on] = False
        _SIDE_READY["purge_ok_" + mat_on] = False
        other = "L" if mat_on == "R" else "R"
        _SIDE_READY[other] = False
        _SIDE_READY["both_empty_lock"] = False
        if _LOT.get("active"):
            _LOT["cycle_sides"] = mat_on
    if _LOT.get("active"):
        nxt = _lot_next_cycle_sides()
        if nxt:
            _LOT["cycle_sides"] = nxt
        elif not _sides_ready_mask():
            return False, "Sin material"
        else:
            return (
                False,
                "Esperando material del lado pendiente. "
                "Completa Purga con material ON y pulsa Reanudar.",
            )
    busy = _motion_owner_busy()
    if busy:
        return False, busy
    idx = int(_MACHINE_STATE.get("ciclo_paso_indice") or 0)
    with _CYCLE_SPAWN_LOCK:
        if error := _cycle_fence_error(stop_epoch):
            return False, error
        lot_open = bool(_LOT.get("active") or _lot_resume_pending())
    if not lot_open:
        if auto_recovery:
            return False, "El lote no se puede reanudar automáticamente. No se iniciará uno nuevo."
        return _cycle_start(stop_epoch=stop_epoch)
    ready, link_err = _links_ready_for_cycle()
    if not ready:
        return False, link_err
    active_fault = _active_fault_message()
    if active_fault:
        return False, active_fault
    if idx >= len(CYCLE_STEPS):
        idx = len(CYCLE_STEPS) - 1
    if idx < 0:
        idx = 0
    if not _lot_ensure_active_for_resume():
        return False, "No hay un lote para reanudar."
    ok_comp, err_comp = _apply_pending_cut_comp_on_resume()
    if not ok_comp:
        return False, err_comp
    ok_ui, err_ui = _apply_lot_ui_params(reason="resume")
    if not ok_ui:
        return False, err_ui
    _CUT_PIECE["kind"] = "reanudado"
    _lm_confirm_invalidate()
    if not _cycle_sync_motion_config(reason="resume"):
        return False, "No se pudo sincronizar la configuración Motion al reanudar."
    _cut_paths_invalidate()
    ok_paths, path_err = _ensure_cut_paths(_lot_cut_cfg())
    if not ok_paths:
        return False, path_err or "No se configuraron las rutas de corte."
    wait_sides = str(_LOT.get("cycle_sides") or _sides_ready_mask() or mat_on or "")
    allow_mat = bool(_LOT.get("active") or _lot_resume_pending())
    ok_h, err_h = _prefeeder_unlock_and_wait_holgura(
        wait_sides,
        stop_epoch=stop_epoch,
        allow_remaining_material=allow_mat,
    )
    if not ok_h:
        return False, err_h
    step_mode = bool(_CYCLE_CTRL.get("step_mode"))
    global _PIECE_TICK0
    frozen = float(_MACHINE_STATE.get("tiempo_corriendo_s") or 0)
    with _CYCLE_SPAWN_LOCK:
        if error := _cycle_fence_error(stop_epoch):
            if _prefeeder_required():
                _prefeeder_set_feed_lock(True)
            return False, error
        if _cycle_thread_alive():
            if _prefeeder_required():
                _prefeeder_set_feed_lock(True)
            return False, "Hay un ciclo en ejecución."
        if _PF_OPERATOR_STOP:
            if _prefeeder_required():
                _prefeeder_set_feed_lock(True)
            return False, "El PreAlimentador está detenido. Pulsa Iniciar o Reanudar de nuevo."
        if not _lot_ensure_active_for_resume():
            if _prefeeder_required():
                _prefeeder_set_feed_lock(True)
            return False, "No hay un lote para reanudar."
        _CYCLE_CTRL["stop"].clear()
        if step_mode:
            _CYCLE_CTRL["pause_after_step"].set()
        else:
            _CYCLE_CTRL["pause_after_step"].clear()
        if not _CADENCE_RECORDED:
            _PIECE_TICK0 = time.time() - max(0.0, frozen)
        if _recovery_get().get("step") == "listo":
            _recovery_clear()
        _cycle_resume_banner(idx, step_mode)
        ok, err = _cycle_spawn_worker(idx, locked=True)
        if not ok:
            if _prefeeder_required():
                _prefeeder_set_feed_lock(True)
            return False, err
    _prefeeder_unlock_for_cycle(stop_epoch=stop_epoch)
    with _CYCLE_SPAWN_LOCK:
        if error := _cycle_fence_error(stop_epoch):
            return False, error
    _andon_publish_from_state()
    return True, ""


def _cycle_resume_banner(idx: int, step_mode: bool) -> None:
    if step_mode:
        step = CYCLE_STEPS[idx] if 0 <= idx < len(CYCLE_STEPS) else None
        sid = step["id"] if step else "?"
        label = step["label"] if step else ""
        _set_machine_ui(
            estado="running",
            estado_label="Paso a paso",
            mensaje=f"Ejecutando paso {sid}" + (f" — {label}." if label else "."),
            en_curso=True,
            publish_andon=False,
        )
        _push_event(f"Paso a paso — ejecutando paso {sid}.")
    else:
        _set_machine_ui(
            estado="running",
            estado_label="Ciclo en marcha",
            mensaje="Reanudando secuencia.",
            en_curso=True,
            publish_andon=False,
        )
        _push_event(
            "Ciclo reanudado. "
            f"QTY {int(_LOT.get('qty_total') or 0)} | "
            f"R{int(_LOT.get('pieces_r') or 0):03d}/L{int(_LOT.get('pieces_l') or 0):03d}."
        )


def _cycle_step_start(*, stop_epoch: int | None = None) -> tuple[bool, str]:
    """Inicia una pieza en modo prueba: pausa al completar cada paso."""
    if _cycle_thread_alive() or _MACHINE_STATE.get("ciclo_en_curso"):
        return False, "Hay un ciclo en curso. Deténlo antes de la prueba paso a paso."
    ok, err = _cycle_start(step_mode=True, stop_epoch=stop_epoch)
    if not ok:
        return False, err
    return True, "Prueba paso a paso iniciada."


def _cycle_step_next(*, stop_epoch: int | None = None) -> tuple[bool, str]:
    """Avanza un paso en la prueba paso a paso (equivalente a Reanudar con pausa armada)."""
    if not _CYCLE_CTRL.get("step_mode"):
        return False, "No hay una prueba paso a paso activa."
    if _MACHINE_STATE.get("estado") != "paused" or not _MACHINE_STATE.get("ciclo_en_curso"):
        return False, "Espera a que termine el paso en curso."
    idx = int(_MACHINE_STATE.get("ciclo_paso_indice") or 0)
    if idx >= len(CYCLE_STEPS):
        _CYCLE_CTRL["step_mode"] = False
        _finish_piece_idle("Prueba paso a paso terminada.")
        return True, "Prueba paso a paso terminada."
    ok, err = _cycle_resume(stop_epoch=stop_epoch)
    if not ok:
        return False, err
    return True, "Siguiente paso."


def _charola_vacia(_data=None) -> tuple[bool, str]:
    if not _LOT["tray_wait"] or not _LOT["active"]:
        return False, "La charola no está en espera."
    busy = _motion_owner_busy()
    if busy:
        return False, busy
    ready, link_err = _links_ready_for_cycle()
    if not ready:
        return False, link_err
    with _CYCLE_SPAWN_LOCK:
        if _cycle_thread_alive():
            return False, "Hay un ciclo en ejecución."
        _LOT["tray_wait"] = False
        _LOT["home_before"] = True
        _CYCLE_CTRL["stop"].clear()
        _CYCLE_CTRL["pause_after_step"].clear()
        _cycle_latch_reset()
        _lm_confirm_invalidate()
        _set_machine_ui(
            estado="running",
            estado_label="Ciclo en marcha",
            mensaje="Charola vacía. Regresando el eje a cero.",
            en_curso=True,
        )
        ok, err = _cycle_spawn_worker(0, locked=True)
        if not ok:
            _LOT["tray_wait"] = True
            _LOT["home_before"] = False
            return False, err
    _prefeeder_unlock_for_cycle()
    return True, "Charola vacía. El eje vuelve a cero y el siguiente corte sale del primer montón."


def _cycle_stop_idle(mensaje: str = "Detener — ciclo detenido. Listo para Iniciar.") -> None:
    """Solo Detener (o el finally del hilo tras Detener) debe llegar aquí y borrar el lote."""
    global _STEP4_CLOSES, _PIECE_TICK0, _LOT_T0, _FEED_EDGE_NEXT
    global _PREV_PIECE_END_T, _CADENCE_T0, _CADENCE_INTERRUPTED, _CADENCE_RECORDED
    global _PROD_PIECE_SEG_KEY, _PROD_LAST_ERROR
    _STEP4_CLOSES = False
    _prod_log_error_outcome("abortado")
    _prod_emit_pending_piece_close()
    _PROD_PIECE_SEG_KEY = None
    _op_ui_lot_close("Abortado")
    if not _CYCLE_CTRL.get("step_mode"):
        pieces_r = int(_LOT.get("pieces_r") or 0)
        pieces_l = int(_LOT.get("pieces_l") or 0)
        produced = pieces_r + pieces_l
        target = int(_LOT.get("qty_total") or 0)
        open_state = _gross_load_open()
        if open_state:
            try:
                target = int(open_state.get("qty_open") or target or 0)
            except (TypeError, ValueError):
                pass
            _gross_time_close(
                kind="ABORT",
                produced=produced,
                snapshot={
                    "pieces_r": pieces_r,
                    "pieces_l": pieces_l,
                    "produced": produced,
                    "target": target,
                    "pending": max(0, target - produced),
                    "ct": (
                        sum(_PROD_CADENCE_SAMPLES) / len(_PROD_CADENCE_SAMPLES)
                        if _PROD_CADENCE_SAMPLES
                        else None
                    ),
                },
            )
    _release_cut_paths()
    _LOT["active"] = False
    _LOT["tray_wait"] = False
    _LOT["home_before"] = False
    _LOT["purge_before"] = False
    _FEED_EDGE_NEXT = False
    _LOT["cycles_done"] = 0
    _LOT["cycles_total"] = 0
    _LOT["qty_total"] = 0
    _LOT["pieces_r"] = 0
    _LOT["pieces_l"] = 0
    _LOT["target_r"] = 0
    _LOT["target_l"] = 0
    _LOT["cycle_sides"] = _LOT.get("sides") or "R"
    _CYCLE_CTRL["step_mode"] = False
    _PIECE_TICK0 = None
    _LOT_T0 = None
    _PREV_PIECE_END_T = None
    _CADENCE_T0 = None
    _CADENCE_INTERRUPTED = False
    _CADENCE_RECORDED = False
    _overlap_reset()
    _cycle_latch_reset()
    _lm_confirm_invalidate()
    _feed_prime_clear()
    with _STATE_LOCK:
        _MACHINE_STATE["post_error_purga"] = False
        _RESET_SECONDARY_FAULTS.clear()
    _recovery_clear()
    _set_machine_ui(
        estado="idle",
        estado_label="En espera",
        mensaje=mensaje,
        en_curso=False,
        ciclo_error="",
        step_id="",
        step_index=0,
        progreso_pct=0,
        tiempo_corriendo_s=0,
        paralelo_id="",
        feed={"R": None, "L": None},
    )
    with _STATE_LOCK:
        _MACHINE_STATE["tiempo_estimado_s"] = None


def _cycle_stop() -> None:
    """Única acción de operador que cancela el lote en curso."""
    with _CYCLE_SPAWN_LOCK:
        th = _CYCLE_CTRL.get("thread")
        running = th is not None and th.is_alive()
        _CYCLE_CTRL["gen"] = int(_CYCLE_CTRL.get("gen") or 0) + 1
        _CYCLE_CTRL["stop_epoch"] = _CYCLE_CTRL.get("stop_epoch", 0) + 1
        _CYCLE_CTRL["stopping"] = _CYCLE_CTRL.get("stopping", 0) + 1
        _CYCLE_CTRL["stop"].set()
        _CYCLE_CTRL["pause_after_step"].clear()
        _CYCLE_CTRL["step_mode"] = False
    try:
        _ROUTINE["stop"].set()
        if _serial_port("motion"):
            _send_motion_urgent(
                ['{"op":"feeder_stop"}', '{"op":"lmguide_stop"}', '{"op":"blower_off"}']
            )
        if _MACHINE_STATE.get("rutina") == "purga" and not (
            _ROUTINE["thread"] and _ROUTINE["thread"].is_alive()
        ):
            _purga_finish(True)
        _cycle_stop_idle()
        if _prefeeder_required():
            _prefeeder_stop_now()
        _push_event("Detener — ciclo abortado.", "warn")
        if running and th is not None:
            th.join(timeout=2.0)
    finally:
        with _CYCLE_SPAWN_LOCK:
            _CYCLE_CTRL["stopping"] -= 1
            if not _CYCLE_CTRL["stopping"] and not _cycle_thread_alive():
                _CYCLE_CTRL["stop"].clear()
                if _CYCLE_CTRL.get("thread") is th:
                    _CYCLE_CTRL["thread"] = None


def _error_physical_clear_now(*, ignore_codes: set[str] | None = None) -> bool:
    """True si no hay fallas PLC ni seguridad Motion activas (lectura puntual).

    ignore_codes solo aplica a fallas de manipulación del PreFeeder.
    """
    ignore = {str(c or "").strip().upper() for c in (ignore_codes or set()) if c}
    plc_port = bool(_serial_port("plc"))
    motion_port = bool(_serial_port("motion"))
    if plc_port:
        st = _plc_status_get()
        if st is None:
            return False
        if _plc_fault_codes_ops(st):
            return False
    if motion_port:
        mst = _motion_status_get()
        if mst is None:
            return False
        if mst.get("safety") is True:
            return False
    if not _prefeeder_fault_clear_now(ignore_codes=ignore):
        return False
    return True


def _wait_error_physical_clear_stable(*, ignore_codes: set[str] | None = None) -> bool:
    """Condiciones despejadas durante _ERROR_RESET_STABLE_MS seguidos."""
    need_s = max(0.05, _ERROR_RESET_STABLE_MS / 1000.0)
    clear_since = None
    deadline = time.time() + 0.6
    while time.time() < deadline:
        if not _error_physical_clear_now(ignore_codes=ignore_codes):
            clear_since = None
        else:
            now = time.time()
            if clear_since is None:
                clear_since = now
            elif now - clear_since >= need_s:
                return True
        time.sleep(0.05)
    return False


def _recovery_recheck_faults(keep: bool) -> bool:
    """Fin de recuperación: limpia secundarias, hace Reset y relee el estado real.

    True si persiste una falla: pasa a ser un evento nuevo con su propia recuperación.
    El lote, las cantidades y los contadores no se tocan.
    """
    with _STATE_LOCK:
        _RESET_SECONDARY_FAULTS.clear()
    codes: list[str] = []
    if _serial_port("plc"):
        st = _plc_status_get()
        if _plc_fault_codes_ops(st):
            _cycle_plc_send({"op": "reset"})
            st = _plc_status_get()
        codes.extend(_plc_fault_codes_ops(st))
    if _serial_port("motion"):
        mst = _motion_status_get()
        if isinstance(mst, dict) and mst.get("safety") is True:
            codes.append("E039")
    codes.extend(_prefeeder_clear_fault_confirmed())
    if not codes:
        return False
    primary, msg = _machine_fault_message(tuple(dict.fromkeys(codes)))
    _recovery_clear()
    with _STATE_LOCK:
        _MACHINE_STATE["post_error_purga"] = False
        _MACHINE_STATE["ciclo_error"] = ""
        _MACHINE_STATE["estado"] = "paused" if keep else "idle"
    _enter_machine_error(primary, msg, en_curso=keep)
    return True


def _cycle_reset_error() -> tuple[bool, str]:
    global _pf_last_fault_sig, _PF_ERROR_LATCH
    with _STATE_LOCK:
        orig_code = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
        orig_estado = _MACHINE_STATE.get("estado")
        rec_raw = dict(_MACHINE_STATE.get("recovery") or {})
        rec_step = str(rec_raw.get("step") or "").strip()
        rec_needs_reset = bool(
            rec_raw.get("active") and rec_step in ("error", "liberar", "")
        )
        code = orig_code or (str(rec_raw.get("code") or "").strip() if rec_needs_reset else "")
        in_err = orig_estado == "error" or bool(orig_code) or rec_needs_reset
        msg_now = str(_MACHINE_STATE.get("mensaje") or "")
    if not in_err:
        return True, ""
    rec_now = _recovery_get()
    if rec_now.get("kind") == "material":
        if str(code or "").strip().upper() == "E047":
            ok_ar, err_ar = _lmguide_alarm_reset_now()
            if not ok_ar:
                return False, err_ar
            side = str(rec_now.get("side") or "R")
            mat_code = _material_code_for_side(side)
            mat_msg = error_codes.format_message(mat_code)
            _recovery_set(code=mat_code, mensaje=mat_msg)
            rec_now = _recovery_get()
            step_now = str(rec_now.get("step") or "")
            _set_machine_ui(
                ciclo_error=mat_code if step_now in ("error", "liberar") else "",
                mensaje=mat_msg,
            )
        step = str(rec_now.get("step") or "")
        if step in ("error", "liberar", "") and (
            _gripper_holding() or _MATERIAL_REC.get("hold_grippers")
        ):
            with _STATE_LOCK:
                _RESET_SECONDARY_FAULTS.clear()
            if _prefeeder_required():
                _prefeeder_clear_fault()
            return _recovery_material_liberar()
        if step in ("error", "liberar", ""):
            with _STATE_LOCK:
                _MACHINE_STATE["ciclo_error"] = ""
                _RESET_SECONDARY_FAULTS.clear()
            if _prefeeder_required():
                _prefeeder_clear_fault()
            _material_enter_ui(
                step="liberar",
                healthy_completed=bool(rec_now.get("healthy_completed")),
            )
            _set_machine_ui(estado="paused", estado_label="Recuperación", ciclo_error="")
            return True, "Sigue la recuperación de material."
        return False, "Usa las acciones del aviso de recuperación de material."
    if rec_now.get("kind") == "holgura":
        ok_h, err_h = _recovery_holgura_ok(_prefeeder_refresh_cache())
        if not ok_h:
            return False, err_h
    def _keep_lot() -> bool:
        return bool(
            _MACHINE_STATE.get("ciclo_en_curso")
            or _LOT.get("active")
            or _LOT.get("tray_wait")
        )

    def _finish_reset_to_purge(keep: bool) -> tuple[bool, str]:
        _gripper_holding_set(False)
        _feed_prime_clear()
        err_fixed = ""
        with _STATE_LOCK:
            _MACHINE_STATE["post_error_purga"] = True
            rec = dict(_MACHINE_STATE.get("recovery") or _recovery_blank())
            prev = dict(_MACHINE_STATE.get("recovery") or _recovery_blank())
            err_fixed = str(
                rec.get("mensaje")
                or msg_now
                or prev.get("mensaje")
                or ""
            ).strip()
            if (
                "Abre el aviso para continuar" in err_fixed
                or "Abre Purga para continuar" in err_fixed
                or not err_fixed
            ):
                c = str(rec.get("code") or code or "").strip()
                if c:
                    try:
                        err_fixed = error_codes.format_messages(
                            error_codes.codes_from_text(c) or [c]
                        )
                    except Exception:
                        err_fixed = c
            _MACHINE_STATE["recovery"] = {
                "active": True,
                "step": "piezas",
                "kind": "",
                "side": "",
                "origin": "",
                "busy": False,
                "lm_at_park": False,
                "grippers_opened": False,
                "sensors_confirmed": False,
                "code": str(rec.get("code") or code or "").strip(),
                "mensaje": err_fixed,
                "guide": (
                    "1. Retira el material hasta apagar ambos sensores láser. "
                    "2. Pulsa Confirmar. "
                    "3. No introduzcas las manos: la purga arranca sola."
                ),
            }
        with _STATE_LOCK:
            _RESET_SECONDARY_FAULTS.clear()
        _set_machine_ui(
            estado="paused" if keep else "idle",
            estado_label="Recuperación",
            ciclo_error="",
            mensaje=_recovery_banner_hint(),
            en_curso=keep,
        )
        _push_event("Reset — holder y pieza liberados; sigue la recuperación.")
        return True, ""

    primary_codes = set(error_codes.codes_from_text(code or rec_now.get("code") or ""))
    known_codes = set(primary_codes)
    for text in (msg_now, rec_now.get("code"), rec_now.get("mensaje")):
        known_codes.update(error_codes.codes_from_text(text or ""))
    # Solo fallas de manipulación del PreFeeder ajenas al error en curso no bloquean el Reset.
    # El error principal, PLC, seguridad y comunicación siempre se validan.
    active_pf = set(_prefeeder_fault_codes_active(_PF_CACHED_STATUS))
    with _STATE_LOCK:
        ignore_pf = ((set(_RESET_SECONDARY_FAULTS) | active_pf) & _PF_FIELD_FAULTS) - known_codes
        _RESET_SECONDARY_FAULTS.update(ignore_pf)
        communication_only = bool(primary_codes) and all(
            error_codes.CLASSIFICATION.get(c) == "Comunicación" for c in known_codes
        )
        communication_only = communication_only and not rec_now.get("kind")
        lmguide_alarm_only = (
            bool(primary_codes)
            and bool(known_codes)
            and all(c == "E047" for c in known_codes)
            and not rec_now.get("kind")
        )
        if communication_only:
            if _cycle_thread_alive():
                return False, "El ciclo está terminando de detenerse. Vuelve a pulsar Reset."
            current_code = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
            if current_code != orig_code or _MACHINE_STATE.get("estado") != orig_estado:
                return False, "Cambió la falla activa. Revisa el aviso antes de Reset."
            keep = _keep_lot()
            _RESET_SECONDARY_FAULTS.clear()
            _MACHINE_STATE.update(
                estado="paused" if keep else "idle",
                estado_label="En pausa" if keep else "En espera",
                mensaje="Falla de comunicación restablecida. Verifica la conexión antes de continuar.",
                ciclo_error="",
                ciclo_en_curso=keep,
                post_error_purga=False,
                recovery=_recovery_blank(),
            )
        elif lmguide_alarm_only:
            if _cycle_thread_alive():
                return False, "El ciclo está terminando de detenerse. Vuelve a pulsar Reset."
            current_code = str(_MACHINE_STATE.get("ciclo_error") or "").strip()
            if current_code != orig_code or _MACHINE_STATE.get("estado") != orig_estado:
                return False, "Cambió la falla activa. Revisa el aviso antes de Reset."
    if communication_only:
        _feed_prime_clear()
        _andon_publish_from_state()
        _push_event("Reset — falla de comunicación limpiada, sin reanudar.")
        _recovery_recheck_faults(_keep_lot())
        return True, ""
    if lmguide_alarm_only:
        ok_ar, err_ar = _lmguide_alarm_reset_now()
        if not ok_ar:
            return False, err_ar
        keep = _keep_lot()
        with _STATE_LOCK:
            _RESET_SECONDARY_FAULTS.clear()
            _MACHINE_STATE.update(
                estado="paused" if keep else "idle",
                estado_label="En pausa" if keep else "En espera",
                mensaje=(
                    "Alarma del LM Guide restablecida. "
                    "Verifica la posición antes de continuar."
                ),
                ciclo_error="",
                ciclo_en_curso=keep,
                post_error_purga=False,
                recovery=_recovery_blank(),
            )
        _feed_prime_clear()
        _andon_publish_from_state()
        _push_event("Reset — alarma LM Guide limpiada, sin reanudar.")
        _recovery_recheck_faults(keep)
        return True, ""
    if not known_codes and not code and (_MACHINE_STATE.get("estado") == "error" or rec_needs_reset):
        return _finish_reset_to_purge(_keep_lot())

    if "E047" in known_codes or "E047" in primary_codes:
        ok_ar, err_ar = _lmguide_alarm_reset_now()
        if not ok_ar:
            return False, err_ar

    if _serial_port("plc"):
        sent = _cycle_plc_send({"op": "reset"})
        if not sent.get("sent"):
            fail_code = str(sent.get("code") or "E019")
            return False, error_codes.format_message(fail_code)
        _plc_wait_ready(1.5)

    pf_codes = set(error_codes.codes_from_text(code) or [])
    pf_codes.update(error_codes.codes_from_text(msg_now))
    _prefeeder_clear_fault_confirmed(ignore=ignore_pf)

    if not _wait_error_physical_clear_stable(ignore_codes=ignore_pf):
        return False, _error_reset_blocked_message(ignore_codes=ignore_pf)
    if _prefeeder_required():
        if not _prefeeder_keep_recovery_now():
            _prefeeder_stop_now()
    # Secundarias: el Reset cierra todas juntas; solo se registran las que siguen tras limpiar.
    leftover = set(_prefeeder_clear_fault_confirmed()) - known_codes
    if leftover:
        _park_secondary_fault(*sorted(leftover))
    st = _PF_CACHED_STATUS
    _pf_last_fault_sig = _prefeeder_fault_sig(st) if st else ()
    _PF_ERROR_LATCH = False
    en_curso = bool(
        _MACHINE_STATE.get("ciclo_en_curso") or _LOT.get("active") or _LOT.get("tray_wait")
    )
    return _finish_reset_to_purge(en_curso)


# ── Vías especiales (rutinas de operador) ──


def _checklist_now() -> dict:
    with _STATE_LOCK:
        return dict(_MACHINE_STATE.get("checklist") or {})


def _checklist_update(**fields) -> None:
    with _STATE_LOCK:
        block = dict(_MACHINE_STATE.get("checklist") or {})
        block.update(fields)
        _MACHINE_STATE["checklist"] = block


def _checklist_blank() -> dict:
    return {
        "ok": False,
        "paso": 1,
        "empleado": "",
        "com_results": {},
        "com_ok": False,
        "hw_init_ok": False,
        "aire_ok": False,
        "aire_sample": None,
        "piezas_cortadas": False,
        "mm_l": None,
        "mm_r": None,
    }


def _set_routine_ui(*, rutina=None, rutina_fase=None, rutina_manos=None, mensaje=None, estado_label=None) -> None:
    with _STATE_LOCK:
        if rutina is not None:
            _MACHINE_STATE["rutina"] = rutina
        if rutina_fase is not None:
            _MACHINE_STATE["rutina_fase"] = rutina_fase
        if rutina_manos is not None:
            _MACHINE_STATE["rutina_manos"] = bool(rutina_manos)
    if mensaje is not None or estado_label is not None:
        _set_machine_ui(mensaje=mensaje, estado_label=estado_label)


def _empleado(value) -> str:
    text = str(value or "").strip()
    if len(text) == 5 and text.isdigit():
        return text
    return ""


def _target_length_mm() -> float:
    try:
        return float(_MOTION_DATA.get("target_length_mm") or 0.0)
    except (TypeError, ValueError):
        return 0.0


_MANT_RESET_LOG: list = []


def _mant_log_normalize(rows) -> list:
    out = []
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        side = str(row.get("side") or "").strip().upper()
        if side not in ("R", "L"):
            continue
        try:
            ciclos = max(0, int(row.get("ciclos") or 0))
        except (TypeError, ValueError):
            ciclos = 0
        out.append(
            {
                "side": side,
                "empleado": str(row.get("empleado") or "").strip(),
                "fecha": str(row.get("fecha") or "").strip(),
                "ciclos": ciclos,
            }
        )
    return out[-50:]


def _mant_snapshot() -> dict:
    with _STATE_LOCK:
        return {
            "ciclos": int(_MACHINE_STATE.get("ciclos_mant") or 0),
            "ciclos_r": int(_MACHINE_STATE.get("ciclos_mant_r") or 0),
            "ciclos_l": int(_MACHINE_STATE.get("ciclos_mant_l") or 0),
            "log": list(_MANT_RESET_LOG),
        }


def _mant_write_file(data: dict | None = None) -> None:
    snap = dict(data) if data is not None else _mant_snapshot()
    rows = _mant_log_normalize(snap.get("log"))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MANT_PATH.write_text(
        json.dumps(
            {
                "ciclos": int(snap.get("ciclos") or 0),
                "ciclos_r": int(snap.get("ciclos_r") or 0),
                "ciclos_l": int(snap.get("ciclos_l") or 0),
                "log": rows,
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _mant_load() -> None:
    global _MANT_RESET_LOG
    n = 0
    n_r = 0
    n_l = 0
    rows: list = []
    if MANT_PATH.exists():
        try:
            data = json.loads(MANT_PATH.read_text(encoding="utf-8"))
            n = max(0, int(data.get("ciclos") or 0))
            if "ciclos_r" in data:
                n_r = max(0, int(data.get("ciclos_r") or 0))
            if "ciclos_l" in data:
                n_l = max(0, int(data.get("ciclos_l") or 0))
            rows = _mant_log_normalize(data.get("log"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            n = 0
            n_r = 0
            n_l = 0
            rows = []
    with _STATE_LOCK:
        _MACHINE_STATE["ciclos_mant"] = n
        _MACHINE_STATE["ciclos_mant_r"] = n_r
        _MACHINE_STATE["ciclos_mant_l"] = n_l
        _MANT_RESET_LOG = rows


def _mant_add_cycle() -> None:
    """Ciclo de máquina (global). No reparte piezas entre R/L."""
    with _STATE_LOCK:
        n = int(_MACHINE_STATE.get("ciclos_mant") or 0) + 1
        _MACHINE_STATE["ciclos_mant"] = n
        snap = {
            "ciclos": n,
            "ciclos_r": int(_MACHINE_STATE.get("ciclos_mant_r") or 0),
            "ciclos_l": int(_MACHINE_STATE.get("ciclos_mant_l") or 0),
            "log": list(_MANT_RESET_LOG),
        }
    try:
        _mant_write_file(snap)
    except OSError:
        _push_event("No se pudo guardar el contador de mantenimiento.", "warn")


def _mant_add_side_piece(side: str) -> None:
    """Pieza buena acreditada al lado desde el último reset (independiente del lote)."""
    key = "ciclos_mant_r" if side == "R" else "ciclos_mant_l" if side == "L" else ""
    if not key:
        return
    with _STATE_LOCK:
        n = int(_MACHINE_STATE.get(key) or 0) + 1
        _MACHINE_STATE[key] = n
        snap = {
            "ciclos": int(_MACHINE_STATE.get("ciclos_mant") or 0),
            "ciclos_r": int(_MACHINE_STATE.get("ciclos_mant_r") or 0),
            "ciclos_l": int(_MACHINE_STATE.get("ciclos_mant_l") or 0),
            "log": list(_MANT_RESET_LOG),
        }
    try:
        _mant_write_file(snap)
    except OSError:
        _push_event("No se pudo guardar el contador por lado.", "warn")


def _mant_reset(data) -> tuple[bool, str]:
    """Pone en cero el contador de un lado (R o L) y registra fecha/empleado."""
    global _MANT_RESET_LOG
    empleado = _empleado(data.get("empleado"))
    if not empleado:
        return False, "Hace falta el número de empleado, cinco dígitos."
    side = str((data or {}).get("side") or "").strip().upper()
    if side not in ("R", "L"):
        return False, "Indica el lado a resetear (R o L)."
    key = "ciclos_mant_r" if side == "R" else "ciclos_mant_l"
    with _STATE_LOCK:
        prev = int(_MACHINE_STATE.get(key) or 0)
        _MACHINE_STATE[key] = 0
        entry = {
            "side": side,
            "empleado": empleado,
            "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
            "ciclos": prev,
        }
        rows = list(_MANT_RESET_LOG)
        rows.append(entry)
        del rows[:-50]
        _MANT_RESET_LOG = rows
        snap = {
            "ciclos": int(_MACHINE_STATE.get("ciclos_mant") or 0),
            "ciclos_r": int(_MACHINE_STATE.get("ciclos_mant_r") or 0),
            "ciclos_l": int(_MACHINE_STATE.get("ciclos_mant_l") or 0),
            "log": rows,
        }
    try:
        _mant_write_file(snap)
    except OSError:
        return False, "No se pudo guardar el contador."
    _push_event(f"Contador {side} en cero. Empleado {empleado}.")
    return True, f"Contador {side} en cero."


def _mant_log_read() -> list:
    with _STATE_LOCK:
        return list(_MANT_RESET_LOG)


_ERROR_HIST_CACHE: dict = {"sig": None, "rows": []}


def _error_hist_parse_operator_line(line: str) -> dict | None:
    """Una línea 'ERROR:' de operator.log → fila de historial Mtto."""
    raw = str(line or "").strip()
    if "ERROR:" not in raw:
        return None
    stamp = ""
    body = raw
    if " | " in raw:
        stamp, body = raw.split(" | ", 1)
    stamp = stamp.strip()
    body = body.strip()
    if not body.upper().startswith("ERROR:"):
        return None
    msg = body.split(":", 1)[1].strip() if ":" in body else body
    codes = error_codes.codes_from_text(msg) or error_codes.codes_from_text(body)
    if not codes:
        return None
    code = codes[0]
    fecha = "—"
    hora = "—"
    if stamp:
        parts = stamp.replace("T", " ").split()
        if len(parts) >= 2:
            fecha, hora = parts[0], parts[1][:12]
        elif parts:
            fecha = parts[0]
    label = msg.strip() or error_codes.format_message(code)
    return {"fecha": fecha, "hora": hora, "code": code, "label": label}


def _error_hist_load_from_operator() -> list:
    """Fuente única: Logs/operator.log (líneas ERROR)."""
    path = OPERATOR_UI_LOG_PATH
    if not path.exists():
        return []
    try:
        st = path.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return []
    cached = _ERROR_HIST_CACHE
    if cached.get("sig") == sig and isinstance(cached.get("rows"), list):
        return list(cached["rows"])
    rows: list = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                row = _error_hist_parse_operator_line(line)
                if row:
                    rows.append(row)
    except OSError:
        return list(cached.get("rows") or [])
    if len(rows) > _ERROR_HIST_MAX:
        rows = rows[-_ERROR_HIST_MAX:]
    _ERROR_HIST_CACHE["sig"] = sig
    _ERROR_HIST_CACHE["rows"] = rows
    return list(rows)


def _error_hist_read() -> list:
    return _error_hist_load_from_operator()


def _error_counts_read() -> list:
    """Agrega conteos desde operator.log; {code, label, count}."""
    counts: dict[str, int] = {}
    labels: dict[str, str] = {}
    for row in _error_hist_load_from_operator():
        code = str((row or {}).get("code") or "").strip().upper()
        if not code:
            continue
        counts[code] = int(counts.get(code) or 0) + 1
        if code not in labels:
            labels[code] = str((row or {}).get("label") or "") or error_codes.format_message(
                code
            )
    items = [
        {
            "code": code,
            "label": labels.get(code) or error_codes.format_message(code),
            "count": n,
        }
        for code, n in counts.items()
        if n > 0
    ]
    items.sort(key=lambda it: (-int(it["count"]), str(it["code"])))
    return items


def _checklist_log_read() -> list:
    if not CHECKLIST_LOG_PATH.exists():
        return []
    try:
        saved = json.loads(CHECKLIST_LOG_PATH.read_text(encoding="utf-8"))
        if isinstance(saved, list):
            return list(saved)
    except (OSError, json.JSONDecodeError):
        pass
    return []


def _checklist_log(empleado: str, *, extra: dict | None = None) -> None:
    entry = {
        "empleado": empleado,
        "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
        "resultado": "ok",
        "ciclos_mant": int(_MACHINE_STATE.get("ciclos_mant") or 0),
        "ciclos_mant_r": int(_MACHINE_STATE.get("ciclos_mant_r") or 0),
        "ciclos_mant_l": int(_MACHINE_STATE.get("ciclos_mant_l") or 0),
    }
    if isinstance(extra, dict):
        for key in ("mm_l", "mm_r"):
            if key in extra and extra.get(key) is not None:
                entry[key] = extra.get(key)
    rows = _checklist_log_read()
    rows.append(entry)
    del rows[:-50]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CHECKLIST_LOG_PATH.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def _rearm_piece(mensaje: str) -> None:
    """Vuelve la pieza al paso 1. No toca cycles_done ni pieces_r/l."""
    global _PIECE_FEED, _PIECE_BLOWER_MM, _PIECE_TICK0
    _overlap_reset()
    _cycle_latch_reset()
    _cut_piece_reset()
    _PIECE_FEED = {"R": None, "L": None}
    _PIECE_BLOWER_MM = None
    _PIECE_TICK0 = None
    _lot_ensure_active_for_resume()
    _set_machine_ui(
        estado="paused",
        estado_label="Pausa",
        mensaje=mensaje,
        en_curso=True,
        ciclo_error="",
        step_id="1",
        step_index=0,
        progreso_pct=_lot_progress_pct(0) if int(_LOT.get("cycles_total") or 0) > 0 else 0,
        tiempo_corriendo_s=0,
        paralelo_id="",
        feed={"R": None, "L": None},
    )


def _routine_sleep_ms(ms: int) -> bool:
    deadline = time.time() + (max(0, int(ms)) / 1000.0)
    while time.time() < deadline:
        if _ROUTINE["stop"].is_set():
            return False
        time.sleep(0.02)
    return not _ROUTINE["stop"].is_set()


def _run_routine(fn, stop_epoch: int) -> None:
    after_release = None
    try:
        after_release = fn()
    except Exception as exc:
        _ROUTINE["from_lote"] = False
        _push_event(f"La rutina se detuvo: {exc}", "error")
        _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False, mensaje="La rutina se detuvo.")
        rec = _recovery_get()
        if rec.get("active"):
            _recovery_set_guide(
                str(rec.get("guide") or "") + " La rutina se detuvo: " + str(exc)
            )
    finally:
        rec = _recovery_get()
        if rec.get("active") and rec.get("busy"):
            th = _ROUTINE.get("thread")
            if th is None or th is threading.current_thread():
                _recovery_set(busy=False)
        with _CYCLE_SPAWN_LOCK:
            if _ROUTINE["thread"] is threading.current_thread():
                _ROUTINE["thread"] = None
            stopped = (
                _ROUTINE["stop"].is_set()
                or stop_epoch != int(_CYCLE_CTRL.get("stop_epoch") or 0)
            )
    if not stopped and callable(after_release):
        after_release(stop_epoch)


def _start_routine(fn, *, on_claim=None, stop_epoch: int | None = None) -> tuple[bool, str]:
    with _CYCLE_SPAWN_LOCK:
        current_epoch = int(_CYCLE_CTRL.get("stop_epoch") or 0)
        if _CYCLE_CTRL.get("stopping") or (stop_epoch is not None and stop_epoch != current_epoch):
            return False, "La rutina se canceló por Detener."
        busy = _motion_owner_busy()
        if busy:
            return False, busy
        if not _cycle_thread_alive():
            _CYCLE_CTRL["stop"].clear()
        _ROUTINE["stop"].clear()
        _ROUTINE["soft_stop"] = False
        if on_claim is not None:
            on_claim()
        th = threading.Thread(target=_run_routine, args=(fn, current_epoch), daemon=True)
        _ROUTINE["thread"] = th
        th.start()
    return True, ""


def _claim_purge_ui(*, manos: bool, label: str, message: str) -> None:
    """Publica la reserva sin enviar comandos mientras se tiene el lock de dueño."""
    with _STATE_LOCK:
        _MACHINE_STATE.update(
            rutina="purga", rutina_fase="segura", rutina_manos=manos,
            estado_label=label, mensaje=message,
        )
    _prod_write("PURGA | START")
    _op_ui_log_action("purga_start")


def _motion_cmd_ok(sent: dict, op: str) -> bool:
    if not sent.get("sent"):
        return False
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if msg.get("op") != op:
            continue
        if op == "lmguide_move":
            payload = sent.get("last_payload") or {}
            if payload.get("move_id") is not None:
                try:
                    want_puu = (
                        int(payload.get("puu")) if payload.get("puu") is not None else None
                    )
                except (TypeError, ValueError):
                    want_puu = None
                if not _lm_reply_matches(msg, int(payload.get("move_id")), want_puu):
                    continue
        rec = _recovery_get()
        if (
            rec.get("active")
            and rec.get("kind") == "material"
            and _lm_alarm_from_msg(msg)
        ):
            alarm = _lm_alarm_from_msg(msg)
            if alarm:
                _push_event(f"E047 LM Guide alarm ASDA=0x{alarm:04X}", "error")
            _cycle_fail("E047")
            return False
        ok = bool(msg.get("ok", True))
        if ok and op == "lmguide_move":
            _lm_note_move_reply(msg)
        elif ok and op == "release_part" and msg.get("lm_homed") is True:
            _lm_note_mm(0.0)
        return ok
    return False


def _require_links() -> tuple[bool, str]:
    ready, err = _links_ready_for_cycle()
    if not ready:
        return False, err
    return True, ""


def _routine_try_reset_fault() -> bool:
    status = _routine_plc_status()
    if status is None:
        _set_machine_ui(mensaje="No se confirmó el estado del PLC.")
        return False
    faults = _plc_active_errors(status)
    if not faults:
        return True
    if not _routine_plc_ack(_cycle_plc_send({"op": "reset"}), "reset"):
        _set_machine_ui(mensaje="El PLC no confirmó Reset.")
        return False
    status = _routine_plc_status()
    if status is None:
        _set_machine_ui(mensaje="No se confirmó el estado del PLC después de Reset.")
        return False
    faults = _plc_active_errors(status)
    if faults:
        _push_event(faults[0]["message"], "error")
        _set_machine_ui(mensaje="La falla sigue presente.")
        return False
    return True


def _routine_plc_ack(sent: dict, op: str) -> bool:
    """No confundir una escritura serial con la confirmación positiva del MCU."""
    if not sent.get("sent"):
        return False
    for raw in reversed(sent.get("replies") or []):
        try:
            reply = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(reply, dict) and reply.get("op") == op:
            return reply.get("ok") is True
    return False


def _routine_plc_status() -> dict | None:
    st = _plc_status_get()
    if not isinstance(st, dict) or st.get("op") != "status":
        return None
    fields = (*_PLC_VALVES, "fault_cutter", "fault_gripper", "fault_holder", "fault_encoder")
    if any(not isinstance(st.get(key), bool) for key in fields):
        return None
    return st


def _routine_plc_off_confirmed() -> bool:
    if not _routine_plc_ack(_cycle_plc_send({"op": "all_off"}), "all_off"):
        return False
    status = _routine_plc_status()
    return bool(
        status
        and not _plc_fault_codes_ops(status)
        and all(status.get(key) is False for key in _PLC_VALVES)
    )


def _routine_plc_reconcile(required: dict, *, settle_ms: int = 0) -> bool:
    """Prepara salidas PLC: lectura vigente, conserva lo ya correcto, cambia el resto."""
    status = _routine_plc_status()
    if not status or _plc_fault_codes_ops(status):
        return False
    needed: dict[str, bool] = {}
    for key, want in required.items():
        if key not in _PLC_VALVES:
            continue
        if status.get(key) is not bool(want):
            needed[key] = bool(want)
    if not needed:
        _plc_mirror_apply(status)
        return True
    payload: dict = {"op": "valve"}
    if set(needed) <= {"holder", "encoder", "gripper"}:
        payload.update(needed)
        if settle_ms:
            payload["settle_ms"] = int(settle_ms)
    elif len(needed) == 1:
        name, on = next(iter(needed.items()))
        payload.update(name=name, on=on)
        if settle_ms and name in ("holder", "encoder", "gripper"):
            payload["settle_ms"] = int(settle_ms)
    else:
        for name, on in needed.items():
            one = {"op": "valve", "name": name, "on": on}
            ok_hw, _code = _plc_accept_valve(_cycle_plc_send(one), {name: on})
            if not ok_hw:
                return False
        status = _routine_plc_status()
        return bool(
            status
            and not _plc_fault_codes_ops(status)
            and all(status.get(key) is bool(want) for key, want in required.items() if key in _PLC_VALVES)
        )
    ok_hw, _code = _plc_accept_valve(_cycle_plc_send(payload), required)
    if not ok_hw:
        return False
    if settle_ms and payload.get("settle_ms") is None:
        if not _routine_sleep_ms(int(settle_ms)):
            return False
    status = _routine_plc_status()
    return bool(
        status
        and not _plc_fault_codes_ops(status)
        and all(status.get(key) is bool(want) for key, want in required.items() if key in _PLC_VALVES)
    )


def _routine_plc_prepare_safe_move() -> bool:
    """Antes de mover LM: cortadores y pinzas OFF; conserva holder/encoder si ya están."""
    return _routine_plc_reconcile(
        {"cutter_r": False, "cutter_l": False, "gripper": False},
        settle_ms=0,
    )


def _plc_first_active_fault() -> tuple[str, str] | None:
    """(código, mensaje) del primer fallo PLC operativo, o None."""
    if not _serial_port("plc"):
        return None
    faults = _plc_active_errors(_plc_status_get())
    if not faults:
        return None
    return str(faults[0]["code"]), str(faults[0]["message"])


def _purga_abort_keep_fault() -> None:
    """Cancela purga. Si el PLC sigue en falla, latchea error (no deja solo 'En espera')."""
    message = str(_MACHINE_STATE.get("mensaje") or "El PLC no confirmó que se pueda continuar.")
    fault = _plc_first_active_fault()
    rec = _recovery_get()
    if rec.get("active") and rec.get("step") in ("purga", "purga_error"):
        _recovery_auto_purga_fail(message, code=fault[0] if fault else "")
        return
    _purga_finish(True)
    if fault:
        _enter_machine_error(fault[0], fault[1])
    elif not _MACHINE_STATE.get("ciclo_error"):
        _set_machine_ui(mensaje=message)


def _feed_stage_payload(side: str | None = None, *, with_tune: bool = False, edge: bool = False) -> dict:
    """Orden feed_stage. with_tune solo si config inválida o prueba manual.

    No incluye lm_*: cut/travel viven en PR1/PR2; el solape no debe tocarlos.
    Siempre embebe debounce R/L desde Motion.json para que el MCU no quede
    con el default de arranque si set_tune no llegó o se perdió al reiniciar.
    """
    tune = _load_motion_tune()
    if with_tune:
        payload = _motion_tune_flat(tune)
        payload["op"] = "feed_stage"
        for k in (
            "lm_pr_speed_rpm",
            "lm_accel_ms",
            "lm_decel_ms",
            "lm_travel_pr_speed_rpm",
            "lm_travel_accel_ms",
            "lm_travel_decel_ms",
        ):
            payload.pop(k, None)
        if not bool(tune["feed_stage"]["dual_speed_enable"]):
            payload["feed_dual_speed_enable"] = False
            v1_r = int(payload.get("feed_r_vel_pps") or 0)
            v1_l = int(payload.get("feed_l_vel_pps") or 0)
            payload["feed_r_vel2_pps"] = v1_r
            payload["feed_l_vel2_pps"] = v1_l
            payload["feed_r_speed_switch_ms"] = 0
            payload["feed_l_speed_switch_ms"] = 0
    else:
        fs = tune["feed_stage"]
        payload = {
            "op": "feed_stage",
            "feed_laser_confirm_enable": fs["laser_confirm_enable"],
            "feed_r_laser_debounce_ms": fs["R"]["laser_debounce_ms"],
            "feed_l_laser_debounce_ms": fs["L"]["laser_debounce_ms"],
        }
    if side in ("R", "L"):
        payload["side"] = side
    if edge:
        payload["edge"] = True
    return payload


def _feeder_test(side: str, tune: dict) -> dict:
    """Cierra holder/encoder, resetea el contador del lado y alimenta hasta el láser."""
    busy = _motion_owner_busy()
    if busy:
        return {"ok": False, "error": busy}

    for module in ("motion", "plc"):
        linked, code = _check_module_link(module)
        if not linked:
            return {"ok": False, "error": error_codes.format_message(code)}

    params = _load_cycle_params()
    holder_ok, code = _plc_accept_valve(
        _cycle_plc_send(
            {
                "op": "valve",
                "name": "holder_encoder",
                "on": True,
                "settle_ms": int(params["ms_holder_enc_stable"]),
            }
        ),
        {"holder": True, "encoder": True},
    )
    if not holder_ok:
        return {
            "ok": False,
            "error": error_codes.format_message(code) if code else "Detenido.",
        }

    feed_payload = _motion_tune_flat(tune)
    for k in (
        "lm_pr_speed_rpm",
        "lm_accel_ms",
        "lm_decel_ms",
        "lm_travel_pr_speed_rpm",
        "lm_travel_accel_ms",
        "lm_travel_decel_ms",
    ):
        feed_payload.pop(k, None)
    feed_payload["op"] = "feed_stage"
    feed_payload["side"] = side
    feed_payload["mode"] = "laser"
    feed_payload["timeout_ms"] = 8000
    feed_sent = _cycle_motion_send(feed_payload, timeout_s=10.0)
    found, feed_ok, error_name, feed, _warn = _read_feed_stage(feed_sent)
    _set_machine_ui(feed=feed)
    replies = feed_sent.get("replies") or []
    if not feed_sent.get("sent"):
        return {
            "ok": False,
            "error": feed_sent.get("reason") or error_codes.format_message("E043"),
            "lines": [_compact(feed_payload)],
            "replies": replies,
        }
    return {
        "ok": True,
        "sent": True,
        "command_ok": bool(found and feed_ok),
        "error": "" if found and feed_ok else error_codes.feed_stage_message(error_name or "unknown"),
        "lines": [_compact(feed_payload)],
        "replies": replies,
        "feed": feed,
    }


def _purge_feed_side() -> str | None:
    """Lado de purga. None = ambos (LR).

    Respeta feed_sides / lados listos. Checklist dual fuerza ambos.
    Helper Expulsar usa recovery.side.
    """
    if _ROUTINE.get("helper_only"):
        hs = str(
            _ROUTINE.get("helper_sides") or _recovery_get().get("side") or ""
        ).strip().upper()
        if hs in ("R", "L"):
            return hs
        if hs in ("RL", "LR"):
            return None
    if _purge_uses_both_sides():
        return None
    rec = _recovery_get()
    if rec.get("active") and rec.get("kind") == "material":
        selected = str(rec.get("selected_sides") or "").strip().upper()
        if selected == "RL":
            selected = "LR"
        if selected in ("R", "L"):
            return selected
        if selected == "LR":
            return None
    sides = _run_sides()
    if sides in ("R", "L"):
        return sides
    if sides in ("LR", "RL"):
        return None
    fs = _feed_sides_of(_load_cycle_params())
    return fs if fs in ("R", "L") else None


def _purga_sides_mask() -> str:
    """Máscara R|L|LR de la purga en curso (Continuar / Alimentar)."""
    rec = _recovery_get()
    if rec.get("active") and rec.get("kind") == "material":
        selected = str(rec.get("selected_sides") or "").strip().upper()
        if selected == "RL":
            return "LR"
        if selected in ("R", "L", "LR"):
            return selected
    side = _purge_feed_side()
    return side if side in ("R", "L") else "LR"


def _purga_lasers_ready(sides: str | None = None) -> bool:
    """True si los láseres de los lados de purga están ON (material en borde)."""
    return _feed_prime_lasers_present(sides or _purga_sides_mask())


def _purga_alimentar_progress_msg() -> str:
    side = _purge_feed_side()
    if side == "R":
        return (
            "Se está alimentando el lado derecho hasta que el sensor detecte el material."
        )
    if side == "L":
        return (
            "Se está alimentando el lado izquierdo hasta que el sensor detecte el material."
        )
    return (
        "Se están alimentando ambos lados hasta que el sensor detecte el material."
    )


def _purga_feed_ok_msg() -> str:
    return "La alimentación fue exitosa. Pulsa Continuar para terminar de limpiar."


def _purga_continuar_banner() -> tuple[str, str]:
    return "Proceso de limpieza en curso", "NO INTRODUCIR MANOS"


def _auto_purge_core(*, dual: bool = False) -> bool:
    """Purga automática: home + holder + feed láser + corte. True si completa.

    Sin Park: Park es zona segura de la purga manual (operador). Aquí el LM
    queda en home, alimenta hasta láser y corta. No llama _purga_finish.
    Si completa, marca _FEED_EDGE_NEXT para la siguiente alimentación de ciclo.
    """
    global _FEED_EDGE_NEXT
    if _ROUTINE["stop"].is_set():
        return False
    if not _routine_plc_prepare_safe_move():
        return False
    _gripper_holding_set(False)
    _enable_feeder_for_purga("LR" if dual else None)
    label, aviso = _purga_continuar_banner()
    _set_routine_ui(estado_label=label, mensaje=aviso, rutina_manos=True)
    if _ROUTINE["stop"].is_set() or not _routine_move_lm_mm(0.0):
        return False
    if not _purga_close_holder() or _ROUTINE["stop"].is_set():
        return False
    ok_feed, code, _feed = _feed_laser()
    if _ROUTINE["stop"].is_set():
        return False
    if not ok_feed:
        try:
            _send_motion_urgent(['{"op":"feeder_stop"}'])
        except Exception:
            pass
        fail_code = str(code or "E038")
        if _MACHINE_STATE.get("rutina") == "checklist":
            _cycle_fail(fail_code)
        elif code:
            _push_event(error_codes.format_message(code), "error")
        return False
    try:
        ok_cut = _purge_cut()
    except Exception as exc:
        _push_event(f"Purga automática: error en corte ({exc}).", "error")
        return False
    if bool(ok_cut) and not _ROUTINE["stop"].is_set():
        _FEED_EDGE_NEXT = True
        return True
    return False


def _purga_error_action_guide(code: str = "", *, fallback: str = "") -> str:
    """Acción concreta para Error en purga (sin repetir el diagnóstico)."""
    c = str(code or "").strip().upper()
    if c == "E033":
        return "Revisa el sensor láser derecho y pulsa Retry."
    if c == "E034":
        return "Revisa el sensor láser izquierdo y pulsa Retry."
    if c == "E021":
        return "Corrige el encoder y pulsa Retry."
    if c == "E035":
        return "Revisa el encoder derecho y pulsa Retry."
    if c == "E036":
        return "Revisa el encoder izquierdo y pulsa Retry."
    if c == "E020":
        return "Revisa el holder y pulsa Retry."
    if c == "E022":
        return "Revisa el cortador y pulsa Retry."
    if c == "E023":
        return "Revisa las pinzas y pulsa Retry."
    if c == "E044":
        return "Revisa el LM Guide y pulsa Retry."
    text = str(fallback or "").strip()
    if text:
        return text
    return "Revisa el material y pulsa Retry."


def _purge_feed_pps() -> int:
    """PPS constante de Alimentar (purga/helper): PURGE_FEED_RPM."""
    return _clamp_feed_pps(
        int(round(PURGE_FEED_RPM * FEED_SHAFT_INC_PER_REV / 60.0)),
        5000,
    )


def _apply_purge_feed_speed(payload: dict) -> dict:
    """Fuerza velocidad constante 30 rpm (sin V1→V2) en feed_stage de Alimentar."""
    pps = _purge_feed_pps()
    payload["feed_r_vel_pps"] = pps
    payload["feed_l_vel_pps"] = pps
    payload["feed_r_vel2_pps"] = pps
    payload["feed_l_vel2_pps"] = pps
    payload["feed_dual_speed_enable"] = False
    payload["feed_r_speed_switch_ms"] = 0
    payload["feed_l_speed_switch_ms"] = 0
    return payload


def _feed_laser():
    """Purga: lados activos (feed_sides) hasta su láser. Sin encoder ni compensación."""
    _send_motion_urgent(['{"op":"feeder_stop"}'])
    side = _purge_feed_side()
    payload = _feed_stage_payload(side, with_tune=True)
    _apply_purge_feed_speed(payload)
    payload["mode"] = "laser"
    sent = _cycle_motion_send(payload, timeout_s=_MOTION_FEED_TIMEOUT_S)
    found, ok, error_name, feed, warn_name = _read_feed_stage(sent)
    _set_machine_ui(feed=feed)
    if not sent.get("sent"):
        try:
            _send_motion_urgent(['{"op":"feeder_stop"}'])
        except Exception:
            pass
        return False, sent.get("code") or "E043", feed
    if not found or not ok:
        try:
            _send_motion_urgent(['{"op":"feeder_stop"}'])
        except Exception:
            pass
        err = error_name or "feed_no_reply"
        return False, error_codes.feed_stage_code(err), feed
    return True, "", feed


def _feed_clean(side: str | None = None):
    """Expulsar (clean). side R|L fuerza un lado; None = lados activos de purga."""
    feed_side = side if side in ("R", "L") else _purge_feed_side()
    payload = _feed_stage_payload(
        feed_side, with_tune=not bool(_MOTION_CFG.get("ok"))
    )
    payload["mode"] = "clean"
    payload["timeout_ms"] = PURGE_CLEAN_MS
    sent = _cycle_motion_send(payload, timeout_s=8.0)
    found, ok, error_name, feed, warn_name = _read_feed_stage(sent)
    _set_machine_ui(feed=feed)
    if not sent.get("sent"):
        return False, sent.get("code") or "E043", feed
    if not found or not ok:
        err = error_name or "unknown"
        return False, error_codes.feed_stage_code(err), feed
    return True, "", feed


def _routine_move_lm_mm(mm: float, *, for_cut: bool = False) -> bool:
    tune = _load_motion_tune()
    if _ROUTINE["stop"].is_set():
        return False
    _lm_confirm_invalidate()
    payload = {"op": "lmguide_move", "puu": _mm_to_puu(mm), "move_id": _next_lm_move_id()}
    payload.update(_lm_cmd_fields(tune, for_cut=for_cut))
    move = _cycle_motion_send(payload, timeout_s=_MOTION_LM_MOVE_TIMEOUT_S)
    return _motion_cmd_ok(move, "lmguide_move")


def _purga_leave_holder_encoder_closed() -> None:
    """Fin de purga: apaga soplo/pinzas/cortadores; deja holder y encoder cerrados."""
    _cycle_plc_send({"op": "blower_off"})
    _cycle_plc_send({"op": "valve", "name": "cutters", "on": False})
    _cycle_plc_send({"op": "valve", "name": "gripper", "on": False})
    _gripper_holding_set(False)
    _cycle_plc_send({"op": "valve", "name": "holder_encoder", "on": True})


def _purga_return_to_espera(
    mensaje: str = "Movimiento detenido. Puedes repetir, continuar o terminar.",
) -> None:
    """Aborto suave de purga: corta el movimiento y vuelve al menú sin salir ni tocar el lote."""
    _ROUTINE["soft_stop"] = False
    _ROUTINE["stop"].clear()
    _send_motion_urgent(['{"op":"feeder_stop"}'])
    _set_routine_ui(
        rutina="purga",
        rutina_fase="espera",
        rutina_manos=False,
        estado_label="Proceso de limpieza",
        mensaje=mensaje,
    )
    _push_event("Purga: movimiento detenido.", "warn")


def _purga_on_stop() -> None:
    """Tras ver stop en worker de purga: soft → espera; hard → finish."""
    soft = bool(_ROUTINE.get("soft_stop"))
    _ROUTINE["soft_stop"] = False
    if soft:
        _purga_return_to_espera()
    else:
        _purga_finish(True)


def _purga_finish(cancelled: bool) -> None:
    with _STATE_LOCK:
        if _MACHINE_STATE.get("rutina") != "purga":
            return
    _prod_write("PURGA | ABORTADA" if cancelled else "PURGA | END")
    _op_ui_log_action("purga_abort" if cancelled else "purga_end")
    _ROUTINE["soft_stop"] = False
    _ROUTINE.pop("checklist_dual", None)
    _send_motion_urgent(['{"op":"feeder_stop"}'])
    _feed_prime_clear()
    off_confirmed = True
    if cancelled:
        off_confirmed = _routine_plc_off_confirmed()
        if off_confirmed:
            _gripper_holding_set(False)
    else:
        _purga_leave_holder_encoder_closed()
    with _STATE_LOCK:
        _MACHINE_STATE["rutina"] = ""
        _MACHINE_STATE["rutina_fase"] = ""
        _MACHINE_STATE["rutina_manos"] = False
        from_lote = bool(_ROUTINE.get("from_lote"))
        _ROUTINE["from_lote"] = False
        rec_now = dict(_MACHINE_STATE.get("recovery") or {})
        recovery = bool(_MACHINE_STATE.get("post_error_purga")) or bool(
            rec_now.get("active")
        )
        keep = bool(
            _MACHINE_STATE.get("ciclo_en_curso")
            or _LOT.get("active")
            or _LOT.get("tray_wait")
        )
    if not off_confirmed:
        if rec_now.get("active"):
            # La recuperación original sigue; la causa va en las instrucciones del paso.
            _recovery_auto_purga_fail(code="E010")
        else:
            _enter_machine_error("E010", error_codes.format_message("E010"))
        return
    if cancelled:
        _push_event("Purga cancelada.", "warn")
        msg = "Purga cancelada."
        if recovery:
            rec = _recovery_get()
            _set_machine_ui(
                estado="paused" if keep else "idle",
                estado_label="Purga pendiente",
                mensaje="Purga cancelada. Completa la purga para continuar.",
                en_curso=keep,
            )
            return
    else:
        _push_event("Purga terminada.")
        msg = "Purga terminada."
        if recovery:
            with _STATE_LOCK:
                _MACHINE_STATE["post_error_purga"] = False
            _recovery_clear()
            if _recovery_recheck_faults(keep):
                return
            if keep:
                if _LOT.get("tray_wait"):
                    deposits = int(_LOT.get("deposits_per_tray") or 0)
                    _set_machine_ui(
                        estado="paused",
                        estado_label="Charola llena",
                        mensaje=(
                            f"Charola llena — {deposits} ciclos. "
                            "Vacía la charola y confirma."
                        ),
                        en_curso=True,
                        ciclo_error="",
                    )
                else:
                    _rearm_piece("")
            else:
                _set_machine_ui(
                    estado="idle",
                    estado_label="En espera",
                    mensaje="",
                    en_curso=False,
                )
            return
    if from_lote:
        _rearm_piece("")
        return
    if cancelled:
        _set_machine_ui(estado="idle", estado_label="En espera", mensaje="", en_curso=False)
    else:
        _set_machine_ui(
            estado="idle",
            estado_label="Listo para trabajar",
            mensaje="",
            en_curso=False,
        )


def _purga_prepare() -> None:
    """Purga manual: Park como zona segura mientras el operador elige."""
    _set_routine_ui(
        rutina="purga",
        rutina_fase="segura",
        rutina_manos=False,
        estado_label="Proceso de limpieza",
        mensaje="Llevando el eje a un lugar seguro.",
    )
    if not _routine_try_reset_fault() or _ROUTINE["stop"].is_set():
        if _ROUTINE["stop"].is_set():
            _purga_finish(True)
        else:
            _purga_abort_keep_fault()
        return
    if not _routine_plc_reconcile(
        {
            "holder": False,
            "encoder": False,
            "gripper": False,
            "cutter_r": False,
            "cutter_l": False,
        }
    ):
        _purga_finish(True)
        return
    _gripper_holding_set(False)
    if not _ROUTINE["stop"].is_set():
        _enable_feeder_for_purga("LR" if _ROUTINE.get("checklist_dual") else None)
    if _ROUTINE["stop"].is_set() or not _routine_move_lm_mm(PURGE_PARK_MM):
        _purga_finish(True)
        return
    _set_routine_ui(
        rutina_fase="espera",
        estado_label="Proceso de limpieza",
        mensaje="Selecciona la opción que deseas utilizar:",
    )


def _purga_start(_data=None, *, checklist: bool = False) -> tuple[bool, str]:
    stop_epoch = int(_CYCLE_CTRL.get("stop_epoch") or 0)
    if _MACHINE_STATE.get("rutina") == "purga":
        return False, "Ya hay una purga en curso."
    if _MACHINE_STATE.get("estado") == "error" or _MACHINE_STATE.get("ciclo_error"):
        return False, "Limpia el error con Reset antes de la purga."
    if _MACHINE_STATE.get("estado") == "running":
        return False, "Pausa o detén el ciclo antes de la purga."
    busy = _motion_owner_busy()
    if busy:
        return False, busy
    ready, err = _require_links()
    if not ready:
        return False, err
    def on_claim():
        recovery = bool(_MACHINE_STATE.get("post_error_purga"))
        _ROUTINE["checklist_dual"] = bool(not recovery and (checklist or _checklist_dual_active()))
        _ROUTINE["from_lote"] = bool(_MACHINE_STATE.get("ciclo_en_curso")) and not recovery
        _claim_purge_ui(
            manos=False,
            label="Proceso de limpieza",
            message="Llevando el eje a un lugar seguro.",
        )
    ok, err = _start_routine(_purga_prepare, on_claim=on_claim, stop_epoch=stop_epoch)
    if not ok:
        return False, err
    return True, "Purga iniciada."


def _purga_close_holder() -> bool:
    params = _load_cycle_params()
    if not _routine_plc_reconcile(
        {"holder": True, "encoder": True},
        settle_ms=int(params["ms_holder_enc_stable"]),
    ):
        if _ROUTINE["stop"].is_set():
            return False
        _push_event("No se confirmó holder y encoder.", "error")
        return False
    if _ROUTINE["stop"].is_set():
        return False
    return True


def _purga_alimentar_finish_ui(*, ok: bool, msg: str) -> None:
    """Vuelve a espera de purga, o sale si era helper de material."""
    helper = bool(_ROUTINE.pop("helper_only", False))
    if helper:
        rec = _recovery_get()
        side = str(rec.get("side") or "")
        origin = str(_ROUTINE.pop("helper_origin_step", "") or rec.get("step") or "liberar")
        if origin not in ("reponer", "liberar"):
            origin = "liberar"
        _recovery_set(busy=False, step=origin)
        if rec.get("active") and rec.get("kind") == "material":
            if origin == "reponer":
                guide = _material_guide_reponer()
            else:
                guide = _material_guide_liberar(side)
                if rec.get("grippers_opened"):
                    guide = _material_guide_liberar_done(side)
            if not ok:
                guide = guide + " " + str(msg or "").strip()
            _recovery_set_guide(guide)
        _set_routine_ui(
            rutina="",
            rutina_fase="",
            rutina_manos=False,
            estado_label="Recuperación",
            mensaje=_recovery_banner_hint() if rec.get("active") else msg,
        )
        if msg and (not rec.get("active") or not ok):
            _push_event(msg, "warn" if not ok else "info")
        return
    _set_routine_ui(
        rutina_fase="espera",
        estado_label="Proceso de limpieza",
        mensaje=msg,
    )


def _purga_alimentar_run() -> None:
    helper = bool(_ROUTINE.get("helper_only"))
    label = "Alimentando" if helper else "Proceso de limpieza"
    _set_routine_ui(
        rutina_fase="alimentar",
        estado_label=label,
        mensaje="Cerrando holder y encoder.",
    )
    if not _purga_close_holder():
        if _ROUTINE["stop"].is_set():
            if helper:
                origin = str(_ROUTINE.pop("helper_origin_step", "") or _recovery_get().get("step") or "liberar")
                _ROUTINE.pop("helper_only", None)
                _send_motion_urgent(['{"op":"feeder_stop"}'])
                _recovery_set(busy=False, step=origin if origin in ("reponer", "liberar") else "liberar")
                _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
                _set_machine_ui(
                    estado_label="Recuperación",
                    mensaje=_recovery_banner_hint(),
                )
            else:
                _purga_on_stop()
        else:
            fault = _plc_first_active_fault()
            if fault and not helper:
                _purga_abort_keep_fault()
            else:
                _purga_alimentar_finish_ui(
                    ok=False, msg="No se cerró holder y encoder."
                )
        return
    _set_routine_ui(
        estado_label=label,
        mensaje=_purga_alimentar_progress_msg(),
    )
    recovery_purge = (not helper) and bool(
        _MACHINE_STATE.get("post_error_purga") or _recovery_get().get("active")
    )
    if recovery_purge:
        _set_routine_ui(mensaje="Esperando holgura del PreAlimentador…")
        ok_h, err_h = _prefeeder_wait_recovery_for_purge(_purga_sides_mask())
        if _ROUTINE["stop"].is_set():
            _purga_on_stop()
            return
        if not ok_h:
            _purga_alimentar_finish_ui(ok=False, msg=err_h or "Holgura no confirmada.")
            return
        _set_routine_ui(
            estado_label=label,
            mensaje=_purga_alimentar_progress_msg(),
        )
    ok, code, _feed = _feed_laser()
    if _ROUTINE["stop"].is_set():
        if helper:
            origin = str(_ROUTINE.pop("helper_origin_step", "") or _recovery_get().get("step") or "liberar")
            _ROUTINE.pop("helper_only", None)
            _send_motion_urgent(['{"op":"feeder_stop"}'])
            _recovery_set(busy=False, step=origin if origin in ("reponer", "liberar") else "liberar")
            _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
            _set_machine_ui(
                estado_label="Recuperación",
                mensaje=_recovery_banner_hint(),
            )
        else:
            _purga_on_stop()
        return
    if not ok:
        _push_event(error_codes.format_message(code), "error")
        _purga_alimentar_finish_ui(
            ok=False,
            msg=(
                "No llegó al láser."
                if helper
                else "No llegó al láser. Puedes repetir, continuar o terminar."
            ),
        )
        return
    _purga_alimentar_finish_ui(
        ok=True,
        msg="Alimentación lista." if helper else _purga_feed_ok_msg(),
    )


def _purge_cut(side: str | None = None) -> bool:
    """Solo purga: home, corte con pinzas, depósito fijo, home.

    side R|L limita el cortador a ese lado; None/RL = ambos (cutters).
    """
    params = _load_cycle_params()
    label, aviso = _purga_continuar_banner()
    cut_side = str(side or "").strip().upper()
    if cut_side == "R":
        cutter_name = "cutter_r"
    elif cut_side == "L":
        cutter_name = "cutter_l"
    else:
        cutter_name = "cutters"
    _set_routine_ui(
        rutina_fase="corte",
        rutina_manos=True,
        estado_label=label,
        mensaje=aviso,
    )

    if not _routine_move_lm_mm(0.0) or _ROUTINE["stop"].is_set():
        return False

    _set_routine_ui(estado_label=label, mensaje=aviso)
    ok_g, code_g = _plc_accept_valve(
        _cycle_plc_send({"op": "valve", "name": "gripper", "on": True}),
        {"gripper": True},
    )
    if not ok_g or _ROUTINE["stop"].is_set():
        if code_g:
            _push_event(error_codes.format_message(code_g), "error")
        return False
    ok_hw, code = _plc_accept_valve(
        _cycle_plc_send(
            {
                "op": "valve",
                "name": "holder_encoder",
                "on": True,
                "settle_ms": int(params["ms_holder_enc_stable"]),
            }
        ),
        {"gripper": True, "holder": True, "encoder": True},
    )
    if not ok_hw or _ROUTINE["stop"].is_set():
        if code:
            _push_event(error_codes.format_message(code), "error")
        return False
    ok_c, code_c = _plc_accept_valve(
        _cycle_plc_send(
            {
                "op": "valve",
                "name": cutter_name,
                "on": True,
                "ms": int(params["ms_cutter_on"]),
            }
        )
    )
    if not ok_c or _ROUTINE["stop"].is_set():
        if code_c:
            _push_event(error_codes.format_message(code_c), "error")
        return False
    if not _routine_sleep_ms(PURGE_AFTER_CUT_MS):
        return False

    _set_routine_ui(estado_label=label, mensaje=aviso)
    # Purga: después del corte va al depósito scrap fijo (absoluto).
    scrap_mm = _scrap_deposit_mm(params)
    ok_travel, travel_err = _lm_within_travel(scrap_mm, label="Depósito scrap")
    if not ok_travel:
        _push_event(travel_err or "Depósito scrap fuera de carrera.", "error")
        return False
    if not _routine_move_lm_mm(scrap_mm):
        return False
    if not _routine_sleep_ms(int(params["ms_lm_at_discharge"])):
        return False
    ok_off, code_off = _plc_accept_valve(
        _cycle_plc_send(
            {
                "op": "valve",
                "name": "gripper",
                "on": False,
                "settle_ms": int(params["ms_after_grip_release"]),
            }
        ),
        {"gripper": False},
    )
    if not ok_off or _ROUTINE["stop"].is_set():
        if code_off:
            _push_event(error_codes.format_message(code_off), "error")
        return False

    _set_routine_ui(estado_label=label, mensaje=aviso)
    payload = {
        "op": "release_part",
        "blower_delay_ms": _MS_BLOWER_DELAY,
        "blower_ms": 1,
        "home_settle_ms": int(params["ms_at_home_end"]),
    }
    payload.update(_lm_cmd_fields(_load_motion_tune(), for_cut=False))
    sent = _cycle_motion_send(payload, timeout_s=_MOTION_RELEASE_PART_TIMEOUT_S)
    if _ROUTINE["stop"].is_set():
        _send_motion_urgent(['{"op":"blower_off"}', '{"op":"lmguide_stop"}'])
        return False
    if not _motion_cmd_ok(sent, "release_part"):
        _send_motion_urgent(['{"op":"blower_off"}'])
        return False
    _purga_leave_holder_encoder_closed()
    return not _ROUTINE["stop"].is_set()


def _purga_cut_run() -> None:
    ok = False
    try:
        ok = _purge_cut()
    finally:
        soft = bool(_ROUTINE.get("soft_stop"))
        _ROUTINE["soft_stop"] = False
        if ok and not _ROUTINE["stop"].is_set():
            _purga_finish(False)
        elif soft:
            _cycle_plc_send({"op": "all_off"})
            _gripper_holding_set(False)
            _purga_return_to_espera()
        else:
            _cycle_plc_send({"op": "all_off"})
            _purga_finish(True)


def _cal_feeder_revisar_run() -> None:
    """Calibración: pinzas + corte + depósito, sin menú de purga."""
    _set_routine_ui(
        rutina="cal_feeder",
        rutina_fase="corte",
        rutina_manos=True,
        estado_label="Revisar piezas",
        mensaje="NO INTRODUCIR MANOS",
    )
    ok = False
    try:
        ok = _purge_cut()
    finally:
        soft = bool(_ROUTINE.get("soft_stop"))
        _ROUTINE["soft_stop"] = False
        _send_motion_urgent(['{"op":"feeder_stop"}'])
        if ok and not _ROUTINE["stop"].is_set():
            _purga_leave_holder_encoder_closed()
            _set_routine_ui(
                rutina="",
                rutina_fase="",
                rutina_manos=False,
                estado_label="En espera",
                mensaje="Piezas sacadas. Ingresa el valor medido.",
            )
            _push_event("Calibración alimentadores: piezas revisadas.")
        else:
            _cycle_plc_send({"op": "all_off"})
            _gripper_holding_set(False)
            msg = (
                "Revisión detenida."
                if soft or _ROUTINE["stop"].is_set()
                else "No se pudieron sacar las piezas."
            )
            _set_routine_ui(
                rutina="",
                rutina_fase="",
                rutina_manos=False,
                estado_label="En espera",
                mensaje=msg,
            )
            if not soft and not _ROUTINE["stop"].is_set():
                _push_event(msg, "error")


def _cal_feeder_revisar_action(_data=None) -> tuple[bool, str]:
    """Desde Calibración: cierra pinzas, corta y deposita las piezas de prueba."""
    if _MACHINE_STATE.get("estado") == "running":
        return False, "Pausa o detén el ciclo antes de revisar piezas."
    if _MACHINE_STATE.get("estado") == "error" or _MACHINE_STATE.get("ciclo_error"):
        return False, "Limpia el error con Reset antes de revisar piezas."
    if _MACHINE_STATE.get("rutina"):
        return False, "Hay otra rutina en curso."
    ready, err = _require_links()
    if not ready:
        return False, err
    ok, err = _start_routine(_cal_feeder_revisar_run)
    if not ok:
        return False, err
    return True, "Revisando piezas."


def _purga_limpiar_run(side: str | None = None) -> None:
    label = {"R": "derecho", "L": "izquierdo"}.get(side or "", "ambos lados")
    _set_routine_ui(
        rutina_fase="limpiar",
        estado_label="Proceso de limpieza",
        mensaje="Cerrando holder y encoder.",
    )
    if not _purga_close_holder():
        if _ROUTINE["stop"].is_set():
            _purga_on_stop()
        else:
            fault = _plc_first_active_fault()
            if fault:
                _purga_abort_keep_fault()
            else:
                _set_routine_ui(
                    rutina_fase="espera",
                    estado_label="Proceso de limpieza",
                    mensaje="No se cerró holder y encoder.",
                )
        return
    _set_routine_ui(
        estado_label="Proceso de limpieza",
        mensaje=f"Expulsando material residual ({label}). Espera a que termine.",
    )
    ok, code, _feed = _feed_clean(side if side in ("R", "L") else None)
    if _ROUTINE["stop"].is_set():
        _purga_on_stop()
        return
    if not ok:
        _push_event(error_codes.format_message(code), "error")
        _set_routine_ui(
            rutina_fase="espera",
            estado_label="Proceso de limpieza",
            mensaje="La expulsión no completó. Puedes repetir, continuar o terminar.",
        )
        return
    _set_routine_ui(
        rutina_fase="espera",
        estado_label="Proceso de limpieza",
        mensaje=_purga_feed_ok_msg(),
    )


def _purga_limpiar_action(data=None) -> tuple[bool, str]:
    side = str((data or {}).get("side") or "").strip().upper()
    if side in ("R", "L") and _MACHINE_STATE.get("rutina") == "purga" and _ROUTINE.get("checklist_dual"):
        return False, "En la purga del checklist usa Expulsar ambos lados."
    if not _purga_claim("limpiar"):
        return False, "La purga no está en espera."
    if side not in ("R", "L"):
        side = None
    _enable_feeder_for_purga(side or None)
    ok, err = _start_routine(lambda: _purga_limpiar_run(side))
    if not ok:
        _set_routine_ui(rutina_fase="espera", rutina_manos=False)
        return False, err
    if side == "R":
        return True, "Expulsando R."
    if side == "L":
        return True, "Expulsando L."
    return True, "Expulsando."


def _purga_continuar_action(_data=None) -> tuple[bool, str]:
    if _MACHINE_STATE.get("rutina") != "purga":
        return False, "La purga no está en espera."
    if _MACHINE_STATE.get("rutina_fase") != "espera":
        return False, "La purga no está en espera."
    sides = _purga_sides_mask()
    if not _purga_lasers_ready(sides):
        if sides == "R":
            detail = "el láser derecho"
        elif sides == "L":
            detail = "el láser izquierdo"
        else:
            detail = "ambos láseres"
        return False, (
            f"Alimenta o confirma material en {detail} antes de Continuar."
        )
    if not _purga_claim("corte"):
        return False, "La purga no está en espera."
    label, aviso = _purga_continuar_banner()
    _set_routine_ui(
        rutina_fase="corte",
        rutina_manos=True,
        estado_label=label,
        mensaje=aviso,
    )
    ok, err = _start_routine(_purga_cut_run)
    if not ok:
        _set_routine_ui(
            rutina_fase="espera",
            rutina_manos=False,
            estado_label="Proceso de limpieza",
            mensaje="Selecciona la opción que deseas utilizar:",
        )
        return False, err
    return True, "Purga en corte."


def _purga_terminar_action(_data=None) -> tuple[bool, str]:
    if not _purga_claim("terminar"):
        return False, "La purga no está en espera."
    _purga_finish(False)
    return True, "Purga terminada."


def _purga_detener_action(_data=None) -> tuple[bool, str]:
    """Aborta el movimiento de purga/helper en curso sin borrar el lote ni salir del menú (salvo segura)."""
    helper = bool(_ROUTINE.get("helper_only"))
    if _MACHINE_STATE.get("rutina") != "purga" and not helper:
        return False, "No hay purga en curso."
    fase = str(_MACHINE_STATE.get("rutina_fase") or "")
    if fase == "espera" and not helper:
        return False, "No hay movimiento de purga en curso."
    th = _ROUTINE.get("thread")
    alive = th is not None and th.is_alive()
    if not alive and fase not in ("segura", "alimentar", "limpiar", "corte"):
        if helper:
            origin = str(_ROUTINE.pop("helper_origin_step", "") or _recovery_get().get("step") or "liberar")
            _ROUTINE.pop("helper_only", None)
            _recovery_set(busy=False, step=origin if origin in ("reponer", "liberar") else "liberar")
            return True, "Helper detenido."
        return False, "No hay movimiento de purga en curso."
    if fase in ("alimentar", "limpiar", "corte"):
        _ROUTINE["soft_stop"] = True
    else:
        _ROUTINE["soft_stop"] = False
    _ROUTINE["stop"].set()
    cmds = ['{"op":"feeder_stop"}']
    if fase in ("corte", "segura") and not helper:
        cmds.extend(['{"op":"lmguide_stop"}', '{"op":"blower_off"}'])
    _send_motion_urgent(cmds)
    return True, "Deteniendo…"


def _posicion_inicial_run() -> None:
    in_purge = _MACHINE_STATE.get("rutina") == "purga"
    _feed_prime_clear()
    if not in_purge:
        _set_routine_ui(rutina="posicion_inicial", rutina_fase="", rutina_manos=False, mensaje="Posición inicial.")
    if not _routine_try_reset_fault() or _ROUTINE["stop"].is_set():
        if in_purge and _ROUTINE["stop"].is_set():
            _purga_finish(True)
        elif in_purge:
            _ROUTINE["from_lote"] = False
            _ROUTINE.pop("checklist_dual", None)
            _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
            _enter_machine_error("E010", error_codes.format_message("E010"))
        elif not in_purge:
            _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
        return
    home = _cycle_motion_send(
        {
            "op": "lmguide_move",
            "target": "home",
            "move_id": _next_lm_move_id(),
            **_lm_cmd_fields(_load_motion_tune(), for_cut=False),
        },
        timeout_s=_MOTION_RELEASE_PART_TIMEOUT_S,
    )
    if _ROUTINE["stop"].is_set() or not _motion_cmd_ok(home, "lmguide_move"):
        if in_purge:
            _purga_finish(True)
        else:
            _set_routine_ui(rutina="", mensaje="No se llegó a cero.")
        return
    if not _routine_plc_off_confirmed():
        _ROUTINE["from_lote"] = False
        _ROUTINE.pop("checklist_dual", None)
        _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
        _enter_machine_error("E010", error_codes.format_message("E010"))
        return
    _gripper_holding_set(False)
    if in_purge:
        if _ROUTINE["stop"].is_set():
            _purga_finish(True)
        else:
            _set_routine_ui(
                rutina_fase="espera",
                mensaje="Purga en espera. Eje en cero y aire apagado.",
            )
        return
    if _MACHINE_STATE.get("ciclo_en_curso"):
        _rearm_piece("Posición inicial. El ciclo queda en pausa y la pieza vuelve al paso 1.")
    else:
        _set_machine_ui(
            estado="idle",
            estado_label="En espera",
            mensaje="",
            en_curso=False,
        )
    _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)


def _posicion_inicial(_data=None) -> tuple[bool, str]:
    stop_epoch = int(_CYCLE_CTRL.get("stop_epoch") or 0)
    if _MACHINE_STATE.get("rutina_manos"):
        return False, "Espera a que termine el tramo de purga."
    rutina = _MACHINE_STATE.get("rutina") or ""
    if rutina == "purga" and _MACHINE_STATE.get("rutina_fase") != "espera":
        return False, "La purga todavía se está moviendo."
    if rutina not in ("", "purga"):
        return False, "Hay otra rutina en curso."
    if _MACHINE_STATE.get("estado") == "running":
        return False, "Detén el ciclo antes de la posición inicial."
    rec = _recovery_get()
    if (
        _MACHINE_STATE.get("estado") == "error"
        or _MACHINE_STATE.get("ciclo_error")
        or (rec.get("active") and str(rec.get("step") or "") in ("error", "liberar", ""))
    ):
        return False, "Limpia el error con Reset antes de la posición inicial."
    if rutina != "purga" and (
        _MACHINE_STATE.get("post_error_purga")
        or (rec.get("active") and str(rec.get("step") or "") != "listo")
    ):
        return False, "Completa la recuperación antes de la posición inicial."
    ready, err = _require_links()
    if not ready:
        return False, err
    ok, err = _start_routine(_posicion_inicial_run, stop_epoch=stop_epoch)
    if not ok:
        return False, err
    return True, "Posición inicial en curso."


def _motion_hw_init_fail_message(sent: dict) -> str:
    """Mensaje de fallo de motion_hw_init sin fingir E043 si el MCU sí respondió.

    Sin prefijo E0xx: el checklist puede reintentar Iniciar servos sin enclavar
    Reset/COM (ese latch reabría puertos y dejaba la HMI bloqueada).
    """
    if not sent.get("sent"):
        if sent.get("busy"):
            return "Motion ocupado. Espera e inténtalo de nuevo."
        reason = str(sent.get("reason") or "").strip()
        if reason:
            return reason
        return "Motion no respondió al iniciar servos. Revisa el puerto y reintenta."
    reply = _motion_reply_op(sent, "motion_hw_init")
    if isinstance(reply, dict) and reply.get("ok") is False:
        err = str(reply.get("error") or "").strip().lower()
        if err == "safety":
            return "Error de seguridad / Maquina apagada."
        if err == "feeder_init":
            return "Los alimentadores CAN no quedaron listos. Reintenta Iniciar servos."
        if err in ("lmguide_init", "lmguide_home"):
            return "El LM Guide no completó el homing. Reintenta Iniciar servos."
        return "La inicialización Motion no se completó. Reintenta Iniciar servos."
    return "Motion no confirmó la inicialización a tiempo. Reintenta Iniciar servos."


def _feeder_init_now() -> tuple[bool, str]:
    ok_link, code = _check_module_link("motion")
    if not ok_link:
        if code == "E041":
            return False, "Sin puerto de Motion. Elígelo en Conexión y reintenta."
        if code == "E042":
            return False, "El puerto no es Motion. Corrige Conexión y reintenta."
        return False, "Motion no respondió. Revisa el puerto y reintenta."
    tune = _load_motion_tune()
    lines = _build_motion_lines("motion_hw_init", tune, {})[1]
    _actuators_set("initializing", "feeder")
    sent = _send_motion_serial(
        lines,
        line_timeout_s=120.0,
        reply_until_op="motion_hw_init",
        on_line=_hw_init_on_line,
    )
    sent["last_payload"] = {"op": "motion_hw_init"}
    if not _motion_cmd_ok(sent, "motion_hw_init"):
        _actuators_set("offline")
        return False, _motion_hw_init_fail_message(sent)
    _actuators_set("online")
    _push_event("Hardware Motion inicializado (CAN + LM home).")
    return True, "Hardware Motion inicializado (CAN + LM home)."


def _prealimentador_iniciar(_data=None) -> tuple[bool, str]:
    if _MACHINE_STATE.get("rutina"):
        return False, "Hay una rutina en curso."
    if not _prefeeder_required():
        return True, "PreAlimentador sin COM (omite estabilización)."
    ok, msg = _prefeeder_stabilize_and_lock()
    _prefeeder_refresh_cache()
    if not ok:
        st = _PF_CACHED_STATUS
        sig = _prefeeder_fault_sig(st) if st else ()
        if sig:
            _prefeeder_raise_fault(sig)
        else:
            codes = _prefeeder_not_ready_codes(st)
            if codes:
                primary, detail = _machine_fault_message(tuple(codes))
                if _prefeeder_side_link_codes(st) or not st:
                    _prefeeder_mark_com_result(False, detail)
                _enter_machine_error(primary, detail, en_curso=False)
                return False, detail
        return False, msg
    global _pf_last_fault_sig, _PF_ERROR_LATCH
    _pf_last_fault_sig = ()
    _PF_ERROR_LATCH = False
    sides = "/".join(_active_feed_sides()) or "—"
    _prefeeder_mark_com_result(
        True, f"Maestro en línea; lados {sides} con enlace."
    )
    need_idle = False
    with _STATE_LOCK:
        need_idle = (
            _MACHINE_STATE.get("estado") == "error"
            and not _MACHINE_STATE.get("ciclo_en_curso")
            and not _MACHINE_STATE.get("post_error_purga")
            and not bool((_MACHINE_STATE.get("recovery") or {}).get("active"))
        )
    if need_idle:
        _set_machine_ui(
            estado="idle",
            estado_label="En espera",
            ciclo_error="",
            mensaje="PreAlimentador estabilizado y bloqueado.",
        )
    _push_event("PreAlimentador estabilizado y bloqueado.")
    return True, "PreAlimentador estabilizado y bloqueado."


def _checklist_motion_free() -> str:
    rec = _recovery_get()
    if (
        _MACHINE_STATE.get("estado") == "error"
        or _MACHINE_STATE.get("ciclo_error")
        or _MACHINE_STATE.get("post_error_purga")
        or rec.get("active")
    ):
        return "Completa la recuperación del error antes de continuar la revisión."
    if _MACHINE_STATE.get("ciclo_en_curso") or _LOT.get("active") or _LOT.get("tray_wait"):
        return "Termina el ciclo antes de este paso de la revisión."
    if _MACHINE_STATE.get("rutina"):
        return "Hay una rutina en curso."
    return _motion_owner_busy()


def _checklist_empezar(data) -> tuple[bool, str]:
    if _checklist_now().get("ok"):
        return False, "La revisión ya está completa. Puedes cerrar la ventana."
    empleado = _empleado(data.get("empleado"))
    if not empleado:
        return False, "Hace falta el número de empleado, cinco dígitos."
    ciclos_r = int(_MACHINE_STATE.get("ciclos_mant_r") or 0)
    ciclos_l = int(_MACHINE_STATE.get("ciclos_mant_l") or 0)
    if ciclos_r >= CHECKLIST_MAX_CYCLES or ciclos_l >= CHECKLIST_MAX_CYCLES:
        lados = []
        if ciclos_r >= CHECKLIST_MAX_CYCLES:
            lados.append("R")
        if ciclos_l >= CHECKLIST_MAX_CYCLES:
            lados.append("L")
        return False, (
            "El contador llegó a 10000 ciclos en "
            + "/".join(lados)
            + ". Resetealo en Parámetros → Ciclo (Mtto)."
        )
    blank = _checklist_blank()
    blank["empleado"] = empleado
    blank["paso"] = 2
    _checklist_update(**blank)
    _force_sides_ambos_startup(reason="revisión de arranque")
    _push_event(f"Revisión de arranque. Empleado {empleado}.")
    return True, "Revisión iniciada."


def _checklist_prefeeder_side_map(status: dict | None) -> dict:
    """En el checklist ambos enlaces son requeridos, independientemente de producción."""
    out: dict = {}
    for side in ("R", "L"):
        block = status.get(side) if isinstance(status, dict) else None
        online = bool(isinstance(block, dict) and block.get("online"))
        out[side] = {"online": online, "watched": True}
    return out


def _checklist_com_probe_one(which: str) -> dict:
    """Prueba un módulo COM y devuelve resultado para la UI del checklist."""
    which = str(which or "").strip().lower()
    port = _serial_port(which)
    if which == "prefeeder" and not _prefeeder_required():
        return {
            "module": which,
            "ok": True,
            "skipped": True,
            "port": "",
            "message": "PreAlimentador sin COM configurado.",
            "master_ok": False,
            "sides": _checklist_prefeeder_side_map(None),
        }
    if which == "prefeeder":
        if not port:
            msg = error_codes.format_message("E090")
            try:
                _set_module_online(which, ok=False, message=msg)
            except OSError:
                pass
            return {
                "module": which,
                "ok": False,
                "skipped": False,
                "port": "",
                "message": msg,
                "code": "E090",
                "master_ok": False,
                "sides": _checklist_prefeeder_side_map(None),
            }
        st = _prefeeder_refresh_cache()
        sides = _checklist_prefeeder_side_map(st)
        if not st:
            err = error_codes.format_message("E092")
            try:
                _set_module_online(which, ok=False, message=err)
            except OSError:
                pass
            return {
                "module": which,
                "ok": False,
                "skipped": False,
                "port": port,
                "message": err,
                "code": "E092",
                "master_ok": False,
                "sides": sides,
            }
        if st.get("mcu") != "prefeeder":
            err = error_codes.format_message("E091")
            try:
                _set_module_online(which, ok=False, message=err)
            except OSError:
                pass
            return {
                "module": which,
                "ok": False,
                "skipped": False,
                "port": port,
                "message": err,
                "code": "E091",
                "master_ok": False,
                "sides": sides,
            }
        offline = [
            side
            for side, info in sides.items()
            if info.get("watched") and not info.get("online")
        ]
        if offline:
            codes = []
            if "L" in offline:
                codes.append("E094")
            if "R" in offline:
                codes.append("E097")
            msg = error_codes.format_messages(codes)
            try:
                _set_module_online(which, ok=False, message=msg)
            except OSError:
                pass
            return {
                "module": which,
                "ok": False,
                "skipped": False,
                "port": port,
                "message": msg,
                "code": codes[0] if codes else "",
                "codes": codes,
                "master_ok": True,
                "sides": sides,
            }
        linked = [
            side
            for side, info in sides.items()
            if info.get("watched") and info.get("online")
        ]
        msg = (
            f"Maestro en {port}; lados {'/'.join(linked) or '—'} con enlace."
        )
        try:
            _set_module_online(which, ok=True, message=msg)
        except OSError:
            pass
        return {
            "module": which,
            "ok": True,
            "skipped": False,
            "port": port,
            "message": msg,
            "master_ok": True,
            "sides": sides,
        }
    if not port:
        port_codes = {"motion": "E041", "plc": "E017", "andon": "E070"}
        msg = error_codes.format_message(port_codes.get(which, "E000"))
        try:
            _set_module_online(which, ok=False, message=msg)
        except OSError:
            pass
        return {
            "module": which,
            "ok": False,
            "skipped": False,
            "port": "",
            "message": msg,
        }
    probe_timeout = (
        max(1.0, _MOTION_DIAG_TEST_TIMEOUT_MS / 1000.0 - 2.0)
        if which == "motion"
        else 15.0
    )
    ok, code = _check_module_link(which, status_timeout_s=probe_timeout)
    if not ok:
        err = error_codes.format_message(code)
        diag = dict(_LAST_MODULE_LINK_DIAG or {})
        detail = str(diag.get("detail") or "").strip()
        kind = str(diag.get("diag") or "").strip()
        if which == "motion" and detail:
            if kind == "absent":
                err = detail
            elif kind == "busy":
                err = detail
            elif kind in ("open_error", "timeout", "wrong_mcu"):
                err = detail if kind != "wrong_mcu" else err
        try:
            _set_module_online(which, ok=False, message=err)
        except OSError:
            pass
        return {
            "module": which,
            "ok": False,
            "skipped": False,
            "port": port,
            "message": err,
            "code": code,
            "diag": kind,
        }
    msg = f"{which.upper()} en {port} en línea."
    try:
        _set_module_online(which, ok=True, message=msg)
    except OSError:
        pass
    return {
        "module": which,
        "ok": True,
        "skipped": False,
        "port": port,
        "message": msg,
    }


def _checklist_com_probar(_data=None) -> tuple[bool, str]:
    if _checklist_now().get("paso") != 2:
        return False, "La prueba de COM no corresponde a este paso."
    blocked = _checklist_motion_free()
    if blocked:
        return False, blocked
    results = {}
    labels = {
        "motion": "Motion",
        "plc": "PLC",
        "andon": "Andon",
        "prefeeder": "Prealimentador R/L",
    }
    for which in ("motion", "plc", "andon", "prefeeder"):
        results[which] = _checklist_com_probe_one(which)
    failed = []
    for which, label in labels.items():
        item = results.get(which) or {}
        if item.get("ok") or item.get("skipped"):
            continue
        failed.append(label)
    com_ok = not failed
    _checklist_update(com_results=results, com_ok=com_ok, hw_init_ok=False)
    if not com_ok:
        return False, "COM con fallas. Revisa " + ", ".join(failed) + "."
    _push_event("Checklist: prueba de COM correcta.")
    return True, "COM correctos."


def _checklist_com_init(_data=None) -> tuple[bool, str]:
    """motion_hw_init (feeders CAN + LM home), PLC all_off y PreAlimentador si aplica."""
    ch = _checklist_now()
    if ch.get("paso") != 2:
        return False, "La inicialización no corresponde a este paso."
    if not ch.get("com_ok"):
        return False, "Primero completa la prueba de COM (incluye Prefeeder R/L)."
    pf = (ch.get("com_results") or {}).get("prefeeder") or {}
    if not pf.get("skipped"):
        sides = pf.get("sides") or {}
        offline = [
            side
            for side, info in sides.items()
            if isinstance(info, dict) and info.get("watched") and not info.get("online")
        ]
        if offline or not pf.get("ok"):
            _checklist_update(com_ok=False, hw_init_ok=False)
            return (
                False,
                "Sin enlace Prefeeder "
                + ("/".join(offline) if offline else "R/L")
                + ". Vuelve a probar conexión.",
            )
    motion = (ch.get("com_results") or {}).get("motion") or {}
    if not motion.get("ok"):
        return False, "Primero conecta Motion."
    blocked = _checklist_motion_free()
    if blocked:
        return False, blocked
    ok, err = _feeder_init_now()
    if not ok:
        _actuators_set("offline")
        _checklist_update(hw_init_ok=False)
        return False, err
    if _serial_port("plc"):
        ok_plc, code_plc = _check_module_link("plc")
        if not ok_plc:
            _checklist_update(hw_init_ok=False)
            return False, error_codes.format_message(code_plc)
        sent_off = _cycle_plc_send({"op": "all_off"})
        if not sent_off.get("sent"):
            _checklist_update(hw_init_ok=False)
            return False, error_codes.format_message(
                sent_off.get("code") or "E019"
            )
        _gripper_holding_set(False)
    if _prefeeder_required():
        ok_pf, err_pf = _prealimentador_iniciar()
        if not ok_pf:
            _checklist_update(hw_init_ok=False)
            return False, err_pf
    _force_sides_ambos_startup(reason="home en checklist")
    _checklist_update(hw_init_ok=True)
    _push_event("Checklist: Motion inicializado (CAN + LM home) y PLC all_off.")
    return True, "Inicialización lista."


def _checklist_com_continuar(_data=None) -> tuple[bool, str]:
    ch = _checklist_now()
    if ch.get("paso") != 2:
        return False, "Este paso no está activo."
    if not ch.get("com_ok") or not ch.get("hw_init_ok"):
        return False, "Completa la prueba de COM y la inicialización."
    pf = (ch.get("com_results") or {}).get("prefeeder") or {}
    if not pf.get("skipped"):
        sides = pf.get("sides") or {}
        offline = [
            side
            for side, info in sides.items()
            if isinstance(info, dict) and info.get("watched") and not info.get("online")
        ]
        if offline or not pf.get("ok"):
            _checklist_update(com_ok=False)
            return (
                False,
                "Sin enlace Prefeeder "
                + ("/".join(offline) if offline else "R/L")
                + ". Vuelve a probar conexión.",
            )
    _checklist_update(paso=3)
    return True, "COM e inicialización confirmados."


def _checklist_aire_force_off() -> tuple[bool, str | None]:
    """Apaga salidas PLC y exige holder/encoder OFF en status real."""
    sent = _cycle_plc_send({"op": "all_off"})
    if not sent.get("sent"):
        return False, sent.get("code") or (
            "E019" if _plc_serial_configured() else "E017"
        )
    st = _plc_status_get()
    if st is None:
        return False, "E019"
    return _plc_verify_logical(st, {"holder": False, "encoder": False})


def _checklist_aire_publish(holder: bool, encoder: bool, *, fault_holder=False, fault_encoder=False) -> None:
    """Publica estado de aire para la HMI (LEDs en vivo durante el hold)."""
    sample = {
        "known": True,
        "holder": bool(holder),
        "encoder": bool(encoder),
        "fault_holder": bool(fault_holder),
        "fault_encoder": bool(fault_encoder),
    }
    _checklist_update(aire_sample=sample)
    _plc_mirror_apply(sample)


def _checklist_aire_run() -> None:
    hold_ms = max(0, int(CHECKLIST_AIRE_HOLD_MS))
    _set_routine_ui(
        rutina="checklist",
        rutina_fase="aire",
        mensaje="Prueba de aire: apagando holder/encoder…",
    )
    ok_off, code_off = _checklist_aire_force_off()
    _checklist_aire_publish(False, False)
    if not ok_off or _ROUTINE["stop"].is_set():
        _checklist_update(aire_ok=False)
        _set_routine_ui(
            rutina="",
            rutina_fase="",
            mensaje=(
                error_codes.format_message(code_off)
                if code_off
                else "No se pudo apagar holder/encoder. Revisa el PLC y vuelve a probar."
            ),
        )
        return
    _checklist_aire_publish(True, True)
    _set_routine_ui(
        rutina="checklist",
        rutina_fase="aire",
        mensaje=f"Prueba de aire: holder/encoder activos {hold_ms / 1000:.0f} s…",
    )
    sent = _cycle_plc_send(
        {
            "op": "valve",
            "name": "holder_encoder",
            "on": True,
            "settle_ms": hold_ms,
        }
    )
    if _ROUTINE["stop"].is_set():
        _checklist_aire_force_off()
        _checklist_aire_publish(False, False)
        _checklist_update(aire_ok=False)
        _set_routine_ui(rutina="", rutina_fase="", mensaje="Prueba de aire detenida.")
        return
    reply = _plc_valve_reply(sent) or {}
    fault_holder = bool(reply.get("fault_holder"))
    fault_encoder = bool(reply.get("fault_encoder"))
    ok_hw, code = _plc_accept_valve(sent, {"holder": True, "encoder": True})
    ok_end, code_end = _checklist_aire_force_off()
    _checklist_aire_publish(
        False,
        False,
        fault_holder=fault_holder,
        fault_encoder=fault_encoder,
    )
    if not ok_hw or fault_holder or fault_encoder:
        _checklist_update(aire_ok=False)
        _set_routine_ui(
            rutina="",
            rutina_fase="",
            mensaje=error_codes.format_message(code) if code else "Prueba de aire fallida.",
        )
        return
    if not ok_end:
        _checklist_update(aire_ok=False)
        _set_routine_ui(
            rutina="",
            rutina_fase="",
            mensaje=(
                error_codes.format_message(code_end)
                if code_end
                else "Holder/encoder no se apagaron tras la prueba."
            ),
        )
        return
    _checklist_update(aire_ok=True)
    _set_routine_ui(rutina="", rutina_fase="", mensaje="")
    _push_event("Prueba de aire correcta.")


def _checklist_aire(_data=None) -> tuple[bool, str]:
    if _checklist_now().get("paso") != 3:
        return False, "La prueba de aire no corresponde a este paso."
    if _checklist_now().get("aire_ok"):
        return False, "La prueba de aire ya está hecha."
    blocked = _checklist_motion_free()
    if blocked:
        return False, blocked
    ok_link, code = _check_module_link("plc")
    if not ok_link:
        return False, error_codes.format_message(code)
    _checklist_update(aire_ok=False)
    ok, err = _start_routine(_checklist_aire_run)
    if not ok:
        return False, err
    return True, "Prueba de aire en curso."


def _checklist_aire_continuar(_data=None) -> tuple[bool, str]:
    ch = _checklist_now()
    if ch.get("paso") != 3:
        return False, "Este paso no está activo."
    if not ch.get("aire_ok"):
        return False, "Primero prueba el aire."
    _checklist_update(paso=4)
    return True, "Aire confirmado."


def _recovery_holgura_ok(status: dict | None) -> tuple[bool, str]:
    """Holgura de recuperación: solo los lados de la operación, no el checklist."""
    rec = _recovery_get()
    code = str(rec.get("code") or _MACHINE_STATE.get("ciclo_error") or "").strip().upper()
    if code == "E099":
        sides = ("L",)
    elif code == "E100":
        sides = ("R",)
    else:
        raw = str(rec.get("side") or rec.get("selected_sides") or _run_sides() or "LR").upper()
        if raw in ("R", "L"):
            sides = (raw,)
        else:
            sides = ("R", "L")
    if not isinstance(status, dict):
        return False, "Sin estado del Prealimentador. Revisa la conexión."
    missing = []
    for side in sides:
        block = status.get(side)
        sensors = block.get("sensors") if isinstance(block, dict) else None
        if not (
            isinstance(block, dict)
            and block.get("online") is True
            and isinstance(sensors, dict)
            and sensors.get("holgura") is True
        ):
            missing.append(side)
    if missing:
        return False, "Holgura sin detección en " + "/".join(missing) + "."
    return True, ""


def _checklist_holgura_sides_ok(status: dict | None) -> tuple[bool, str]:
    """Exige holgura ON en R y L antes de confirmar el paso."""
    if not isinstance(status, dict):
        return False, "Sin estado del Prealimentador. Revisa la conexión."
    missing = []
    for side in ("R", "L"):
        block = status.get(side)
        sensors = block.get("sensors") if isinstance(block, dict) else None
        if not (
            isinstance(block, dict) and block.get("online") is True
            and isinstance(sensors, dict) and sensors.get("holgura") is True
        ):
            missing.append(side)
    if missing:
        return False, "Holgura sin detección en " + "/".join(missing) + "."
    return True, ""


def _checklist_holgura(_data=None) -> tuple[bool, str]:
    if _checklist_now().get("paso") != 4:
        return False, "La confirmación de holgura no corresponde a este paso."
    if not _prefeeder_required():
        return False, "Sin COM del PreAlimentador."
    ok_h, err_h = _checklist_holgura_sides_ok(_prefeeder_refresh_cache())
    if not ok_h:
        return False, err_h
    if _material_motion_sides_on() != "LR":
        return False, "Confirma presencia de material en ambas entradas (R/L)."
    with _STATE_LOCK:
        ch = dict(_MACHINE_STATE.get("checklist") or {})
        if ch.get("paso") != 4:
            return False, "La confirmación de holgura no corresponde a este paso."
        ch["paso"] = 5
        _MACHINE_STATE["checklist"] = ch
    _push_event("Holgura y material confirmados en ambos lados.")
    return True, "Holgura y material confirmados."


def _checklist_push_target_length(mm: float) -> bool:
    """Publica target_length a Motion sin marcar fallo de ciclo de producción."""
    _MOTION_DATA["target_length_mm"] = float(mm)
    sent = _cycle_motion_send(_motion_data_flat(_MOTION_DATA), timeout_s=2.0)
    if not sent.get("sent") or not _motion_cmd_ok(sent, "set_data"):
        return False
    _MOTION_CFG["data_fp"] = _motion_data_fingerprint()
    return True


def _checklist_piezas_run() -> None:
    """Purga automática y luego 1 pieza por lado a CHECKLIST_PIEZAS_MM."""
    prev_len = _MOTION_DATA.get("target_length_mm")
    _set_routine_ui(
        rutina="checklist",
        rutina_fase="piezas",
        rutina_manos=True,
        mensaje="Hacer piezas de prueba: purga automática…",
    )
    _prefeeder_unlock_for_cycle()
    try:
        if _ROUTINE["stop"].is_set():
            _set_routine_ui(
                rutina="", rutina_fase="", rutina_manos=False,
                mensaje="Piezas de prueba detenidas.",
            )
            return
        _prod_write("PURGA | START")
        _op_ui_log_action("purga_start")
        ok_purge = _auto_purge_core(dual=True)
        _prod_write("PURGA | END" if ok_purge else "PURGA | ABORTADA")
        _op_ui_log_action("purga_end" if ok_purge else "purga_abort")
        if not ok_purge:
            _set_routine_ui(
                rutina="",
                rutina_fase="",
                rutina_manos=False,
                mensaje=(
                    "Piezas de prueba detenidas."
                    if _ROUTINE["stop"].is_set()
                    else "La purga de prueba no se completó."
                ),
            )
            return
        if _ROUTINE["stop"].is_set():
            _set_routine_ui(
                rutina="", rutina_fase="", rutina_manos=False,
                mensaje="Piezas de prueba detenidas.",
            )
            return
        _set_routine_ui(
            rutina="checklist",
            rutina_fase="piezas",
            rutina_manos=True,
            mensaje=f"Hacer piezas de prueba: cortando {CHECKLIST_PIEZAS_MM:.0f} mm…",
        )
        if not _checklist_push_target_length(CHECKLIST_PIEZAS_MM):
            _set_routine_ui(
                rutina="",
                rutina_fase="",
                rutina_manos=False,
                mensaje="No se pudo fijar la longitud de prueba en Motion.",
            )
            return
        _cycle_latch_reset()
        _lm_confirm_invalidate()
        _overlap_reset()
        _CYCLE_CTRL["stop"].clear()
        _CYCLE_CTRL["pause_after_step"].clear()
        _set_machine_ui(feed={"R": None, "L": None})
        for s in ("R", "L"):
            _SIDE_READY[s] = True
            _SIDE_READY["need_purge_" + s] = False
            _SIDE_READY["purge_ok_" + s] = False
        _SIDE_READY["both_empty_lock"] = False
        saved_lot = {
            "active": bool(_LOT.get("active")),
            "tray_wait": bool(_LOT.get("tray_wait")),
            "purge_before": bool(_LOT.get("purge_before")),
            "home_before": bool(_LOT.get("home_before")),
        }
        _LOT["active"] = False
        _LOT["tray_wait"] = False
        _LOT["purge_before"] = False
        _LOT["home_before"] = False
        _ROUTINE.pop("checklist_cut_ok", None)
        try:
            _cycle_worker(0, int(_CYCLE_CTRL.get("gen") or 0))
        finally:
            _LOT["active"] = saved_lot["active"]
            _LOT["tray_wait"] = saved_lot["tray_wait"]
            _LOT["purge_before"] = saved_lot["purge_before"]
            _LOT["home_before"] = saved_lot["home_before"]
        cut_ok = bool(_ROUTINE.pop("checklist_cut_ok", False))
        if (
            not cut_ok
            or _MACHINE_STATE.get("ciclo_error")
            or _ROUTINE["stop"].is_set()
        ):
            failed = bool(_MACHINE_STATE.get("ciclo_error")) or (
                not cut_ok and not _ROUTINE["stop"].is_set()
            )
            _cycle_latch_reset()
            _lm_confirm_invalidate()
            _set_machine_ui(en_curso=False, step_id="", step_index=0, progreso_pct=0)
            _set_routine_ui(
                rutina="",
                rutina_fase="",
                rutina_manos=False,
                mensaje=(
                    "La pieza de prueba no se completó."
                    if failed
                    else "Piezas de prueba detenidas."
                ),
            )
            return
        _checklist_update(piezas_cortadas=True)
        _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False, mensaje="")
    finally:
        restore = prev_len
        if restore is None:
            try:
                restore = float(_MACHINE_STATE.get("longitud_modelo_mm") or 0.0) or None
            except (TypeError, ValueError):
                restore = None
        if restore is not None:
            if not _checklist_push_target_length(float(restore)):
                _push_event(
                    "Checklist: no se restauró la longitud del modelo en Motion.",
                    "warn",
                )
        if _prefeeder_required():
            ok_pf, msg_pf = _prefeeder_stabilize_and_lock()
            _prefeeder_refresh_cache()
            if not ok_pf and msg_pf:
                _push_event(msg_pf, "warn")


def _checklist_piezas(_data=None) -> tuple[bool, str]:
    ch = _checklist_now()
    if ch.get("paso") != 5:
        return False, "Las piezas de prueba no corresponden a este paso."
    if ch.get("piezas_cortadas"):
        return False, "Las piezas ya se cortaron. Anota la medida."
    blocked = _checklist_motion_free()
    if blocked:
        return False, blocked
    ready, err = _require_links()
    if not ready:
        return False, err
    both_material, err = _material_sides_validate_want("LR")
    if not both_material:
        return False, err
    if _prefeeder_required():
        st = _prefeeder_refresh_cache()
        if not isinstance(st, dict) or not all(
            isinstance(st.get(side), dict) and st[side].get("online") is True
            and not _prefeeder_side_in_standby(side, st)
            for side in ("R", "L")
        ) or error_codes.prefeeder_fault_codes(st):
            return False, "Confirma ambos lados del PreAlimentador antes de cortar las piezas."
    ok, err = _start_routine(_checklist_piezas_run)
    if not ok:
        return False, err
    return True, "Hacer piezas de prueba: purga y corte en automático."


def _checklist_medicion(data) -> tuple[bool, str]:
    ch = _checklist_now()
    if ch.get("paso") != 5 or not ch.get("piezas_cortadas"):
        return False, "Primero corta las dos piezas."
    try:
        mm_l = float(data.get("mm_l"))
        mm_r = float(data.get("mm_r"))
    except (TypeError, ValueError):
        return False, "Anota las dos longitudes en milímetros."
    expected = CHECKLIST_PIEZAS_MM
    tol = CHECKLIST_PIEZAS_TOL_MM
    if abs(mm_l - expected) > tol or abs(mm_r - expected) > tol:
        return False, (
            f"Fuera de tolerancia. Se espera {expected:.0f} mm ±{tol:.0f}."
        )
    _checklist_update(mm_l=mm_l, mm_r=mm_r, paso=6)
    _set_machine_ui(mensaje="")
    _push_event(f"Checklist piezas: L={mm_l:.2f} R={mm_r:.2f} mm.")
    return True, "Medición aceptada."


def _checklist_ciclos_confirmar(_data=None) -> tuple[bool, str]:
    ch = _checklist_now()
    if ch.get("paso") != 6:
        return False, "La confirmación de ciclos no corresponde a este paso."
    ciclos_r = int(_MACHINE_STATE.get("ciclos_mant_r") or 0)
    ciclos_l = int(_MACHINE_STATE.get("ciclos_mant_l") or 0)
    if ciclos_r >= CHECKLIST_MAX_CYCLES or ciclos_l >= CHECKLIST_MAX_CYCLES:
        lados = []
        if ciclos_r >= CHECKLIST_MAX_CYCLES:
            lados.append("R")
        if ciclos_l >= CHECKLIST_MAX_CYCLES:
            lados.append("L")
        return False, (
            "El contador llegó a "
            + str(CHECKLIST_MAX_CYCLES)
            + " ciclos en "
            + "/".join(lados)
            + ". Requiere cambio: resetealo en Parámetros → Ciclo (Mtto) antes de completar."
        )
    try:
        _checklist_log(
            ch.get("empleado") or "",
            extra={
                "mm_l": ch.get("mm_l"),
                "mm_r": ch.get("mm_r"),
            },
        )
    except OSError:
        _push_event("La revisión pasó, pero no se pudo guardar el registro.", "warn")
    _checklist_update(ok=True)
    _set_machine_ui(mensaje="")
    _push_event("Revisión de arranque completa.")
    return True, "Revisión completa."


def _purga_claim(fase: str) -> bool:
    with _STATE_LOCK:
        if _MACHINE_STATE.get("rutina") != "purga" or _MACHINE_STATE.get("rutina_fase") != "espera":
            return False
        _MACHINE_STATE["rutina_fase"] = fase
        return True


def _purga_alimentar_action(data=None) -> tuple[bool, str]:
    """Alimentar a 30 rpm: menú de purga."""
    if _MACHINE_STATE.get("rutina") == "purga":
        if not _purga_claim("alimentar"):
            return False, "La purga no está esperando alimentación."
        _ROUTINE.pop("helper_only", None)
        _enable_feeder_for_purga()
        ok, err = _start_routine(_purga_alimentar_run)
        if not ok:
            _set_routine_ui(rutina_fase="espera")
            return False, err
        return True, "Alimentando."
    return False, "La purga no está esperando alimentación."


def _recovery_confirm_piezas(_data=None) -> tuple[bool, str]:
    rec = _recovery_get()
    if not rec.get("active"):
        return False, "No hay una recuperación en curso."
    if rec.get("kind") == "material":
        return False, (
            "En recuperación de material usa Liberar piezas y Continuar."
        )
    if rec.get("step") not in ("piezas", "error"):
        return False, "Primero limpia el error con Reset."
    if _MACHINE_STATE.get("estado") == "error" or _MACHINE_STATE.get("ciclo_error"):
        return False, "Todavía hay un error activo. Pulsa Reset."
    if rec.get("step") == "error":
        return False, "Todavía hay un error activo. Pulsa Reset."
    if not _recovery_lasers_clear_now():
        _recovery_set(sensors_confirmed=False)
        return False, "Los sensores láser aún detectan material. Retíralo hasta Apagado."
    _recovery_set(lm_at_park=False, sensors_confirmed=True)
    return _recovery_start_auto_purga()


def _recovery_material_helper_ok() -> tuple[bool, str]:
    """Precondiciones comunes de helpers en Liberar piezas o Reponer material."""
    rec = _recovery_get()
    if not rec.get("active") or rec.get("kind") != "material":
        return False, "No hay recuperación de material."
    if str(rec.get("step") or "") not in ("error", "liberar", "reponer", ""):
        return False, "Este helper solo aplica en Liberar piezas o Reponer material."
    if rec.get("busy"):
        return False, "Espera a que termine la acción en curso."
    busy = _motion_owner_busy()
    if busy:
        return False, busy
    ready, err = _require_links()
    if not ready:
        return False, err
    return True, ""


def _recovery_helper_origin_step() -> str:
    rec = _recovery_get()
    step = str(rec.get("step") or "").strip()
    if step in ("reponer", "liberar", "error"):
        return "reponer" if step == "reponer" else "liberar"
    origin = str(_ROUTINE.get("helper_origin_step") or "").strip()
    if origin in ("reponer", "liberar"):
        return origin
    return "liberar"


def _recovery_helper_feed_sides(data=None) -> str:
    """Lado a alimentar por helper. Independiente de la selección de Continuar."""
    raw = str(
        (data or {}).get("helper_sides")
        or (data or {}).get("sides")
        or ""
    ).strip().upper()
    if raw == "RL":
        raw = "LR"
    if raw in ("R", "L", "LR"):
        return raw
    rec = _recovery_get()
    side = str(rec.get("side") or "").strip().upper()
    if side in ("R", "L"):
        return side
    if side in ("RL", "LR"):
        return "LR"
    return ""


def _recovery_material_expulsar(_data=None) -> tuple[bool, str]:
    """Helper: alimenta hasta láser (misma ruta que Alimentar de purga)."""
    ok_pre, err_pre = _recovery_material_helper_ok()
    if not ok_pre:
        return False, err_pre
    if _MACHINE_STATE.get("rutina") == "purga" and not _ROUTINE.get("helper_only"):
        return False, "Hay una purga en curso."
    origin = _recovery_helper_origin_step()
    side = _recovery_helper_feed_sides(_data)
    _enable_feeder_for_purga(side if side in ("R", "L", "LR") else None)

    def on_claim():
        _ROUTINE["helper_only"] = True
        _ROUTINE["helper_sides"] = side
        _ROUTINE["helper_origin_step"] = origin
        _ROUTINE["from_lote"] = False
        _ROUTINE.pop("checklist_dual", None)
        _recovery_set(busy=True, step=origin, grippers_opened=False)
        with _STATE_LOCK:
            _MACHINE_STATE["rutina"] = "purga"
            _MACHINE_STATE["rutina_fase"] = "alimentar"
            _MACHINE_STATE["rutina_manos"] = False
        _set_machine_ui(
            estado_label="Alimentando",
            mensaje=_purga_alimentar_progress_msg(),
        )

    ok, err = _start_routine(_purga_alimentar_run, on_claim=on_claim)
    if not ok:
        _ROUTINE.pop("helper_only", None)
        _recovery_set(busy=False)
        _set_routine_ui(rutina="", rutina_fase="", rutina_manos=False)
        return False, err
    return True, "Expulsando hasta el sensor."


def _recovery_material_liberar_helper_run() -> None:
    """Helper Liberar: all_off como Posición inicial; LM permanece/va a park."""
    rec = _recovery_get()
    side = str(rec.get("side") or "")
    origin = str(_ROUTINE.get("helper_origin_step") or rec.get("step") or "liberar")
    if origin not in ("reponer", "liberar"):
        origin = "liberar"
    try:
        _send_motion_urgent(['{"op":"blower_off"}'])
    except Exception:
        pass
    moved_to_park = bool(rec.get("lm_at_park"))
    hold = (not moved_to_park) and _material_lm_hold_beyond_park()
    _set_machine_ui(
        estado_label="Recuperación",
        mensaje=(
            "Abriendo aire…"
            if hold or moved_to_park
            else "Abriendo aire y dejando el eje en park…"
        ),
    )
    if not moved_to_park and not hold:
        if _ROUTINE["stop"].is_set() or not _routine_move_lm_mm(PURGE_PARK_MM):
            _recovery_set(busy=False, lm_at_park=False, step=origin)
            fail_guide = _material_guide_for_step(origin)
            _recovery_set_guide(fail_guide + " No se confirmó park. Reintenta Liberar.")
            _set_machine_ui(
                estado_label="Recuperación",
                mensaje=_recovery_banner_hint(),
            )
            return
        _recovery_set(lm_at_park=True)
        moved_to_park = True
    if not _routine_plc_off_confirmed():
        _recovery_set(busy=False, step=origin)
        fail_guide = _material_guide_for_step(origin)
        _recovery_set_guide(fail_guide + " No se confirmó abrir todo. Reintenta Liberar.")
        _set_machine_ui(
            estado_label="Recuperación",
            mensaje=_recovery_banner_hint(),
        )
        return
    if _ROUTINE["stop"].is_set():
        _recovery_set(busy=False, step=origin)
        _set_machine_ui(
            estado_label="Recuperación",
            mensaje=_recovery_banner_hint(),
        )
        return
    _gripper_holding_set(False)
    _MATERIAL_REC["hold_grippers"] = False
    with _STATE_LOCK:
        _CYCLE_LATCH["holder_encoder_active"] = False
    clas = str(
        rec.get("classifiable")
        or _MATERIAL_REC.get("classifiable")
        or _material_compute_classifiable(side)
    )
    _MATERIAL_REC["classifiable"] = clas
    guide = (
        _material_guide_reponer()
        if origin == "reponer"
        else _material_guide_liberar_done(side)
    )
    _recovery_set(
        busy=False,
        step=origin,
        grippers_opened=True,
        sensors_confirmed=False,
        lm_at_park=moved_to_park,
        classifiable=clas,
        guide=guide,
    )
    _set_machine_ui(
        estado="paused",
        estado_label="Recuperación",
        ciclo_error="",
        mensaje=_recovery_banner_hint(),
    )


def _recovery_material_liberar_helper(_data=None) -> tuple[bool, str]:
    """Helper: park + all_off (como Posición inicial, sin ir a home)."""
    ok_pre, err_pre = _recovery_material_helper_ok()
    if not ok_pre:
        return False, err_pre

    def on_claim():
        origin = _recovery_helper_origin_step()
        _ROUTINE.pop("helper_only", None)
        _ROUTINE["helper_origin_step"] = origin
        _recovery_set(busy=True, step=origin)

    ok, err = _start_routine(
        _recovery_material_liberar_helper_run, on_claim=on_claim
    )
    if not ok:
        _recovery_set(busy=False)
        return False, err
    return True, "Liberando (park + aire apagado)."


def _recovery_material_liberar(_data=None) -> tuple[bool, str]:
    """Material: Liberar piezas = grippers OFF + holder/encoder OFF. Continuar avanza."""
    rec = _recovery_get()
    if not rec.get("active") or rec.get("kind") != "material":
        return False, "No hay recuperación de material."
    if str(rec.get("step") or "") not in ("error", "liberar", ""):
        return False, "Liberar piezas ya no aplica en este paso."
    if rec.get("busy"):
        return False, "Espera a que termine la acción en curso."
    if rec.get("grippers_opened"):
        return True, "Piezas ya liberadas. Retira el material y pulsa Continuar."

    _recovery_set(busy=True, step="liberar", grippers_opened=False)
    _recovery_set_guide(_material_guide_liberar(str(rec.get("side") or "")))
    _set_machine_ui(estado_label="Recuperación", mensaje=_recovery_banner_hint())

    with _STATE_LOCK:
        _MACHINE_STATE["ciclo_error"] = ""

    params = _load_cycle_params()
    if _plc_serial_configured():
        st = _plc_status_get()
        holder_off = (
            isinstance(st, dict)
            and st.get("holder") is False
            and st.get("encoder") is False
        )
        if not holder_off:
            ok_he, _code_he = _plc_accept_valve(
                _cycle_plc_send(
                    {
                        "op": "valve",
                        "name": "holder_encoder",
                        "on": False,
                        "settle_ms": int(params.get("ms_holder_enc_stable") or 100),
                    }
                ),
                {"holder": False, "encoder": False},
            )
            if not ok_he:
                _recovery_set(busy=False, step="liberar", grippers_opened=False)
                _recovery_set_guide(
                    _material_guide_liberar(str(rec.get("side") or ""))
                    + " No se confirmó liberar holder/encoder. Reintenta Liberar piezas."
                )
                _set_machine_ui(
                    estado="paused",
                    estado_label="Recuperación",
                    ciclo_error="",
                    mensaje=_recovery_banner_hint(),
                )
                return (
                    False,
                    "Holder/encoder: sin confirmación. Reintenta Liberar piezas.",
                )
        with _STATE_LOCK:
            _CYCLE_LATCH["holder_encoder_active"] = False

        st = _plc_status_get()
        already_off = isinstance(st, dict) and st.get("gripper") is False
        if not already_off:
            ok_g, _code_g = _plc_accept_valve(
                _cycle_plc_send(
                    {
                        "op": "valve",
                        "name": "gripper",
                        "on": False,
                        "settle_ms": int(params.get("ms_after_grip_release") or 50),
                    }
                ),
                {"gripper": False},
            )
            if not ok_g:
                _recovery_set(busy=False, step="liberar", grippers_opened=False)
                _recovery_set_guide(
                    _material_guide_liberar(str(rec.get("side") or ""))
                    + " La apertura de pinzas no se confirmó. Reintenta Liberar piezas."
                )
                _set_machine_ui(
                    estado="paused",
                    estado_label="Recuperación",
                    ciclo_error="",
                    mensaje=_recovery_banner_hint(),
                )
                return False, "Pinzas: sin confirmación de apertura. Reintenta Liberar piezas."

    _gripper_holding_set(False)
    _MATERIAL_REC["hold_grippers"] = False
    clas = str(
        rec.get("classifiable")
        or _MATERIAL_REC.get("classifiable")
        or _material_compute_classifiable(str(rec.get("side") or ""))
    )
    _MATERIAL_REC["classifiable"] = clas
    _recovery_set(
        busy=False,
        step="liberar",
        grippers_opened=True,
        sensors_confirmed=False,
        classifiable=clas,
        guide=_material_guide_liberar_done(str(rec.get("side") or "")),
    )
    _set_machine_ui(
        estado="paused",
        estado_label="Recuperación",
        ciclo_error="",
        mensaje=_recovery_banner_hint(),
    )
    return True, "Piezas liberadas. Retira el material hasta Apagado y pulsa Continuar."


def _recovery_material_release_ok() -> tuple[bool, str]:
    """Validaciones existentes: Liberar piezas, PLC y láseres apagados."""
    rec = _recovery_get()
    if not rec.get("grippers_opened"):
        return False, "Primero pulsa Liberar piezas."
    if rec.get("busy"):
        return False, "Espera a que termine la acción en curso."
    if _plc_serial_configured():
        st = _plc_status_get()
        if not isinstance(st, dict):
            return False, "No se confirmó el estado del PLC."
        if st.get("gripper") is not False:
            return False, "Las pinzas siguen cerradas. Pulsa Liberar piezas."
        if st.get("holder") is not False or st.get("encoder") is not False:
            return False, "Holder y encoder no están liberados."
    if not _recovery_lasers_clear_now():
        _recovery_set(sensors_confirmed=False)
        return False, "Los sensores láser aún detectan material. Retíralo hasta Apagado."
    return True, ""


def _recovery_material_liberar_continue(_data=None) -> tuple[bool, str]:
    """Tras Liberar piezas: consulta material y purga, o pide reposición."""
    rec = _recovery_get()
    if not rec.get("active") or rec.get("kind") != "material":
        return False, "No hay recuperación de material."
    if str(rec.get("step") or "") not in ("error", "liberar", ""):
        return False, "Continuar ya no aplica en este paso."
    ok_rel, err_rel = _recovery_material_release_ok()
    if not ok_rel:
        return False, err_rel
    ok_mat, sides, err_mat = _material_available_purge_choice()
    if not ok_mat:
        return False, err_mat
    _material_settle_piece_counts()
    _recovery_set(sensors_confirmed=True)
    if not sides:
        _material_enter_reponer()
        return True, "Coloca material en al menos un lado."
    return _recovery_material_begin_purga(sides)


def _recovery_material_inspect(data=None) -> tuple[bool, str]:
    _ = data
    return False, "La inspección de piezas ya no forma parte de esta recuperación."


def _recovery_material_select_sides(data=None) -> tuple[bool, str]:
    _ = data
    return False, "Los lados de la purga se detectan automáticamente."


def _recovery_material_purga_run():
    """Purga de lados seleccionados; al terminar queda en pausa para Reanudar."""
    rec = _recovery_get()
    selected = str(rec.get("selected_sides") or "").strip().upper()
    if selected not in ("R", "L", "LR"):
        _recovery_auto_purga_fail("Selección de lados inválida.")
        return
    feed_side = None if selected == "LR" else selected
    _ROUTINE["from_lote"] = bool(_LOT.get("active") or _MACHINE_STATE.get("ciclo_en_curso"))
    label, aviso = _purga_continuar_banner()
    _recovery_set(step="purga", busy=True)
    _set_routine_ui(
        rutina="purga",
        rutina_fase="segura",
        rutina_manos=True,
        estado_label=label,
        mensaje=aviso,
    )
    _recovery_set_guide("")
    _set_machine_ui(mensaje=_recovery_banner_hint())

    if not _routine_sleep_ms(500):
        _recovery_auto_purga_fail("Purga cancelada.")
        return
    if not _routine_try_reset_fault() or _ROUTINE["stop"].is_set():
        if _ROUTINE["stop"].is_set():
            _recovery_auto_purga_fail("Purga cancelada o falla de reset.")
        else:
            _purga_abort_keep_fault()
        return
    if not _routine_plc_prepare_safe_move():
        _recovery_auto_purga_fail("No se pudo preparar salidas PLC para la purga.")
        return
    _gripper_holding_set(False)
    _set_routine_ui(estado_label=label, mensaje=aviso)
    if _ROUTINE["stop"].is_set() or not _routine_move_lm_mm(0.0):
        _recovery_auto_purga_fail("No se alcanzó home en la purga.", code="E044")
        return

    if _ROUTINE["stop"].is_set():
        _recovery_auto_purga_fail("Purga cancelada.")
        return
    _enable_feeder_for_purga(selected)
    _set_routine_ui(rutina_fase="alimentar", estado_label=label, mensaje=aviso)
    if not _purga_close_holder() or _ROUTINE["stop"].is_set():
        if _ROUTINE["stop"].is_set():
            _recovery_auto_purga_fail("No se cerró holder/encoder.")
        else:
            fault = _plc_first_active_fault()
            if fault:
                code, _msg = fault
                _recovery_auto_purga_fail(code=code)
            else:
                _recovery_auto_purga_fail("No se cerró holder/encoder.")
        return

    _set_routine_ui(estado_label=label, mensaje="Esperando holgura del PreAlimentador…")
    ok_h, err_h = _prefeeder_wait_recovery_for_purge(selected)
    if _ROUTINE["stop"].is_set():
        _recovery_auto_purga_fail("Purga cancelada durante la espera de holgura.")
        return
    if not ok_h:
        _recovery_auto_purga_fail(err_h or "Holgura no confirmada.", code="")
        return
    _set_routine_ui(estado_label=label, mensaje=aviso)
    _send_motion_urgent(['{"op":"feeder_stop"}'])
    payload = _feed_stage_payload(feed_side, with_tune=True)
    _apply_purge_feed_speed(payload)
    payload["mode"] = "laser"
    sent = _cycle_motion_send(payload, timeout_s=_MOTION_FEED_TIMEOUT_S)
    found, ok, error_name, feed, _warn_name = _read_feed_stage(sent)
    _set_machine_ui(feed=feed)
    if _ROUTINE["stop"].is_set():
        _recovery_auto_purga_fail("Purga cancelada durante la alimentación.")
        return
    if not sent.get("sent") or not found or not ok:
        try:
            _send_motion_urgent(['{"op":"feeder_stop"}'])
        except Exception:
            pass
        code = sent.get("code") if not sent.get("sent") else error_codes.feed_stage_code(
            error_name or "feed_no_reply"
        )
        _recovery_auto_purga_fail(
            error_codes.format_message(code) if code else "Falló la alimentación.",
            code=str(code or ""),
        )
        return

    ok_cut = _purge_cut(feed_side)
    if not ok_cut or _ROUTINE["stop"].is_set():
        if _ROUTINE.get("soft_stop") or _ROUTINE.get("purga_user_cancel"):
            _ROUTINE["soft_stop"] = False
            _ROUTINE["purga_user_cancel"] = True
            _recovery_auto_purga_fail("Purga cancelada.")
        else:
            _recovery_auto_purga_fail("Falló el corte de purga.")
        return
    _side_mark_purge_ok("RL" if selected == "LR" else selected)
    ok_en, en_err = _sides_enable_manual(selected)
    if _ROUTINE["stop"].is_set():
        _recovery_auto_purga_fail("Purga cancelada.")
        return
    if not ok_en:
        _recovery_auto_purga_fail(en_err or "No se pudieron habilitar los lados.")
        return
    _purga_finish(False)


def _release_idle_purga_for_recovery() -> None:
    """Cierra una purga manual ya detenida para que la recuperación pueda arrancar la suya."""
    if str(_MACHINE_STATE.get("rutina") or "") != "purga":
        return
    th = _ROUTINE.get("thread")
    if th is not None and th.is_alive():
        return
    rec = _recovery_get()
    if not rec.get("active"):
        return
    if str(rec.get("step") or "") == "purga":
        return
    with _STATE_LOCK:
        if str(_MACHINE_STATE.get("rutina") or "") != "purga":
            return
        th = _ROUTINE.get("thread")
        if th is not None and th.is_alive():
            return
        _MACHINE_STATE["rutina"] = ""
        _MACHINE_STATE["rutina_fase"] = ""
        _MACHINE_STATE["rutina_manos"] = False
    _ROUTINE["soft_stop"] = False
    _ROUTINE.pop("checklist_dual", None)
    _ROUTINE.pop("helper_only", None)
    _ROUTINE["from_lote"] = False


def _recovery_material_begin_purga(sides: str) -> tuple[bool, str]:
    """Arranca la purga de los lados detectados. Ignora selección manual."""
    stop_epoch = int(_CYCLE_CTRL.get("stop_epoch") or 0)
    rec = _recovery_get()
    if not rec.get("active") or rec.get("kind") != "material":
        return False, "No hay recuperación de material."
    selected = str(sides or "").strip().upper()
    if selected == "RL":
        selected = "LR"
    if selected not in ("R", "L", "LR"):
        return False, "No hay un lado con material confirmado para purgar."
    ok_mat, err_mat = _material_sides_validate_want(selected)
    if not ok_mat:
        return False, err_mat
    _release_idle_purga_for_recovery()
    if _MACHINE_STATE.get("rutina") == "purga":
        return False, "Ya hay una purga en curso."
    busy = _motion_owner_busy()
    if busy:
        return False, busy
    ready, err = _require_links()
    if not ready:
        return False, err
    _recovery_set(selected_sides=selected, sensors_confirmed=True)

    def on_claim():
        _ROUTINE.pop("purga_user_cancel", None)
        label, aviso = _purga_continuar_banner()
        _recovery_set(step="purga", busy=True, guide="", selected_sides=selected)
        _claim_purge_ui(manos=True, label=label, message=aviso)

    ok, start_err = _start_routine(
        _recovery_material_purga_run, on_claim=on_claim, stop_epoch=stop_epoch,
    )
    if not ok:
        return False, start_err
    return True, "Purga automática iniciada."


def _recovery_material_continue(data=None) -> tuple[bool, str]:
    """Reposición o reintento: relee sensores y arranca la purga automática."""
    _ = data
    rec = _recovery_get()
    if not rec.get("active") or rec.get("kind") != "material":
        return False, "No hay recuperación de material."
    step = str(rec.get("step") or "")
    if step not in ("reponer", "purga_error"):
        return False, "Continuar aplica en la reposición de material o al reintentar la purga."
    ok_rel, err_rel = _recovery_material_release_ok()
    if not ok_rel:
        return False, err_rel
    if _cycle_error_active() and step != "purga_error":
        return False, "Hay un error activo."
    ok_mat, sides, err_mat = _material_available_purge_choice()
    if not ok_mat:
        return False, err_mat
    if not sides:
        if step != "reponer":
            _material_enter_reponer()
        return False, "Coloca material en al menos un lado."
    _material_settle_piece_counts()
    return _recovery_material_begin_purga(sides)


def _recovery_banner_hint() -> str:
    """Solo el error fijo. Sin hints de «abre el aviso»."""
    rec = _recovery_get()
    fixed = str(rec.get("mensaje") or "").strip()
    if fixed and "Abre el aviso" not in fixed and "Abre Purga" not in fixed:
        return fixed
    code = str(rec.get("code") or "").strip()
    if not code:
        return ""
    try:
        return error_codes.format_messages(error_codes.codes_from_text(code) or [code])
    except Exception:
        return code


def _recovery_auto_purga_fail(msg: str = "", *, code: str = "") -> None:
    """Fallo o cancelación de purga automática."""
    user_cancel = bool(_ROUTINE.pop("purga_user_cancel", False))
    rec0 = _recovery_get()
    material = rec0.get("kind") == "material"
    _purga_finish(True)
    if user_cancel:
        back = _material_resume_step(rec0) if material else "piezas"
        _recovery_set(step=back, busy=False, sensors_confirmed=False)
        _recovery_set_guide(
            _material_guide_for_step(back, rec0)
            if material
            else (
                "Purga detenida. Retira material hasta Apagado y vuelve a Confirmar."
            )
        )
        _set_machine_ui(
            estado_label="Recuperación",
            mensaje=_recovery_banner_hint(),
        )
        return
    # Código y mensaje de la recuperación original no se tocan: la causa de la
    # falla de purga va en las instrucciones del paso y en el log como secundaria.
    fail_code = str(code or "").strip().upper()
    fail_msg = str(msg or "").strip()
    if fail_code:
        try:
            fail_msg = error_codes.format_message(fail_code)
        except Exception:
            if not fail_msg:
                fail_msg = fail_code
        _park_secondary_fault(fail_code, mensaje=fail_msg)
    if fail_msg and fail_msg[-1] not in ".!?…":
        fail_msg += "."
    _recovery_set(step="purga_error", busy=False)
    if material:
        _recovery_set_guide(_material_guide_purga_error(fail_msg))
    else:
        action = _purga_error_action_guide(
            fail_code,
            fallback="Revisa el material y pulsa Retry.",
        )
        _recovery_set_guide(f"{fail_msg} {action}".strip())
    _set_machine_ui(
        estado_label="Purga — error",
        mensaje=_recovery_banner_hint(),
    )


def _recovery_auto_purga_run() -> None:
    """Purga automática post-error: home + holder/encoder + feed + corte.

    Sin Park: esa zona segura es solo de la purga manual.
    """
    _ROUTINE["from_lote"] = False
    label, aviso = _purga_continuar_banner()
    _recovery_set(step="purga", busy=True)
    _set_routine_ui(
        rutina="purga",
        rutina_fase="segura",
        rutina_manos=True,
        estado_label=label,
        mensaje=aviso,
    )
    _recovery_set_guide("")
    _set_machine_ui(mensaje=_recovery_banner_hint())

    if not _routine_sleep_ms(500):
        _recovery_auto_purga_fail("Purga cancelada.")
        return
    if not _routine_try_reset_fault() or _ROUTINE["stop"].is_set():
        if _ROUTINE["stop"].is_set():
            _recovery_auto_purga_fail("Purga cancelada o falla de reset.")
        else:
            _purga_abort_keep_fault()
        return
    if not _routine_plc_prepare_safe_move():
        _recovery_auto_purga_fail(
            "No se pudo preparar salidas PLC para la purga.",
        )
        return
    _gripper_holding_set(False)
    _set_routine_ui(estado_label=label, mensaje=aviso)
    if _ROUTINE["stop"].is_set() or not _routine_move_lm_mm(0.0):
        _recovery_auto_purga_fail("No se alcanzó home en la purga.", code="E044")
        return

    if _ROUTINE["stop"].is_set():
        _recovery_auto_purga_fail("Purga cancelada.")
        return
    _enable_feeder_for_purga()
    _set_routine_ui(rutina_fase="alimentar", estado_label=label, mensaje=aviso)
    if not _purga_close_holder() or _ROUTINE["stop"].is_set():
        if _ROUTINE["stop"].is_set():
            _recovery_auto_purga_fail(
                "No se cerró holder/encoder.",
            )
        else:
            fault = _plc_first_active_fault()
            if fault:
                code, _msg = fault
                _recovery_auto_purga_fail(code=code)
            else:
                _recovery_auto_purga_fail(
                    "No se cerró holder/encoder.",
                )
        return
    _set_routine_ui(estado_label=label, mensaje="Esperando holgura del PreAlimentador…")
    ok_h, err_h = _prefeeder_wait_recovery_for_purge(_purga_sides_mask())
    if _ROUTINE["stop"].is_set():
        _recovery_auto_purga_fail("Purga cancelada durante la espera de holgura.")
        return
    if not ok_h:
        _recovery_auto_purga_fail(err_h or "Holgura no confirmada.")
        return
    _set_routine_ui(estado_label=label, mensaje=aviso)
    ok_feed, code, _feed = _feed_laser()
    if _ROUTINE["stop"].is_set():
        _recovery_auto_purga_fail("Purga cancelada durante la alimentación.")
        return
    if not ok_feed:
        msg = (
            error_codes.format_message(code)
            if code
            else "Falló la alimentación hasta el láser."
        )
        _push_event(msg, "error")
        _recovery_auto_purga_fail(msg, code=code or "")
        return

    ok = False
    try:
        ok = _purge_cut()
    finally:
        if not ok or _ROUTINE["stop"].is_set():
            _recovery_auto_purga_fail(
                "Falló el corte de purga.",
            )
        else:
            _purga_finish(False)


def _recovery_start_auto_purga() -> tuple[bool, str]:
    """Arranca la purga automática post-error (tras confirmar sensores en paso 2)."""
    stop_epoch = int(_CYCLE_CTRL.get("stop_epoch") or 0)
    if _MACHINE_STATE.get("estado") == "error" or _MACHINE_STATE.get("ciclo_error"):
        return False, "Todavía hay un error activo."
    _release_idle_purga_for_recovery()
    if _MACHINE_STATE.get("rutina") == "purga":
        return False, "Ya hay una purga en curso."
    busy = _motion_owner_busy()
    if busy:
        return False, busy
    ready, err = _require_links()
    if not ready:
        return False, err
    if not _recovery_lasers_clear_now():
        _recovery_set(step="piezas", busy=False, sensors_confirmed=False)
        _recovery_set_guide(
            "1. Retira el material hasta apagar ambos sensores láser. "
            "2. Pulsa Confirmar. "
            "3. No introduzcas las manos: la purga arranca sola."
        )
        return False, "Los sensores láser aún detectan material. Retíralo hasta Apagado."
    def on_claim():
        _ROUTINE.pop("purga_user_cancel", None)
        label, aviso = _purga_continuar_banner()
        _recovery_set(step="purga", busy=True, sensors_confirmed=True, guide="")
        _claim_purge_ui(manos=True, label=label, message=aviso)
    ok, start_err = _start_routine(
        _recovery_auto_purga_run, on_claim=on_claim, stop_epoch=stop_epoch,
    )
    if not ok:
        return False, start_err
    return True, "Purga automática iniciada."


def _recovery_confirm_manguera(_data=None) -> tuple[bool, str]:
    """Compat: confirma láseres e inicia purga (mismo efecto que paso 2)."""
    rec = _recovery_get()
    if not rec.get("active"):
        return False, "No hay una recuperación en curso."
    if rec.get("kind") == "material":
        return False, "En recuperación de material usa Liberar piezas y Continuar."
    if rec.get("step") not in ("manguera", "piezas"):
        return False, "Primero limpia el error con Reset."
    if not _recovery_lasers_clear_now():
        _recovery_set(step="piezas", sensors_confirmed=False)
        return False, "Los sensores láser aún detectan material. Retíralo hasta Apagado."
    _recovery_set(sensors_confirmed=True)
    return _recovery_start_auto_purga()


def _recovery_invalidate_sensors(_data=None) -> tuple[bool, str]:
    """Invalida la confirmación de sensores si cambian las condiciones."""
    rec = _recovery_get()
    if not rec.get("active") or rec.get("kind") == "material":
        return False, "No aplica."
    if rec.get("step") not in ("piezas", "manguera"):
        return False, "No aplica en este paso."
    if not rec.get("sensors_confirmed"):
        return True, ""
    _recovery_set(step="piezas", sensors_confirmed=False)
    _recovery_set_guide(
        "Los láseres detectaron material otra vez. "
        "Retíralo hasta Apagado y vuelve a Confirmar."
    )
    return True, "Confirmación invalidada."


def _recovery_purga_start(_data=None) -> tuple[bool, str]:
    """Compat: arranca purga si sensores OK (ruta principal es Confirmar en paso 2)."""
    rec = _recovery_get()
    if not rec.get("active"):
        return False, "No hay una recuperación en curso."
    if rec.get("kind") == "material":
        return False, "En recuperación de material usa Continuar para la purga automática."
    if rec.get("step") not in ("piezas", "manguera", "purga_error"):
        return False, "Primero confirma los sensores apagados."
    if not _recovery_lasers_clear_now():
        _recovery_set(sensors_confirmed=False, step="piezas")
        _recovery_set_guide(
            "1. Retira el material hasta apagar ambos sensores láser. "
            "2. Pulsa Confirmar. "
            "3. No introduzcas las manos: la purga arranca sola."
        )
        return False, "Los sensores láser aún detectan material. Retíralo hasta Apagado."
    _recovery_set(sensors_confirmed=True)
    return _recovery_start_auto_purga()


def _recovery_retry_purga(_data=None) -> tuple[bool, str]:
    rec = _recovery_get()
    if not rec.get("active"):
        return False, "No hay una recuperación en curso."
    if rec.get("kind") == "material":
        if rec.get("step") != "purga_error":
            return False, "Reintentar aplica cuando la purga de material falló."
        return _recovery_material_continue(_data)
    if rec.get("step") != "purga_error":
        return False, "Retry aplica cuando la purga automática falló."
    _recovery_set(step="piezas", busy=False, sensors_confirmed=False)
    _recovery_set_guide(
        "1. Retira el material hasta apagar ambos sensores láser. "
        "2. Pulsa Confirmar. "
        "3. No introduzcas las manos: la purga arranca sola."
    )
    _set_machine_ui(estado_label="Recuperación", mensaje=_recovery_banner_hint())
    return True, "Vuelve a confirmar sensores."


def _recovery_cancel_purga(_data=None) -> tuple[bool, str]:
    """Detiene la purga de recuperación y vuelve al paso de sensores/selección."""
    rec = _recovery_get()
    if not rec.get("active"):
        return False, "No hay una recuperación en curso."
    if rec.get("step") not in ("purga_error", "purga"):
        return False, "Detener aplica durante la purga de recuperación."
    if _MACHINE_STATE.get("rutina") == "purga":
        _ROUTINE["purga_user_cancel"] = True
        fase = str(_MACHINE_STATE.get("rutina_fase") or "")
        if fase in ("alimentar", "limpiar", "corte"):
            _ROUTINE["soft_stop"] = True
        else:
            _ROUTINE["soft_stop"] = False
        _ROUTINE["stop"].set()
        cmds = ['{"op":"feeder_stop"}']
        if fase in ("corte", "segura"):
            cmds.extend(['{"op":"lmguide_stop"}', '{"op":"blower_off"}'])
        try:
            _send_motion_urgent(cmds)
        except Exception:
            pass
        return True, "Deteniendo purga…"
    _cycle_plc_send({"op": "all_off"})
    back = _material_resume_step(rec) if rec.get("kind") == "material" else "piezas"
    _recovery_set(step=back, busy=False, sensors_confirmed=False)
    if back == "piezas":
        _recovery_set_guide(
            "1. Retira el material hasta apagar ambos sensores láser. "
            "2. Pulsa Confirmar. "
            "3. No introduzcas las manos: la purga arranca sola."
        )
    else:
        _recovery_set_guide(_material_guide_for_step(back, rec))
    _set_machine_ui(
        estado_label="Recuperación",
        mensaje=_recovery_banner_hint(),
    )
    return True, "Purga detenida."


def _recovery_skip_allowed(rec: dict | None = None) -> tuple[bool, str]:
    """SKIP en recuperación (incluye error activo). No durante purga en curso."""
    rec = rec if rec is not None else _recovery_get()
    if not rec.get("active"):
        return False, "No hay una recuperación en curso."
    step = str(rec.get("step") or "")
    allowed = (
        "error",
        "liberar",
        "piezas",
        "manguera",
        "purga",
        "purga_error",
        "reponer",
    )
    if step not in allowed:
        return False, "SKIP no está disponible en este paso."
    if _MACHINE_STATE.get("rutina") == "purga":
        return False, "SKIP no está disponible durante la purga."
    return True, step


def _recovery_skip(data=None) -> tuple[bool, str]:
    data = data or {}
    empleado = _empleado(data.get("empleado"))
    if not empleado:
        return False, "Hace falta el número de empleado, cinco dígitos."
    rec = _recovery_get()
    ok, detail = _recovery_skip_allowed(rec)
    if not ok:
        return False, detail
    step = detail
    code = str(rec.get("code") or "").strip() or "—"
    _push_event(
        f"SKIP recuperación. Empleado {empleado}. Error {code}. Paso {step}.",
        "warn",
    )
    _prod_log_error_outcome("skip")
    with _STATE_LOCK:
        _MACHINE_STATE["post_error_purga"] = False
    _gripper_holding_set(False)
    _recovery_clear()
    keep = bool(
        _MACHINE_STATE.get("ciclo_en_curso")
        or _LOT.get("active")
        or _LOT.get("tray_wait")
    )
    if _recovery_recheck_faults(keep):
        return True, "Recuperación omitida. Persiste una falla; revisa el aviso."
    if keep:
        if _LOT.get("tray_wait"):
            deposits = int(_LOT.get("deposits_per_tray") or 0)
            _set_machine_ui(
                estado="paused",
                estado_label="Charola llena",
                mensaje=(
                    f"Charola llena — {deposits} ciclos. "
                    "Vacía la charola y confirma."
                ),
                en_curso=True,
                ciclo_error="",
            )
        else:
            _rearm_piece("")
    else:
        _set_machine_ui(
            estado="idle",
            estado_label="En espera",
            mensaje="Listo para operar.",
            en_curso=False,
            ciclo_error="",
        )
    return True, "Recuperación omitida. Listo."


def _recovery_done(data=None) -> tuple[bool, str]:
    rec = _recovery_get()
    if not rec.get("active"):
        return True, ""
    if rec.get("step") == "purga" or _MACHINE_STATE.get("rutina") == "purga":
        return False, "Espera a que termine la purga."
    allowed = (
        "listo",
        "piezas",
        "manguera",
        "purga_error",
        "error",
        "liberar",
        "reponer",
    )
    if rec.get("step") not in allowed:
        return False, "La recuperación aún no termina."
    if rec.get("step") != "listo":
        return True, "Puedes volver cuando quieras."
    if _cycle_error_active():
        return False, "Hay un error activo. No se puede reanudar."
    if _MACHINE_STATE.get("post_error_purga"):
        return False, "Completa la purga antes de reanudar."
    keep = bool(
        _LOT.get("active") or _lot_resume_pending() or _MACHINE_STATE.get("ciclo_en_curso")
    )
    if _recovery_recheck_faults(keep):
        return False, "Persiste una falla. Revisa el aviso."
    if keep:
        conf = str((data or {}).get("confirm_single_side") or "")
        ok_res, err_res = _cycle_resume(confirm_single_side=conf)
        if not ok_res:
            return False, err_res or "No se pudo reanudar."
        if _recovery_get().get("active"):
            _recovery_clear()
        return True, "Recuperación terminada. Producción reanudada."
    _recovery_clear()
    return True, "Listo."


_ROUTINE_ACTIONS = {
    "purga": _purga_start,
    "purga_alimentar": _purga_alimentar_action,
    "purga_limpiar": _purga_limpiar_action,
    "purga_continuar": _purga_continuar_action,
    "purga_terminar": _purga_terminar_action,
    "purga_detener": _purga_detener_action,
    "cal_feeder_revisar": _cal_feeder_revisar_action,
    "habilitar_lado": lambda data=None: _sides_enable_manual(
        str((data or {}).get("sides") or (data or {}).get("feed_sides") or "")
    ),
    "posicion_inicial": _posicion_inicial,
    "checklist_empezar": _checklist_empezar,
    "checklist_com_probar": _checklist_com_probar,
    "checklist_com_init": _checklist_com_init,
    "checklist_com_continuar": _checklist_com_continuar,
    "checklist_aire": _checklist_aire,
    "checklist_aire_continuar": _checklist_aire_continuar,
    "checklist_holgura": _checklist_holgura,
    "checklist_piezas": _checklist_piezas,
    "checklist_medicion": _checklist_medicion,
    "checklist_ciclos_confirmar": _checklist_ciclos_confirmar,
    "mantenimiento_reset": _mant_reset,
    "charola_vacia": _charola_vacia,
    "recovery_confirm_piezas": _recovery_confirm_piezas,
    "recovery_confirm_manguera": _recovery_confirm_manguera,
    "recovery_invalidate_sensors": _recovery_invalidate_sensors,
    "recovery_purga_start": _recovery_purga_start,
    "recovery_retry_purga": _recovery_retry_purga,
    "recovery_cancel_purga": _recovery_cancel_purga,
    "recovery_skip": _recovery_skip,
    "recovery_done": _recovery_done,
    "recovery_material_liberar": _recovery_material_liberar,
    "recovery_material_liberar_continue": _recovery_material_liberar_continue,
    "recovery_material_expulsar": _recovery_material_expulsar,
    "recovery_material_liberar_helper": _recovery_material_liberar_helper,
    "recovery_material_inspect": _recovery_material_inspect,
    "recovery_material_select": _recovery_material_select_sides,
    "recovery_material_continue": _recovery_material_continue,
}

_mant_load()

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/modelos", methods=["GET"])
def get_modelos():
    """Colores HMI. El catálogo local BOM ya no se usa (orden API / trial)."""
    return jsonify({
        "ok": True,
        "modelos": _load_modelos(),
        "colores": [
            {"name": name, "hex": hex_v}
            for name, hex_v in _BOM_COLOR_HEX.items()
            if name != "GREY"
        ],
    })


@app.route("/api/orden/actualizar", methods=["POST"])
def api_orden_actualizar():
    """Carga la orden en proceso desde WorkstationSlots (timeout → Error)."""
    if _is_develop():
        return jsonify({
            "ok": False,
            "error": "En develop no se usa la API de orden. Cambia a Producción.",
            "state": _public_machine_state(),
        }), 400
    ok, err = _refresh_work_order()
    state = _public_machine_state()
    if not ok:
        busy = "en curso" in str(err or "").lower()
        blocked = any(
            token in str(err or "")
            for token in ("lote en curso", "lote terminado", "invalidada", "Develop")
        )
        code = 409 if busy or blocked else (408 if "timeout" in str(err or "").lower() else 502)
        return jsonify({
            "ok": False,
            "error": err or "No se pudo actualizar la orden.",
            "state": state,
            "orden": state.get("orden"),
        }), code
    return jsonify({"ok": True, "state": state, "orden": state.get("orden")})


@app.route("/api/gross-time", methods=["GET"])
def api_gross_time():
    """Últimas filas de gross.log para el operador (tabla)."""
    try:
        limit = int(request.args.get("limit") or 20)
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 200))
    rows: list[dict] = []
    try:
        if GROSS_TIME_LOG_PATH.exists():
            raw = _gross_read_tail_lines(GROSS_TIME_LOG_PATH, limit * 3)
            parsed = []
            for ln in raw:
                row = _gross_parse_line(ln)
                if row:
                    parsed.append(row)
            rows = parsed[-limit:]
            rows.reverse()
    except OSError as exc:
        return jsonify({"ok": False, "error": str(exc), "rows": [], "open": {}}), 500
    return jsonify({
        "ok": True,
        "rows": rows,
        "open": _gross_load_open(),
        "path": str(GROSS_TIME_LOG_PATH.name),
    })


@app.route("/api/modo", methods=["POST"])
def api_set_modo():
    """Cambia Producción ↔ Develop (trial editable)."""
    data = request.get_json(silent=True) or {}
    mode = data.get("mode") or data.get("modo") or ""
    prev_mode = _app_mode()
    ok, err = _set_app_mode(mode)
    state = _public_machine_state()
    if not ok:
        return jsonify({"ok": False, "error": err, "state": state}), 400
    try:
        if str(prev_mode) != str(_app_mode()):
            _op_ui_log_param_changes(
                [f"Modo {_op_ui_fmt_val(prev_mode)}→{_op_ui_fmt_val(_app_mode())}"]
            )
    except Exception:
        pass
    return jsonify({"ok": True, "mode": _app_mode(), "state": state})


@app.route("/api/longitud", methods=["POST"])
def api_set_longitud():
    """Longitud editable solo en develop."""
    if not _is_develop():
        return jsonify({
            "ok": False,
            "error": "La longitud solo se edita en modo Develop.",
            "state": _public_machine_state(),
        }), 400
    data = request.get_json(silent=True) or {}
    raw = data.get("longitud_mm")
    if raw is None:
        raw = data.get("longitud")
    if raw is None:
        raw = data.get("length")
    try:
        length = float(raw)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "La longitud tiene que ser un número."}), 400
    if length <= 0:
        return jsonify({"ok": False, "error": "La longitud tiene que ser mayor que 0."}), 400
    with _CYCLE_SPAWN_LOCK:
        if _LOT["active"] or _LOT["tray_wait"]:
            return jsonify({
                "ok": False,
                "error": "No se cambia la longitud con un lote en curso.",
                "state": _public_machine_state(),
            }), 400
        prev_len = _MACHINE_STATE.get("longitud_modelo_mm")
        mid = str(_MACHINE_STATE.get("numero_modelo") or TRIAL_MODEL["item"]).strip()
        desc = str(_MACHINE_STATE.get("modelo_desc") or TRIAL_MODEL["desc"]).strip()
        ok, err = _apply_modelo_selection(mid, length, desc, apply_qty=False)
        if not ok:
            return jsonify({"ok": False, "error": err}), 400
        color_name, _ = _resolve_bom_color(_MACHINE_STATE.get("modelo_color"))
        if color_name:
            _MACHINE_STATE["modelo_color"] = color_name
    _save_hmi_cycle_extras()
    try:
        if prev_len != length:
            _op_ui_log_param_changes(
                [f"Longitud {_op_ui_fmt_val(prev_len)}→{_op_ui_fmt_val(length)} mm"]
            )
    except Exception:
        pass
    return jsonify({"ok": True, "state": _public_machine_state()})


@app.route("/api/modelo", methods=["POST"])
def set_modelo():
    if _is_develop():
        return jsonify({
            "ok": False,
            "error": "En develop el modelo trial es fijo. Edita cantidad y longitud.",
            "state": _public_machine_state(),
        }), 400
    if _work_order_public().get("setup_locked"):
        return jsonify({
            "ok": False,
            "error": "El modelo viene de la orden de trabajo. Usa Actualizar orden.",
            "state": _public_machine_state(),
        }), 400
    data = request.get_json(silent=True) or {}
    modelo_id = str(data.get("modelo") or data.get("item") or "").strip()
    desc = data.get("desc")
    if desc is not None:
        desc = str(desc).strip()
    longitud = data.get("longitud_mm")
    if longitud is None:
        longitud = data.get("longitud")
    apply_qty = bool(data.get("apply_qty", True)) if modelo_id else False
    prev_modelo = str(_MACHINE_STATE.get("numero_modelo") or "").strip()
    prev_color = str(_MACHINE_STATE.get("modelo_color") or "").strip()
    ok, err = _apply_modelo_selection(
        modelo_id, longitud, desc, apply_qty=apply_qty
    )
    if not ok:
        return jsonify({"ok": False, "error": err}), 400
    color_in = data.get("color")
    if color_in is not None and str(color_in).strip() != "":
        color_name, _hex = _resolve_bom_color(color_in)
        if color_name is None:
            return jsonify({"ok": False, "error": "Color no válido."}), 400
        _MACHINE_STATE["modelo_color"] = color_name
    _save_hmi_cycle_extras()
    try:
        changes: list[str] = []
        new_modelo = str(_MACHINE_STATE.get("numero_modelo") or "").strip()
        if modelo_id and prev_modelo != new_modelo:
            changes.append(f"Modelo {prev_modelo or '—'}→{new_modelo or '—'}")
        new_color = str(_MACHINE_STATE.get("modelo_color") or "").strip()
        if color_in is not None and prev_color != new_color:
            changes.append(f"Color {prev_color or '—'}→{new_color or '—'}")
        if longitud is not None:
            changes.append(f"Longitud →{_op_ui_fmt_val(longitud)} mm")
        _op_ui_log_param_changes(changes)
    except Exception:
        pass
    return jsonify({"ok": True, "state": _public_machine_state(), "motion_data": dict(_MOTION_DATA)})


@app.route("/api/modelo/color", methods=["POST"])
def set_modelo_color():
    """Color de presentación HMI."""
    data = request.get_json(silent=True) or {}
    prev_color = str(_MACHINE_STATE.get("modelo_color") or "").strip()
    color_name, color_hex = _resolve_bom_color(data.get("color"))
    if color_name is None:
        return jsonify({"ok": False, "error": "Color no válido."}), 400
    _MACHINE_STATE["modelo_color"] = color_name
    _save_hmi_cycle_extras()
    try:
        if prev_color != str(color_name):
            _op_ui_log_param_changes(
                [f"Color {prev_color or '—'}→{color_name}"]
            )
    except Exception:
        pass
    return jsonify({
        "ok": True,
        "color": color_name,
        "color_hex": color_hex,
        "state": _public_machine_state(),
    })


@app.route("/api/cantidad", methods=["POST"])
def set_cantidad():
    if _work_order_public().get("qty_readonly"):
        return jsonify({
            "ok": False,
            "error": "La cantidad viene de la orden de trabajo (solo lectura).",
            "state": _public_machine_state(),
        }), 400
    data = request.get_json(silent=True) or {}
    try:
        n = int(data.get("cantidad"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "La cantidad tiene que ser un entero."}), 400
    if n < 1:
        return jsonify({"ok": False, "error": "La cantidad tiene que ser al menos 1."}), 400
    with _CYCLE_SPAWN_LOCK:
        if _LOT["active"] or _LOT["tray_wait"]:
            return jsonify({"ok": False, "error": "No se cambia la cantidad con un lote en curso."}), 400
        prev_n = _MACHINE_STATE.get("cantidad")
        _MACHINE_STATE["cantidad"] = n
    _save_hmi_cycle_extras()
    try:
        if prev_n != n:
            _op_ui_log_param_changes(
                [f"Cantidad {_op_ui_fmt_val(prev_n)}→{_op_ui_fmt_val(n)}"]
            )
    except Exception:
        pass
    return jsonify({"ok": True, "state": _public_machine_state()})


@app.route("/api/state", methods=["GET"])
def get_state():
    _sides_maybe_refresh_ready()
    return jsonify({"ok": True, **_public_machine_state()})


@app.route("/api/events/clear", methods=["POST"])
def clear_events():
    """Borra solo la vista del registro de producción en UI; el archivo permanece."""
    rev = _prod_ui_clear_view()
    return jsonify({"ok": True, "prod_log_rev": rev})


@app.route("/api/errors", methods=["GET"])
def api_errors():
    return jsonify({"ok": True, "catalog": error_codes.catalog_for_api()})


@app.route("/api/cycle", methods=["GET", "POST"])
def cycle_config():
    if request.method == "GET":
        params = _load_cycle_params()
        comps = _cut_comp_params_of(params)
        params["cut_comp_mode"] = True
        params["cut_comp_dual_mm"] = comps["cut_comp_dual_mm"]
        params["cut_comp_r_mm"] = comps["cut_comp_r_mm"]
        params["cut_comp_l_mm"] = comps["cut_comp_l_mm"]
        params["cut_offset_mm"] = 0.0
        return jsonify(
            {
                "ok": True,
                "steps": list(CYCLE_STEPS),
                "params": params,
                "state": _public_machine_state(),
            }
        )

    data = request.get_json(silent=True) or {}
    patch = data.get("params") or data
    if not isinstance(patch, dict):
        return jsonify({"ok": False, "error": "JSON inválido"}), 400
    params = _load_cycle_params()
    _op_ui_param_before = {
        k: params.get(k)
        for k in list(_DEFAULT_CYCLE_PARAMS.keys())
        + ["cut_comp_dual_mm", "cut_comp_r_mm", "cut_comp_l_mm", "feed_sides"]
        if k in patch
    }
    for key in _DEFAULT_CYCLE_PARAMS:
        if key in patch and patch[key] is not None and key not in (
            "cut_comp_mode",
            "deposit_max_travel_mm",
        ):
            params[key] = patch[key]
    params["feed_sides"] = _feed_sides_of(params)
    comp_keys = ("cut_comp_dual_mm", "cut_comp_r_mm", "cut_comp_l_mm")
    for key in comp_keys:
        if key in patch and patch[key] is not None:
            number, num_err = _parse_cut_number(patch.get(key), key)
            if num_err:
                return jsonify({"ok": False, "error": num_err}), 400
            params[key] = number
    comps, comp_err = _validate_cut_comp_values(params)
    if comp_err or comps is None:
        return jsonify({"ok": False, "error": comp_err or "Compensación inválida."}), 400
    params["cut_comp_mode"] = True
    params["cut_comp_dual_mm"] = comps["cut_comp_dual_mm"]
    params["cut_comp_r_mm"] = comps["cut_comp_r_mm"]
    params["cut_comp_l_mm"] = comps["cut_comp_l_mm"]
    params["cut_offset_mm"] = 0.0
    for key in (
        "deposit_scrap_mm",
        "deposit_work_gap_mm",
        "deposit_stack_gap_mm",
        "gripper_clearance_mm",
    ):
        params[key] = _num(params.get(key), _DEFAULT_CYCLE_PARAMS[key])
    params.pop("deposit_scrap_gap_mm", None)
    params.pop("deposit_work_mm", None)
    params["cut_comp_dual_mm"] = comps["cut_comp_dual_mm"]
    params["cut_comp_r_mm"] = comps["cut_comp_r_mm"]
    params["cut_comp_l_mm"] = comps["cut_comp_l_mm"]
    params.pop("blower_ms_per_mm", None)
    params.pop("blower_ms_min", None)
    params.pop("ms_blower_delay", None)
    params.pop("tolerance_mm", None)
    params["deposit_max_travel_mm"] = float(LMGUIDE_MAX_TRAVEL_MM)
    params["deposit_batch_size"] = int(_num(params.get("deposit_batch_size"), 50))
    if _MOTION_CFG.get("data_fp") != _motion_data_fingerprint():
        _MOTION_CFG["data_fp"] = ""
    try:
        params["cantidad"] = max(1, int(_MACHINE_STATE.get("cantidad") or 1))
    except (TypeError, ValueError):
        params["cantidad"] = 1
    params["numero_modelo"] = str(_MACHINE_STATE.get("numero_modelo") or "").strip()
    params["modelo_desc"] = str(_MACHINE_STATE.get("modelo_desc") or "").strip()
    try:
        length = _MACHINE_STATE.get("longitud_modelo_mm")
        params["longitud_modelo_mm"] = float(length) if length is not None else None
    except (TypeError, ValueError):
        params["longitud_modelo_mm"] = None
    tray_warn = ""
    tray_error = ""
    tray_plan = None
    length_mm = _target_length_mm()
    if length_mm > 0:
        tray_plan, tray_error = _tray_plan(length_mm, params)
        if tray_plan and tray_plan.get("warn"):
            tray_warn = str(tray_plan["warn"])
        if tray_error:
            tray_warn = tray_error
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CYCLE_PATH.write_text(
            json.dumps(params, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        return jsonify({"ok": False, "error": "No se pudo guardar cycle.json"}), 500
    lot_comp_changed = False
    if (
        "cut_comp_dual_mm" in patch
        or "cut_comp_r_mm" in patch
        or "cut_comp_l_mm" in patch
    ) and _LOT.get("active"):
        lot_comp_changed = _sync_active_lot_cut_comp(params)
        if lot_comp_changed:
            _push_event(
                f"Compensación guardada para Reanudar: "
                f"dual {float(params['cut_comp_dual_mm']):+.2f} / "
                f"R {float(params['cut_comp_r_mm']):+.2f} / "
                f"L {float(params['cut_comp_l_mm']):+.2f} mm."
            )
    if _LOT.get("active"):
        lot_ui_keys = [k for k in _CYCLE_LOT_PARAM_KEYS if k in patch]
        if lot_ui_keys and not lot_comp_changed:
            _push_event(
                "Parámetros guardados; se aplican al Reanudar (o al próximo Iniciar)."
            )
    if tray_warn:
        _push_event(tray_warn, "warn" if not tray_error else "error")
    elif tray_plan and int(tray_plan.get("stacks") or 0) > 0:
        clr = _num(tray_plan.get("clearance_mm"), 0.0)
        reach = (
            f"Plan de montones: {int(tray_plan['stacks'])} caben "
            f"(depósito máx. {_num(tray_plan['max_deposit_mm'], 0):.1f} mm"
            + (
                f" + despeje {clr:.1f} = {_num(tray_plan['max_clear_mm'], 0):.1f} mm"
                if clr > 0
                else ""
            )
            + f" / límite {LMGUIDE_MAX_TRAVEL_MM:.0f} mm)."
        )
        _push_event(reach)
    try:
        _op_ui_log_param_changes(
            _op_ui_diff_params(_op_ui_param_before, params, _op_ui_param_before.keys())
        )
    except Exception:
        pass
    return jsonify(
        {
            "ok": True,
            "steps": list(CYCLE_STEPS),
            "params": params,
            "state": _public_machine_state(),
            "tray_plan": tray_plan,
            "warn": tray_warn or None,
            "tray_error": tray_error or None,
        }
    )


@app.route("/api/motion/tune", methods=["GET", "POST"])
def motion_tune():
    try:
        tune = _load_motion_tune()
    except (OSError, json.JSONDecodeError):
        return jsonify({"ok": False, "error": "No se pudo leer Motion.json"}), 500

    if request.method == "GET":
        return jsonify(
            {
                "ok": True,
                "tune": tune,
                **_motion_scale(tune),
                "esp32_line": _motion_tune_flat(tune),
            }
        )

    data = request.get_json(silent=True) or {}
    patch = data.get("tune") or data
    if not isinstance(patch, dict):
        return jsonify({"ok": False, "error": "JSON inválido"}), 400
    before = json.loads(json.dumps(tune))
    _deep_merge_motion_tune(tune, patch)
    tune = _canonical_motion_tune(tune)
    try:
        _save_motion_tune(tune)
    except OSError:
        return jsonify({"ok": False, "error": "No se pudo guardar Motion.json"}), 500
    try:
        _op_ui_log_param_changes(_op_ui_diff_nested(before, tune))
    except Exception:
        pass
    return jsonify(
        {
            "ok": True,
            "tune": tune,
            **_motion_scale(tune),
            "esp32_line": _motion_tune_flat(tune),
        }
    )


def _encoder_from_status(replies):
    """Sensores por lado desde status Motion (clave legada enc_*). Sin counts OM."""
    reading = {"R": None, "L": None}
    for raw in replies or []:
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(msg, dict) or msg.get("op") != "status":
            continue
        for side in ("R", "L"):
            block = msg.get("enc_" + side)
            if not isinstance(block, dict):
                reading[side] = None
                continue
            item = {
                key: block[key]
                for key in ("laser", "material", "material_event")
                if type(block.get(key)) is bool
            }
            reading[side] = item or None
    return reading


@app.route("/api/motion/status", methods=["GET"])
def motion_status():
    sent = _send_motion_serial(
        ['{"op":"status"}'],
        line_timeout_s=2.0,
        reply_until_op="status",
        nonblocking=True,
    )
    lm_servo_on = None
    lm_homed = None
    feeder_ready = {"R": None, "L": None}
    feeder_servo_on = {"R": None, "L": None}
    safety = None
    for raw in reversed(sent.get("replies") or []):
        try:
            status_reply = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(status_reply, dict) and status_reply.get("op") == "status":
            lm_servo_on = status_reply.get("lm_servo_on")
            lm_homed = status_reply.get("lm_homed")
            feeder_ready["R"] = status_reply.get("feeder_r_ready")
            feeder_ready["L"] = status_reply.get("feeder_l_ready")
            feeder_servo_on["R"] = status_reply.get("feeder_r_servo_on")
            feeder_servo_on["L"] = status_reply.get("feeder_l_servo_on")
            safety = status_reply.get("safety")
            break
    encoder = _encoder_from_status(sent.get("replies"))
    status_reply = None
    for raw in reversed(sent.get("replies") or []):
        try:
            msg = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(msg, dict) and msg.get("op") == "status":
            status_reply = msg
            break
    if status_reply:
        _actuators_sync_from_motion_status(status_reply)
    return jsonify(
        {
            "ok": True,
            "sent": bool(sent.get("sent")),
            "encoder": encoder,
            "lm_servo_on": lm_servo_on,
            "lm_homed": lm_homed,
            "feeder_ready": feeder_ready,
            "feeder_servo_on": feeder_servo_on,
            "safety": safety,
            "actuators": dict(_MACHINE_STATE.get("actuators") or {}),
        }
    )


@app.route("/api/motion/cmd", methods=["POST"])
def motion_cmd():
    body = request.get_json(silent=True) or {}
    op = (body.get("op") or "").strip()
    try:
        tune = _load_motion_tune()
    except (OSError, json.JSONDecodeError):
        return jsonify({"ok": False, "error": "No se pudo leer Motion.json"}), 500

    before_tune = json.loads(json.dumps(tune))
    patch = body.get("tune")
    if isinstance(patch, dict):
        _deep_merge_motion_tune(tune, patch)
        tune = _canonical_motion_tune(tune)

    def _log_motion_tune_save(*, skip_keys: set | None = None) -> None:
        try:
            _op_ui_log_param_changes(
                _op_ui_diff_nested(before_tune, tune, skip_keys=skip_keys)
            )
        except Exception:
            pass

    if op == "feeder_test":
        side = str(body.get("side") or "").upper()
        if side not in ("R", "L"):
            return jsonify({"ok": False, "error": "El Test pide lado R o L."}), 400
        try:
            _save_motion_tune(tune)
        except OSError:
            return jsonify({"ok": False, "error": "No se pudo guardar Motion.json"}), 500
        _log_motion_tune_save()
        result = _feeder_test(side, tune)
        result.update({"op": op, "tune": tune, **_motion_scale(tune)})
        return jsonify(result)

    if op == "lmguide_calibrate":
        try:
            cal = _calibrate_lm_steps_per_mm(tune, body.get("mm_cmd"), body.get("mm_real"))
        except (TypeError, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        tune = cal["tune"]
        try:
            _save_motion_tune(tune)
        except OSError:
            return jsonify({"ok": False, "error": "No se pudo guardar Motion.json"}), 500
        _log_motion_tune_save()
        return jsonify(
            {
                "ok": True,
                "op": op,
                "tune": tune,
                "sent": False,
                "command_ok": True,
                "mm_cmd": cal["mm_cmd"],
                "mm_real": cal["mm_real"],
                "puu_cmd": cal["puu_cmd"],
                "steps_per_mm_old": cal["steps_per_mm_old"],
                **_motion_scale(tune),
            }
        )

    try:
        tune, lines = _build_motion_lines(op, tune, body)
    except (TypeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    if isinstance(patch, dict) or op in ("set_tune", "lmguide_move"):
        try:
            _save_motion_tune(tune)
        except OSError:
            return jsonify({"ok": False, "error": "No se pudo guardar Motion.json"}), 500
        _log_motion_tune_save(
            skip_keys={"lmguide.pos_puu"} if op == "lmguide_move" else None
        )

    if op == "lmguide_stop":
        sent = _send_motion_urgent(lines)
    elif op == "motion_hw_init":
        _actuators_set("initializing", "feeder")
        sent = _send_motion_serial(
            lines,
            line_timeout_s=120.0,
            reply_until_op="motion_hw_init",
            nonblocking=True,
            on_line=_hw_init_on_line,
        )
    elif op == "set_tune":
        # Esperar ack: si va nonblocking puede perderse con Motion ocupado
        # y el disco queda con valores que el MCU nunca aplicó.
        sent = _send_motion_serial(
            lines,
            line_timeout_s=4.0,
            reply_until_op="set_tune",
        )
    else:
        sent = _send_motion_serial(lines, nonblocking=True)
    try:
        response_op = str(json.loads(lines[-1]).get("op") or op)
    except (IndexError, TypeError, json.JSONDecodeError):
        response_op = op
    command_ok = None
    for raw in reversed(sent.get("replies") or []):
        try:
            reply = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if reply.get("op") == response_op:
            command_ok = bool(reply.get("ok", True))
            if command_ok and response_op == "lmguide_move":
                _lm_note_move_reply(reply)
            elif command_ok and response_op == "release_part" and reply.get("lm_homed") is True:
                _lm_note_mm(0.0)
            break
    if op == "set_tune":
        applied = command_ok is True
        _MOTION_CFG["ok"] = applied
        _MOTION_CFG["tune_fp"] = _motion_tune_fingerprint(tune) if applied else ""
    if op == "motion_hw_init":
        if command_ok is True:
            _actuators_set("online")
        elif command_ok is False:
            _actuators_set("offline")
    return jsonify(
        {
            "ok": True,
            "op": op,
            "tune": tune,
            "lines": lines,
            "command_ok": command_ok,
            **_motion_scale(tune),
            **sent,
        }
    )


@app.route("/api/motion/data", methods=["GET", "POST"])
def motion_data():
    global _MOTION_DATA
    if request.method == "GET":
        return jsonify(
            {
                "ok": True,
                "data": dict(_MOTION_DATA),
                "esp32_line": _motion_data_flat(_MOTION_DATA),
            }
        )

    data = request.get_json(silent=True) or {}
    patch = data.get("data") or data
    if not isinstance(patch, dict):
        return jsonify({"ok": False, "error": "JSON inválido"}), 400
    before = {
        k: _MOTION_DATA.get(k)
        for k in ("target_length_mm", "modelo_id", "measure_comp_mm")
    }
    for key in ("target_length_mm", "modelo_id", "measure_comp_mm"):
        if key in patch:
            _MOTION_DATA[key] = patch[key]
    if "measure_comp_mm" in patch:
        try:
            comp = float(patch["measure_comp_mm"])
        except (TypeError, ValueError):
            comp = 0.0
        _MOTION_DATA["measure_comp_mm"] = comp
        _MACHINE_STATE["compensacion_medicion_mm"] = 0.0
    try:
        after = {
            k: _MOTION_DATA.get(k)
            for k in ("target_length_mm", "modelo_id", "measure_comp_mm")
        }
        _op_ui_log_param_changes(_op_ui_diff_nested(before, after))
    except Exception:
        pass
    flat = _motion_data_flat(_MOTION_DATA)
    return jsonify({"ok": True, "data": dict(_MOTION_DATA), "esp32_line": flat})


@app.route("/api/plc/status", methods=["GET"])
def plc_status():
    status = _plc_status_get()
    if isinstance(status, dict):
        status = dict(status)
        status["blower"] = bool(_MOTION_BLOWER_ON)
    elif status is None and _serial_port("motion"):
        status = {"blower": bool(_MOTION_BLOWER_ON)}
    return jsonify(
        {
            "ok": True,
            "sent": bool(_plc_serial_configured() and status is not None),
            "status": status,
            "active_errors": _plc_active_errors(status if isinstance(status, dict) else None),
        }
    )


@app.route("/api/plc/cmd", methods=["POST"])
def plc_cmd():
    body = request.get_json(silent=True) or {}
    op = (body.get("op") or "").strip()
    if op in ("blower_on", "blower_off"):
        sent = _motion_blower_send({"op": op, **body}, push_log=False)
        packed = _compact(sent.get("last_payload") or {"op": op})
        command_ok = None
        for raw in reversed(sent.get("replies") or []):
            try:
                reply = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            if reply.get("op") == op:
                command_ok = bool(reply.get("ok", True))
                break
        status = _plc_status_get() or {}
        if isinstance(status, dict):
            status = dict(status)
            status["blower"] = bool(_MOTION_BLOWER_ON)
        return jsonify(
            {
                "ok": True,
                "op": op,
                "lines": [packed],
                "command_ok": command_ok,
                "status": status,
                "active_errors": _plc_active_errors(status),
                **sent,
            }
        )
    try:
        line = _build_plc_line(op, body)
    except (TypeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    sent = _plc_send_payload(line, push_log=False)
    packed = _compact(line)
    command_ok = None
    for raw in reversed(sent.get("replies") or []):
        try:
            reply = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if reply.get("op") == op:
            command_ok = bool(reply.get("ok", True))
            break
    status = _plc_status_after_command(sent)
    if sent.get("sent") and op in ("valve", "all_off", "reset"):
        status = _plc_wait_ready(2.5) or status
    if isinstance(status, dict):
        status = dict(status)
        status["blower"] = bool(_MOTION_BLOWER_ON)
    return jsonify(
        {
            "ok": True,
            "op": op,
            "lines": [packed],
            "command_ok": command_ok,
            "status": status,
            "active_errors": _plc_active_errors(status),
            **sent,
        }
    )


@app.route("/api/prefeeder/tune", methods=["GET", "POST"])
def prefeeder_tune():
    try:
        tune = _load_prefeeder_tune()
    except (OSError, json.JSONDecodeError):
        return jsonify({"ok": False, "error": "No se pudo leer PreFeeder.json"}), 500

    if request.method == "GET":
        st = None
        if _serial_port("prefeeder"):
            st = _prefeeder_status_get() or _PF_CACHED_STATUS
            if st:
                _prefeeder_reconcile_pushed_from_status(st)
        changed = False
        for side in ("L", "R"):
            live = _prefeeder_cfg_from_status_side(st, side)
            if live is not None:
                if _prefeeder_cfg_signature(tune[side]) != _prefeeder_cfg_signature(live):
                    changed = True
                tune[side] = live
        if changed:
            try:
                _save_prefeeder_tune(tune)
            except OSError:
                pass
        return jsonify({"ok": True, "tune": tune, "live": bool(st)})

    data = request.get_json(silent=True) or {}
    patch = data.get("tune") or data
    if not isinstance(patch, dict):
        return jsonify({"ok": False, "error": "JSON inválido"}), 400
    merged = dict(tune)
    for side in ("L", "R"):
        if isinstance(patch.get(side), dict):
            merged[side] = {**(tune.get(side) or {}), **patch[side]}
    next_tune = _canonical_prefeeder_tune(merged)

    push = {"L": False, "R": False}
    applied: dict[str, bool | None] = {"L": None, "R": None}
    if not _serial_port("prefeeder"):
        return jsonify(
            {
                "ok": False,
                "error": "Sin COM del maestro; no se pueden guardar parámetros en el ESP32.",
                "tune": next_tune,
                "pushed": push,
                "applied": applied,
            }
        ), 400

    if _PF_CACHED_STATUS:
        _prefeeder_reconcile_pushed_from_status(_PF_CACHED_STATUS)
    for side in ("L", "R"):
        if not isinstance(patch.get(side), dict):
            continue
        ok, _changed = _prefeeder_set_config_side(side, next_tune[side])
        push[side] = ok
    st = _prefeeder_refresh_cache()
    for side in ("L", "R"):
        live = _prefeeder_cfg_from_status_side(st, side)
        if isinstance(patch.get(side), dict):
            if live is None:
                applied[side] = False
            else:
                applied[side] = (
                    _prefeeder_cfg_signature(live)
                    == _prefeeder_cfg_signature(next_tune[side])
                )
        if live is not None:
            next_tune[side] = live
    try:
        _save_prefeeder_tune(next_tune)
    except OSError:
        return jsonify({"ok": False, "error": "No se pudo guardar PreFeeder.json"}), 500
    try:
        before_pf = {
            s: tune.get(s)
            for s in ("L", "R")
            if isinstance(patch.get(s), dict)
        }
        after_pf = {
            s: next_tune.get(s)
            for s in ("L", "R")
            if isinstance(patch.get(s), dict)
        }
        _op_ui_log_param_changes(_op_ui_diff_nested(before_pf, after_pf))
    except Exception:
        pass
    return jsonify(
        {"ok": True, "tune": next_tune, "pushed": push, "applied": applied}
    )


@app.route("/api/prefeeder/status", methods=["GET"])
def prefeeder_status():
    global _PF_CACHED_STATUS
    port_ok = bool(_serial_port("prefeeder"))
    force = request.args.get("force") == "1"
    status = None
    if port_ok and (force or _prefeeder_comm_active()):
        status = _prefeeder_refresh_cache()
    elif _PF_CACHED_STATUS:
        status = _PF_CACHED_STATUS
    return jsonify(
        {
            "ok": True,
            "sent": bool(port_ok and status is not None),
            "status": status,
            "active_errors": _prefeeder_active_errors(status),
        }
    )


@app.route("/api/prefeeder/cmd", methods=["POST"])
def prefeeder_cmd():
    body = request.get_json(silent=True)
    if isinstance(body, dict) and body.get("op") == "stop_prefeeder":
        ok, msg = _prefeeder_operator_stop()
        state = _public_machine_state()
        stop_view = _prefeeder_operator_stop_view()
        if ok:
            stop_view = {
                **stop_view,
                "latched": True,
                "ack": True,
                "confirmed": True,
                "reading": True,
                "missing": [],
                "label": "Detenido",
            }
            pf = dict(state.get("prefeeder") or {})
            pf.update(
                operator_stop=True,
                stop_confirmed=True,
                stop_label="Detenido",
                stop_missing=[],
                label="Detenido",
            )
            state["prefeeder"] = pf
        payload = {
            "ok": ok,
            "state": state,
            "prefeeder_stop": stop_view,
        }
        if ok:
            payload["message"] = msg
            return jsonify(payload)
        payload["error"] = msg
        return jsonify(payload), 503
    if not isinstance(body, dict) or body.get("op") != "set_force_feed":
        return jsonify({"ok": False, "error": "Orden no reconocida."}), 400
    side = str(body.get("side") or "").upper()
    on = body.get("on")
    renew = body.get("renew", False)
    ok_force, err_force, code_http = _prefeeder_manual_force_feed(
        side, on, renew=renew, started=time.monotonic()
    )
    if not ok_force:
        return jsonify({"ok": False, "error": err_force}), code_http
    return jsonify({"ok": True, "op": "set_force_feed", "side": side, "on": on})


@app.route("/api/serial", methods=["GET", "POST"])
def serial_ports():
    """Puertos serie elegidos en la pantalla."""
    if request.method == "GET":
        listed = _ports_for_ui()
        _prune_missing_serial_assignments(listed)
        return jsonify(
            {
                "ok": True,
                "ports": listed,
                "motion": _serial_port("motion"),
                "plc": _serial_port("plc"),
                "andon": _serial_port("andon"),
                "prefeeder": _serial_port("prefeeder"),
                "online": _online_snapshot(listed),
            }
        )

    body = request.get_json(silent=True) or {}
    listed = _ports_for_ui()
    motion_raw = str(body.get("motion") or "").strip()
    plc_raw = str(body.get("plc") or "").strip()
    andon_raw = str(body.get("andon") or "").strip()
    prefeeder_raw = str(body.get("prefeeder") or "").strip()
    prev_motion = _serial_port("motion")
    prev_plc = _serial_port("plc")
    prev_andon = _serial_port("andon")
    prev_prefeeder = _serial_port("prefeeder")
    motion = _accept_assigned_port(motion_raw, listed, prev_motion)
    plc = _accept_assigned_port(plc_raw, listed, prev_plc)
    prefeeder = _accept_assigned_port(prefeeder_raw, listed, prev_prefeeder)
    andon = _accept_assigned_port(andon_raw, listed, prev_andon)
    if motion_raw and not motion:
        return jsonify({"ok": False, "error": "El puerto de Motion no está conectado."}), 400
    if plc_raw and not plc:
        return jsonify({"ok": False, "error": "El puerto del PLC no está conectado."}), 400
    if andon_raw and not andon:
        return jsonify({"ok": False, "error": "El puerto del Andon no está conectado."}), 400
    if prefeeder_raw and not prefeeder:
        return jsonify({"ok": False, "error": "El puerto del PreAlimentador no está conectado."}), 400
    chosen = [port for port in (motion, plc, andon, prefeeder) if port]
    if len(chosen) != len({_port_compare_key(port) for port in chosen}):
        return jsonify({"ok": False, "error": "Cada módulo tiene que usar un puerto distinto."}), 400

    try:
        _save_serial_cfg(motion, plc, andon, prefeeder, listed=listed)
    except OSError:
        return jsonify({"ok": False, "error": "No se pudo guardar el puerto."}), 500
    if prefeeder:
        _prefeeder_adopt_live_config()
    try:
        changes: list[str] = []
        for lab, old_p, new_p in (
            ("COM Motion", prev_motion, motion),
            ("COM PLC", prev_plc, plc),
            ("COM Andon", prev_andon, andon),
            ("COM PreAlim", prev_prefeeder, prefeeder),
        ):
            old_s = str(old_p or "").strip() or "—"
            new_s = str(new_p or "").strip() or "—"
            if old_s != new_s:
                changes.append(f"{lab} {old_s}→{new_s}")
        _op_ui_log_param_changes(changes)
    except Exception:
        pass

    return jsonify(
        {
            "ok": True,
            "motion": motion,
            "plc": plc,
            "andon": andon,
            "prefeeder": prefeeder,
            "online": _online_snapshot(),
        }
    )


@app.route("/api/serial/test", methods=["POST"])
def serial_module_test():
    """Comprueba que el COM elegido responde y es el MCU pedido. Andon incluido."""
    body = request.get_json(silent=True) or {}
    which = str(body.get("module") or "").strip().lower()
    if which not in ("motion", "plc", "andon", "prefeeder"):
        return jsonify({"ok": False, "error": "Módulo no reconocido."}), 400
    probe_timeout = (
        max(1.0, _MOTION_DIAG_TEST_TIMEOUT_MS / 1000.0 - 2.0)
        if which == "motion"
        else 15.0
    )
    ok, code = _check_module_link(which, status_timeout_s=probe_timeout)
    diag = dict(_LAST_MODULE_LINK_DIAG or {})
    diag_kind = str(diag.get("diag") or "").strip()
    diag_detail = str(diag.get("detail") or "").strip()
    timeout_ms = _MOTION_DIAG_TEST_TIMEOUT_MS if which == "motion" else None
    if not ok:
        err = error_codes.format_message(code)
        if which == "prefeeder" and code in ("E094", "E097"):
            side_codes = _prefeeder_side_link_codes(_PF_CACHED_STATUS, diagnostic=True)
            if side_codes:
                code = side_codes[0]
                err = error_codes.format_messages(side_codes)
        elif which == "motion":
            reason_blob = f"{_MOTION_LAST_SEND_REASON} {diag_detail}"
            if "Guru Meditation" in reason_blob:
                err = (
                    "Motion en bucle de pánico (Guru Meditation). "
                    "Desconecta y vuelve a conectar el USB de Motion; "
                    "no hace falta desconectar los demás."
                )
                diag_kind = "open_error"
            elif (
                "flash" in reason_blob.lower()
                or "invalid header" in reason_blob.lower()
                or "reflashea" in reason_blob.lower()
            ):
                err = (
                    diag_detail
                    if "Reflashea" in diag_detail or "reflashea" in diag_detail.lower()
                    else (
                        "Motion sin firmware válido (flash vacía o corrupta). "
                        "Reflashea el MCU Motion por USB; Probar no lo recupera."
                    )
                )
                diag_kind = "open_error"
            elif diag_kind == "absent":
                err = diag_detail or f"{_serial_port(which) or 'COM'} ausente."
            elif diag_kind == "busy":
                err = diag_detail or "Motion ocupado (ciclo o rutina en curso)."
            elif diag_kind == "open_error":
                err = diag_detail or "No se pudo abrir el puerto de Motion."
            elif diag_kind == "wrong_mcu":
                err = error_codes.format_message("E042")
                if diag_detail:
                    err = f"{err} {diag_detail}"
            elif diag_kind == "timeout":
                err = diag_detail or error_codes.format_message("E043")
            elif diag_detail:
                err = diag_detail
        try:
            _set_module_online(which, ok=False, message=err)
        except OSError:
            pass
        return jsonify(
            {
                "ok": False,
                "module": which,
                "code": code,
                "diag": diag_kind,
                "detail": diag_detail,
                "error": err,
                "timeout_ms": timeout_ms,
                "online": _online_snapshot(),
            }
        )
    port = _serial_port(which)
    if which == "prefeeder":
        msg = f"Maestro en {port} en línea; esclavos L/R con enlace."
    else:
        msg = f"{which.upper()} en {port} en línea."
    try:
        _set_module_online(which, ok=True, message=msg)
    except OSError:
        pass
    return jsonify(
        {
            "ok": True,
            "module": which,
            "port": port,
            "message": msg,
            "diag": "ok",
            "timeout_ms": timeout_ms,
            "online": _online_snapshot(),
        }
    )


def _action_rejected(err: str):
    """El rechazo queda en el letrero. El panel de eventos puede estar cerrado."""
    if err:
        locked = _error_ui_locked()
        if locked:
            # No reemplazar el error/recuperación en curso ni sus instrucciones.
            head = (err.split(maxsplit=1)[0] if err else "") or ""
            if len(head) >= 4 and head[0] == "E" and head[1:].isdigit():
                _park_secondary_fault(head)
            _push_event(err, "warn")
        else:
            _push_event(err, "error")
            head = (err.split(maxsplit=1)[0] if err else "") or ""
            if len(head) >= 4 and head[0] == "E" and head[1:].isdigit():
                code = head
                with _STATE_LOCK:
                    _RESET_SECONDARY_FAULTS.clear()
                _recovery_begin(code, err)
                _set_machine_ui(
                    estado="error",
                    estado_label="Error",
                    mensaje=err,
                    ciclo_error=code,
                )
            else:
                _set_machine_ui(mensaje=err)
    return jsonify({"ok": False, "error": err, "state": _public_machine_state()}), 400


@app.route("/api/action", methods=["POST"])
def action():
    """Orquestador: acciones de proceso (Start / Pausa / …) y registro del resto."""
    data = request.get_json(silent=True) or {}
    block = data.get("block", "")
    action_name = (data.get("action") or "").strip()
    message = ""

    if action_name in _ROUTINE_ACTIONS:
        ok, err = _ROUTINE_ACTIONS[action_name](data)
        if not ok:
            if str(err or "").startswith("CONFIRM_SIDE:"):
                side_c = str(err).split(":", 1)[-1].strip().upper()
                return jsonify(
                    {
                        "ok": False,
                        "need_confirm_side": side_c,
                        "error": f"¿Continuar solo con el lado {side_c}?",
                        "state": _public_machine_state(),
                    }
                ), 409
            return _action_rejected(err)
        message = err or "Listo."
    elif block == "proceso":
        stop_epoch = data.get("stop_epoch")
        expected = data.get("expected_cantidad")
        if action_name in ("start", "resume", "step_start", "step_next"):
            session = data.get("process_session")
            if session is not None and session != _PROCESS_SESSION:
                return _action_rejected("La sesión del control cambió. Actualiza la pantalla.")
            if stop_epoch is not None and (type(stop_epoch) is not int or stop_epoch < 0):
                return _action_rejected("Estado de Detener inválido. Actualiza la pantalla.")
        if action_name == "start":
            if expected is not None and (type(expected) is not int or expected < 1):
                return _action_rejected("La cantidad indicada no es válida.")
            ok, err = _cycle_start(
                confirm_single_side=str(data.get("confirm_single_side") or ""),
                stop_epoch=stop_epoch, expected_cantidad=expected,
            )
            if not ok:
                if str(err or "").startswith("CONFIRM_SIDE:"):
                    side_c = str(err).split(":", 1)[-1].strip().upper()
                    return jsonify(
                        {
                            "ok": False,
                            "need_confirm_side": side_c,
                            "error": f"¿Continuar solo con el lado {side_c}?",
                            "state": _public_machine_state(),
                        }
                    ), 409
                return _action_rejected(err)
            message = "Lote iniciado."
        elif action_name == "step_start":
            ok, err = _cycle_step_start(stop_epoch=stop_epoch)
            if not ok:
                return _action_rejected(err)
            message = err or "Prueba paso a paso iniciada."
        elif action_name == "step_next":
            ok, err = _cycle_step_next(stop_epoch=stop_epoch)
            if not ok:
                return _action_rejected(err)
            message = err or "Siguiente paso."
        elif action_name == "pause":
            _cycle_pause()
            message = "Pausa solicitada."
        elif action_name == "resume":
            ok, err = _cycle_resume(
                confirm_single_side=str(data.get("confirm_single_side") or ""), stop_epoch=stop_epoch
            )
            if not ok:
                if str(err or "").startswith("CONFIRM_SIDE:"):
                    side_c = str(err).split(":", 1)[-1].strip().upper()
                    return jsonify(
                        {
                            "ok": False,
                            "need_confirm_side": side_c,
                            "error": f"¿Continuar solo con el lado {side_c}?",
                            "state": _public_machine_state(),
                        }
                    ), 409
                return _action_rejected(err)
            message = "Reanudar."
        elif action_name == "stop":
            _cycle_stop()
            message = "Detener solicitado."
        elif action_name == "reset":
            ok, err = _cycle_reset_error()
            if not ok:
                return _action_rejected(err)
            message = "Reset."
        else:
            message = f"Acción proceso: {action_name}"
    elif block == "andon" and action_name in _ANDON_CALLS:
        nxt = _andon_call_toggle(action_name)
        if nxt:
            message = f"Andon: {action_name} activo."
        else:
            message = f"Andon: {action_name} apagado."
    elif block == "andon" and action_name == "mute_buzzer":
        try:
            muted = _andon_mute_buzzer_toggle()
        except RuntimeError as exc:
            return _action_rejected(str(exc))
        message = "Andon: buzzer silenciado." if muted else "Andon: buzzer activo."
    else:
        message = f"Acción registrada: {block} / {action_name}"

    try:
        _op_ui_log_action(action_name, data)
    except Exception:
        pass

    return jsonify(
        {
            "ok": True,
            "block": block,
            "action": action_name,
            "message": message,
            "state": _public_machine_state(),
        }
    )


_hydrate_hmi_from_cycle()

threading.Thread(target=_prefeeder_watch_loop, daemon=True, name="prefeeder_watch").start()
threading.Thread(target=_prefeeder_boot_lock, daemon=True, name="prefeeder_boot").start()


def _terminate_sibling_app_py() -> None:
    """Cierra otras copias vivas de este app.py (no puede limpiar zombies de Windows)."""
    me = os.getpid()
    here = str(Path(__file__).resolve().parent).lower()
    try:
        raw = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" "
                "| Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress",
            ],
            text=True,
            timeout=15,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return
    if not raw.strip():
        return
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return
    if isinstance(data, dict):
        data = [data]
    for row in data:
        pid = int(row.get("ProcessId") or 0)
        cmd = (row.get("CommandLine") or "").lower()
        cmd_norm = cmd.replace("/", "\\")
        if pid in (0, me) or "app.py" not in cmd_norm:
            continue
        if here.replace("/", "\\") not in cmd_norm:
            continue
        try:
            r = subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if r.returncode == 0:
                print(f"[HMI] Cerrada instancia previa PID {pid}", flush=True)
            else:
                print(
                    f"[HMI] PID {pid} no se pudo cerrar (posible zombie de Windows).",
                    flush=True,
                )
        except Exception:
            pass


def _port_free_exclusive(host: str, port: int) -> bool:
    """True si este proceso puede reclamar el puerto en exclusivo (Windows)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _pick_hmi_port(host: str, preferred: int = 5000, span: int = 5) -> int:
    """Elige un puerto libre. Si 5000 está zombie, avanza al siguiente."""
    _terminate_sibling_app_py()
    bind_host = "0.0.0.0" if host in ("0.0.0.0", "::", "") else host
    for port in range(preferred, preferred + span):
        if _port_free_exclusive(bind_host, port):
            if port != preferred:
                print(
                    f"[HMI] Puerto {preferred} bloqueado (instancia zombie). "
                    f"Usando {port}. Abre http://127.0.0.1:{port}/",
                    flush=True,
                )
            return port
    print(
        f"[HMI] No hay puerto libre en {preferred}–{preferred + span - 1}. "
        "Reinicia Windows para liberar el socket zombie.",
        flush=True,
    )
    sys.exit(1)


def _harden_wsgi_bind() -> None:
    """Sin SO_REUSEADDR: evita dos listeners en el mismo puerto (HMI en blanco)."""
    BaseWSGIServer.allow_reuse_address = False
    _orig_bind = BaseWSGIServer.server_bind

    def _bind_exclusive(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        return _orig_bind(self)

    BaseWSGIServer.server_bind = _bind_exclusive


if __name__ == "__main__":
    _hmi_host = "0.0.0.0"
    _hmi_port = _pick_hmi_port(_hmi_host, preferred=5000)
    _harden_wsgi_bind()
    app.run(
        debug=True,
        use_reloader=False,
        threaded=True,
        host=_hmi_host,
        port=_hmi_port,
        request_handler=_QuietRequestHandler,
    )
