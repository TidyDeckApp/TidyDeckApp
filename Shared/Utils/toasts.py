"""Notifications Windows coupées par le mode Discret : on rétablit ce qu'on a coupé.

Le mode Discret peut couper les notifications Windows (ToastEnabled = 0) et mémorise
la valeur d'origine dans la configuration (`toasts_prev`). Elles sont remises quand on
quitte le mode. Si TidyDeck est fermé avant ce rétablissement (plantage, écriture
refusée, ancienne version), la valeur d'origine reste mémorisée alors que le mode
n'est plus actif : on la remet au démarrage suivant, sans rien écraser d'autre."""
from Shared.Utils import registry

TOAST_KEY = r"Software\Microsoft\Windows\CurrentVersion\PushNotifications"


def _valeur_d_origine(prev):
    return prev if isinstance(prev, int) and not isinstance(prev, bool) else 1


def retablir_orphelines(cfg, journal=None):
    """À appeler au démarrage. Renvoie :
      "rien"      : le mode est actif, ou rien n'était mémorisé ;
      "retablies" : les notifications étaient encore coupées par nous : elles sont remises ;
      "nettoyees" : elles étaient déjà dans l'état d'origine (ou la clé n'existe pas) :
                    on oublie seulement la valeur mémorisée, on n'écrit rien ;
      "echec"     : écriture refusée : la valeur reste mémorisée, nouvel essai au prochain
                    démarrage, jamais d'exception.

    On ne rétablit QUE si Windows indique encore ToastEnabled = 0 : si tu as réglé les
    notifications toi-même entre-temps, ton réglage n'est pas écrasé."""
    prev = cfg.get("toasts_prev")
    if prev is None or cfg.get("stream_mode"):
        return "rien"
    voulu = _valeur_d_origine(prev)
    try:
        actuel = registry.read("HKCU", TOAST_KEY, "ToastEnabled")
        if actuel == 0 and voulu != 0:
            registry.write("HKCU", TOAST_KEY, "ToastEnabled", voulu)
            etat = "retablies"
        else:
            etat = "nettoyees"
    except OSError:
        from Shared.Utils import depannage
        depannage.noter("Shared/Utils/toasts.py:retablir_orphelines")
        return "echec"
    cfg["toasts_prev"] = None
    if etat == "retablies" and journal is not None:
        try:
            journal.add("notifications", "Notifications Windows rétablies",
                        ("{v0} : valeur « ToastEnabled » remise à {v1} (le mode Discret avait été "
                         "quitté sans les rétablir).").format(
                             v0=registry.full_path("HKCU", TOAST_KEY), v1=voulu),
                        None)
        except Exception:
            from Shared.Utils import depannage
            depannage.noter("Shared/Utils/toasts.py:journal")
    return etat
