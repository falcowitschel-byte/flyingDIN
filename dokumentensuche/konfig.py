# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Konfiguration (dokumentensuche.toml) und Datenordner (~/.dokumentensuche, Rechte 700).

Suchreihenfolge der Konfiguration: DOKUMENTENSUCHE_KONFIG, <Datenordner>/dokumentensuche.toml.
Datenordner: DOKUMENTENSUCHE_HOME oder ~/.dokumentensuche. Liegt er (oder eine Schlüsseldatei) in einem
synchronisierten Ordner (DOKUMENTENSUCHE_GESPERRT oder [allgemein] synchronisierte_ordner), gibt es einen Hinweis
mit Bestätigung, aber keine Sperre.
"""
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

ARTEN = ("ordner", "paperless", "normen")
KLASSEN = ("privat", "oeffentlich")
# Endungen, deren Text gelesen wird; alles andere (außer Ausschluss) nur über Dateiname und Ordnerpfad
TEXT_ENDUNGEN = ("pdf", "docx", "docm", "xlsx", "xlsm", "pptx", "eml", "txt", "md", "csv", "tsv", "vtt", "srt",
                 "html", "htm")
# Code, Programme, Systemdateien, Maschinendaten: gar nicht aufnehmen
AUSSCHLUSS_ENDUNGEN = ("py", "pyc", "pyo", "js", "mjs", "cjs", "ts", "tsx", "jsx", "css", "scss", "less", "map",
                       "sh", "bash", "ps1", "psm1", "bat", "cmd", "exe", "dll", "so", "dylib", "msi", "bin", "o",
                       "a", "obj", "class", "jar", "lnk", "tmp", "ini", "db", "sqlite", "sqlite3", "lock", "log",
                       "json", "jsonl", "pkl", "npy", "npz", "onnx", "pt", "whl", "ds_store", "crdownload", "part")
SYNCHRON_VARIABLE = "DOKUMENTENSUCHE_GESPERRT"  # synchronisierte Ordner, mit os.pathsep getrennt
SYNCHRON_DATEI = "synchron_bestaetigt.txt"


class KonfigFehler(ValueError):
    """Fehler in der Konfiguration."""


@dataclass
class Sammlung:
    name: str
    art: str
    pfade: list = field(default_factory=list)
    klasse: str = "privat"
    klassen: dict = field(default_factory=dict)  # Unterordner (relativ, mit /) -> Klasse
    ausschluss_ordner: list = field(default_factory=list)  # relativ zum Sammlungspfad, mit /
    aktenverzeichnis: dict = field(default_factory=dict)  # datei, ordner_spalte, nummer_spalte, felder, trennzeichen
    korrekturen: str = ""  # CSV mit Korrekturen der Erkennung (siehe metadaten.korrekturen_laden)
    url: str = ""
    token_datei: str = ""
    ordner: str = ""  # normen: Projektordner der Normensuche
    abschnitt_zeichen: int = 0  # 0 = Vorgabe aus [allgemein]
    ki: str = "lokal"  # Text an eine KI: aus, lokal (nur Modelle auf diesem Rechner) oder online
    ki_bestaetigt: bool = False  # Hinweis zu online gelesen und bestätigt (alternativ `ki zustimmen`)

    def klasse_fuer(self, rel):
        """Klasse einer Datei: längster passender Unterordner aus klassen, sonst Sammlungsklasse."""
        teile = PurePosixPath(rel).parts
        beste, laenge = self.klasse, -1
        for ordner, klasse in self.klassen.items():
            praefix = PurePosixPath(ordner).parts
            if teile[:len(praefix)] == praefix and len(praefix) > laenge:
                beste, laenge = klasse, len(praefix)
        return beste

    def ausgeschlossen(self, rel):
        teile = PurePosixPath(rel).parts
        return any(teile[:len(PurePosixPath(o).parts)] == PurePosixPath(o).parts for o in self.ausschluss_ordner)


# Bausteine und Vorgaben. Was abgeschaltet ist, wird weder berechnet noch geladen.
BAUSTEINE = {
    "normen": True,              # Dokumentart, Nummer, Ausgabe und Stand von Normen und Regelwerken
    "verknuepfungen": True,      # Ausgaben, Beiblätter, Verweise zwischen Dokumenten, Vorausschau
    "vervollstaendigung": True,  # Nummernregister und Vorschläge beim Tippen
    "leistungsmodus": True,      # Modus nach Netzteil, Speicher und Kernen; aus = immer sparsam
    "synonyme": True,            # Synonymgruppen bei der Suche
    "reranker": True,            # Nachsortierung, nur wenn installiert und Modell vorhanden
    "ocr": False,                # Texterkennung mit Tesseract (muss installiert sein)
    "ki": True,                  # eigene KI, nur wenn zusätzlich ki_url gesetzt ist
}


@dataclass
class Konfig:
    sammlungen: list
    datenordner: Path
    max_datei_mb: float = 64.0
    max_zeichen: int = 400_000
    abschnitt_zeichen: int = 1500
    profil_gewicht: float = 2.0
    pruefen_minuten: int = 10
    text_endungen: tuple = TEXT_ENDUNGEN
    ausschluss_endungen: tuple = AUSSCHLUSS_ENDUNGEN
    nummernmuster: dict = field(default_factory=dict)
    reranker_ordner: str = ""
    teilwoerter: str = ""  # eigene Teilwortliste (leer = mitgelieferte Liste), Änderung erst nach aufbauen --neu
    synonyme: str = ""  # zusätzliche Synonymdatei (eine Gruppe je Zeile, Begriffe mit ; getrennt)
    ocr: bool = False  # Tesseract für Scans ohne Textebene, nur wenn installiert
    ki_url: str = ""  # OpenAI-kompatibler Endpunkt (…/v1), leer = KI aus
    ki_modell: str = ""
    ki_schluessel_datei: str = ""  # Schlüssel aus einer Datei außerhalb des Pakets …
    ki_schluessel_variable: str = "DOKUMENTENSUCHE_KI_SCHLUESSEL"  # … oder aus dieser Umgebungsvariable
    ki_api: str = "auto"  # openai (/chat/completions), anthropic (/messages) oder auto (nach Adresse)
    ki_parameter: dict = field(default_factory=dict)  # zusätzliche Felder der Anfrage, z. B. {think = false}
    ki_begriffe: bool = True  # KI-Begriffe (ki/begriffe.jsonl) beim Aufbau ins Profil übernehmen
    ki_anfragen_online: bool = False  # eigene Suchanfragen (Vorschläge, Synonyme) auch an eine Online-KI
    suchprotokoll: bool = False  # schwache Suchanfragen lokal merken (für Synonymvorschläge), Vorgabe aus
    nachfuehren: bool = True  # Oberfläche prüft regelmäßig auf Änderungen
    bausteine: dict = field(default_factory=lambda: dict(BAUSTEINE))
    adresse: str = "127.0.0.1"  # Bind-Adresse für Weboberfläche und MCP über HTTP
    hosts: tuple = ()  # erlaubte Host-Namen bei einer anderen Adresse (leer = jeder)
    web_port: int = 8765
    mcp_port: int = 8766
    synchronisiert: tuple = ()  # Ordner, die mit anderen Rechnern oder einer Cloud abgeglichen werden
    synchron_bestaetigt: bool = False  # Hinweise zu synchronisierten Ordnern gelesen (alternativ `aufbauen --ja`)
    quelle: str = ""

    def synchron_hinweise(self):
        """Hinweise, wenn Datenordner oder Schlüsseldateien in synchronisierten Ordnern liegen (keine Sperre)."""
        aus = []
        if im_ordner(self.datenordner, self.synchronisiert):
            aus.append(f"Datenordner {self.datenordner} liegt in einem synchronisierten Ordner; Index und Auszüge "
                       "werden dann mit abgeglichen.")
        dateien = [("ki_schluessel_datei", self.ki_schluessel_datei)]
        dateien += [(f"token_datei der Sammlung {s.name}", s.token_datei) for s in self.sammlungen if s.token_datei]
        for was, datei in dateien:
            if datei and im_ordner(datei, self.synchronisiert):
                aus.append(f"{was} liegt in einem synchronisierten Ordner.")
        if self.ki_schluessel_datei and im_ordner(self.ki_schluessel_datei, [Path(__file__).resolve().parent]):
            aus.append("ki_schluessel_datei liegt im Programmordner und würde beim Weitergeben mitkopiert.")
        return aus

    def synchron_ok(self):
        """Bestätigt in der Konfiguration oder für genau diese Hinweise im Datenordner."""
        datei = self.datenordner / SYNCHRON_DATEI
        return self.synchron_bestaetigt or (datei.is_file() and
                                             datei.read_text(encoding="utf-8") == "\n".join(self.synchron_hinweise()))

    def synchron_merken(self):
        (self.datenordner / SYNCHRON_DATEI).write_text("\n".join(self.synchron_hinweise()), encoding="utf-8")

    def an(self, baustein):
        """Ist der Baustein eingeschaltet? (ocr und ki zusätzlich über ocr bzw. ki_url)"""
        if baustein == "ocr":
            return self.ocr
        if baustein == "ki":
            return bool(self.ki_url) and self.bausteine.get("ki", True)  # ki = false leert ki_url beim Laden
        return self.bausteine.get(baustein, BAUSTEINE[baustein])

    def sammlung(self, name):
        for s in self.sammlungen:
            if s.name == name:
                return s
        raise KonfigFehler(f"Sammlung unbekannt: {name}")


def synchronisierte_ordner(umgebung=None, weitere=()):
    """Ordner aus DOKUMENTENSUCHE_GESPERRT (mit os.pathsep getrennt) und aus der Konfiguration; Vorgabe keine."""
    umgebung = os.environ if umgebung is None else umgebung
    roh = [*umgebung.get(SYNCHRON_VARIABLE, "").split(os.pathsep), *weitere]
    return tuple(Path(p).expanduser().resolve() for p in roh if str(p).strip())


def im_ordner(pfad, ordner):
    pfad = Path(pfad).expanduser().resolve()
    return any(pfad == g or g in pfad.parents for g in ordner)


def datenordner(umgebung=None):
    """Datenordner anlegen (700) und zurückgeben."""
    umgebung = os.environ if umgebung is None else umgebung
    ordner = Path(umgebung.get("DOKUMENTENSUCHE_HOME") or Path.home() / ".dokumentensuche").expanduser()
    ordner.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        ordner.chmod(0o700)
    return ordner


def _akten(roh, name):
    if not roh:
        return {}
    if not roh.get("datei"):
        raise KonfigFehler(f"Sammlung {name}: aktenverzeichnis.datei fehlt")
    return {"datei": str(Path(roh["datei"]).expanduser()), "ordner_spalte": roh.get("ordner_spalte", "Ordnerpfad"),
            "nummer_spalte": roh.get("nummer_spalte", ""), "felder": list(roh.get("felder", [])),
            "trennzeichen": roh.get("trennzeichen", ";")}


def _art_pruefen(roh, name, art, pfade, token):
    if art == "ordner" and not pfade:
        raise KonfigFehler(f"Sammlung {name}: pfade fehlt")
    if art == "paperless":
        if not roh.get("url", "").startswith(("http://", "https://")):
            raise KonfigFehler(f"Sammlung {name}: url mit http:// oder https:// angeben")
        if not token:
            raise KonfigFehler(f"Sammlung {name}: token_datei angeben (Datei mit dem API-Token)")
    if art == "normen" and not roh.get("ordner"):
        raise KonfigFehler(f"Sammlung {name}: ordner der Normensuche angeben")


KI_STUFEN = ("aus", "lokal", "online")


def _ki_stufe(roh, name):
    if "ki" in roh:
        stufe = str(roh["ki"]).strip().lower()
    elif "ki_erlaubt" in roh:  # ältere Schreibweise: true = online nach Bestätigung, false = aus
        stufe = "online" if roh["ki_erlaubt"] else "aus"
    else:
        stufe = "lokal"
    if stufe not in KI_STUFEN:
        raise KonfigFehler(f"Sammlung {name}: ki muss aus, lokal oder online sein")
    return stufe


def _sammlung(roh, nr):
    name = str(roh.get("name") or "").strip()
    art = roh.get("art", "ordner")
    if not name or not name.replace("-", "").replace("_", "").isalnum():
        raise KonfigFehler(f"Sammlung {nr}: name fehlt oder enthält Sonderzeichen")
    if art not in ARTEN:
        raise KonfigFehler(f"Sammlung {name}: art muss {', '.join(ARTEN)} sein")
    klassen = {str(k).strip("/"): v for k, v in (roh.get("klassen") or {}).items()}
    if any(k not in KLASSEN for k in [roh.get("klasse", "privat"), *klassen.values()]):
        raise KonfigFehler(f"Sammlung {name}: klasse muss privat oder oeffentlich sein")
    pfade = [str(Path(p).expanduser()) for p in roh.get("pfade", [])]
    token = str(roh.get("token_datei", ""))
    _art_pruefen(roh, name, art, pfade, token)
    korrekturen = str(Path(roh["korrekturen"]).expanduser()) if roh.get("korrekturen") else ""
    return Sammlung(name=name, art=art, pfade=pfade, klasse=roh.get("klasse", "privat"), klassen=klassen,
                    ausschluss_ordner=[str(o).strip("/") for o in roh.get("ausschluss_ordner", [])],
                    aktenverzeichnis=_akten(roh.get("aktenverzeichnis"), name),
                    korrekturen=korrekturen,
                    url=roh.get("url", "").rstrip("/"), token_datei=str(Path(token).expanduser()) if token else "",
                    ordner=str(roh.get("ordner", "")),
                    abschnitt_zeichen=max(0, int(roh.get("abschnitt_zeichen", 0))),
                    ki=_ki_stufe(roh, name), ki_bestaetigt=bool(roh.get("ki_bestaetigt", False)))


def _pfad(wert):
    return str(Path(wert).expanduser()) if wert else ""


def _ki_url(url):
    if url and not re.match(r"^https?://[^/\s]+", url):
        raise KonfigFehler("ki_url mit http:// oder https:// angeben, z. B. http://127.0.0.1:11434/v1")
    return url.rstrip("/")


def _ki_api(api):
    api = str(api).strip().lower()
    if api not in ("auto", "openai", "anthropic"):
        raise KonfigFehler("ki_api muss auto, openai oder anthropic sein")
    return api


def _bausteine(roh, allgemein):
    aus = dict(BAUSTEINE)
    if "ocr" in allgemein:  # auch unter [allgemein] erlaubt
        aus["ocr"] = allgemein["ocr"]
    for name, wert in roh.items():
        if name not in BAUSTEINE:
            raise KonfigFehler(f"[bausteine]: {name} unbekannt (möglich: {', '.join(BAUSTEINE)})")
        aus[name] = wert
    for name, wert in aus.items():
        if not isinstance(wert, bool):
            raise KonfigFehler(f"[bausteine]: {name} = true oder false")
    return aus


def aus_text(text, ordner, quelle="", umgebung=None):
    roh = tomllib.loads(text)
    allgemein = roh.get("allgemein", {})
    sammlungen = [_sammlung(s, i) for i, s in enumerate(roh.get("sammlung", []), 1)]
    if len({s.name for s in sammlungen}) != len(sammlungen):
        raise KonfigFehler("Sammlungsnamen doppelt")
    bausteine = _bausteine(roh.get("bausteine", {}), allgemein)
    netz = roh.get("server", {})

    def endungen(schluessel, vorgabe):
        return tuple(e.lower().lstrip(".") for e in allgemein.get(schluessel, vorgabe))
    return Konfig(
        sammlungen=sammlungen, datenordner=ordner,
        max_datei_mb=float(allgemein.get("max_datei_mb", 64)),
        max_zeichen=int(allgemein.get("max_zeichen", 400_000)),
        abschnitt_zeichen=max(300, int(allgemein.get("abschnitt_zeichen", 1500))),
        profil_gewicht=float(allgemein.get("profil_gewicht", 2.0)),
        pruefen_minuten=int(allgemein.get("pruefen_minuten", 10)),
        text_endungen=endungen("text_endungen", TEXT_ENDUNGEN),
        ausschluss_endungen=endungen("ausschluss_endungen", AUSSCHLUSS_ENDUNGEN),
        nummernmuster=dict(roh.get("nummern", {}).get("muster", {})),
        reranker_ordner=_pfad(allgemein.get("reranker_ordner")),
        synonyme=_pfad(allgemein.get("synonyme")),
        teilwoerter=_pfad(allgemein.get("teilwoerter")),
        ocr=bausteine["ocr"], bausteine=bausteine,
        adresse=str(netz.get("adresse", "127.0.0.1")).strip() or "127.0.0.1",
        hosts=tuple(str(h).strip() for h in netz.get("hosts", []) if str(h).strip()),
        web_port=int(netz.get("web_port", 8765)), mcp_port=int(netz.get("mcp_port", 8766)),
        ki_url=_ki_url(allgemein.get("ki_url", "")) if bausteine["ki"] else "", ki_modell=str(allgemein.get("ki_modell", "")),
        ki_schluessel_datei=_pfad(allgemein.get("ki_schluessel_datei")),
        ki_schluessel_variable=str(allgemein.get("ki_schluessel_variable") or "DOKUMENTENSUCHE_KI_SCHLUESSEL"),
        ki_api=_ki_api(allgemein.get("ki_api", "auto")),
        ki_parameter=dict(allgemein.get("ki_parameter", {})),
        ki_begriffe=bool(allgemein.get("ki_begriffe", True)),
        ki_anfragen_online=bool(allgemein.get("ki_anfragen_online", False)),
        suchprotokoll=bool(allgemein.get("suchprotokoll", False)),
        nachfuehren=bool(allgemein.get("nachfuehren", True)),
        synchronisiert=synchronisierte_ordner(umgebung, allgemein.get("synchronisierte_ordner", [])),
        synchron_bestaetigt=bool(allgemein.get("synchron_bestaetigt", False)),
        quelle=quelle)


def laden(pfad=None, umgebung=None):
    umgebung = os.environ if umgebung is None else umgebung
    ordner = datenordner(umgebung)
    pfad = Path(pfad or umgebung.get("DOKUMENTENSUCHE_KONFIG") or ordner / "dokumentensuche.toml").expanduser()
    if not pfad.exists():
        raise KonfigFehler(f"Konfiguration fehlt: {pfad} (Vorlage: dokumentensuche.beispiel.toml)")
    return aus_text(pfad.read_text(encoding="utf-8"), ordner, str(pfad), umgebung)
