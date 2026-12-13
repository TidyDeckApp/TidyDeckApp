"""Mode Discret : les notifications Windows coupées sont rétablies au démarrage suivant
si le mode n'est plus actif.

AUCUN de ces tests ne touche au vrai registre : `registry` est remplacé par un faux."""
import inspect
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Shared.Utils import toasts                    # noqa: E402


class FauxRegistre:
    def __init__(self, valeur, echec_ecriture=False):
        self.valeur = valeur
        self.echec_ecriture = echec_ecriture
        self.ecritures = []

    def read(self, hive, key, name):
        return self.valeur

    def write(self, hive, key, name, value, kind=None):
        if self.echec_ecriture:
            raise OSError("refusé")
        self.ecritures.append(value)
        self.valeur = value

    def full_path(self, hive, key):
        return "HKEY_CURRENT_USER\\" + key


class FauxJournal:
    def __init__(self):
        self.lignes = []

    def add(self, kind, title, details="", undo_data=None, meta=None):
        self.lignes.append((kind, title, details, undo_data))


class RetablirTest(unittest.TestCase):
    def lancer(self, valeur, cfg, echec_ecriture=False):
        self.reg = FauxRegistre(valeur, echec_ecriture)
        self.cfg = cfg
        self.j = FauxJournal()
        with mock.patch.object(toasts, "registry", self.reg):
            return toasts.retablir_orphelines(self.cfg, self.j)

    def test_mode_actif_ne_touche_a_rien(self):
        self.assertEqual(self.lancer(0, {"toasts_prev": 1, "stream_mode": True}), "rien")
        self.assertEqual(self.reg.ecritures, [])
        self.assertEqual(self.cfg["toasts_prev"], 1)

    def test_rien_de_memorise(self):
        self.assertEqual(self.lancer(0, {"toasts_prev": None, "stream_mode": False}), "rien")
        self.assertEqual(self.reg.ecritures, [])

    def test_cle_absente_de_la_config(self):
        self.assertEqual(self.lancer(0, {}), "rien")
        self.assertEqual(self.reg.ecritures, [])

    def test_mode_quitte_notifications_encore_coupees_sont_remises(self):
        self.assertEqual(self.lancer(0, {"toasts_prev": 1, "stream_mode": False}), "retablies")
        self.assertEqual(self.reg.ecritures, [1])
        self.assertIsNone(self.cfg["toasts_prev"])
        self.assertEqual(len(self.j.lignes), 1)
        self.assertEqual(self.j.lignes[0][1], "Notifications Windows rétablies")

    def test_reglage_fait_par_l_utilisateur_n_est_pas_ecrase(self):
        # il a lui-même remis les notifications entre-temps : on n'écrit rien
        self.assertEqual(self.lancer(1, {"toasts_prev": 1, "stream_mode": False}), "nettoyees")
        self.assertEqual(self.reg.ecritures, [])
        self.assertIsNone(self.cfg["toasts_prev"])
        self.assertEqual(self.j.lignes, [])

    def test_cle_windows_absente_on_oublie_seulement(self):
        self.assertEqual(self.lancer(None, {"toasts_prev": 1, "stream_mode": False}), "nettoyees")
        self.assertEqual(self.reg.ecritures, [])
        self.assertIsNone(self.cfg["toasts_prev"])

    def test_valeur_d_origine_zero_n_ecrit_rien(self):
        # elles étaient déjà coupées avant le mode : on ne les rallume jamais
        self.assertEqual(self.lancer(0, {"toasts_prev": 0, "stream_mode": False}), "nettoyees")
        self.assertEqual(self.reg.ecritures, [])

    def test_valeur_memorisee_abimee_retombe_sur_actif(self):
        self.assertEqual(self.lancer(0, {"toasts_prev": "oups", "stream_mode": False}), "retablies")
        self.assertEqual(self.reg.ecritures, [1])

    def test_ecriture_refusee_garde_la_valeur_et_ne_plante_pas(self):
        etat = self.lancer(0, {"toasts_prev": 1, "stream_mode": False}, echec_ecriture=True)
        self.assertEqual(etat, "echec")
        self.assertEqual(self.cfg["toasts_prev"], 1)       # nouvel essai au prochain démarrage
        self.assertEqual(self.j.lignes, [])

    def test_sans_journal_ne_plante_pas(self):
        reg = FauxRegistre(0)
        with mock.patch.object(toasts, "registry", reg):
            cfg = {"toasts_prev": 1, "stream_mode": False}
            self.assertEqual(toasts.retablir_orphelines(cfg), "retablies")


class BranchementTest(unittest.TestCase):
    def _source_app(self):
        with open(os.path.join(ROOT, "UI", "app.py"), encoding="utf-8") as fh:
            return fh.read()

    def test_le_demarrage_appelle_le_retablissement_apres_le_journal(self):
        src = self._source_app()
        i_journal = src.index("self.ctx.journal = Journal()")
        i_toasts = src.index("toasts.retablir_orphelines(self.ctx.cfg, self.ctx.journal)")
        i_fenetre = src.index("self.root = self.ctx.root = tk.Tk()")
        self.assertLess(i_journal, i_toasts)
        self.assertLess(i_toasts, i_fenetre)

    def test_la_valeur_d_origine_est_enregistree_tout_de_suite(self):
        src = self._source_app()
        bloc = src.split("def _stream_toasts", 1)[1].split("def _question_autostart", 1)[0]
        self.assertIn("self.ctx.save()", bloc)

    def test_une_seule_definition_de_la_cle(self):
        self.assertNotIn('TOAST_KEY = r"', self._source_app())
        self.assertIn("PushNotifications", inspect.getsource(toasts))

    def test_titre_traduit(self):
        from Shared.Utils.translations import EN
        self.assertIn("Notifications Windows rétablies", EN)


if __name__ == "__main__":
    unittest.main()
