# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Optionale Bausteine. Die Suche läuft ohne jeden von ihnen vollständig.

Heruntergeladen wird nur der Reranker, und nur nach ausdrücklicher Zustimmung („ja“ oder --ja), nachdem die
Lizenzangaben gezeigt wurden. Tesseract, Paperless-ngx und ein Sprachmodell installiert der Nutzer selbst;
hier stehen Lizenz, Zweck und die passende Einstellung.
"""
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path

REPO = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
REVISION = "1427fd652930e4ba29e8149678df786c240d8825"  # fest, damit die Prüfsummen passen
QUELLE = "https://huggingface.co"
MODELL, TOKENIZER = "model.onnx", "tokenizer.json"
DATEIEN = {  # Ziel: (Pfad im Modell-Repo, sha256, Bytes)
    MODELL: ("onnx/model.onnx", "3e9a03ed1e966f7c5288dd4230e3d6a9bf5e3a170a06f1f4241c5bca12c6487c", 470883696),
    TOKENIZER: (TOKENIZER,
                       "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",  # gitleaks:allow
                       17082660),  # öffentliche Prüfsumme, kein Schlüssel
}
TEXTE_MAX = 300000  # Abschnitte aus dem eigenen Index, deren Wortbausteine nach dem Kürzen erhalten bleiben
BLOCK = 2**20

BAUSTEINE = {
    "reranker": {
        "name": "Reranker mmarco-mMiniLMv2-L12-H384-v1 (Cross-Encoder, ONNX, CPU)",
        "lizenz": "Apache-2.0 (Modellkarte). Trainiert auf mMARCO, einer Übersetzung von MS MARCO; für MS MARCO "
                  "gelten eigene Nutzungsbedingungen (Forschung, nicht kommerziell). Ob diese auf das Modell "
                  "durchgreifen, ist nicht geklärt: vor gewerblicher Nutzung selbst prüfen.",
        "zweck": "Ordnet im starken Modus die besten Treffer nach Bedeutung nach (rund 1 s je Frage).",
        "groesse": "470 MB Download; nach Kürzung auf die Wortbausteine Ihrer Dokumente meist 150–200 MB.",
        "quelle": f"{QUELLE}/{REPO} (Revision {REVISION[:12]})",
    },
    "tesseract": {
        "name": "Tesseract OCR (Texterkennung für Scans)",
        "lizenz": "Apache-2.0; Sprachdaten deu/eng ebenfalls Apache-2.0",
        "zweck": "Text aus gescannten PDF und Bildern. Ohne Tesseract bleiben Scans über Namen und Ordner findbar.",
        "einrichten": "Linux: Paket tesseract-ocr und tesseract-ocr-deu; Windows: Installer von UB Mannheim; "
                      "macOS: brew install tesseract tesseract-lang. Dann in der Konfiguration `ocr = true` "
                      "und `dokumentensuche aufbauen --neu`. pdftotext (Poppler, GPL) liest zusätzlich "
                      "beschädigte PDF, falls installiert.",
    },
    "paperless": {
        "name": "Paperless-ngx (Dokumentenarchiv mit eigener OCR)",
        "lizenz": "GPL-3.0; läuft als eigener Dienst (z. B. Docker), wird nicht mitgeliefert",
        "zweck": "Sammlung mit art = \"paperless\": Text und Titel kommen aus der Paperless-API.",
        "einrichten": "In Paperless einen Lese-Token anlegen, in eine Datei außerhalb des Programmordners "
                      "schreiben (nur für Sie lesbar) und in der Sammlung url und token_datei eintragen.",
    },
    "sprachmodell": {
        "name": "Kleines Sprachmodell (Ollama oder llama.cpp, OpenAI-kompatibel)",
        "lizenz": "Ollama und llama.cpp: MIT. Jedes Modell hat eine eigene Lizenz (Modellkarte lesen).",
        "zweck": "Eigene KI: Suchbegriffe je Dokument, Synonymvorschläge, Suchvorschläge (siehe README).",
        "einrichten": "Ollama installieren, z. B. `ollama pull qwen3:4b`, dann ki_url = "
                      "\"http://127.0.0.1:11434/v1\" und ki_modell = \"qwen3:4b\" eintragen. Lokale Adressen "
                      "brauchen keine weitere Zustimmung; jede andere Adresse nur je Sammlung mit Zustimmung.",
    },
}


class ZusatzFehler(Exception):
    """Download oder Kürzung gescheitert."""


def modellordner(konfig):
    return Path(konfig.datenordner) / "modelle" / "reranker"


def zustand(konfig):
    ordner = modellordner(konfig)
    return {
        "reranker": (ordner / MODELL).exists() and (ordner / TOKENIZER).exists(),
        "tesseract": bool(shutil.which("tesseract")),
        "paperless": any(s.art == "paperless" for s in konfig.sammlungen),
        "sprachmodell": bool(konfig.ki_url),
    }


def beschreibung(name):
    b = BAUSTEINE[name]
    return [b["name"], f"  Lizenz: {b['lizenz']}", f"  Zweck: {b['zweck']}"] + \
        [f"  {k.capitalize()}: {b[k]}" for k in ("groesse", "quelle", "einrichten") if k in b]


def pruefsumme(pfad):
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for block in iter(lambda: f.read(BLOCK), b""):
            h.update(block)
    return h.hexdigest()


def herunterladen(url, ziel, sha256, oeffnen=urllib.request.urlopen, melden=print):
    """Datei laden und nur bei passender Prüfsumme behalten."""
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ZusatzFehler("nur https")
    teil = ziel.with_name(ziel.name + ".teil")
    h, zahl = hashlib.sha256(), 0
    with oeffnen(url, timeout=60) as antwort, open(teil, "wb") as f:  # nosec B310 # Schema oben geprüft
        for block in iter(lambda: antwort.read(BLOCK), b""):
            f.write(block)
            h.update(block)
            zahl += len(block)
            if zahl % (64 * BLOCK) < BLOCK:
                melden(f"  {ziel.name}: {zahl // 2**20} MB")
    if h.hexdigest() != sha256:
        teil.unlink()
        raise ZusatzFehler(f"{ziel.name}: Prüfsumme passt nicht, Datei verworfen")
    teil.replace(ziel)


def _texte(konfig, grenze=TEXTE_MAX):
    """Abschnittstexte aus dem eigenen Index (bleiben auf dem Rechner)."""
    import tantivy

    from . import index as idx
    from .aufbau import aktueller_stand
    stand = aktueller_stand(Path(konfig.datenordner))
    if stand is None or not (stand / "index" / "meta.json").exists():
        return []
    suche = tantivy.Index(idx.schema(), path=str(stand / "index"), reuse=True).searcher()
    treffer = suche.search(tantivy.Query.all_query(), limit=grenze).hits
    return [json.loads(suche.doc(adr)["daten"][0])["text"] for _, adr in treffer]


def wortschatz(tok_json, texte, kodieren):
    """IDs der Wortbausteine, die in den Texten vorkommen, plus Sonderzeichen und alle Einzelzeichen."""
    ids = set(range(4))
    for i in range(0, len(texte), 4000):
        for e in kodieren(texte[i:i + 4000]):
            ids.update(e.ids)
    vocab = tok_json["model"]["vocab"]
    ids.update(i for i, (stueck, _) in enumerate(vocab) if len(stueck.replace("▁", "")) <= 1)
    ids.update(t["id"] for t in tok_json["added_tokens"])
    return sorted(ids)


def tokenizer_kuerzen(tok_json, behalten):
    neu = {alt: n for n, alt in enumerate(behalten)}
    j = json.loads(json.dumps(tok_json))
    j["model"]["vocab"] = [tok_json["model"]["vocab"][i] for i in behalten]
    j["model"]["unk_id"] = neu[j["model"]["unk_id"]]
    for t in j["added_tokens"]:
        t["id"] = neu[t["id"]]
    for sp in (j.get("post_processor") or {}).get("special_tokens", {}).values():
        sp["ids"] = [neu[i] for i in sp["ids"]]
    return j, neu


def modell_kuerzen(quelle, ziel, behalten, wortzahl):
    """Einbettungstabelle (wortzahl × Breite) auf die behaltenen Zeilen kürzen. Braucht das Paket onnx."""
    import onnx
    from onnx import numpy_helper
    modell = onnx.load(str(quelle))
    tabellen = [t for t in modell.graph.initializer if len(t.dims) == 2 and t.dims[0] == wortzahl]
    if len(tabellen) != 1:
        raise ZusatzFehler("Einbettungstabelle im Modell nicht eindeutig gefunden")
    tabelle = tabellen[0]
    gekuerzt = numpy_helper.to_array(tabelle)[behalten]
    tabelle.CopyFrom(numpy_helper.from_array(gekuerzt, tabelle.name))
    onnx.save(modell, str(ziel))


def kuerzen(voll, ziel, texte, melden=print):
    """Reranker auf die Wortbausteine der eigenen Dokumente kürzen; gleiche Zerlegung wird gegengeprüft."""
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(str(voll / TOKENIZER))
    tok_json = json.loads((voll / TOKENIZER).read_text(encoding="utf-8"))
    behalten = wortschatz(tok_json, texte, lambda t: tok.encode_batch(t, add_special_tokens=False))
    klein_json, neu = tokenizer_kuerzen(tok_json, behalten)
    klein = Tokenizer.from_str(json.dumps(klein_json, ensure_ascii=False))
    probe = texte[::max(1, len(texte) // 2000)][:2000]
    paare = [("Frage", p) for p in probe]
    abweichend = sum(1 for a, b in zip(tok.encode_batch(paare), klein.encode_batch(paare))
                     if [neu.get(i, -1) for i in a.ids] != b.ids)
    if abweichend:
        raise ZusatzFehler(f"Zerlegung weicht in {abweichend} Proben ab, Kürzung verworfen")
    ziel.mkdir(parents=True, exist_ok=True)
    teil = ziel / (MODELL + ".teil")
    modell_kuerzen(voll / MODELL, teil, behalten, len(tok_json["model"]["vocab"]))
    (ziel / TOKENIZER).write_text(json.dumps(klein_json, ensure_ascii=False), encoding="utf-8")
    teil.replace(ziel / MODELL)
    melden(f"Wortbausteine {len(tok_json['model']['vocab'])} -> {len(behalten)}, Gegenprobe {len(paare)} gleich")
    return len(behalten)


def reranker(konfig, melden=print, laden=herunterladen, texte=None):
    """Modell laden (Prüfsumme), auf den eigenen Wortschatz kürzen; -> Zahl der Wortbausteine (0 = ungekürzt)."""
    voll = Path(konfig.datenordner) / "modelle" / "reranker-voll"
    voll.mkdir(parents=True, exist_ok=True)
    for name, (pfad, sha, _) in DATEIEN.items():
        ziel = voll / name
        if ziel.exists() and pruefsumme(ziel) == sha:
            continue
        melden(f"Lade {name} …")
        laden(f"{QUELLE}/{REPO}/resolve/{REVISION}/{pfad}", ziel, sha)
    ziel = modellordner(konfig)
    texte = _texte(konfig) if texte is None else texte
    try:
        import onnx  # noqa: F401  # nur zum Kürzen nötig
    except ImportError:
        onnx = None
    if onnx is None or not texte:
        grund = "Paket onnx fehlt" if onnx is None else "noch kein Index (erst aufbauen)"
        melden(f"Ohne Kürzung ({grund}): volles Modell, im Betrieb rund 1,2 GB Arbeitsspeicher. Kürzen später mit "
               "erneutem Aufruf, nachdem onnx installiert bzw. der Index gebaut ist.")
        ziel.mkdir(parents=True, exist_ok=True)
        for name in DATEIEN:
            shutil.copyfile(voll / name, ziel / name)
        return 0
    return kuerzen(voll, ziel, texte, melden)


def zustimmung(name, ja, eingabe=input, interaktiv=None):
    if ja:
        return True
    interaktiv = sys.stdin.isatty() if interaktiv is None else interaktiv
    if not interaktiv:
        return False
    return eingabe(f"{BAUSTEINE[name]['name']} herunterladen? Lizenz gelesen, mit „ja“ zustimmen: ").strip() == "ja"


def ausfuehren(konfig, baustein, ja=False, melden=print, eingabe=input, interaktiv=None):
    stand = zustand(konfig)
    if baustein == "liste":
        for name in BAUSTEINE:
            melden(f"[{'x' if stand[name] else ' '}] {name}: {BAUSTEINE[name]['name']}")
        melden("Details: dokumentensuche zusatz <name>. Die Suche funktioniert ohne jeden Baustein.")
        return 0
    for zeile in beschreibung(baustein):
        melden(zeile)
    if baustein != "reranker":
        melden(f"  Status: {'eingerichtet' if stand[baustein] else 'nicht eingerichtet'}")
        return 0
    if not zustimmung(baustein, ja, eingabe, interaktiv):
        melden("Nichts heruntergeladen. Zustimmen mit: dokumentensuche zusatz reranker --ja")
        return 1
    try:
        reranker(konfig, melden)
        return 0
    except (ZusatzFehler, OSError) as fehler:
        melden(f"Abgebrochen: {fehler}")
        return 1
