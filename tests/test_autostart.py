"""Lancement avec Windows : l'entrée « Run » suit la copie de TidyDeck qu'on utilise.

AUCUN de ces tests ne touche au vrai registre : le module `registry` d'autostart
est remplacé par un faux registre en mémoire, et les dossiers sont des dossiers
temporaires.
"""
import inspect
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Services.Reminders import autostart            # noqa: E402
from Shared.Utils import config                      # noqa: E402


class FauxRegistre:
    """Même interface que Shared.Utils.registry, mais en mémoire."""

    def __init__(self, valeur=None, echec_ecriture=False):
        self.valeur = valeur
        self.echec_ecriture = echec_ecriture
        self.ecritures = 0
        self.suppressions = 0

    def read(self, hive, key, name):
        return self.valeur

    def write(self, hive, key, name, value, kind=None):
        if self.echec_ecriture:
            raise OSError("refusé par la stratégie")
        self.ecritures += 1
        self.valeur = value

    def delete(self, hive, key, name):
        self.suppressions += 1
        self.valeur = None

    def full_path(self, hive, key):
        return "HKEY_CURRENT_USER\\" + key


class FauxJournal:
    def __init__(self):
        self.lignes = []

    def add(self, kind, title, details="", undo_data=None, meta=None):
        self.lignes.append((kind, title, details, undo_data))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ancien = os.path.join(self.tmp.name, "TidyDeck-0.6.2", "TidyDeck.exe")
        self.neuf = os.path.join(self.tmp.name, "TidyDeck-0.6.3", "TidyDeck.exe")
        for p in (self.ancien, self.neuf):
            os.makedirs(os.path.dirname(p))
            open(p, "wb").close()
        self.cfg = {"autostart_skipped_paths": []}

    def lancer(self, valeur, frozen=True, exe=None):
        """Patch : registre simulé, copie courante = self.neuf (ou exe), compilé ou non."""
        self.reg = FauxRegistre(valeur)
        courant = exe or self.neuf
        patches = [mock.patch.object(autostart, "registry", self.reg),
                   mock.patch.object(sys, "executable", courant)]
        if frozen:
            patches.append(mock.patch.object(sys, "frozen", True, create=True))
        else:
            patches.append(mock.patch.object(sys, "frozen", False, create=True))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def entree(self, chemin):
        return f'"{chemin}" --minimized'


class EvaluerEntreeTest(Base):
    def test_entree_orpheline_donne_rediriger(self):
        os.remove(self.ancien)
        self.lancer(self.entree(self.ancien))
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "rediriger")

    def test_ancienne_copie_encore_la_donne_demander(self):
        self.lancer(self.entree(self.ancien))
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "demander")

    def test_chemin_deja_refuse_donne_rien(self):
        self.lancer(self.entree(self.ancien))
        self.cfg["autostart_skipped_paths"] = [self.ancien]
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "rien")

    def test_refus_compare_sans_tenir_compte_de_la_forme_du_chemin(self):
        self.lancer(self.entree(self.ancien))
        detour = os.path.join(os.path.dirname(self.ancien), "..", "TidyDeck-0.6.2", "TidyDeck.exe")
        self.cfg["autostart_skipped_paths"] = [detour]
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "rien")

    def test_lance_par_windows_donne_rien_meme_si_orphelin(self):
        os.remove(self.ancien)
        self.lancer(self.entree(self.ancien))
        self.assertEqual(autostart.evaluer_entree(True, self.cfg), "rien")

    def test_pas_compile_donne_rien(self):
        os.remove(self.ancien)
        self.lancer(self.entree(self.ancien), frozen=False)
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "rien")

    def test_deja_la_bonne_cible_donne_rien(self):
        self.lancer(self.entree(self.neuf))
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "rien")

    def test_bonne_cible_ecrite_autrement_donne_rien(self):
        detour = os.path.join(os.path.dirname(self.neuf), "..", "TidyDeck-0.6.3", "TidyDeck.exe")
        self.lancer(self.entree(detour))
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "rien")

    def test_pas_d_entree_donne_rien(self):
        self.lancer(None)
        self.assertEqual(autostart.evaluer_entree(False, self.cfg), "rien")

    def test_config_sans_la_cle_ne_plante_pas(self):
        self.lancer(self.entree(self.ancien))
        self.assertEqual(autostart.evaluer_entree(False, {}), "demander")
        self.assertEqual(autostart.evaluer_entree(False, {"autostart_skipped_paths": None}), "demander")


class RedirectionTest(Base):
    def test_rediriger_ecrit_la_commande_et_journalise_annulable(self):
        self.lancer(self.entree(self.ancien))
        j = FauxJournal()
        self.assertTrue(autostart.rediriger_entree(j))
        self.assertEqual(self.reg.valeur, autostart.command())
        self.assertIn(self.neuf, self.reg.valeur)
        self.assertEqual(len(j.lignes), 1)
        kind, titre, _details, undo = j.lignes[0]
        self.assertEqual(kind, "autostart")
        self.assertEqual(titre, "Lancement automatique redirigé vers cette version")
        self.assertEqual(undo, {"prev": self.entree(self.ancien)})

    def test_annulation_remet_l_ancienne_valeur(self):
        self.lancer(self.entree(self.ancien))
        j = FauxJournal()
        autostart.rediriger_entree(j)
        msg = autostart._undo(j.lignes[0][3])
        self.assertEqual(self.reg.valeur, self.entree(self.ancien))
        self.assertTrue(msg)

    def test_annulation_par_le_vrai_journal(self):
        from Services.Logger.journal import Journal
        with tempfile.TemporaryDirectory() as data, mock.patch.dict(os.environ, {"LOCALAPPDATA": data}):
            self.lancer(self.entree(self.ancien))
            journal = Journal()
            autostart.rediriger_entree(journal)
            self.assertEqual(self.reg.valeur, autostart.command())
            journal.undo(journal.entries[-1]["id"])
            self.assertEqual(self.reg.valeur, self.entree(self.ancien))

    def test_echec_d_ecriture_ne_plante_pas_et_ne_change_rien(self):
        self.lancer(self.entree(self.ancien))
        self.reg.echec_ecriture = True
        j = FauxJournal()
        self.assertFalse(autostart.rediriger_entree(j))
        self.assertEqual(self.reg.valeur, self.entree(self.ancien))
        self.assertEqual(j.lignes, [])


class RefuserCheminTest(unittest.TestCase):
    def test_ajout_simple(self):
        cfg = {"autostart_skipped_paths": []}
        chemin = os.path.abspath(os.path.join("a", "b", "TidyDeck.exe"))
        self.assertTrue(autostart.refuser_chemin(cfg, chemin))
        self.assertEqual(cfg["autostart_skipped_paths"], [chemin])

    def test_doublon_refuse_meme_ecrit_autrement(self):
        cfg = {"autostart_skipped_paths": []}
        chemin = os.path.abspath(os.path.join("a", "b", "TidyDeck.exe"))
        autostart.refuser_chemin(cfg, chemin)
        detour = os.path.join("a", "c", "..", "b", "TidyDeck.exe")
        self.assertFalse(autostart.refuser_chemin(cfg, detour))
        self.assertEqual(len(cfg["autostart_skipped_paths"]), 1)

    def test_cle_absente_ou_cassee_est_recreee(self):
        for cfg in ({}, {"autostart_skipped_paths": None}):
            self.assertTrue(autostart.refuser_chemin(cfg, os.path.abspath("x.exe")))
            self.assertEqual(len(cfg["autostart_skipped_paths"]), 1)

    def test_chemin_vide_ignore(self):
        cfg = {}
        self.assertFalse(autostart.refuser_chemin(cfg, ""))


class ReparerOrphelineTest(Base):
    """reparer_entree_orpheline ne SUPPRIME plus jamais l'entrée."""

    def test_orphelin_est_redirige_pas_supprime(self):
        os.remove(self.ancien)
        self.lancer(self.entree(self.ancien))
        j = FauxJournal()
        mort = autostart.reparer_entree_orpheline(j)
        self.assertEqual(mort, self.ancien)
        self.assertEqual(self.reg.suppressions, 0)
        self.assertEqual(self.reg.valeur, autostart.command())
        self.assertEqual(len(j.lignes), 1)

    def test_lance_par_windows_ne_touche_pas_au_registre(self):
        os.remove(self.ancien)
        self.lancer(self.entree(self.ancien))
        j = FauxJournal()
        self.assertEqual(autostart.reparer_entree_orpheline(j, minimized=True), "")
        self.assertEqual(self.reg.ecritures, 0)
        self.assertEqual(self.reg.suppressions, 0)
        self.assertEqual(self.reg.valeur, self.entree(self.ancien))
        self.assertEqual(j.lignes, [])

    def test_depuis_les_sources_ne_touche_pas_au_registre(self):
        os.remove(self.ancien)
        self.lancer(self.entree(self.ancien), frozen=False)
        self.assertEqual(autostart.reparer_entree_orpheline(FauxJournal()), "")
        self.assertEqual(self.reg.ecritures, 0)
        self.assertEqual(self.reg.suppressions, 0)

    def test_ancienne_copie_encore_la_n_est_pas_touchee_ici(self):
        self.lancer(self.entree(self.ancien))
        self.assertEqual(autostart.reparer_entree_orpheline(FauxJournal()), "")
        self.assertEqual(self.reg.valeur, self.entree(self.ancien))

    def test_rien_a_faire_si_deja_la_bonne_cible(self):
        self.lancer(self.entree(self.neuf))
        self.assertEqual(autostart.reparer_entree_orpheline(FauxJournal()), "")
        self.assertEqual(self.reg.ecritures, 0)

    def test_echec_d_ecriture_ne_plante_pas(self):
        os.remove(self.ancien)
        self.lancer(self.entree(self.ancien))
        self.reg.echec_ecriture = True
        self.assertEqual(autostart.reparer_entree_orpheline(FauxJournal()), "")
        self.assertEqual(self.reg.valeur, self.entree(self.ancien))

    def test_le_code_ne_supprime_jamais_l_entree(self):
        for fonction in (autostart.reparer_entree_orpheline, autostart.rediriger_entree,
                         autostart.evaluer_entree, autostart.refuser_chemin):
            self.assertNotIn("registry.delete", inspect.getsource(fonction), fonction.__name__)


class ConfigEtInterfaceTest(unittest.TestCase):
    def test_cle_par_defaut_et_independante_entre_chargements(self):
        self.assertEqual(config.DEFAULTS["autostart_skipped_paths"], [])
        with tempfile.TemporaryDirectory() as data, mock.patch.dict(os.environ, {"LOCALAPPDATA": data}):
            a = config.load()
            a["autostart_skipped_paths"].append("x")
            self.assertEqual(config.load()["autostart_skipped_paths"], [])
            self.assertEqual(config.DEFAULTS["autostart_skipped_paths"], [])

    def _source_app(self):
        with open(os.path.join(ROOT, "UI", "app.py"), encoding="utf-8") as fh:
            return fh.read()

    def test_l_application_passe_minimized_et_pose_la_question_hors_minimized(self):
        src = self._source_app()
        self.assertIn("reparer_entree_orpheline(self.ctx.journal, minimized)", src)
        bloc = src.split("def _question_autostart", 1)[1].split("def maybe_remind", 1)[0]
        self.assertIn("_minimized", bloc)
        self.assertIn("askyesno", bloc)
        self.assertIn("refuser_chemin", bloc)
        self.assertIn("rediriger_entree", bloc)

    def test_textes_traduits(self):
        from Shared.Utils.translations import EN
        question = ("Le lancement automatique pointe vers un autre dossier. Le mettre sur cette version ?"
                    "\n\nOui : annulable dans Journaux.\nNon : on ne te le redemandera pas.")
        self.assertIn(question, EN)
        self.assertIn("Lancement automatique redirigé vers cette version", EN)
        self.assertIn("Lancement automatique", EN)
        self.assertNotIn("’", EN[question])


if __name__ == "__main__":
    unittest.main()
