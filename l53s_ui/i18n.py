"""Shared language handling (GUI-free). Tools add their own texts with register()."""
from .storage import atomic_write, data_file

LANGS = ["en", "de", "es", "fr"]
NAMES = ["English", "Deutsch", "Español", "Français"]
FILE = data_file("language.txt")
current = 0
S = {}


def register(strings):
    S.update(strings)


def load():
    global current
    try:
        code = FILE.read_text(encoding="utf-8").strip()
        if code in LANGS:
            current = LANGS.index(code)
    except (OSError, UnicodeDecodeError):
        pass


def set_lang(index):
    """Switch the language. Returns False if the choice could not be saved."""
    global current
    current = index
    try:
        atomic_write(FILE, LANGS[index])
        return True
    except OSError:
        return False


def t(key, *args):
    return S[key][current].format(*args)


register({
    "settings": ("Settings", "Einstellungen", "Ajustes", "Paramètres"),
    "language": ("Language", "Sprache", "Idioma", "Langue"),
    "scheme":   ("Color scheme", "Farbschema", "Esquema de color", "Palette"),
    "fontl":    ("Font", "Schriftart", "Fuente", "Police"),
    "size":     ("Size", "Größe", "Tamaño", "Taille"),
    "boot":     ("Boot animation", "Boot-Animation", "Animación de inicio", "Animation de démarrage"),
    "updates":  ("Check for updates", "Nach Updates suchen", "Buscar actualizaciones", "Mises à jour"),
    "reset":    ("Reset", "Zurücksetzen", "Restablecer", "Réinitialiser"),
    "online":   ("ONLINE", "ONLINE", "EN LÍNEA", "EN LIGNE"),
    "browse":   ("Browse", "Durchsuchen", "Examinar", "Parcourir"),
    "nofolder": ("Folder not found: {}", "Ordner nicht gefunden: {}", "Carpeta no encontrada: {}", "Dossier introuvable : {}"),
    "error":    ("Error: {}", "Fehler: {}", "Error: {}", "Erreur : {}"),
    "confirm":  ("Confirm", "Bestätigen", "Confirmar", "Confirmer"),
    "working":  ("working …", "arbeite …", "trabajando …", "en cours …"),
    "save_fail": ("Could not save. Check that the folder %APPDATA%\\l53s is writable and the disk isn't full.",
                  "Speichern fehlgeschlagen. Prüfe, ob der Ordner %APPDATA%\\l53s beschreibbar und die Festplatte nicht voll ist.",
                  "No se pudo guardar. Comprueba que la carpeta %APPDATA%\\l53s permita escribir y que el disco no esté lleno.",
                  "Enregistrement impossible. Vérifie que le dossier %APPDATA%\\l53s est accessible en écriture et que le disque n'est pas plein."),
    "modules_n": ("{} modules", "{} Module", "{} módulos", "{} modules"),
    "c_purple":  ("Purple", "Lila", "Morado", "Violet"),
    "c_blue":    ("Blue", "Blau", "Azul", "Bleu"),
    "c_cyan":    ("Cyan", "Türkis", "Cian", "Cyan"),
    "c_teal":    ("Teal", "Petrol", "Petróleo", "Sarcelle"),
    "c_green":   ("Green", "Grün", "Verde", "Vert"),
    "c_lime":    ("Lime", "Limette", "Lima", "Citron vert"),
    "c_yellow":  ("Yellow", "Gelb", "Amarillo", "Jaune"),
    "c_orange":  ("Orange", "Orange", "Naranja", "Orange"),
    "c_coral":   ("Coral", "Koralle", "Coral", "Corail"),
    "c_red":     ("Red", "Rot", "Rojo", "Rouge"),
    "c_pink":    ("Pink", "Pink", "Rosa", "Rose"),
    "c_magenta": ("Magenta", "Magenta", "Magenta", "Magenta"),
    "c_mono":    ("Mono", "Mono", "Mono", "Mono"),
    # dialogs, messages, settings, keyboard
    "yes": ("Yes", "Ja", "Sí", "Oui"),
    "no": ("No", "Nein", "No", "Non"),
    "cancel": ("Cancel", "Abbrechen", "Cancelar", "Annuler"),
    "cancelled": ("cancelled", "abgebrochen", "cancelado", "annulé"),
    "copied": ("copied", "kopiert", "copiado", "copié"),
    "new_output": ("new output", "neue Ausgabe", "nueva salida", "nouvelle sortie"),
    "saved_ok": ("saved ✓", "gespeichert ✓", "guardado ✓", "enregistré ✓"),
    "offline": ("OFFLINE", "OFFLINE", "SIN CONEXIÓN", "HORS LIGNE"),
    "discard": ("Discard", "Verwerfen", "Descartar", "Abandonner"),
    "unapplied": ("unapplied changes",
        "nicht übernommene Änderungen",
        "cambios sin aplicar",
        "modifications non appliquées"),
    "skip_hint": ("click or press any key to skip",
        "klicken oder Taste drücken zum Überspringen",
        "haz clic o pulsa una tecla para saltar",
        "clique ou appuie sur une touche pour passer"),
    "no_recent": ("no folders used yet",
        "noch keine Ordner benutzt",
        "aún no hay carpetas usadas",
        "aucun dossier utilisé"),
    "err_host": ("Host not found.", "Host nicht gefunden.", "Host no encontrado.", "Hôte introuvable."),
    "err_timeout": ("Timed out, no answer.",
        "Zeitüberschreitung, keine Antwort.",
        "Tiempo agotado, sin respuesta.",
        "Délai dépassé, pas de réponse."),
    "err_access": ("Access denied.", "Zugriff verweigert.", "Acceso denegado.", "Accès refusé."),
    "err_refused": ("Connection refused.", "Verbindung abgelehnt.", "Conexión rechazada.", "Connexion refusée."),
    "err_connection": ("The connection was interrupted.",
        "Die Verbindung wurde unterbrochen.",
        "Se interrumpió la conexión.",
        "La connexion a été interrompue."),
    "tip_star": ("Add to or remove from favorites",
        "Zu Favoriten hinzufügen oder entfernen",
        "Añadir o quitar de favoritos",
        "Ajouter aux favoris ou retirer"),
    "tip_open": ("Open this folder in Explorer",
        "Diesen Ordner im Explorer öffnen",
        "Abrir esta carpeta en el Explorador",
        "Ouvrir ce dossier dans l'Explorateur"),
    "tip_recent": ("Recently used folders", "Zuletzt benutzte Ordner", "Carpetas usadas recientemente", "Dossiers récents"),
    "tip_copy": ("Click to copy", "Klicken zum Kopieren", "Clic para copiar", "Cliquer pour copier"),
    "tip_dismiss": ("Hide this message", "Diese Meldung ausblenden", "Ocultar este mensaje", "Masquer ce message"),
    "tip_fold": ("Make the sidebar narrow",
        "Seitenleiste schmal machen",
        "Estrechar la barra lateral",
        "Réduire la barre latérale"),
    "tip_unfold": ("Make the sidebar wide",
        "Seitenleiste breit machen",
        "Ensanchar la barra lateral",
        "Élargir la barre latérale"),
    "set_look": ("Appearance", "Aussehen", "Apariencia", "Apparence"),
    "set_motion": ("Motion", "Bewegung", "Movimiento", "Mouvement"),
    "set_start": ("Start and window", "Start und Fenster", "Inicio y ventana", "Démarrage et fenêtre"),
    "set_behaviour": ("Behaviour", "Verhalten", "Comportamiento", "Comportement"),
    "set_keys": ("Keyboard shortcuts", "Tastenkürzel", "Atajos de teclado", "Raccourcis clavier"),
    "density": ("Density", "Abstände", "Densidad", "Densité"),
    "density_comfortable": ("Comfortable", "Normal", "Cómoda", "Confortable"),
    "density_compact": ("Compact", "Kompakt", "Compacta", "Compacte"),
    "motion": ("Animations", "Animationen", "Animaciones", "Animations"),
    "motion_fast": ("Fast", "Schnell", "Rápidas", "Rapides"),
    "motion_normal": ("Normal", "Normal", "Normales", "Normales"),
    "motion_relaxed": ("Relaxed", "Gemütlich", "Relajadas", "Tranquilles"),
    "motion_off": ("Off", "Aus", "Desactivadas", "Désactivées"),
    "motion_note": ("\"Off\" also turns off the splash screen, blinking and pulsing",
        "„Aus“ schaltet auch Startbildschirm, Blinken und Pulsieren ab",
        "«Desactivadas» quita también la pantalla de inicio, los parpadeos y los pulsos",
        "« Désactivées » coupe aussi l'écran de démarrage, les clignotements et pulsations"),
    "start_page": ("Open at start", "Beim Start öffnen", "Abrir al iniciar", "Ouvrir au démarrage"),
    "start_last": ("Last used page", "Zuletzt benutzte Seite", "Última página usada", "Dernière page utilisée"),
    "remember_window": ("Remember window size and position",
        "Fenstergröße und -position merken",
        "Recordar tamaño y posición de la ventana",
        "Mémoriser la taille et la position de la fenêtre"),
    "sidebar_compact": ("Narrow sidebar", "Schmale Seitenleiste", "Barra lateral estrecha", "Barre latérale étroite"),
    "tooltips": ("Show tooltips", "Kurzhinweise anzeigen", "Mostrar descripciones emergentes", "Afficher les infobulles"),
    "prebuild_pages": ("Prepare pages in the background",
        "Seiten im Hintergrund vorbereiten",
        "Preparar páginas en segundo plano",
        "Préparer les pages en arrière-plan"),
    "prebuild_note": ("pages open without a hitch the first time",
        "Seiten öffnen sich schon beim ersten Mal ohne Ruckeln",
        "las páginas se abren sin tirones la primera vez",
        "les pages s'ouvrent sans à-coup dès la première fois"),
    "notify_done": ("When a long job is finished",
        "Wenn eine lange Aufgabe fertig ist",
        "Cuando termina una tarea larga",
        "Quand une longue tâche est terminée"),
    "notify_off": ("Do nothing", "Nichts tun", "No hacer nada", "Ne rien faire"),
    "notify_flash": ("Flash in the taskbar",
        "In der Taskleiste blinken",
        "Parpadear en la barra de tareas",
        "Clignoter dans la barre des tâches"),
    "notify_flash_sound": ("Flash and play a sound",
        "Blinken und Ton abspielen",
        "Parpadear y sonar",
        "Clignoter et émettre un son"),
    "notify_note": ("only for jobs over 10 seconds while you use another window",
        "nur bei Aufgaben über 10 Sekunden, während du ein anderes Fenster benutzt",
        "solo con tareas de más de 10 segundos mientras usas otra ventana",
        "seulement pour les tâches de plus de 10 secondes, si tu utilises une autre fenêtre"),
    "clock": ("Clock in the status bar",
        "Uhr in der Statusleiste",
        "Reloj en la barra de estado",
        "Horloge dans la barre d'état"),
    "clock_24h": ("24 hours", "24 Stunden", "24 horas", "24 heures"),
    "clock_12h": ("12 hours (AM/PM)", "12 Stunden (AM/PM)", "12 horas (AM/PM)", "12 heures (AM/PM)"),
    "clock_off": ("Off", "Aus", "Desactivado", "Désactivée"),
    "k_search": ("search modules", "Module suchen", "buscar módulos", "chercher un module"),
    "k_page": ("open a module by its position in the sidebar, favorites first",
        "Modul nach Position in der Seitenleiste öffnen, Favoriten zuerst",
        "abrir un módulo por su posición en la barra lateral, favoritos primero",
        "ouvrir un module selon sa position dans la barre latérale, favoris d'abord"),
    "k_settings": ("open the settings", "Einstellungen öffnen", "abrir los ajustes", "ouvrir les paramètres"),
    "k_next": ("next module", "nächstes Modul", "módulo siguiente", "module suivant"),
    "k_previous": ("previous module", "vorheriges Modul", "módulo anterior", "module précédent"),
    "k_back": ("back to the page before",
        "zurück zur vorigen Seite",
        "volver a la página anterior",
        "revenir à la page précédente"),
    "k_whatsnew": ("what's new", "Neuheiten", "novedades", "nouveautés"),
    "k_enter": ("run the page's action from an input field",
        "Aktion der Seite aus einem Eingabefeld starten",
        "ejecutar la acción de la página desde un campo",
        "lancer l'action de la page depuis un champ"),
    "k_ctrl_enter": ("apply the settings, check proxies, save a terminal shortcut",
        "Einstellungen übernehmen, Proxys prüfen, Terminal-Kurzbefehl speichern",
        "aplicar ajustes, comprobar proxies, guardar un atajo de terminal",
        "appliquer les réglages, vérifier les proxys, enregistrer un raccourci terminal"),
    "k_esc": ("clear the search, close a dialog, stop editing a note",
        "Suche leeren, Dialog schließen, Bearbeiten einer Notiz abbrechen",
        "vaciar la búsqueda, cerrar un diálogo, dejar de editar una nota",
        "vider la recherche, fermer un dialogue, arrêter la modification d'une note"),
    "k_clear": ("clear the terminal", "Terminal leeren", "limpiar la terminal", "effacer le terminal"),
})
