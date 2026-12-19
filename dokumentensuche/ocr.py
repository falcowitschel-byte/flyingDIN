# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Optionale Systemwerkzeuge für schwierige Dateien (nur wenn installiert und `ocr = true`).

- Tesseract: Text aus Scans ohne Textebene (PDF-Seiten werden mit pypdfium2 gerendert) und aus Bildern.
- pdftotext (Poppler): Ersatzleser für beschädigte PDF, deren Seiten pypdfium2 nicht laden kann.

Beide laufen lokal als Unterprozess, ohne Netz. Fehlt ein Werkzeug, bleibt die Datei über Namen und Pfad findbar.
"""
import os
import shutil
import subprocess  # nosec B404 # feste Programme, Argumente als Liste, keine Shell
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import islice

from .text import Inhalt, pdf_seiten, saeubern

AUFLOESUNG = 300  # dpi für die Texterkennung
SPRACHEN = "deu+eng"
SEITE_SEKUNDEN = 180
BILDER = ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp")
MIN_JE_SEITE = 50  # weniger Zeichen je Seite: als Scan behandeln
UMGEBUNG = {"OMP_THREAD_LIMIT": "1"}  # Tesseract nicht über alle Kerne laufen lassen


def _programm(name):
    return shutil.which(name)


def verfuegbar():
    return bool(_programm("tesseract"))


def _umgebung():
    return {**os.environ, **UMGEBUNG}


def tesseract(eingabe, programm=None, ausfuehren=subprocess.run):
    """Texterkennung für Bilddaten (bytes, z. B. PGM) oder einen Dateipfad (str)."""
    programm = programm or _programm("tesseract")
    if not programm:
        return ""
    quelle = "stdin" if isinstance(eingabe, bytes) else str(eingabe)
    ergebnis = ausfuehren([programm, quelle, "stdout", "-l", SPRACHEN, "--psm", "3"],
                          input=eingabe if isinstance(eingabe, bytes) else None, capture_output=True,
                          timeout=SEITE_SEKUNDEN, env=_umgebung(), check=False)
    return ergebnis.stdout.decode("utf-8", "replace") if ergebnis.returncode == 0 else ""


def pgm(bitmap):
    """Graustufen-Bitmap von pypdfium2 als PGM (ohne Pillow)."""
    breite, hoehe, schritt = bitmap.width, bitmap.height, bitmap.stride
    roh = bytes(bitmap.buffer)
    zeilen = roh if schritt == breite else b"".join(roh[z * schritt:z * schritt + breite] for z in range(hoehe))
    return b"P5\n%d %d\n255\n" % (breite, hoehe) + zeilen


def _seitenbilder(pfad, pdfium, inhalt):
    for nr, seite in pdf_seiten(pfad, inhalt):
        try:
            bitmap = seite.render(scale=AUFLOESUNG / 72, grayscale=True)
        except pdfium.PdfiumError:
            inhalt.unlesbar += 1
            continue
        bild = pgm(bitmap)
        bitmap.close()
        yield nr, bild


def _erkennen_stapelweise(bilder, pool, erkennen, faeden, inhalt, grenze):
    zahl = 0
    while zahl <= grenze:
        stapel = [(nr, pool.submit(erkennen, bild)) for nr, bild in islice(bilder, faeden)]
        if not stapel:
            return
        for nr, auftrag in stapel:
            text = saeubern(auftrag.result())
            inhalt.seiten.append((nr, text))
            zahl += len(text)
    inhalt.gekuerzt = f"nach Seite {inhalt.seiten[-1][0]}" + (f" von {inhalt.seitenzahl}" if inhalt.seitenzahl else "")


def pdf_erkennen(pfad, grenze, erkennen=None, faeden=1):
    """Seiten rendern und erkennen; bis zu `faeden` Seiten gleichzeitig (Tesseract läuft je Seite einfädig)."""
    import pypdfium2 as pdfium
    inhalt, faeden = Inhalt(), max(1, faeden)
    try:
        with ThreadPoolExecutor(faeden) as pool, closing(_seitenbilder(pfad, pdfium, inhalt)) as bilder:
            _erkennen_stapelweise(bilder, pool, erkennen or tesseract, faeden, inhalt, grenze)
    except pdfium.PdfiumError as fehler:
        inhalt.fehler = f"PDF nicht lesbar: {fehler}"
        return inhalt
    if inhalt.seiten:
        inhalt.fehler = inhalt.fehler or "Text per Texterkennung"
    return inhalt


def pdftotext(pfad, grenze, programm=None, ausfuehren=subprocess.run):
    """Ersatzleser für beschädigte PDF. Seiten trennt pdftotext mit Seitenvorschub."""
    programm = programm or _programm("pdftotext")
    if not programm:
        return None
    try:
        ergebnis = ausfuehren([programm, "-q", "-enc", "UTF-8", str(pfad), "-"], capture_output=True,
                              timeout=SEITE_SEKUNDEN * 2, check=False)
    except subprocess.TimeoutExpired:
        return None
    if ergebnis.returncode != 0:
        return None
    inhalt, zahl = Inhalt(fehler="Text per pdftotext (PDF beschädigt)"), 0
    for nr, roh in enumerate(ergebnis.stdout.decode("utf-8", "replace").split("\f"), 1):
        text = saeubern(roh)
        if not text and nr > 1 and not roh:
            continue
        inhalt.seiten.append((nr, text))
        zahl += len(text)
        if zahl > grenze:
            inhalt.gekuerzt = f"nach Seite {nr}"
            break
    return inhalt if inhalt.zeichen() else None


def _pdf_nochmal(pfad, grenze, vorher, faeden):
    bisher = vorher.zeichen() if vorher is not None else 0
    if vorher is not None and vorher.unlesbar:
        ersatz = pdftotext(pfad, grenze)
        if ersatz and ersatz.zeichen() > bisher:
            return ersatz
    if vorher is not None and bisher >= MIN_JE_SEITE * max(1, len(vorher.seiten)):
        return None
    if not verfuegbar():
        return None
    erkannt = pdf_erkennen(pfad, grenze, faeden=faeden)
    return erkannt if erkannt.zeichen() > bisher else None


def lesen(pfad, endung, grenze, vorher=None, faeden=1):
    """Zweiter Versuch für eine Datei, deren normaler Leser wenig oder nichts geliefert hat (None = kein Gewinn)."""
    if endung == "pdf":
        return _pdf_nochmal(pfad, grenze, vorher, faeden)
    if endung in BILDER and verfuegbar():
        text = saeubern(tesseract(str(pfad)))
        return Inhalt(seiten=[(1, text)], fehler="Text per Texterkennung") if text else None
    return None
