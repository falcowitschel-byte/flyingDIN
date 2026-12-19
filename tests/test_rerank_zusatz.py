# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""Reranker (Rangfusion), Kürzen des Modells, Download nur mit Zustimmung und passender Prüfsumme."""
import hashlib
import importlib.util
import io
import json
import types
import unittest
from pathlib import Path
from unittest import mock

import hilfe

RERANKER = all(importlib.util.find_spec(m) for m in ("numpy", "onnxruntime", "tokenizers", "onnx"))
NUR_MIT_RERANKER = unittest.skipUnless(RERANKER, "Baustein Reranker nicht installiert")
from dokumentensuche import rerank, zusatz


def _modell_und_tokenizer(ordner, woerter):
    """Winziges Modell: Gather(Einbettung, input_ids) -> Summe -> logits; Unigram-Tokenizer wie XLM-R."""
    import numpy as np
    import onnx
    from onnx import TensorProto, helper, numpy_helper
    from tokenizers import Tokenizer, models, pre_tokenizers, processors
    vocab = [("<s>", 0.0), ("<pad>", 0.0), ("</s>", 0.0), ("<unk>", 0.0)] + \
        [("▁" + w, -1.0 - i / 100) for i, w in enumerate(woerter)] + [(c, -9.0) for c in "abcdefghijklmnopqrstuvwxyzäöü"]
    tok = Tokenizer(models.Unigram(vocab, unk_id=3))
    tok.pre_tokenizer = pre_tokenizers.Metaspace()
    tok.post_processor = processors.TemplateProcessing(
        single="<s> $A </s>", pair="<s> $A </s> </s> $B </s>", special_tokens=[("<s>", 0), ("</s>", 2)])
    tok.add_special_tokens(["<s>", "<pad>", "</s>", "<unk>"])
    tok.save(str(ordner / "tokenizer.json"))
    gewichte = np.arange(len(vocab) * 2, dtype=np.float32).reshape(len(vocab), 2) / 100
    graph = helper.make_graph(
        [helper.make_node("Gather", ["emb", "input_ids"], ["g"]),
         helper.make_node("ReduceSum", ["g", "achse"], ["logits"], keepdims=0)],
        "mini", [helper.make_tensor_value_info("input_ids", TensorProto.INT64, ["n", "l"]),
                 helper.make_tensor_value_info("attention_mask", TensorProto.INT64, ["n", "l"])],
        [helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["n", 2])],
        [numpy_helper.from_array(gewichte, "emb"), numpy_helper.from_array(np.array([1], dtype=np.int64), "achse")])
    onnx.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)]), str(ordner / "model.onnx"))
    return len(vocab)


class TestRerank(unittest.TestCase):
    def test_ohne_modell_unveraendert(self):
        treffer = [{"dok": i, "text": "t", "titel": ""} for i in range(3)]
        self.assertEqual(rerank.umordnen("f", treffer, "/nicht/da"), (treffer, False))
        self.assertEqual(rerank.laden(""), (None, None))

    @NUR_MIT_RERANKER
    def test_rangfusion_mit_attrappe(self):
        treffer = [{"dok": i, "text": f"text {i}", "titel": "T"} for i in range(4)]
        sitzung = types.SimpleNamespace(
            get_inputs=lambda: [types.SimpleNamespace(name="input_ids"), types.SimpleNamespace(name="token_type_ids")],
            run=lambda _, feed: [__import__("numpy").array([[float(z[1])] for z in feed["input_ids"]])])
        kod = types.SimpleNamespace(encode_batch=lambda paare: [
            types.SimpleNamespace(ids=[0, int(t.split()[-1])], attention_mask=[1, 1], type_ids=[0, 0])
            for _, t in paare])
        neu, ok = rerank.umordnen("f", treffer, "x", laden_=lambda o, f: (sitzung, kod))
        self.assertTrue(ok)
        self.assertEqual([t["dok"] for t in neu][:2], [3, 0] if neu[0]["dok"] == 3 else [0, 3])

    @NUR_MIT_RERANKER
    def test_echtes_kleines_modell(self):
        o = hilfe.Ordner()
        try:
            ordner = o.wurzel / "modell"
            ordner.mkdir()
            _modell_und_tokenizer(ordner, ["wärme", "schutz", "norm"])
            treffer = [{"dok": i, "text": t, "titel": ""} for i, t in enumerate(["norm", "wärme schutz", "x"])]
            neu, ok = rerank.umordnen("wärme", treffer, str(ordner), faeden=1)
            self.assertTrue(ok)
            self.assertEqual(len(neu), 3)
        finally:
            o.aufraeumen()


class TestZusatz(unittest.TestCase):
    def setUp(self):
        self.o = hilfe.Ordner()
        self.k = self.o.konfig('[[sammlung]]\nname = "s"\npfade = ["@/s"]\n')

    def tearDown(self):
        self.o.aufraeumen()

    def test_liste_und_info_ohne_download(self):
        zeilen = []
        self.assertEqual(zusatz.ausfuehren(self.k, "liste", melden=zeilen.append), 0)
        self.assertEqual(len(zeilen), 6)
        for name in ("tesseract", "paperless", "sprachmodell"):
            zeilen.clear()
            self.assertEqual(zusatz.ausfuehren(self.k, name, melden=zeilen.append), 0)
            self.assertTrue(any("Lizenz" in z for z in zeilen))

    def test_reranker_nur_mit_zustimmung(self):
        zeilen = []
        with mock.patch.object(zusatz, "reranker") as laden:
            self.assertEqual(zusatz.ausfuehren(self.k, "reranker", melden=zeilen.append, interaktiv=False), 1)
            self.assertEqual(zusatz.ausfuehren(self.k, "reranker", melden=zeilen.append, interaktiv=True,
                                               eingabe=lambda t: "nein"), 1)
            laden.assert_not_called()
            self.assertTrue(any("MS MARCO" in z for z in zeilen), "Lizenzlage wird gezeigt")
            zusatz.ausfuehren(self.k, "reranker", melden=zeilen.append, interaktiv=True, eingabe=lambda t: "ja")
            zusatz.ausfuehren(self.k, "reranker", ja=True, melden=zeilen.append)
            self.assertEqual(laden.call_count, 2)
        with mock.patch.object(zusatz, "reranker", side_effect=zusatz.ZusatzFehler("Prüfsumme")):
            self.assertEqual(zusatz.ausfuehren(self.k, "reranker", ja=True, melden=zeilen.append), 1)

    def test_herunterladen_prueft_summe(self):
        inhalt = b"modell" * 1000
        summe = hashlib.sha256(inhalt).hexdigest()
        ziel = self.o.wurzel / "m.onnx"
        zusatz.herunterladen("https://example.invalid/m", ziel, summe, oeffnen=lambda u, timeout: io.BytesIO(inhalt),
                             melden=lambda t: None)
        self.assertEqual(ziel.read_bytes(), inhalt)
        with self.assertRaises(zusatz.ZusatzFehler):
            zusatz.herunterladen("https://example.invalid/m", self.o.wurzel / "b", "0" * 64,
                                 oeffnen=lambda u, timeout: io.BytesIO(b"falsch"), melden=lambda t: None)
        self.assertFalse((self.o.wurzel / "b").exists())
        self.assertFalse((self.o.wurzel / "b.teil").exists())
        with self.assertRaises(zusatz.ZusatzFehler):
            zusatz.herunterladen("ftp://x", ziel, summe)

    @NUR_MIT_RERANKER
    def test_kuerzen_gleiche_zerlegung(self):
        voll = self.o.wurzel / "voll"
        voll.mkdir()
        wortzahl = _modell_und_tokenizer(voll, ["wärme", "schutz", "norm", "ungenutzt", "selten"])
        ziel = self.o.wurzel / "klein"
        behalten = zusatz.kuerzen(voll, ziel, ["wärme schutz", "norm"], melden=lambda t: None)
        self.assertLess(behalten, wortzahl)
        klein = json.loads((ziel / "tokenizer.json").read_text(encoding="utf-8"))
        self.assertNotIn("▁ungenutzt", [s for s, _ in klein["model"]["vocab"]])
        import onnx
        tabelle = [t for t in onnx.load(str(ziel / "model.onnx")).graph.initializer
                   if t.name.startswith("emb") and t.dims][0]  # nach int8: emb_quantized
        self.assertEqual(tabelle.dims[0], behalten)
        a, _ = rerank.laden(str(voll), 1)
        b, _ = rerank.laden(str(ziel), 1)
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)

    @NUR_MIT_RERANKER
    def test_reranker_ablauf_mit_attrappe(self):
        voll = self.o.wurzel / "quelle"
        voll.mkdir()
        _modell_und_tokenizer(voll, ["wärme", "schutz"])
        dateien = {name: (voll / name).read_bytes() for name in zusatz.DATEIEN}
        summen = {name: (pfad, hashlib.sha256(dateien[name]).hexdigest(), 0)
                  for name, (pfad, _, _) in zusatz.DATEIEN.items()}

        def laden(url, ziel, sha):
            ziel.write_bytes(dateien[ziel.name])
        with mock.patch.object(zusatz, "DATEIEN", summen):
            self.assertEqual(zusatz.reranker(self.k, melden=lambda t: None, laden=laden, texte=[]), 0)
            self.assertTrue((Path(self.k.datenordner) / "modelle" / "reranker" / "model.onnx").exists())
            self.assertGreater(zusatz.reranker(self.k, melden=lambda t: None, laden=laden, texte=["wärme"]), 0)
        self.assertTrue(zusatz.zustand(self.k)["reranker"])
        self.assertEqual(zusatz._texte(self.k), [])


if __name__ == "__main__":
    unittest.main()
