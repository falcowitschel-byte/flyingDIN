# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Textgewinnung ohne KI: PDF (pypdfium2), DOCX/XLSX/PPTX aus dem ZIP-XML, EML (email), TXT/MD/CSV, HTML.

Bilder und andere Dateien werden nur über Dateiname und Ordnerpfad gefunden; Scans und beschädigte PDF
liest ocr.py, wenn Tesseract bzw. pdftotext installiert und `ocr = true` gesetzt ist.
"""
import ctypes
import ctypes.util
import email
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
from xml.etree import ElementTree  # nosec B405 # Office-XML aus eigenen Ablagen, keine externen Entitäten

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
DC = "{http://purl.org/dc/elements/1.1/}"
GEKUERZT = "Text gekürzt"
DATEI_ENDUNGEN = (".doc", ".docx", ".xls", ".xlsx", ".pdf", ".indd", ".qxd")
ZIP_GLIED_MAX = 200 * 2**20  # Schutz vor ZIP-Bomben: größere Teile werden nicht entpackt
UEBERSCHRIFT = re.compile(r"^(heading|berschrift|title|titel|subtitle|untertitel)\s*\d*$", re.I)
DATUM_NAME = re.compile(r"^(\d{6}|\d{8})(?=[_\s.-])")
LEER = re.compile(r"[ \t\r\f\v ]+")
ZEILEN = re.compile(r"\n{3,}")  # Zeilen sind vorher gestutzt


@dataclass
class Inhalt:
    seiten: list = field(default_factory=list)  # [(seite, text)], seite 0 = ohne Seitenangabe
    titel: str = ""
    ueberschriften: list = field(default_factory=list)
    datum: int = 0  # JJJJMMTT
    fehler: str = ""
    unlesbar: int = 0  # Seiten, die der Leser nicht laden konnte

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
                zahl = len(dok)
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
                    inhalt.fehler = f"{GEKUERZT} nach Seite {nr}"
                    break
    except pdfium.PdfiumError as fehler:
        inhalt.fehler = f"PDF nicht lesbar: {fehler}"
        return inhalt
    if inhalt.unlesbar:
        inhalt.fehler = inhalt.fehler or f"{inhalt.unlesbar} Seiten nicht lesbar"
    return inhalt


# ---------------------------------------------------------------- Office (ZIP-XML)

def _glied(zip_datei, name):
    info = zip_datei.getinfo(name)
    if info.file_size > ZIP_GLIED_MAX:
        raise zipfile.BadZipFile(f"{name} zu groß")
    return zip_datei.open(info)


def _kern_titel(zip_datei):
    try:
        with _glied(zip_datei, "docProps/core.xml") as f:
            titel = ElementTree.parse(f).find(f"{DC}title")  # nosec B314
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
                for ereignis, e in ElementTree.iterparse(f, events=("start", "end")):  # nosec B314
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
            inhalt.fehler = GEKUERZT
    inhalt.seiten.append((0, saeubern("\n".join(zeilen))))
    return inhalt


def _geteilte_texte(z):
    try:
        f = _glied(z, "xl/sharedStrings.xml")
    except KeyError:
        return []
    texte = []
    with f:
        for _, e in ElementTree.iterparse(f):  # nosec B314
            if e.tag == f"{S}si":
                texte.append("".join(t.text or "" for t in e.iter(f"{S}t")))
                e.clear()
    return texte


def _blaetter(z):
    """[(Blattname, Pfad im ZIP)] in Arbeitsmappen-Reihenfolge."""
    with _glied(z, "xl/_rels/workbook.xml.rels") as f:
        ziele = {r.get("Id"): r.get("Target") for r in ElementTree.parse(f).getroot().iter(f"{PR}Relationship")}  # nosec B314
    with _glied(z, "xl/workbook.xml") as f:
        blaetter = ElementTree.parse(f).getroot().iter(f"{S}sheet")  # nosec B314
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


def xlsx(pfad, grenze):
    inhalt, zaehler = Inhalt(), _Sammler(grenze)
    with zipfile.ZipFile(pfad) as z:
        inhalt.titel = _kern_titel(z)
        geteilt = _geteilte_texte(z)
        try:
            for nr, (name, glied) in enumerate(_blaetter(z), 1):
                zeilen = [f"Blatt {name}"]
                try:
                    with _glied(z, glied) as f:
                        for _, e in ElementTree.iterparse(f):  # nosec B314
                            if e.tag == f"{S}row":
                                zeile = "\t".join(x for x in (_zelle(c, geteilt) for c in e.iter(f"{S}c")) if x)
                                if zeile:
                                    zeilen.append(zeile)
                                    zaehler.zaehlen(zeile)
                                e.clear()
                finally:
                    inhalt.seiten.append((nr, saeubern("\n".join(zeilen))))
                    inhalt.ueberschriften.append(name)
        except Zuviel:
            inhalt.fehler = GEKUERZT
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
                    wurzel = ElementTree.parse(f).getroot()  # nosec B314
                absaetze = ["".join(t.text or "" for t in p.iter(f"{A}t")) for p in wurzel.iter(f"{A}p")]
                text = saeubern("\n".join(a for a in absaetze if a.strip()))
                if absaetze and absaetze[0].strip():
                    inhalt.ueberschriften.append(absaetze[0].strip()[:140])
                inhalt.seiten.append((nr, text))
                zaehler.zaehlen(text)
        except Zuviel:
            inhalt.fehler = GEKUERZT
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
    inhalt = Inhalt(titel=str(nachricht.get("subject") or "").strip())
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
    inhalt.seiten.append((0, saeubern("\n".join(kopf) + "\n\n" + text[:grenze])))
    return inhalt


def klartext(pfad, grenze):
    with open(pfad, "rb") as f:
        daten = f.read(grenze * 2)
    return Inhalt(seiten=[(0, saeubern(dekodieren(daten)[:grenze]))])


def html(pfad, grenze):
    with open(pfad, "rb") as f:
        text, titel, ueberschriften = html_text(dekodieren(f.read(grenze * 4)))
    return Inhalt(seiten=[(0, text[:grenze])], titel=titel, ueberschriften=ueberschriften)


LESER = {"pdf": pdf, "docx": docx, "docm": docx, "xlsx": xlsx, "xlsm": xlsx, "pptx": pptx, "eml": eml,
         "txt": klartext, "md": klartext, "csv": klartext, "tsv": klartext, "vtt": klartext, "srt": klartext,
         "html": html, "htm": html}


def lesen(pfad, endung, grenze):
    """Text einer Datei. Fehler beim Lesen landen in Inhalt.fehler, die Datei bleibt über den Namen findbar."""
    leser = LESER.get(endung)
    if leser is None:
        return Inhalt()
    try:
        inhalt = leser(pfad, grenze)
    except (OSError, zipfile.BadZipFile, ElementTree.ParseError, ValueError, LookupError, RuntimeError) as fehler:
        return Inhalt(fehler=f"{type(fehler).__name__}: {fehler}"[:300])
    return inhalt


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
