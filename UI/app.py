import time
import tkinter as tk
from tkinter import messagebox
from Services.Logger.journal import Journal
from Shared.Utils import config, quarantine, privacy, registry
from Shared.Utils.common import IS_WINDOWS, APP_NAME, relaunch_as_admin, appliquer_icone, identifier_processus_tache
from Shared.Utils import instance
from UI import theme
from UI import tray
from UI.components import Sidebar, ModeBanner
from UI.Home.home import HomePage
from UI.Pages.check_page import ChecksPage
from UI.Pages.services_page import ServicesPage
from UI.Pages.tweaks_page import TweaksPage
from UI.Pages.debloat_page import DebloatPage
from UI.Pages.clean_page import CleanPage
from UI.Pages.startup_page import StartupPage
from UI.Pages.storage_page import StoragePage
from UI.Pages.games_page import GamesPage
from UI.Pages.journal_page import JournalPage
from UI.Pages.reminders_page import RemindersPage
from UI.Pages.settings_page import SettingsPage, ConfigPage
from UI.Pages.profile_page import ProfilePage
from UI.Pages.about_page import AboutPage
from UI.Pages.info_pc_page import InfoPCPage
from UI.PreInstall.welcome import show_welcome
from UI import routine
from UI.toast import show_toast
from Services.Reminders.scheduler import Scheduler, MESSAGES, notif_for
from Services.Reminders import autostart
from Shared.Utils import winui
from Shared.Utils import toasts
from Shared.Utils.toasts import TOAST_KEY
from Shared.Utils import lang, tkmsg
from Core.Health.report import run_checks
from Shared.Utils.lang import T

NAV_ITEMS = [
    "Accueil",
    ("Nettoyer", ["Nettoyage", "Fichiers et résidus"]),
    ("Régler Windows", ["Calmer Windows", "Démarrage",
                        ("Services", "Admin"), ("Applications préinstallées", "Avancé")]),
    "Jeu et live",
    "Rappels bien-être",
    ("Suivre", ["État des lieux", "Journaux", "Info PC"]),
    ("Paramètres", ["Apparence et modes", "Configuration", "Sauvegarde et transfert"]),
    "À propos",
]
ADVANCED_ONLY = {"Applications préinstallées"}
SERENE_TOP = ["Accueil", "Nettoyage", "Calmer Windows",
              "Rappels bien-être", "État des lieux", "Jeu et live"]

_PAGE_CLASSES = {
    "Accueil": HomePage,
    "Nettoyage": CleanPage,
    "Fichiers et résidus": StoragePage,
    "Calmer Windows": TweaksPage,
    "Démarrage": StartupPage,
    "Services": ServicesPage,
    "Applications préinstallées": DebloatPage,
    "Jeu et live": GamesPage,
    "Rappels bien-être": RemindersPage,
    "État des lieux": ChecksPage,
    "Journaux": JournalPage,
    "Info PC": InfoPCPage,
    "Apparence et modes": SettingsPage,
    "Configuration": ConfigPage,
    "Sauvegarde et transfert": ProfilePage,
    "À propos": AboutPage,
}


class _PagesLazies(dict):
    """Pages construites à la première visite : à l'ouverture, seule la page
    affichée est fabriquée (les 16 d'un coup, c'était ~1 seconde de trop)."""

    def __init__(self, app):
        dict.__init__(self)
        self._app = app

    def __missing__(self, cle):
        if cle not in _PAGE_CLASSES:
            raise KeyError(cle)
        page = self._app._fabrique_page(cle)
        self[cle] = page
        return page

    def __contains__(self, cle):
        return dict.__contains__(self, cle) or cle in _PAGE_CLASSES


def flatten_nav(items):
    out = []
    for it in items:
        if isinstance(it, tuple):
            for c in it[1]:
                out.append((c[0], c[1]) if isinstance(c, tuple) else (c, None))
        else:
            out.append((it, None))
    return out


class Context:
    root = cfg = journal = theme = status_colors = symbols = app = None

    def __init__(self):
        self.cache, self.loading = {}, set()

    @property
    def advanced(self):
        return self.cfg["advanced"]

    @property
    def scale(self):
        return theme.SIZES[self.cfg["text_size"]]

    def mask(self, text):
        return privacy.mask(text, self.cfg["stream_mode"])

    def save(self):
        config.save(self.cfg)

    def ask_admin(self, confirm=True):
        if not IS_WINDOWS:
            messagebox.showinfo("TidyDeck", T("Les droits administrateur ne concernent que Windows."))
            return
        if confirm and not messagebox.askyesno("Droits administrateur",
                                               "TidyDeck va se relancer avec les droits administrateur.\n"
                                               "Windows te demandera ton accord. Continuer ?"):
            return
        if relaunch_as_admin():
            self.root.destroy()
        else:
            messagebox.showwarning("TidyDeck", T("La demande a été refusée ou n'a pas pu partir. Rien n'a changé."))


class App:
    def __init__(self, minimized=False):
        self._minimized = minimized
        self.ctx = Context()
        self.ctx.cfg = config.load()
        lang.set_lang(self.ctx.cfg.get("lang", "fr"))
        tkmsg.installe()
        self.ctx.journal = Journal()
        autostart.reparer_entree_orpheline(self.ctx.journal, minimized)
        if toasts.retablir_orphelines(self.ctx.cfg, self.ctx.journal) != "rien":
            self.ctx.save()
        if not self.ctx.cfg["installed"]:
            self.ctx.cfg["installed"] = time.strftime(T("%Y-%m-%d %H:%M:%S"))
        quarantine.purge(self.ctx.cfg["quarantine_days"])
        instance.activer_dpi()          # avant tk.Tk() : apres, c'est trop tard
        identifier_processus_tache()    # idem : la tache doit porter l'identite TidyDeck
        self.root = self.ctx.root = tk.Tk()
        self.ctx.app = self
        self.title = T("{v0} — Le ménage de ton PC, tout en douceur").format(v0=APP_NAME)
        self.root.title(self.title)
        appliquer_icone(self.root)   # avant la 1re image : apres, la tache a deja sa plume Tk
        self.root.bind("<FocusIn>", lambda e: self.root.title(self.title))
        self._size_window()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.pages = {}
        self.current_page = None
        self.build()
        if self.ctx.cfg["first_run"]:
            self.ctx.cfg["first_run"] = False
            self.ctx.save()
            show_welcome(self.ctx, self.rebuild)
        else:
            self.root.after(1500, self._question_autostart)
            self.root.after(2500, self.maybe_remind)
        self.scheduler = Scheduler(self.ctx, self.show_reminder, self.flash_reminder)
        self.scheduler.start()
        if minimized:
            self.root.after(400, self.root.iconify)
        self.prefetch()
        self.root.after(600, self._poll_tray)

    def prefetch(self):
        """Rechauffe les lectures lentes pendant que l'utilisateur prend ses marques.

        Le relevé matériel coute ~4,5 s (PowerShell + WMI) : il ne doit jamais tomber
        sur le chemin d'un clic. On le lance des que la fenetre est en place ; il est
        en plus garde 12 h sur disque, donc en pratique la page « Info PC » s'affiche
        deja prte. En cas de clic pendant le relevé, le verrou du module evite de
        payer deux fois."""
        from Core.SystemInfo import hardware
        from UI.components import run_bg

        def job():
            try:
                hardware.load()
            except Exception:  # noqa: BLE001  un prefetch rate n'est pas grave
                from Shared.Utils import depannage
                depannage.noter("UI/app.py:149")
        run_bg(self.root, job, lambda r, e: None)

    def _size_window(self):
        if getattr(self, "_sized_once", False):
            # Rebuild (theme/taille/mode) : on garde la position actuelle de la fenetre,
            # on ne re-centre pas et on ne reimplose pas la geometrie par defaut.
            return
        self._sized_once = True
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # Taille standard identique pour tous les modes (stabilite de l'interface) :
        # 1200 x 750, reduite seulement si l'ecran est plus petit.
        w, h = min(1200, sw - 20), min(750, sh - 40)
        self._fen_h = h
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 3)}")
        self.root.minsize(min(900, w), min(600, h))

    def on_close(self):
        # Trois choix exclusifs (Configuration) : « tray » n'est proposé que si
        # l'icône existe vraiment ; sinon on retombe sur la barre des tâches.
        action = self.ctx.cfg.get("close_action", "quit")
        if action == "tray":
            if tray.afficher(T("Ouvrir TidyDeck"), T("Quitter TidyDeck")):
                self.root.withdraw()      # discret pres de l'horloge ; l'icene ramene la fenetre
                return
            self.root.iconify()
        elif action == "minimize":
            self.root.iconify()
        else:
            tray.retirer()
            self.root.destroy()

    # --- zone de notification (option « pres de l'horloge ») ---
    def _poll_tray(self):
        for ev in tray.events():
            if ev == "restore":
                self._tray_restore()
            elif ev == "quit":
                self._tray_quit()
        self.root.after(250, self._poll_tray)

    def _tray_restore(self):
        tray.retirer()
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def _tray_quit(self):
        tray.retirer()
        self.root.destroy()

    def build(self, keep=None):
        self.ctx.theme, self.ctx.status_colors, self.ctx.symbols = theme.apply(self.root, self.ctx.cfg)

        self.main = tk.Frame(self.root, bg=self.ctx.theme["bg"])
        self.main.pack(fill="both", expand=True)

        self.sidebar = Sidebar(self.main, self._nav_items(), self._on_nav, self.ctx.theme,
                             disabled=self._nav_disabled(), scale=self.ctx.scale,
                             hauteur=getattr(self, "_fen_h", 750))
        self.sidebar.pack(side="left", fill="y")

        self.content = tk.Frame(self.main, bg=self.ctx.theme["bg"])
        self.content.pack(side="left", fill="both", expand=True, padx=(16, 0))
        self._wrap_avail = 0
        self.content.bind("<Configure>", self._on_content_resize)

        # Banniere PARTAGEE (Mode Jeu + Mode Discret) placee dans la zone de contenu :
        # la sidebar garde toute sa hauteur. Les pages vivent dans pages_host, ce qui
        # garde la banniere au-dessus d'elles quel que soit l'ordre des pack().
        self.pages_host = tk.Frame(self.content, bg=self.ctx.theme["bg"])
        self.pages_host.pack(side="top", fill="both", expand=True)
        self.banner = ModeBanner(self.content, self.ctx, self.exit_mode, before=self.pages_host)
        self.banner.refresh()

        self.pages = _PagesLazies(self)

        target = keep if keep in self.pages else "Accueil"
        self.goto(target)

    def _fabrique_page(self, cle):
        classe = _PAGE_CLASSES[cle]
        if cle == "Accueil":
            return classe(self.pages_host, self.ctx, self.goto)
        if cle == "État des lieux":
            return classe(self.pages_host, self.ctx,
                          lambda: run_checks(self.ctx.cfg["serenity"]), "health")
        if cle in ("Apparence et modes", "Configuration"):
            return classe(self.pages_host, self.ctx, self.apply_appearance)
        return classe(self.pages_host, self.ctx)

    def goto(self, name):
        if name not in self.pages:
            return
        self.sidebar.select(name)

    def _fit_wrap(self, page):
        from UI.components import clamp_wrap
        avail = getattr(self, "_wrap_avail", 0)
        if not avail:
            w = self.content.winfo_width()
            avail = max(60, w - 48)
        clamp_wrap(page, avail)

    def _on_content_resize(self, e):
        self._wrap_avail = max(60, e.width - 48)
        if self.current_page in self.pages:
            self._fit_wrap(self.pages[self.current_page])

    def _nav_disabled(self):
        return set() if self.ctx.advanced else set(ADVANCED_ONLY)

    def _nav_items(self):
        if not self.ctx.cfg.get("serenity"):
            return NAV_ITEMS
        rest = []
        for name, badge in flatten_nav(NAV_ITEMS):
            if name in SERENE_TOP:
                continue
            rest.append((name, badge) if badge else name)
        return list(SERENE_TOP) + [("PLUS", rest, False)]

    def _on_nav(self, name):
        if name in ADVANCED_ONLY and not self.ctx.advanced:
            return
        if name not in self.pages:
            for item in NAV_ITEMS:
                if isinstance(item, tuple) and item[0] == name and item[1]:
                    name = item[1][0]
                    break
            else:
                return
        for page in self.pages.values():
            page.pack_forget()
        self.current_page = name
        page = self.pages[name]
        page.pack(fill="both", expand=True)
        self.root.update_idletasks()
        self._fit_wrap(page)
        if hasattr(page, "on_show"):
            page.on_show()

    def current(self):
        return self.current_page

    def apply_appearance(self, prev=None):
        if prev is not None and self.ctx.cfg["stream_mode"] != prev.get("stream_mode"):
            self._stream_toasts(self.ctx.cfg["stream_mode"])
        self.rebuild()

    def exit_mode(self, key):
        """Sortie d'un mode depuis la banniere : un clic, aucune confirmation.
        Le Mode Jeu et le Mode Discret sont independants : quitter l'un laisse l'autre."""
        self.ctx.cfg[key] = False
        self.ctx.save()
        if key == "stream_mode":
            self._stream_toasts(False)
        self.rebuild()

    def _stream_toasts(self, on):
        if not IS_WINDOWS:
            return
        cfg = self.ctx.cfg
        try:
            if on:
                if messagebox.askyesno("Mode Discret", "Couper aussi les notifications Windows pendant que le mode est actif ?\n"
                                       "(Elles seront rétablies quand tu quitteras ce mode.)"):
                    cfg["toasts_prev"] = registry.read("HKCU", TOAST_KEY, "ToastEnabled")
                    cfg["toasts_prev"] = 1 if cfg["toasts_prev"] is None else cfg["toasts_prev"]
                    registry.write("HKCU", TOAST_KEY, "ToastEnabled", 0)
            elif cfg.get("toasts_prev") is not None:
                registry.write("HKCU", TOAST_KEY, "ToastEnabled", cfg["toasts_prev"])
                cfg["toasts_prev"] = None
            self.ctx.save()        # la valeur d'origine doit survivre à une fermeture brutale
        except OSError as e:
            messagebox.showwarning("TidyDeck", T("Impossible de modifier les notifications : {err}").format(err=e))

    def _question_autostart(self):
        """Mise à jour dans un autre dossier : l'entrée « Lancer avec Windows » vise
        peut-être encore l'ancienne copie. Une seule question douce, jamais en
        --minimized (c'est Windows qui lance, personne n'est là pour répondre)."""
        if not IS_WINDOWS or getattr(self, "_minimized", False):
            return
        try:
            if autostart.evaluer_entree(False, self.ctx.cfg) != "demander":
                return
            ancien = autostart.cible()
            self._question_ouverte = True
            try:
                oui = messagebox.askyesno(
                    "Lancement automatique",
                    "Le lancement automatique pointe vers un autre dossier. Le mettre sur cette version ?\n\n"
                    "Oui : annulable dans Journaux.\nNon : on ne te le redemandera pas.")
            finally:
                self._question_ouverte = False
            if oui:
                autostart.rediriger_entree(self.ctx.journal)
            elif autostart.refuser_chemin(self.ctx.cfg, ancien):
                self.ctx.save()
        except Exception:  # noqa: BLE001  une question ratée ne doit jamais gêner le démarrage
            from Shared.Utils import depannage
            depannage.noter("UI/app.py:_question_autostart")

    def maybe_remind(self):
        cfg = self.ctx.cfg
        if getattr(self, "_question_ouverte", False):
            self.root.after(3000, self.maybe_remind)   # une seule fenêtre à la fois
            return
        if not cfg["reminder"] or cfg["first_run"]:
            return
        fmt = T("%Y-%m-%d %H:%M:%S")

        def days(ts):
            return (time.time() - time.mktime(time.strptime(ts, fmt))) / 86400 if ts else 9999
        if days(cfg.get("last_calm") or cfg["installed"]) >= 30 and days(cfg.get("last_reminder")) >= 30:
            cfg["last_reminder"] = time.strftime(fmt)
            self.ctx.save()
            if messagebox.askyesno("Petit rappel doux 🌿", "Ça fait un moment : on fait un petit nettoyage de 10 secondes ?\n\n"
                                   "(Une seule validation, rien n'est supprimé tout de suite, tout est annulable.)"):
                self.goto("Accueil")
                routine.gentle_clean(self.ctx, self.pages["Accueil"], self.pages["Accueil"].on_show)

    def show_reminder(self, kind, test=False):
        notif = notif_for(self.ctx.cfg, kind)
        if test and notif == "none":
            notif = "visual"   # « Tester » montre toujours quelque chose
        if notif == "none":
            return
        title, text, countdown = MESSAGES[kind]
        if notif in ("visual", "both"):
            show_toast(self.ctx, title, text, countdown, on_snooze=None if test else (lambda: self.scheduler.snooze(kind)))
        if notif in ("sound", "both"):
            from Shared.Utils import sound
            try:
                v = float(self.ctx.cfg.get("sound_volume", 70)) / 100.0
            except (TypeError, ValueError):
                v = 0.7
            sound.play(self.ctx.cfg.get("custom_sound") or None, v)

    def flash_reminder(self, kind):
        winui.flash_taskbar(self.root)
        self.root.title(f"{self.title}   ·   {MESSAGES[kind][0]}")

    def rebuild(self):
        keep = self.current()
        self.ctx.save()
        lang.set_lang(self.ctx.cfg.get("lang", "fr"))
        tkmsg.installe()   # la langue peut changer à chaud
        self.title = T("{v0} — Le ménage de ton PC, tout en douceur").format(v0=APP_NAME)
        self.root.title(self.title)
        self._size_window()
        for w in self.root.winfo_children():
            w.destroy()
        self.build(keep)
        self.root.focus_set()

    def run(self):
        self.root.mainloop()
