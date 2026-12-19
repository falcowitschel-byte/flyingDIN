# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Dokumentart und Metadaten ohne KI: aus Dateiname, Ordnerkette und erster Seite.

Dokumentarten: Norm, Entwurf, Beiblatt, Berichtigung, Änderung (Normen und Regelwerke), Gesetz/Verordnung,
Verwaltungsvorschrift, Förderrichtlinie, Merkblatt, Formular, Akte, Dokument. Bei Gesetzen, Verwaltungsvorschriften und
anderen Dokumenten gilt als Ausgabe vorrangig der „Stand“ bzw. „zuletzt geändert“, nicht das Datum der Erstfassung. Erkennungsfehler lassen sich je Sammlung mit einer
Korrekturdatei (CSV) überschreiben, siehe korrekturen_laden().
"""
import csv
import re
from pathlib import PurePosixPath

AENDERUNG = "Änderung"
NORM_ARTEN = ("Norm", "Entwurf", "Beiblatt", "Berichtigung", AENDERUNG, "Fachbeitrag")
ZUGEHOERIG = ("Beiblatt", "Berichtigung", AENDERUNG, "Fachbeitrag")
BEG_TEILE = BEG_EM, BEG_WG, BEG_NWG = ("BEG EM", "BEG WG", "BEG NWG")
REIHE = (r"(?:E\s+)?(?:DIN(?:[\s_/-]+(?:CEN|TS|SPEC|VDE|IEC))?(?:[\s_-]+TS)?(?:[\s_]+EN)?(?:[\s_]+ISO)?"
         r"(?:[\s_/-]+(?:IEC|TR|TS))?(?:[\s_]+V)?"
         r"|DIN-?TS|DIN-Fachbericht|VDI(?:[\s_-]+(?:EE|WTA|MT))?(?:[\s_]+WTA)?|EN(?:[\s_]+ISO)?|ISO(?:[\s_/-]+(?:IEC|TR|TS))?"
         r"|DVGW[\s_]+[GW]|DWA-?[\s_]?[AM]|ATV(?:-DVWK)?[\s_-]?[AM]|VDE|TGL|ÖNORM|SIA|ASR|TRGS|TRBS|TRWI|AMEV"
         r"|RAL[\s_-]?GZ|RAL)")
NORMNAME = re.compile(
    rf"(?<![A-Za-z])({REIHE})[\s_-]*(\d{{2,5}})"
    r"(?:(?:\s*[-_]\s*|\s*-?T)(\d{1,3}(?!\d)(?:-\d{1,3}(?![\d.]))?)(?![.]\d)|\s+(\d{1,3})(?=\s|$)"
    r"|[\s_]+(?:Blatt|Teil|T)[\s_]*(\d{1,3}(?:\.\d{1,2})?))?",
    re.I)
AUSGABE_NAME = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.](0[1-9]|1[0-2])(?:[-_.]\d{2})?(?!\d)")
JAHR_NAME = re.compile(r"(?<![\d-])((?:19|20)\d{2})(?![\d-])")
MONATE = {"januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6,
          "juli": 7, "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12}
MONAT_JAHR = re.compile(r"\b(" + "|".join(MONATE) + r")\s+((?:19|20)\d{2})\b", re.I)
_MONAT = "(" + "|".join(MONATE) + ")"
_DATUM_LANG = rf"(?:\d{{1,2}}\.\s*)?{_MONAT}\s+((?:19|20)\d{{2}})"  # 13. November 2026, November 2026
_DATUM_ZAHL = r"(?:\d{1,2}\.\s*)?(\d{1,2})[./]\s*((?:19|20)\d{2})"  # 31.12.2024, 01/2024
# „Stand 13. November 2026“, „Stand: 01/2024“, „nach dem Stand zum 31. Dezember 2025“, „zuletzt … geändert … vom …“
STAND = re.compile(rf"\bStand(?:\s+(?:vom|zum|per))?\s*:?\s*(?:{_DATUM_LANG}|{_DATUM_ZAHL})"
                   rf"|zuletzt\s+(?:durch|geändert|ergänzt)[^.;]{{0,250}}?\bvom\s+{_DATUM_LANG}", re.I)
PARAGRAF = re.compile(r"(?m)^\s*§\s*\d+[a-z]?\b")
# Kurznamen von Gesetzen, Verordnungen und Förderrichtlinien: Kurzname -> Schreibweisen im Text/Dateinamen
GESETZE = {
    "GEG": ("GEG", "Gebäudeenergiegesetz", "Gebaeudeenergiegesetz"),
    "GModG": ("GModG", "Gebäudemodernisierungsgesetz", "Gebaeudemodernisierungsgesetz"),
    "EnEV": ("EnEV", "Energieeinsparverordnung"),
    "EnEG": ("EnEG", "Energieeinsparungsgesetz"),
    "EEWärmeG": ("EEWärmeG", "EEWaermeG", "Erneuerbare-Energien-Wärmegesetz"),
    "WSchV": ("WSchV", "WaermeschutzV", "Wärmeschutzverordnung", "WärmeschutzV"),
    "HeizkostenV": ("HeizkostenV", "Heizkostenverordnung"),
    "UStAE": ("UStAE", "Umsatzsteuer-Anwendungserlass"),
    "UStG": ("UStG", "Umsatzsteuergesetz"),
    BEG_EM: (BEG_EM, "BEG-EM", "BEG_EM", "Einzelmaßnahmen"),
    BEG_WG: (BEG_WG, "BEG-WG", "BEG_WG", "Wohngebäude"),
    BEG_NWG: (BEG_NWG, "BEG-NWG", "BEG_NWG", "Nichtwohngebäude"),
    "BEG": ("BEG", "Bundesförderung für effiziente Gebäude"),
    "BauGB": ("BauGB", "Baugesetzbuch"),
    "BauNVO": ("BauNVO", "Baunutzungsverordnung"),
    "HOAI": ("HOAI",),
    "BGB": ("BGB", "Bürgerliches Gesetzbuch"),
    "ZPO": ("ZPO", "Zivilprozessordnung"),
    "JVEG": ("JVEG",),
    "SächsBO": ("SächsBO", "Sächsische Bauordnung"),
    "MBO": ("MBO", "Musterbauordnung"),
}
_GESETZ_RE = {k: re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(s) for s in v) + r")(?![\w-])", re.I)
              for k, v in GESETZE.items() if k not in BEG_TEILE}
_BEG_TEIL = re.compile(r"BEG[\s_-]?(EM|WG|NWG)\b", re.I)


def _klar(name):
    return re.sub(r"\s+", " ", name.replace("_", " ")).strip()


def _reihe(roh):
    reihe = re.sub(r"[\s_]+", " ", roh.upper()).strip()
    reihe = reihe.replace("DIN-TS", "DIN/TS").replace("DIN TS", "DIN/TS").replace("DIN-SPEC", "DIN SPEC")
    reihe = re.sub(r"^E ", "", reihe)
    reihe = re.sub(r"^VDI[ -](EE|MT)", r"VDI-\1", reihe).replace("DWA ", "DWA-")
    reihe = re.sub(r"^DWA-?([AM])$", r"DWA-\1", reihe)
    return reihe


def norm_aus_text(text):
    """Erste Normbezeichnung im Text: (reihe, kern, teil) oder None."""
    m = NORMNAME.search(text)
    if not m:
        return None
    return _reihe(m.group(1)), str(int(m.group(2))), (m.group(3) or m.group(4) or m.group(5) or "").strip()


def _zusatz(name):
    """Zusatz und Dokumentart aus dem Namen (Beiblatt n, Berichtigung n, An, Entwurf)."""
    if m := re.search(r"Beiblatt\s*(\d{0,2})(?!\d)", name, re.I):
        return ("Beiblatt " + m.group(1)).strip(), "Beiblatt"
    if m := re.search(r"Berichtigung\s*(\d{1,2}(?!\d))?|\bBer\.?\s+(\d{1,2})(?!\d)", name, re.I):
        return ("Berichtigung " + (m.group(1) or m.group(2) or "")).strip(), "Berichtigung"
    if m := re.search(r"(?<![A-Za-z])(A\d{1,3})(?![\d])", name):
        return m.group(1), AENDERUNG
    if re.search(r"Änderung|Aenderung", name, re.I):
        return AENDERUNG, AENDERUNG
    if re.search(r"Entwurf|Entwuerfe|Entwürfe|(?<![a-z])E[\s_]+DIN", name, re.I):
        return "", "Entwurf"
    return "", "Norm"


def stand_aus_text(text):
    """Neuester „Stand“ bzw. „zuletzt geändert“ im Text als JJJJ-MM, sonst ""."""
    daten = []
    for m in STAND.finditer(text):
        monat_name, jahr_lang, monat_zahl, jahr_zahl, monat_z, jahr_z = m.groups()
        if monat_name or monat_z:
            name = (monat_name or monat_z).lower()
            daten.append(f"{jahr_lang or jahr_z}-{MONATE[name]:02d}")
        elif monat_zahl and 1 <= int(monat_zahl) <= 12:
            daten.append(f"{jahr_zahl}-{int(monat_zahl):02d}")
    return max(daten, default="")


def _ausgabe(name, erste_seite, kern, kopfzeilen=""):
    """Ausgabe JJJJ-MM: Dateiname, Kopfzeile der Folgeseiten (DIN 1946-6:2009-05), Deckblatt (Mai 2009).
    Ohne Normnummer zählt vor dem Deckblattdatum der Stand („Stand 13. November 2026“, „zuletzt geändert …“)."""
    if m := AUSGABE_NAME.search(name):
        return f"{m.group(1)}-{m.group(2)}", "Dateiname"
    if not kern and (stand := stand_aus_text(erste_seite[:3000])):
        return stand, "Stand"
    eigene = re.compile(rf"(?<!\d){kern}(?:-\d{{1,3}})?(?:\s*Beiblatt\s*\d*|\s*Berichtigung\s*\d*)?\s*:\s*"
                        r"((?:19|20)\d{2})-(0[1-9]|1[0-2])") if kern else None
    if eigene and (m := eigene.search(kopfzeilen)):
        return f"{m.group(1)}-{m.group(2)}", "Deckblatt"
    if m := MONAT_JAHR.search(erste_seite[:400]):
        return f"{m.group(2)}-{MONATE[m.group(1).lower()]:02d}", "Deckblatt"
    if eigene:
        for m in eigene.finditer(erste_seite):
            if "ersatz" not in erste_seite[max(0, m.start() - 40):m.start()].lower():
                return f"{m.group(1)}-{m.group(2)}", "Deckblatt"
    if m := JAHR_NAME.search(name):
        return m.group(1), "Dateiname"
    return "", ""


def _gesetz(name):
    if m := _BEG_TEIL.search(name):
        return "BEG " + m.group(1).upper()
    for kurz, regex in _GESETZE_RE_ITEMS:
        if regex.search(name):
            return kurz
    return ""


_GESETZE_RE_ITEMS = list(_GESETZ_RE.items())


def gesetzesverweise(text):
    """Kurznamen von Gesetzen/Richtlinien, die im Text genannt werden."""
    aus = {"BEG " + m.group(1).upper() for m in _BEG_TEIL.finditer(text)}
    aus.update(k for k, r in _GESETZE_RE_ITEMS if r.search(text))
    if aus & set(BEG_TEILE):
        aus.discard("BEG")
    return aus


def _sonstige_art(name, text):
    klein = name.lower()
    if re.search(r"richtlinie|\brili\b", klein) and re.search(
            r"förder|foerder|beg", klein + " " + text[:3000].lower()):
        return "Förderrichtlinie"
    if re.search(r"merkblatt|infoblatt|informationsblatt|faq|leitfaden|hinweise|übersicht|uebersicht", klein):
        return "Merkblatt"
    if re.search(r"formular|antrag|erklärung|erklaerung|bestätigung|bestaetigung|vordruck", klein):
        return "Formular"
    if re.search(r"Förderrichtlinie|Richtlinie\s+(?:für\s+die|zur)\s+(?:Bundes)?[Ff]örderung", text[:1500]):
        return "Förderrichtlinie"
    if re.search(r"anwendungserlass|verwaltungsvorschrift|bmf[\s_-]?schreiben|\bustae\b", klein) or re.search(
            r"Verwaltungsvorschrift|Verwaltungsregelung|Anwendungserlass|Bundesministerium der Finanzen.{0,600}\bGZ\b",
            text[:3000], re.S):
        return "Verwaltungsvorschrift"
    if len(PARAGRAF.findall(text)) >= 5 or re.search(r"gesetz|verordnung|\bbanz\b|bgbl", klein):
        return "Gesetz/Verordnung"
    return ""


def _norm_finden(name, ordner):
    """-> (norm, quelle_name); „Blatt 30.pdf“ im Ordner „VDI 2067 …“: Ordner liefert Reihe und Nummer."""
    norm = norm_aus_text(name)
    if norm is not None:
        return norm, name
    for o in reversed(ordner):
        if (norm := norm_aus_text(o)) is not None:
            teil = re.search(r"(?:Blatt|Teil|T)\s*(\d{1,3}(?:\.\d{1,2})?)", name)
            if teil and not norm[2]:
                norm = (norm[0], norm[1], teil.group(1))
            return norm, o + " " + name
    return None, name


def _norm_art(art, name, quelle_name, ordner, erste_seite):
    if art != "Norm":
        return art
    if re.search(r"Entw(?:urf|uerfe|ürfe)", " ".join(ordner[-1:]), re.I):
        return "Entwurf"
    if re.search(r"(?<![\w-])(?:E\s+DIN|Entwurf)(?![\w-])|Einsprüche bis", erste_seite[:600]):
        return "Entwurf"
    if quelle_name != name and not re.search(r"(?:Blatt|Teil|T)\s*\d", name):
        return "Fachbeitrag"  # Nummer nur aus dem Ordner: Begleitdokument zur Norm
    return art


def _bezeichnung(reihe, kern, teil, zusatz):
    aus = f"{reihe} {kern}"
    if teil:
        aus += f" Blatt {teil}" if "." in teil else f"-{teil}"
    return aus + (f" {zusatz}" if zusatz else "")


def erkennen(rel, erste_seite="", text_anfang="", akte=False, kopfzeilen="", normen=True):
    """Metadaten eines Dokuments. rel: Pfad relativ zur Sammlung (mit /). normen=False: Baustein normen aus."""
    pfad = PurePosixPath(rel)
    name = _klar(pfad.stem)
    ordner = [_klar(o) for o in pfad.parts[:-1]]
    info = {"dokumentart": "Dokument", "bezeichnung": name, "nummer": "", "kern": "", "teil": "", "zusatz": "",
            "ausgabe": "", "ausgabe_quelle": "", "kurzname": ""}
    norm, quelle_name = _norm_finden(name, ordner) if normen else (None, name)
    if norm is not None and not akte:
        reihe, kern, teil = norm
        zusatz, art = _zusatz(quelle_name)
        ausgabe, quelle = _ausgabe(name, erste_seite, kern, kopfzeilen)
        info.update(dokumentart=_norm_art(art, name, quelle_name, ordner, erste_seite), nummer=f"{reihe} {kern}",
                    kern=kern, teil=teil, zusatz=zusatz, titel="", ausgabe=ausgabe, ausgabe_quelle=quelle,
                    bezeichnung=_bezeichnung(reihe, kern, teil, zusatz))
        return info
    if akte:
        info["dokumentart"] = "Akte"
    elif art := _sonstige_art(" ".join(ordner[-1:] + [name]), text_anfang):
        info["dokumentart"] = art
        info["kurzname"] = _gesetz(name) or _gesetz(" ".join(ordner[-1:]))
    ausgabe, quelle = _ausgabe(name, erste_seite if info["dokumentart"] != "Akte" else "", "")
    info.update(ausgabe=ausgabe, ausgabe_quelle=quelle)
    return info


# ---------------------------------------------------------------- Stand und Ausgabenkette

def kettenschluessel(m):
    """Dokumente derselben Norm (Nummer und Teil) oder desselben Gesetzes bilden eine Ausgabenkette."""
    if m.get("dokumentart") in NORM_ARTEN and m.get("kern"):
        return ("norm", m["kern"], m.get("teil") or "")
    if m.get("kurzname"):
        return ("gesetz", m["kurzname"], "")
    return None


def staende(dokumente):
    """{dok: stand}: neueste, ersetzt oder Entwurf. dokumente: Liste von Metadaten-dicts mit dok."""
    ketten = {}
    for m in dokumente:
        schluessel = kettenschluessel(m)
        if schluessel:
            ketten.setdefault(schluessel, []).append(m)
    stand = {}
    for glieder in ketten.values():
        haupt = [m for m in glieder if m["dokumentart"] not in ZUGEHOERIG + ("Entwurf",)]
        neueste = max((m.get("ausgabe") or "" for m in haupt), default="")
        for m in glieder:
            stand[m["dok"]] = _stand(m, neueste)
    return stand


def _stand(m, neueste):
    ausgabe = m.get("ausgabe") or ""
    if m["dokumentart"] == "Entwurf":
        return "ersetzt" if neueste and ausgabe and ausgabe < neueste else "Entwurf"
    if m["dokumentart"] in ZUGEHOERIG:
        return "zugehörig"
    return "ersetzt" if ausgabe and neueste and ausgabe < neueste[:len(ausgabe)] else "neueste"


# ---------------------------------------------------------------- Korrekturen

KORREKTUR_FELDER = ("dokumentart", "bezeichnung", "nummer", "kern", "teil", "zusatz", "ausgabe", "kurzname",
                    "stand", "titel")


def korrekturen_laden(pfad):
    """CSV (Semikolon) mit Spalte pfad (relativ zur Sammlung, mit /, Platzhalter * erlaubt) und beliebigen
    Spalten aus KORREKTUR_FELDER. Leere Zellen ändern nichts. Rückgabe [(muster, {feld: wert})]."""
    if not pfad:
        return []
    aus = []
    with open(pfad, encoding="utf-8-sig", newline="") as f:
        for zeile in csv.DictReader(f, delimiter=";"):
            muster = (zeile.get("pfad") or "").strip().strip("/")
            werte = {k: v.strip() for k, v in zeile.items() if k in KORREKTUR_FELDER and v and v.strip()}
            if muster and werte:
                aus.append((muster, werte))
    return aus


def korrigieren(rel, info, korrekturen):
    for muster, werte in korrekturen:
        if PurePosixPath(rel).match(muster) or rel == muster:
            info.update(werte)
            if "nummer" in werte and "kern" not in werte:
                info["kern"] = werte["nummer"].split()[-1]
    return info
