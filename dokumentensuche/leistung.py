# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Leistungsmodus: stark oder sparsam, je nach Rechner (Netz/Akku, Energiesparen, freier Speicher, Kerne).

Nur Standardbibliothek, damit auch die Normensuche dieses Modul über seinen Pfad laden kann.
Übersteuern mit DOKUMENTENSUCHE_MODUS=auto|stark|sparsam.

Stark: Netzbetrieb, kein Energiesparen, mindestens 1,5 GB frei und mindestens 4 Kerne. Dann darf der Reranker
laufen (falls installiert), es gibt mehr Kandidaten und bis zu 4 Fäden. Sparsam: alles andere.
"""
import ctypes
import os
import platform
import re
import subprocess  # nosec B404 # nur feste Systembefehle ohne Shell (powerprofilesctl, pmset, vm_stat)
import time
from pathlib import Path

FREI_MB_MIN = 1536
KERNE_MIN = 4
STARK = "stark"
SPARSAM = "sparsam"
ZWISCHENSPEICHER_S = 30
_letzter = {}


def _lesen(pfad):
    try:
        return Path(pfad).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _befehl(argumente):
    """Festen Systembefehl ohne Shell ausführen; fehlt er, None."""
    try:
        aus = subprocess.run(argumente, capture_output=True, text=True, timeout=3, check=False)  # nosec B603
    except (OSError, subprocess.SubprocessError):
        return None
    return aus.stdout if aus.returncode == 0 else None


# ---------------------------------------------------------------- Linux

def _cgroup(wurzel):
    """Grenzen der eigenen cgroup v2 (systemd-run, Container): (frei_mb, kerne) oder (None, None)."""
    zeile = _lesen(wurzel / "proc/self/cgroup") or ""
    treffer = re.search(r"^0::(/.*)$", zeile, re.M)
    if not treffer:
        return None, None
    ordner = wurzel / "sys/fs/cgroup" / treffer.group(1).lstrip("/")
    frei = kerne = None
    grenze, belegt = _lesen(ordner / "memory.max"), _lesen(ordner / "memory.current")
    if grenze and grenze.isdigit() and belegt and belegt.isdigit():
        frei = max(0, int(grenze) - int(belegt)) // 2**20
    cpu = (_lesen(ordner / "cpu.max") or "").split()
    if len(cpu) == 2 and cpu[0].isdigit() and cpu[1].isdigit() and int(cpu[1]):
        kerne = max(1, int(cpu[0]) // int(cpu[1]))
    return frei, kerne


def _akku_stand(geraet):
    stand = _lesen(geraet / "capacity")
    return int(stand) if stand and stand.isdigit() else None


def _linux_strom(wurzel):
    netz, akku, akku_vorhanden = None, None, False
    basis = wurzel / "sys/class/power_supply"
    for geraet in sorted(basis.iterdir()) if basis.is_dir() else []:
        art = _lesen(geraet / "type")
        if art == "Mains" and _lesen(geraet / "online") == "1":
            netz = True
        elif art == "Battery":
            akku_vorhanden = True
            stand = _akku_stand(geraet)
            akku = stand if stand is not None else akku
            if _lesen(geraet / "status") == "Discharging" and netz is None:
                netz = False
    if akku_vorhanden and netz is None:
        netz = True  # lädt oder voll: Netzteil steckt
    return netz, akku


def _linux_sparmodus(wurzel, befehl):
    profil = _lesen(wurzel / "sys/firmware/acpi/platform_profile")
    if profil:
        return profil in ("low-power", "quiet", "cool")
    aus = befehl(["powerprofilesctl", "get"])
    return None if aus is None else aus.strip() == "power-saver"


def werte_linux(wurzel="/", befehl=_befehl):
    wurzel = Path(wurzel)
    frei = None
    treffer = re.search(r"^MemAvailable:\s+(\d+)\s*kB", _lesen(wurzel / "proc/meminfo") or "", re.M)
    if treffer:
        frei = int(treffer.group(1)) // 1024
    try:
        kerne = len(os.sched_getaffinity(0)) if str(wurzel) == "/" else os.cpu_count()
    except AttributeError:  # pragma: no cover - nur ohne sched_getaffinity
        kerne = os.cpu_count()
    cg_frei, cg_kerne = _cgroup(wurzel)
    if cg_frei is not None:
        frei = cg_frei if frei is None else min(frei, cg_frei)
    if cg_kerne is not None:
        kerne = min(kerne or cg_kerne, cg_kerne)
    netz, akku = _linux_strom(wurzel)
    return {"frei_mb": frei, "netz": netz, "akku_prozent": akku,
            "sparmodus": _linux_sparmodus(wurzel, befehl), "kerne": kerne}


# ---------------------------------------------------------------- Windows

class _Strom(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


class _Speicher(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def werte_windows(kernel32=None):
    """GetSystemPowerStatus (ACLineStatus, SystemStatusFlag = Energiesparen) und GlobalMemoryStatusEx."""
    if kernel32 is None:  # pragma: no cover - nur unter Windows
        kernel32 = ctypes.windll.kernel32
    strom = _Strom()
    netz = akku = sparen = None
    if kernel32.GetSystemPowerStatus(ctypes.byref(strom)):
        netz = {0: False, 1: True}.get(strom.ACLineStatus)
        akku = None if strom.BatteryLifePercent == 255 or strom.BatteryFlag & 128 else strom.BatteryLifePercent
        sparen = bool(strom.SystemStatusFlag & 1)
    speicher = _Speicher()
    speicher.dwLength = ctypes.sizeof(_Speicher)
    frei = speicher.ullAvailPhys // 2**20 if kernel32.GlobalMemoryStatusEx(ctypes.byref(speicher)) else None
    return {"frei_mb": frei, "netz": netz, "akku_prozent": akku, "sparmodus": sparen, "kerne": os.cpu_count()}


# ---------------------------------------------------------------- macOS

def werte_macos(befehl=_befehl):
    batt = befehl(["pmset", "-g", "batt"]) or ""
    netz = None
    if "AC Power" in batt:
        netz = True
    elif "Battery Power" in batt:
        netz = False
    stand = re.search(r"(\d{1,3})%", batt)
    einstellungen = befehl(["pmset", "-g"]) or ""
    spar = re.search(r"^\s*lowpowermode\s+(\d)", einstellungen, re.M)
    vm = befehl(["vm_stat"]) or ""
    seite = re.search(r"page size of (\d+) bytes", vm)
    frei = None
    if seite:
        seiten = sum(int(m.group(2)) for m in re.finditer(r"Pages (free|inactive|speculative):\s+(\d+)", vm))
        frei = seiten * int(seite.group(1)) // 2**20
    kerne = befehl(["sysctl", "-n", "hw.ncpu"])
    return {"frei_mb": frei, "netz": netz, "akku_prozent": int(stand.group(1)) if stand else None,
            "sparmodus": spar.group(1) == "1" if spar else None,
            "kerne": int(kerne) if kerne and kerne.strip().isdigit() else os.cpu_count()}


def werte_lesen(system=None):
    system = system or platform.system()
    if system == "Windows":  # pragma: no cover - nur unter Windows
        return werte_windows()
    if system == "Darwin":  # pragma: no cover - nur unter macOS
        return werte_macos()
    return werte_linux()


# ---------------------------------------------------------------- Entscheidung

def _gb(mb):
    return f"{mb / 1024:.1f}".replace(".", ",") + " GB"


def _gruende(werte):
    gruende = []
    if werte.get("netz") is False:
        stand = werte.get("akku_prozent")
        gruende.append("Akkubetrieb" + (f" ({stand} %)" if stand is not None else ""))
    if werte.get("sparmodus"):
        gruende.append("Energiesparen")
    frei = werte.get("frei_mb")
    if frei is None:
        gruende.append("freier Speicher unbekannt")
    elif frei < FREI_MB_MIN:
        gruende.append(f"nur {_gb(frei)} frei")
    if (werte.get("kerne") or 1) < KERNE_MIN:
        gruende.append(f"nur {werte.get('kerne') or 1} Kern(e)")
    return gruende


def _verbinden(teile):
    return teile[0] if len(teile) == 1 else ", ".join(teile[:-1]) + " und " + teile[-1]


def _modus_hinweis(vorgabe, gruende, werte):
    if vorgabe in (STARK, SPARSAM):
        return vorgabe, f"{vorgabe.capitalize()}er Modus per DOKUMENTENSUCHE_MODUS festgelegt"
    if gruende:
        return SPARSAM, _verbinden(gruende) + ": sparsamer Modus, Ergebnis ohne Nachsortierung"
    return STARK, (f"Netzbetrieb, {_gb(werte.get('frei_mb'))} frei, {werte.get('kerne')} Kerne: starker Modus, "
                   "Nachsortierung erlaubt")


def ermitteln(werte=None, umgebung=None, fest=""):
    """Modus aus Systemwerten. werte und umgebung lassen sich für Tests vorgeben; fest = Modus ohne Systemabfrage
    (Baustein leistungsmodus aus)."""
    umgebung = os.environ if umgebung is None else umgebung
    vorgabe = (umgebung.get("DOKUMENTENSUCHE_MODUS") or fest or "auto").strip().lower()
    if werte is None:
        werte = {"kerne": os.cpu_count()} if fest else werte_lesen()
    gruende = _gruende(werte)
    modus, hinweis = _modus_hinweis(vorgabe, gruende, werte)
    if fest and not umgebung.get("DOKUMENTENSUCHE_MODUS"):
        hinweis = f"{modus.capitalize()}er Modus fest eingestellt (Baustein leistungsmodus aus)"
    kerne = werte.get("kerne") or 1
    stark = modus == STARK
    return {"modus": modus, "hinweis": hinweis, "gruende": gruende, "werte": werte,
            "faeden": min(4, kerne) if stark else 1, "kandidaten": 60 if stark else 25,
            "reranker_erlaubt": stark,
            "aufbau": {"faeden": min(4, kerne) if stark else 1, "heap_mb": 128 if stark else 40,
                       "pause_ms": 0 if stark else 5}}


_fest = {}


def festlegen(name):
    """Baustein leistungsmodus aus: fester Modus ohne Abfrage des Systems (DOKUMENTENSUCHE_MODUS hat Vorrang)."""
    if _fest.get("modus", "") != name:
        _fest["modus"] = name
        _letzter.clear()


def einstellen(konfig):
    """Baustein leistungsmodus aus der Konfiguration übernehmen."""
    festlegen("" if konfig.an("leistungsmodus") else SPARSAM)


def modus(neu=False):
    """Zwischengespeicherter Modus (30 s), damit nicht jede Anfrage das System befragt."""
    jetzt = time.monotonic()
    vorgabe = os.environ.get("DOKUMENTENSUCHE_MODUS", "") or _fest.get("modus", "")
    if neu or not _letzter or jetzt - _letzter["zeit"] > ZWISCHENSPEICHER_S or _letzter["vorgabe"] != vorgabe:
        _letzter.update(zeit=jetzt, vorgabe=vorgabe, wert=ermitteln(fest=_fest.get("modus", "")))
    return _letzter["wert"]
