# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Textgewinnung ohne KI: PDF (pypdfium2), DOCX/XLSX/PPTX aus dem ZIP-XML, EML (email), TXT/MD/CSV, HTML.

Bilder und andere Dateien werden nur über Dateiname und Ordnerpfad gefunden; Scans und beschädigte PDF
liest ocr.py, wenn Tesseract bzw. pdftotext installiert und `ocr = true` gesetzt ist.
"""
import ctypes
import ctypes.util
import email
import os
import re
import sys
import time
import zipfile
from contextlib import closing
from dataclasses import dataclass, field
from email import policy
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import PurePosixPath
# Begründung nosec B405/nosemgrep: Office-XML wird über _xml() ohne DTD gelesen, damit ohne Entitäten
from xml.etree import ElementTree  # nosec B405 # nosemgrep

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
DC = "{http://purl.org/dc/elements/1.1/}"
GEKUERZT = "Text gekürzt"
DATEI_ENDUNGEN = (".doc", ".docx", ".xls", ".xlsx", ".pdf", ".indd", ".qxd")
ZIP_GLIED_MAX = 200 * 2**20  # Schutz vor ZIP-Bomben: größere Teile werden nicht entpackt
ZIP_STROM_MAX = 4 * 2**30  # Tabellenblätter werden gestreamt und an der Zeichengrenze abgebrochen
UEBERSCHRIFT = re.compile(r"^(heading|berschrift|title|titel|subtitle|untertitel)\s*\d*$", re.I)
DATUM_NAME = re.compile(r"^(\d{6}|\d{8})(?=[_\s.-])")
LEER = re.compile(r"[ \t\r\f\v ]+")
ZEILEN = re.compile(r"\n{3,}")  # Zeilen sind vorher gestutzt
# Gegliederte Überschrift am Zeilenanfang („4.14.1. Anwendungsbereich …“, „3.5. Sanktionsvorschriften“,
# „4.2.1 Allgemeines“), davor höchstens eine Seitenangabe. Mindestens zwei Gliederungsstufen, damit Randnummern
# und Aufzählungen nicht zählen; dreistellige Stufen hinter dem Punkt wären eher Beträge („1.000 Euro“).
KAPITEL = re.compile(r"^(?:Seite \d+(?: von \d+)?\s+)?(\d{1,3}[a-z]?(?:\.\d{1,2}[a-z]?){1,4}\.?)\s+"
                     r"([A-ZÄÖÜ][^\n]{2,110})$")
KAPITEL_ANFANG = 0.25  # Überschrift im ersten Viertel eines Abschnitts gilt schon für ihn
KAPITEL_MINDESTENS = 3  # so viele verschiedene Überschriften braucht ein gegliedertes Dokument


@dataclass
class Inhalt:
    seiten: list = field(default_factory=list)  # [(seite, text)], seite 0 = ohne Seitenangabe
    titel: str = ""
    ueberschriften: list = field(default_factory=list)
    datum: int = 0  # JJJJMMTT
    fehler: str = ""
    unlesbar: int = 0  # Seiten, die der Leser nicht laden konnte
    gekuerzt: str = ""  # Text an der Zeichengrenze abgeschnitten, z. B. „nach Seite 90 von 876“
    seitenzahl: int = 0  # Seiten laut Datei (PDF), auch wenn nicht alle gelesen wurden
    absender: str = ""  # E-Mail: Von

    def zeichen(self):
        return sum(len(t) for _, t in self.seiten)


class Zuviel(Exception):
    """Zeichengrenze erreicht."""


class _Sammler:
    def __init__(self, grenze):
        self.grenze, self.zahl = grenze, 0

    def zaehlen(self, text):
        self.zahl += len(text)
        if self.zahl > self.grenze:
            raise Zuviel


def zeichen_text(zahl):
    """400000 -> „400 000 Zeichen“ (für Hinweise)."""
    return f"{zahl:,} Zeichen".replace(",", " ")


def titel_brauchbar(titel):
    """Titel aus Dateieigenschaften nur, wenn er nach Titel aussieht (nicht „Datum:…“, „Microsoft Word - …“)."""
    titel = (titel or "").strip()
    if not 6 <= len(titel) <= 200 or len(titel.split()) < 2:
        return False
    if re.match(r"(?i)(datum|microsoft|untitled|unbenannt|dokument\d|document\d|titel|title)\b", titel):
        return False
    return not titel.lower().endswith(DATEI_ENDUNGEN)


def saeubern(text):
    text = LEER.sub(" ", text.replace("\r\n", "\n").replace("\x00", ""))
    return ZEILEN.sub("\n\n", "\n".join(z.strip() for z in text.split("\n"))).strip()


def datum_aus_name(name):
    """Datum aus Namen wie 261212_… (JJMMTT) oder 20261212_… (JJJJMMTT), sonst 0."""
    m = DATUM_NAME.match(name)
    if not m:
        return 0
    roh = m.group(1)
    wert = int("20" + roh if len(roh) == 6 else roh)
    jahr, monat, tag = wert // 10000, wert // 100 % 100, wert % 100
    return wert if 1990 <= jahr <= 2100 and 1 <= monat <= 12 and 1 <= tag <= 31 else 0


def datum_aus_zeit(sekunden):
    t = time.localtime(sekunden)
    return t.tm_year * 10000 + t.tm_mon * 100 + t.tm_mday


# ---------------------------------------------------------------- PDF

SEITEN_JE_OEFFNUNG = 16  # danach neu öffnen: pdfium gibt Schriften und Bilder erst beim Schließen frei


def _malloc_trim():
    if not sys.platform.startswith("linux"):
        return None
    try:
        return ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6").malloc_trim
    except (OSError, AttributeError):  # z. B. musl ohne malloc_trim
        return None


_TRIM = _malloc_trim()


def speicher_freigeben():
    """Freigegebenen Speicher an das System zurückgeben (glibc hält ihn sonst bis zum Prozessende)."""
    if _TRIM is not None:
        _TRIM(0)


def pdf_seiten(pfad, inhalt):
    """Seiten eines PDF als (Nummer, Seite). Öffnet das Dokument alle SEITEN_JE_OEFFNUNG Seiten neu, damit der
    Speicher auch bei großen Dokumenten klein bleibt. Unladbare Seiten zählt `inhalt.unlesbar`; ist das Dokument
    gar nicht zu öffnen, wirft der erste Schritt PdfiumError. Den Titel setzt die erste Öffnung."""
    import pypdfium2 as pdfium  # erst hier laden: spart Speicher, wenn keine PDF vorkommt
    start, zahl = 0, None
    while zahl is None or start < zahl:
        dok = pdfium.PdfDocument(str(pfad))
        try:
            if zahl is None:
                zahl = inhalt.seitenzahl = len(dok)
                inhalt.titel = (dok.get_metadata_dict().get("Title") or "").strip()
            yield from _seiten_von(dok, pdfium, inhalt, start, min(zahl, start + SEITEN_JE_OEFFNUNG))
        finally:
            dok.close()
            speicher_freigeben()
        start += SEITEN_JE_OEFFNUNG


def _seiten_von(dok, pdfium, inhalt, von, bis):
    for nr in range(von, bis):
        try:
            seite = dok[nr]
        except pdfium.PdfiumError:
            inhalt.unlesbar += 1  # beschädigte Seite: übrige Seiten trotzdem lesen
            continue
        try:
            yield nr + 1, seite
        finally:
            seite.close()


def _seitentext(seite, pdfium):
    try:
        textseite = seite.get_textpage()
    except pdfium.PdfiumError:
        return None
    try:
        return saeubern(textseite.get_text_bounded())
    finally:
        textseite.close()


def pdf(pfad, grenze):
    import pypdfium2 as pdfium
    inhalt, zahl = Inhalt(), 0
    try:
        with closing(pdf_seiten(pfad, inhalt)) as seiten:
            for nr, seite in seiten:
                text = _seitentext(seite, pdfium)
                if text is None:
                    inhalt.unlesbar += 1
                    continue
                inhalt.seiten.append((nr, text))
                zahl += len(text)
                if zahl > grenze:
                    inhalt.gekuerzt = f"nach Seite {nr} von {inhalt.seitenzahl}"
                    break
    except pdfium.PdfiumError as fehler:
        inhalt.fehler = f"PDF nicht lesbar: {fehler}"
        return inhalt
    if inhalt.unlesbar:
        inhalt.fehler = inhalt.fehler or f"{inhalt.unlesbar} Seiten nicht lesbar"
    return inhalt


# ---------------------------------------------------------------- Office (ZIP-XML)

_DTD = re.compile(rb"<!(?:DOCTYPE|ENTITY)")


def _ohne_dtd(daten):
    if _DTD.search(daten):
        raise ElementTree.ParseError("XML mit DTD wird nicht gelesen")


class _StromOhneDtd:
    """Lesestrom für iterparse, der wie _xml jede DTD ablehnt, ohne das Glied ganz in den Speicher zu laden."""

    def __init__(self, f):
        self.f = f
        self.rest = b""

    def read(self, n=-1):
        teil = self.f.read(n)
        _ohne_dtd(self.rest + teil)
        self.rest = teil[-8:]
        return teil


def _xml(f):
    """Wurzel eines XML-Glieds. Office-XML hat keine DTD; Dateien mit DOCTYPE oder ENTITY werden abgelehnt,
    so kann auch eine fremde Datei keine Entitäten definieren (XXE, Entitäten-Bomben)."""
    daten = f.read()
    _ohne_dtd(daten)
    # Begründung nosec B314/nosemgrep: DTD oben abgelehnt, das Glied ist durch _glied in der Größe begrenzt
    return ElementTree.fromstring(daten)  # nosec B314 # nosemgrep


def _glied(zip_datei, name, grenze=ZIP_GLIED_MAX):
    info = zip_datei.getinfo(name)
    if info.file_size > grenze:
        raise zipfile.BadZipFile(f"{name} zu groß")
    return zip_datei.open(info)


def _kern_titel(zip_datei):
    try:
        with _glied(zip_datei, "docProps/core.xml") as f:
            titel = _xml(f).find(f"{DC}title")
        return (titel.text or "").strip() if titel is not None else ""
    except (KeyError, ElementTree.ParseError):
        return ""


def _absatz(element):
    teile = []
    for e in element.iter():
        if e.tag == f"{W}t" and e.text:
            teile.append(e.text)
        elif e.tag == f"{W}tab":
            teile.append("\t")
        elif e.tag in (f"{W}br", f"{W}cr"):
            teile.append("\n")
    return "".join(teile)


def docx(pfad, grenze):
    inhalt, zeilen, zaehler = Inhalt(), [], _Sammler(grenze)
    with zipfile.ZipFile(pfad) as z:
        inhalt.titel = _kern_titel(z)
        try:
            with _glied(z, "word/document.xml") as f:
                tiefe = 0
                # Begründung nosec B314: Strom ohne DTD (_StromOhneDtd), damit ohne Entitäten
                for ereignis, e in ElementTree.iterparse(_StromOhneDtd(f), events=("start", "end")):  # nosec B314
                    if e.tag != f"{W}p":
                        continue
                    if ereignis == "start":
                        tiefe += 1
                        continue
                    tiefe -= 1
                    if tiefe:
                        continue  # verschachtelter Absatz (Textfeld) steckt im äußeren
                    text = _absatz(e)
                    stil = e.find(f"{W}pPr/{W}pStyle")
                    if stil is not None and UEBERSCHRIFT.match(stil.get(f"{W}val", "")) and text.strip():
                        inhalt.ueberschriften.append(text.strip())
                    zeilen.append(text)
                    zaehler.zaehlen(text)
                    e.clear()
        except Zuviel:
            inhalt.gekuerzt = f"nach {zeichen_text(grenze)}"
    inhalt.seiten.append((0, saeubern("\n".join(zeilen))))
    return inhalt


def _geteilte_texte(z):
    try:
        f = _glied(z, "xl/sharedStrings.xml")
    except KeyError:
        return []
    texte = []
    with f:
        wurzel = None
        # Begründung nosec B314: Strom ohne DTD (_StromOhneDtd), damit ohne Entitäten
        for ereignis, e in ElementTree.iterparse(_StromOhneDtd(f), events=("start", "end")):  # nosec B314
            if wurzel is None:
                wurzel = e
            if ereignis == "end" and e.tag == f"{S}si":
                texte.append("".join(t.text or "" for t in e.iter(f"{S}t")))
                wurzel.clear()  # gelesene Einträge nicht im Baum halten (Speicher bei großen Tabellen)
    return texte


def _blaetter(z):
    """[(Blattname, Pfad im ZIP)] in Arbeitsmappen-Reihenfolge."""
    with _glied(z, "xl/_rels/workbook.xml.rels") as f:
        wurzel = _xml(f)
        ziele = {r.get("Id"): r.get("Target") for r in wurzel.iter(f"{PR}Relationship")}
    with _glied(z, "xl/workbook.xml") as f:
        blaetter = _xml(f).iter(f"{S}sheet")
        aus = []
        for b in blaetter:
            ziel = ziele.get(b.get(f"{R}id"), "")
            pfad = ziel.lstrip("/") if ziel.startswith("/") else str(PurePosixPath("xl") / ziel)
            aus.append((b.get("name") or "", pfad))
    return aus


def _zelle(c, geteilt):
    art = c.get("t")
    if art == "inlineStr":
        return "".join(t.text or "" for t in c.iter(f"{S}t"))
    wert = c.find(f"{S}v")
    if wert is None or wert.text is None:
        return ""
    if art == "s":
        nr = int(wert.text)
        return geteilt[nr] if 0 <= nr < len(geteilt) else ""
    return wert.text


def _blatt_zeilen(f, geteilt, zeilen, zaehler):
    """Zeilen eines Blatts; gelesene Zeilen werden sofort aus dem Baum entfernt (Speicher)."""
    daten = None
    # Begründung nosec B314: Strom ohne DTD (_StromOhneDtd), damit ohne Entitäten
    for ereignis, e in ElementTree.iterparse(_StromOhneDtd(f), events=("start", "end")):  # nosec B314
        if ereignis == "start":
            if e.tag == f"{S}sheetData":
                daten = e
            continue
        if e.tag == f"{S}row":
            zeile = "\t".join(x for x in (_zelle(c, geteilt) for c in e.iter(f"{S}c")) if x)
            if daten is not None:
                daten.clear()
            else:
                e.clear()
            if zeile:
                zeilen.append(zeile)
                zaehler.zaehlen(zeile)


def xlsx(pfad, grenze):
    inhalt, zaehler, blatt = Inhalt(), _Sammler(grenze), ""
    with zipfile.ZipFile(pfad) as z:
        inhalt.titel = _kern_titel(z)
        geteilt = _geteilte_texte(z)
        try:
            for nr, (name, glied) in enumerate(_blaetter(z), 1):
                zeilen, blatt = [f"Blatt {name}"], name
                try:
                    with _glied(z, glied, ZIP_STROM_MAX) as f:
                        _blatt_zeilen(f, geteilt, zeilen, zaehler)
                finally:
                    inhalt.seiten.append((nr, saeubern("\n".join(zeilen))))
                    inhalt.ueberschriften.append(name)
        except Zuviel:
            inhalt.gekuerzt = f"nach {zeichen_text(grenze)} (Blatt {blatt})"
    return inhalt


def pptx(pfad, grenze):
    inhalt, zaehler = Inhalt(), _Sammler(grenze)
    with zipfile.ZipFile(pfad) as z:
        inhalt.titel = _kern_titel(z)
        folien = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda n: int(n[len("ppt/slides/slide"):-len(".xml")]))
        try:
            for nr, name in enumerate(folien, 1):
                with _glied(z, name) as f:
                    wurzel = _xml(f)
                absaetze = ["".join(t.text or "" for t in p.iter(f"{A}t")) for p in wurzel.iter(f"{A}p")]
                text = saeubern("\n".join(a for a in absaetze if a.strip()))
                if absaetze and absaetze[0].strip():
                    inhalt.ueberschriften.append(absaetze[0].strip()[:140])
                inhalt.seiten.append((nr, text))
                zaehler.zaehlen(text)
        except Zuviel:
            inhalt.gekuerzt = f"nach Folie {len(inhalt.seiten)} von {len(folien)}"
    return inhalt


# ---------------------------------------------------------------- E-Mail, Text, HTML

class _HtmlText(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.teile, self.titel, self.ueberschriften, self._still, self._tag = [], "", [], 0, ""

    def handle_starttag(self, tag, attrs):
        self._tag = tag
        if tag in ("script", "style", "noscript"):
            self._still += 1
        elif tag in self.BLOCK:
            self.teile.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._still:
            self._still -= 1
        self._tag = ""

    def handle_data(self, data):
        if self._still:
            return
        if self._tag == "title":
            self.titel += data.strip()
            return
        if self._tag in ("h1", "h2", "h3") and data.strip():
            self.ueberschriften.append(data.strip())
        self.teile.append(data)


def html_text(roh):
    leser = _HtmlText()
    leser.feed(roh)
    leser.close()
    return saeubern("".join(leser.teile)), leser.titel, leser.ueberschriften


def dekodieren(daten):
    for kodierung in ("utf-8-sig", "cp1252"):
        try:
            return daten.decode(kodierung)
        except UnicodeDecodeError:
            continue
    return daten.decode("latin-1")


def eml(pfad, grenze):
    with open(pfad, "rb") as f:
        nachricht = email.message_from_binary_file(f, policy=policy.default)
    inhalt = Inhalt(titel=str(nachricht.get("subject") or "").strip(), absender=str(nachricht.get("from") or "")[:200])
    try:
        inhalt.datum = datum_aus_zeit(parsedate_to_datetime(nachricht["date"]).timestamp()) if nachricht["date"] else 0
    except (TypeError, ValueError):
        inhalt.datum = 0
    koerper = nachricht.get_body(preferencelist=("plain", "html"))
    text = ""
    if koerper is not None:
        try:
            text = koerper.get_content()
        except (LookupError, ValueError):
            text = dekodieren(koerper.get_payload(decode=True) or b"")
        if koerper.get_content_subtype() == "html":
            text = html_text(text)[0]
    anhaenge = [a.get_filename() for a in nachricht.iter_attachments() if a.get_filename()]
    kopf = [f"Betreff: {inhalt.titel}", f"Von: {nachricht.get('from', '')}", f"An: {nachricht.get('to', '')}",
            f"Datum: {nachricht.get('date', '')}"]
    if anhaenge:
        kopf.append("Anhänge: " + "; ".join(anhaenge))
    if len(text) > grenze:
        inhalt.gekuerzt = f"nach {zeichen_text(grenze)}"
    inhalt.seiten.append((0, saeubern("\n".join(kopf) + "\n\n" + text[:grenze])))
    return inhalt


def _roh(pfad, grenze_bytes):
    """Bytes bis zur Grenze und ob die Datei länger ist."""
    with open(pfad, "rb") as f:
        groesse = os.fstat(f.fileno()).st_size
        daten = f.read(min(grenze_bytes, groesse) + 1)
    return daten[:grenze_bytes], len(daten) > grenze_bytes


def klartext(pfad, grenze):
    daten, mehr = _roh(pfad, grenze * 2)
    text = dekodieren(daten)
    inhalt = Inhalt(seiten=[(0, saeubern(text[:grenze]))])
    if mehr or len(text) > grenze:
        inhalt.gekuerzt = f"nach {zeichen_text(grenze)}"
    return inhalt


def html(pfad, grenze):
    daten, mehr = _roh(pfad, grenze * 4)
    text, titel, ueberschriften = html_text(dekodieren(daten))
    inhalt = Inhalt(seiten=[(0, text[:grenze])], titel=titel, ueberschriften=ueberschriften)
    if mehr or len(text) > grenze:
        inhalt.gekuerzt = f"nach {zeichen_text(grenze)}"
    return inhalt


LESER = {"pdf": pdf, "docx": docx, "docm": docx, "xlsx": xlsx, "xlsm": xlsx, "pptx": pptx, "eml": eml,
         "txt": klartext, "md": klartext, "csv": klartext, "tsv": klartext, "vtt": klartext, "srt": klartext,
         "html": html, "htm": html}


TABELLEN = ("xlsx", "xlsm", "csv", "tsv")
UNBEGRENZT = 2**62


def grenze_fuer(endung, max_zeichen, max_zeichen_tabelle=0):
    """Zeichengrenze einer Datei: max_zeichen (0 = ohne Grenze), für Tabellen zusätzlich max_zeichen_tabelle."""
    grenze = max_zeichen or UNBEGRENZT
    if endung in TABELLEN and max_zeichen_tabelle:
        grenze = min(grenze, max_zeichen_tabelle)
    return grenze


def lesen(pfad, endung, grenze):
    """Text einer Datei. Fehler beim Lesen landen in Inhalt.fehler, die Datei bleibt über den Namen findbar.
    Wird der Text an der Grenze abgeschnitten, steht das in Inhalt.gekuerzt."""
    leser = LESER.get(endung)
    if leser is None:
        return Inhalt()
    try:
        inhalt = leser(pfad, grenze)
    except (OSError, zipfile.BadZipFile, ElementTree.ParseError, ValueError, LookupError, RuntimeError) as fehler:
        return Inhalt(fehler=f"{type(fehler).__name__}: {fehler}"[:300])
    return inhalt


def ueberschrift(zeile):
    """Gegliederte Überschrift einer Zeile („4.14.1. Titel“) oder ''."""
    treffer = KAPITEL.match(zeile.strip())
    if not treffer or treffer.group(2).rstrip().endswith((",", ";", ":")) or "...." in treffer.group(2):
        return ""  # Satzteil oder Zeile eines Inhaltsverzeichnisses
    return f"{treffer.group(1)} {treffer.group(2).strip()}"


def _kapitel_im_abschnitt(text, aktuell):
    """-> (Kapitel dieses Abschnitts, geltende Überschrift an seinem Ende)."""
    eigenes, lage = aktuell, 0
    for zeile in (text or "").split("\n"):
        kopf = ueberschrift(zeile)
        if kopf:
            if not aktuell or lage <= len(text) * KAPITEL_ANFANG:
                eigenes = kopf if eigenes == aktuell else eigenes
            aktuell = kopf
        lage += len(zeile) + 1
    return eigenes, aktuell


def kapitel(texte):
    """Je Abschnitt (in Textreihenfolge) die geltende gegliederte Überschrift oder ''.

    Gilt bis zur nächsten Überschrift; steht eine im ersten Viertel eines Abschnitts, gilt sie schon für ihn.
    Hat ein Dokument weniger als KAPITEL_MINDESTENS verschiedene Überschriften, ist es nicht so gegliedert (etwa
    ein Schreiben, das nur einzelne Nummern anderer Texte zitiert): dann keine Kapitel."""
    aus, aktuell = [], ""
    for text in texte:
        eigenes, aktuell = _kapitel_im_abschnitt(text, aktuell)
        aus.append(eigenes)
    if len(set(aus) - {""}) < KAPITEL_MINDESTENS:
        return [""] * len(aus)
    return aus


def abschnitte(seiten, laenge):
    """Seiten in Abschnitte von etwa laenge Zeichen teilen (Schnitt an Absatz, Satz oder Wort)."""
    aus = []
    for seite, text in seiten:
        while len(text) > laenge * 1.3:
            schnitt = laenge  # Vorrang: Absatz, dann Satzende, dann Wortgrenze in der zweiten Hälfte
            for zeichen, plus in (("\n", 0), (". ", 1), (" ", 0)):
                lage = text.rfind(zeichen, laenge // 2, laenge)
                if lage > 0:
                    schnitt = lage + plus
                    break
            aus.append((seite, text[:schnitt].strip()))
            text = text[schnitt:].strip()
        if text or not aus:
            aus.append((seite, text))
    return aus
