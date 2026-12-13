"""Lancer TidyDeck avec Windows (réduit) : nécessaire pour que les rappels fonctionnent sans y penser.
Simple entrée « Run » de ton compte, visible et modifiable dans l'onglet Démarrage."""
import os
import re
import sys
from Shared.Utils import registry
from Services.Logger.journal import register_undo

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "TidyDeck"


def command():
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        exe = w if os.path.exists(w) else exe
    script = os.path.abspath(sys.argv[0])
    return f'"{exe}" "{script}" --minimized' if not getattr(sys, "frozen", False) else f'"{exe}" --minimized'


def is_enabled():
    return registry.read("HKCU", RUN, NAME) is not None


def cible():
    """Le fichier que l'entrée « Run » essaie de lancer ('' si aucune entrée)."""
    val = registry.read("HKCU", RUN, NAME) or ""
    m = re.match(r'^"([^"]+)"', val) or re.match(r"^([^\s]+)", val)
    return m.group(1) if m else ""


def entree_orpheline():
    """Vrai si l'entrée de démarrage pointe vers un fichier qui n'existe plus.

    Cas réel : l'utilisateur met TidyDeck à jour dans un autre dossier puis supprime
    l'ancien (ou supprime le dossier à la main) sans avoir décoché « Lancer avec
    Windows ». Windows rejoue alors une erreur à chaque démarrage."""
    c = cible()
    return bool(c) and not os.path.exists(c)


def _norm(chemin):
    """Forme comparable d'un chemin : absolu, casse et séparateurs normalisés."""
    return os.path.normcase(os.path.abspath(chemin))


def _chemins_refuses(cfg):
    liste = (cfg or {}).get("autostart_skipped_paths")
    return {_norm(p) for p in liste if isinstance(p, str) and p} if isinstance(liste, list) else set()


def evaluer_entree(minimized, cfg):
    """Décide quoi faire de l'entrée « Run » quand TidyDeck démarre. Ne touche à rien.

    Renvoie :
      "rien"      : on ne fait rien (lancé depuis les sources, lancé par Windows avec
                    --minimized, pas d'entrée, entrée déjà sur cette copie, ou
                    l'utilisateur a déjà refusé de changer pour ce dossier) ;
      "rediriger" : l'entrée vise un fichier qui n'existe plus (ancien dossier supprimé) ;
      "demander"  : l'entrée vise une AUTRE copie de TidyDeck qui existe encore.

    Un lancement avec --minimized ne modifie jamais le registre : c'est Windows qui
    ouvre la session, personne n'est là pour répondre ni pour être prévenu."""
    if minimized or not getattr(sys, "frozen", False):
        return "rien"
    visee = cible()
    if not visee:
        return "rien"
    if _norm(visee) == _norm(sys.executable):
        return "rien"
    if not os.path.exists(visee):
        return "rediriger"
    if _norm(visee) in _chemins_refuses(cfg):
        return "rien"
    return "demander"


def rediriger_entree(journal=None):
    """Remet l'entrée « Run » sur CETTE copie de TidyDeck, avec une ligne annulable
    dans Journaux. Renvoie True si l'entrée est bien à jour, False sinon (aucune
    exception : un échec d'écriture ne doit jamais empêcher TidyDeck de démarrer)."""
    avant = registry.read("HKCU", RUN, NAME)
    voulu = command()
    try:
        registry.write("HKCU", RUN, NAME, voulu, kind=1)         # REG_SZ
    except OSError:
        from Shared.Utils import depannage
        depannage.noter("Services/Reminders/autostart.py:rediriger_entree")
        return False
    if registry.read("HKCU", RUN, NAME) != voulu:
        return False
    if journal is not None:
        try:
            journal.add("autostart",
                        "Lancement automatique redirigé vers cette version",
                        ("{v0} : valeur « {v1} » ({v2} → {v3})."
                         ).format(v0=registry.full_path('HKCU', RUN), v1=NAME,
                                  v2=avant or "", v3=voulu),
                        {"prev": avant})
        except Exception:
            from Shared.Utils import depannage
            depannage.noter("Services/Reminders/autostart.py:journal")
    return True


def refuser_chemin(cfg, chemin):
    """Mémorise un dossier pour lequel l'utilisateur a répondu « Non » : on ne lui
    reposera pas la question. Sans doublon. Renvoie True si le chemin est ajouté.
    L'appelant enregistre la configuration."""
    liste = cfg.get("autostart_skipped_paths")
    if not isinstance(liste, list):
        liste = cfg["autostart_skipped_paths"] = []
    if not chemin or _norm(chemin) in {_norm(p) for p in liste if isinstance(p, str) and p}:
        return False
    liste.append(os.path.abspath(chemin))
    return True


def reparer_entree_orpheline(journal=None, minimized=False):
    """Si l'entrée vise un fichier disparu (ancien dossier supprimé), la REDIRIGE vers
    cette copie au lieu de la supprimer : le lancement avec Windows continue de
    fonctionner après une mise à jour. Renvoie l'ancien chemin visé, ou '' s'il n'y
    avait rien à faire (ou si TidyDeck tourne depuis les sources, ou en --minimized)."""
    if evaluer_entree(minimized, None) != "rediriger":
        return ""
    mort = cible()
    return mort if rediriger_entree(journal) else ""


def set_enabled(on, journal):
    prev = registry.read("HKCU", RUN, NAME)
    if on:
        registry.write("HKCU", RUN, NAME, command(), kind=1)       # REG_SZ
    else:
        registry.delete("HKCU", RUN, NAME)
    ok = is_enabled() == on
    if ok:
        journal.add("autostart", "TidyDeck " + ("se lancera avec Windows (réduit)" if on else "ne se lance plus avec Windows"),
                    f"{registry.full_path('HKCU', RUN)} — valeur « {NAME} »", {"prev": prev})
    return ok


@register_undo("autostart")
def _undo(d):
    if d["prev"] is None:
        registry.delete("HKCU", RUN, NAME)
    else:
        registry.write("HKCU", RUN, NAME, d["prev"], kind=1)
    return "Lancement automatique de TidyDeck remis comme avant."
