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
    "c_teal":    ("Teal", "Petrol", "Verde azulado", "Sarcelle"),
    "c_green":   ("Green", "Grün", "Verde", "Vert"),
    "c_lime":    ("Lime", "Limette", "Lima", "Citron vert"),
    "c_yellow":  ("Yellow", "Gelb", "Amarillo", "Jaune"),
    "c_orange":  ("Orange", "Orange", "Naranja", "Orange"),
    "c_coral":   ("Coral", "Koralle", "Coral", "Corail"),
    "c_red":     ("Red", "Rot", "Rojo", "Rouge"),
    "c_pink":    ("Pink", "Pink", "Rosa", "Rose"),
    "c_magenta": ("Magenta", "Magenta", "Magenta", "Magenta"),
    "c_mono":    ("Mono", "Mono", "Mono", "Mono"),
})
