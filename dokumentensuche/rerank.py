# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Optionale Nachsortierung mit einem Cross-Encoder (ONNX, ohne torch), nur im starken Modus.

Wie P/normen/flex.py (_umordnen): bewertet die besten 2 Abschnitte der 10 besten Dokumente und mischt per
Rangfusion (RRF, k=10) mit der Stichwortsuche. Ohne Modell oder ohne onnxruntime bleibt die Reihenfolge.
Modellordner: model.onnx und tokenizer.json (siehe README, Abschnitt Optionale Bausteine).
"""
import os
from pathlib import Path

os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")  # keine Telemetrie von onnxruntime

PAKET, DOKUMENTE, JE_DOKUMENT, LAENGE, RRF_K = 2, 10, 2, 256, 10
MODELL, TOKENIZER = "model.onnx", "tokenizer.json"
_geladen = {}


def laden(ordner, faeden=4):
    """(sitzung, tokenizer) oder (None, None), zwischengespeichert je Ordner."""
    if not ordner:
        return None, None
    if ordner not in _geladen:
        modell, tok_datei = Path(ordner) / MODELL, Path(ordner) / TOKENIZER
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError:
            _geladen[ordner] = (None, None)
            return _geladen[ordner]
        if not modell.exists() or not tok_datei.exists():
            _geladen[ordner] = (None, None)
            return _geladen[ordner]
        ort.disable_telemetry_events()
        opt = ort.SessionOptions()
        opt.intra_op_num_threads, opt.inter_op_num_threads = faeden, 1
        sitzung = ort.InferenceSession(str(modell), opt, providers=["CPUExecutionProvider"])
        tok = Tokenizer.from_file(str(tok_datei))
        tok.enable_truncation(max_length=LAENGE, strategy="only_second")
        tok.enable_padding()
        _geladen[ordner] = (sitzung, tok)
    return _geladen[ordner]


def auswahl(treffer):
    """Indizes der besten JE_DOKUMENT Abschnitte der DOKUMENTE besten Dokumente."""
    zahl, wahl = {}, []
    for i, t in enumerate(treffer):
        d = t["dok"]
        if d not in zahl and len(zahl) >= DOKUMENTE:
            continue
        zahl[d] = zahl.get(d, 0) + 1
        if zahl[d] <= JE_DOKUMENT:
            wahl.append(i)
    return wahl


def bewerten(sitzung, tok, frage, texte):
    import numpy as np
    kod = tok.encode_batch([(frage, t) for t in texte])
    feed = {"input_ids": np.array([k.ids for k in kod], dtype=np.int64),
            "attention_mask": np.array([k.attention_mask for k in kod], dtype=np.int64)}
    if "token_type_ids" in {e.name for e in sitzung.get_inputs()}:
        feed["token_type_ids"] = np.array([k.type_ids for k in kod], dtype=np.int64)
    roh = np.concatenate([sitzung.run(None, {n: v[i:i + PAKET] for n, v in feed.items()})[0][:, 0]
                          for i in range(0, len(texte), PAKET)])
    return [round(float(w), 4) for w in roh]


def umordnen(frage, treffer, ordner, faeden=4, laden_=laden):
    """treffer: [{dok, text, titel, …}] nach Stichwortrang. Rückgabe (treffer, nachsortiert)."""
    sitzung, tok = laden_(ordner, faeden)
    wahl = auswahl(treffer)
    if sitzung is None or len(wahl) < 2:
        return treffer, False
    werte = bewerten(sitzung, tok, frage, [f"{treffer[i]['titel']}: {treffer[i]['text']}" for i in wahl])
    rang = {i: p for p, i in enumerate(sorted(wahl, key=lambda i: (-werte[wahl.index(i)], i)), 1)}
    wert = {i: 1 / (RRF_K + i + 1) + (1 / (RRF_K + rang[i]) if i in rang else 0) for i in range(len(treffer))}
    return [treffer[i] for i in sorted(range(len(treffer)), key=lambda i: (-wert[i], i))], True
