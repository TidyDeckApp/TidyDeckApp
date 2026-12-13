# -*- coding: utf-8 -*-
"""Info PC : le relevé matériel gardé 12 h ne doit pas ignorer une barrette ou un disque ajouté.

Le cache disque porte une signature (RAM vue par Windows + lettres des lecteurs fixes).
Si elle ne correspond plus à la machine, on relit. Un bouton « Actualiser » force la relecture.
Aucun test ne lance de vrai PowerShell : `run_ps` et la signature sont simulés."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_rapidite import _HwCase              # noqa: E402


class SignatureCacheTest(_HwCase):
    def setUp(self):
        super().setUp()
        self.sig = {"ram": 16 << 30, "lecteurs": "CD"}
        self._iswin = self.hw.IS_WINDOWS
        self._sigfn = self.hw.signature_courante
        self.hw.IS_WINDOWS = True
        self.hw.signature_courante = lambda: dict(self.sig) if self.sig else {}

    def tearDown(self):
        self.hw.IS_WINDOWS = self._iswin
        self.hw.signature_courante = self._sigfn
        super().tearDown()

    def _relance(self):
        """Simule un nouveau lancement : mémoire vidée, compteur d'appels remis à zéro."""
        self.hw._cache.clear()
        self.appels.clear()

    def _fichier(self):
        with open(os.path.join(self.tmp, "TidyDeck", "hardware.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_la_signature_est_ecrite_dans_le_cache(self):
        self.hw.load()
        self.assertEqual(self._fichier()["sig"], {"ram": 16 << 30, "lecteurs": "CD"})

    def test_meme_machine_pas_de_nouvelle_lecture(self):
        self.hw.load()
        self._relance()
        self.hw.load()
        self.assertEqual(self.appels, [])

    def test_ram_ajoutee_declenche_une_relecture(self):
        self.hw.load()
        self._relance()
        self.sig = {"ram": 32 << 30, "lecteurs": "CD"}
        self.hw.load()
        self.assertEqual(len(self.appels), 1, "une barrette ajoutée doit être vue au prochain lancement")
        self.assertEqual(self._fichier()["sig"]["ram"], 32 << 30)

    def test_petite_variation_de_ram_est_ignoree(self):
        self.hw.load()
        self._relance()
        self.sig = {"ram": int((16 << 30) * 0.995), "lecteurs": "CD"}     # réserve Windows : -0,5 %
        self.hw.load()
        self.assertEqual(self.appels, [])

    def test_disque_ajoute_declenche_une_relecture(self):
        self.hw.load()
        self._relance()
        self.sig = {"ram": 16 << 30, "lecteurs": "CDE"}
        self.hw.load()
        self.assertEqual(len(self.appels), 1)

    def test_cache_de_l_ancienne_version_sans_signature_est_relu_une_fois(self):
        self.hw.load()
        p = os.path.join(self.tmp, "TidyDeck", "hardware.json")
        o = self._fichier()
        o.pop("sig")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(o, fh)
        self._relance()
        self.hw.load()
        self.assertEqual(len(self.appels), 1, "un cache 0.6.2 (sans signature) doit être relu")
        self._relance()
        self.hw.load()
        self.assertEqual(self.appels, [], "et seulement une fois")

    def test_signature_illisible_ne_conteste_pas_le_cache(self):
        self.hw.load()
        self._relance()
        self.sig = {}
        self.hw.load()
        self.assertEqual(self.appels, [])

    def test_changement_en_cours_de_session_est_vu(self):
        self.hw.load()
        self.appels.clear()
        self.sig = {"ram": 16 << 30, "lecteurs": "CDE"}      # disque branché, TidyDeck ouvert
        self.hw.load()
        self.assertEqual(len(self.appels), 1)

    def test_est_chaud_ne_ment_pas_apres_un_changement(self):
        self.hw.load()
        self.assertTrue(self.hw.est_chaud())
        self.sig = {"ram": 32 << 30, "lecteurs": "CD"}
        self.hw._cache.clear()
        self.assertFalse(self.hw.est_chaud())

    def test_force_relit_toujours(self):
        self.hw.load()
        self.appels.clear()
        self.hw.load(force=True)
        self.assertEqual(len(self.appels), 1)


class FonctionsSignatureTest(unittest.TestCase):
    def test_meme_signature(self):
        from Core.SystemInfo import hardware as hw
        a = {"ram": 16 << 30, "lecteurs": "CD"}
        self.assertTrue(hw._meme_signature(a, dict(a)))
        self.assertTrue(hw._meme_signature(a, {"ram": int((16 << 30) * 1.005), "lecteurs": "CD"}))
        self.assertFalse(hw._meme_signature(a, {"ram": 32 << 30, "lecteurs": "CD"}))
        self.assertFalse(hw._meme_signature(a, {"ram": 16 << 30, "lecteurs": "C"}))
        self.assertFalse(hw._meme_signature({}, a))
        self.assertFalse(hw._meme_signature(None, a))

    def test_hors_windows_signature_vide(self):
        from Core.SystemInfo import hardware as hw
        saved = hw.IS_WINDOWS
        hw.IS_WINDOWS = False
        try:
            self.assertEqual(hw.signature_courante(), {})
        finally:
            hw.IS_WINDOWS = saved

    @unittest.skipUnless(sys.platform == "win32", "lecture réelle : Windows seulement")
    def test_signature_reelle_lisible_sur_windows(self):
        from Core.SystemInfo import hardware as hw
        s = hw.signature_courante()
        self.assertGreater(s.get("ram", 0), 1 << 30)
        self.assertIn("C", s.get("lecteurs", ""))


class PageInfoPCTest(unittest.TestCase):
    def _src(self):
        with open(os.path.join(ROOT, "UI", "Pages", "info_pc_page.py"), encoding="utf-8") as fh:
            return fh.read()

    def test_bouton_actualiser_force_la_relecture(self):
        src = self._src()
        self.assertIn('self.button("↻ Actualiser", self.actualiser)', src)
        bloc = src.split("def actualiser", 1)[1].split("def render", 1)[0]
        self.assertIn("hardware.load(force=True)", bloc)
        self.assertIn('ctx.cache.pop("hardware"', bloc)

    def test_textes_traduits(self):
        from Shared.Utils.translations import EN
        for fr in ("↻ Actualiser", "Lecture de ton matériel… quelques secondes."):
            self.assertIn(fr, EN)


if __name__ == "__main__":
    unittest.main()
