from l53s_ui import register

register({
    # sidebar categories
    "cat_system":  ("System", "System", "Sistema", "Système"),
    "cat_files":   ("Files", "Dateien", "Archivos", "Fichiers"),
    "cat_media":   ("Media", "Medien", "Multimedia", "Médias"),
    "cat_network": ("Network", "Netzwerk", "Red", "Réseau"),
    # media pages
    "download":    ("Download", "Download", "Descargar", "Téléchargement"),
    "d_download":  ("youtube and more to mp3 or mp4", "YouTube und mehr als MP3 oder MP4", "youtube y más a mp3 o mp4", "youtube et plus en mp3 ou mp4"),
    "convert":     ("Convert", "Konvertieren", "Convertir", "Convertir"),
    "d_convert":   ("turn video files into mp3", "Videodateien in MP3 umwandeln", "convertir vídeos en mp3", "convertir des vidéos en mp3"),
    "login_hint":  ("if YouTube asks for a bot check, pick the browser you are logged in with", "falls YouTube einen Bot-Check will, wähle den Browser, in dem du angemeldet bist", "si YouTube pide verificación, elige el navegador con tu sesión", "si YouTube demande une vérification, choisis le navigateur où tu es connecté"),
    "bot_check":   ("YouTube wants a sign-in check. Set LOGIN to the browser where you are logged in to YouTube, then try again. (Close that browser first, as it can lock its cookies.)", "YouTube verlangt einen Anmelde-Check. Stelle LOGIN auf den Browser, in dem du bei YouTube angemeldet bist, und versuche es erneut. (Schließe den Browser vorher, er kann seine Cookies sperren.)", "YouTube pide verificación de inicio de sesión. Pon LOGIN en el navegador donde tienes sesión en YouTube e inténtalo de nuevo. (Ciérralo antes, puede bloquear sus cookies.)", "YouTube demande une vérification de connexion. Mets LOGIN sur le navigateur où tu es connecté à YouTube, puis réessaie. (Ferme-le d'abord, il peut verrouiller ses cookies.)"),
    "need_ffmpeg": ("This video needs ffmpeg for MP4 (video and audio come separately). Install it (winget install ffmpeg) or put ffmpeg.exe next to the tool, then try again.", "Dieses Video braucht ffmpeg für MP4 (Video und Ton kommen getrennt). Installiere es (winget install ffmpeg) oder lege ffmpeg.exe neben das Tool, dann erneut versuchen.", "Este vídeo necesita ffmpeg para MP4 (vídeo y audio vienen por separado). Instálalo (winget install ffmpeg) o pon ffmpeg.exe junto a la herramienta, luego reintenta.", "Cette vidéo a besoin de ffmpeg pour le MP4 (vidéo et audio séparés). Installe-le (winget install ffmpeg) ou place ffmpeg.exe à côté de l'outil, puis réessaie."),
    "download_now":("Download", "Herunterladen", "Descargar", "Télécharger"),
    "pick_videos": ("Choose files", "Dateien wählen", "Elegir archivos", "Choisir des fichiers"),
    "convert_now": ("Convert", "Umwandeln", "Convertir", "Convertir"),
    "convert_hint":("output folder empty = save next to each file", "Zielordner leer = neben die jeweilige Datei speichern", "carpeta de salida vacía = junto a cada archivo", "dossier de sortie vide = à côté de chaque fichier"),
    "converted":   ("{} file(s) converted.", "{} Datei(en) umgewandelt.", "{} archivo(s) convertido(s).", "{} fichier(s) convertis."),
    "no_ytdlp":    ("yt-dlp is not installed. Run build_exe.bat again, or: pip install yt-dlp", "yt-dlp ist nicht installiert. Starte build_exe.bat erneut, oder: pip install yt-dlp", "yt-dlp no está instalado. Ejecuta build_exe.bat de nuevo, o: pip install yt-dlp", "yt-dlp n'est pas installé. Relance build_exe.bat, ou : pip install yt-dlp"),
    "no_ffmpeg":   ("ffmpeg not found. MP3 and high-quality MP4 need it. Install it (winget install ffmpeg) or put ffmpeg.exe next to the tool.", "ffmpeg nicht gefunden. MP3 und hochwertige MP4 brauchen es. Installiere es (winget install ffmpeg) oder lege ffmpeg.exe neben das Tool.", "ffmpeg no encontrado. MP3 y MP4 de alta calidad lo necesitan. Instálalo (winget install ffmpeg) o pon ffmpeg.exe junto a la herramienta.", "ffmpeg introuvable. MP3 et MP4 haute qualité en ont besoin. Installe-le (winget install ffmpeg) ou place ffmpeg.exe à côté de l'outil."),
    # pages
    "sysinfo":   ("System info", "Systeminfo", "Info del sistema", "Infos système"),
    "d_sysinfo": ("cpu, gpu, usage, temperatures, drives – live", "CPU, GPU, Auslastung, Temperaturen, Laufwerke – live", "cpu, gpu, uso, temperaturas, unidades – en vivo", "cpu, gpu, charge, températures, lecteurs – en direct"),
    "sort":      ("Sort folder", "Ordner sortieren", "Ordenar carpeta", "Trier dossier"),
    "d_sort":    ("organize files into folders by type", "Dateien nach Typ in Ordner einsortieren", "organizar archivos en carpetas por tipo", "ranger les fichiers par type"),
    "dupes":     ("Duplicates", "Duplikate", "Duplicados", "Doublons"),
    "d_dupes":   ("find identical files by content", "identische Dateien anhand des Inhalts finden", "encontrar archivos idénticos por contenido", "trouver les fichiers identiques par contenu"),
    "biggest":   ("Largest files", "Größte Dateien", "Archivos grandes", "Gros fichiers"),
    "d_biggest": ("find what eats your disk space", "Platzfresser auf der Festplatte finden", "encontrar lo que ocupa espacio", "trouver ce qui prend de la place"),
    "checksum":  ("Checksum", "Prüfsumme", "Checksum", "Checksum"),
    "d_checksum":("compute and verify md5 / sha1 / sha256", "MD5 / SHA1 / SHA256 berechnen und prüfen", "calcular y verificar md5 / sha1 / sha256", "calculer et vérifier md5 / sha1 / sha256"),
    "network":   ("Network", "Netzwerk", "Red", "Réseau"),
    "d_network": ("ip addresses, ping, ports and speed test", "IP-Adressen, Ping, Ports und Speedtest", "direcciones ip, ping, puertos y velocidad", "adresses ip, ping, ports et débit"),
    "cleanup":   ("Cleanup", "Aufräumen", "Limpieza", "Nettoyage"),
    "d_cleanup": ("remove empty folders and old temp files", "leere Ordner und alte Temp-Dateien entfernen", "borrar carpetas vacías y temporales antiguos", "supprimer dossiers vides et vieux fichiers temp"),
    "notes":     ("Notes", "Notizen", "Notas", "Notes"),
    "d_notes":   ("save paths with a name and jump there in explorer", "Pfade mit Namen speichern und direkt im Explorer öffnen", "guarda rutas con un nombre y ábrelas en el explorador", "enregistrer des chemins avec un nom et les ouvrir dans l'explorateur"),
    # notes
    "new":       ("New entry", "Neuer Eintrag", "Nueva entrada", "Nouvelle entrée"),
    "n_name":    ("name", "Name", "nombre", "nom"),
    "n_path":    ("path", "Pfad", "ruta", "chemin"),
    "n_note":    ("note (optional)", "Notiz (optional)", "nota (opcional)", "note (facultatif)"),
    "n_folder":  ("Folder", "Ordner", "Carpeta", "Dossier"),
    "n_file":    ("File", "Datei", "Archivo", "Fichier"),
    "save":      ("Save", "Speichern", "Guardar", "Enregistrer"),
    "open":      ("Open", "Öffnen", "Abrir", "Ouvrir"),
    "edit":      ("Edit", "Bearbeiten", "Editar", "Modifier"),
    "delete":    ("Delete", "Löschen", "Borrar", "Supprimer"),
    "search":    ("search …", "suchen …", "buscar …", "rechercher …"),
    "n_need":    ("Please enter a name and a path.", "Bitte Name und Pfad eingeben.", "Introduce un nombre y una ruta.", "Entrez un nom et un chemin."),
    "n_missing": ("path not found", "Pfad nicht gefunden", "ruta no encontrada", "chemin introuvable"),
    "n_gone":    ("This path no longer exists:\n{}", "Dieser Pfad existiert nicht mehr:\n{}", "Esta ruta ya no existe:\n{}", "Ce chemin n'existe plus :\n{}"),
    "n_del_q":   ("Delete the entry \"{}\"? (The file itself is not touched.)", "Eintrag \"{}\" löschen? (Die Datei selbst bleibt unverändert.)", "¿Borrar la entrada \"{}\"? (El archivo no se toca.)", "Supprimer l'entrée « {} » ? (Le fichier n'est pas touché.)"),
    "n_empty":   ("No entries yet. Add a path above.", "Noch keine Einträge. Füge oben einen Pfad hinzu.", "Aún no hay entradas. Añade una ruta arriba.", "Aucune entrée. Ajoutez un chemin ci-dessus."),
    "n_count":   ("{} entries", "{} Einträge", "{} entradas", "{} entrées"),
    # general
    "nofile":    ("File not found.", "Datei nicht gefunden.", "Archivo no encontrado.", "Fichier introuvable."),
    "invalid":   ("Invalid input.", "Ungültige Eingabe.", "Entrada no válida.", "Saisie invalide."),
    "scan":      ("Scan", "Scannen", "Escanear", "Analyser"),
    "preview":   ("Preview", "Vorschau", "Vista previa", "Aperçu"),
    # system
    "host":      ("Host", "Host", "Equipo", "Hôte"),
    "computer":  ("Computer", "Rechner", "Equipo", "Ordinateur"),
    "system":    ("System", "System", "Sistema", "Système"),
    "uptime":    ("Uptime", "Laufzeit", "Activo", "Durée"),
    "uptimef":   ("{} d  {} h  {} min", "{} T  {} Std  {} Min", "{} d  {} h  {} min", "{} j  {} h  {} min"),
    "drives":    ("Drives", "Laufwerke", "Unidades", "Lecteurs"),
    "used_of":   ("{} / {}", "{} / {}", "{} / {}", "{} / {}"),
    "driver":    ("Driver", "Treiber", "Controlador", "Pilote"),
    "drv_ok":    ("up to date", "aktuell", "actualizado", "à jour"),
    "drv_old":   ("maybe outdated", "evtl. veraltet", "quizá antiguo", "peut-être ancien"),
    "drv_unknown": ("date unknown", "Datum unbekannt", "fecha desconocida", "date inconnue"),
    "drv_note":  ("Driver status is estimated from the driver date — the exact newest version is shown by your GPU app (NVIDIA / AMD / Intel).",
                  "Treiberstatus geschätzt aus dem Treiberdatum — die genaue neueste Version zeigt die App deiner Grafikkarte (NVIDIA / AMD / Intel).",
                  "El estado del controlador se estima por la fecha — la versión exacta la muestra la app de tu GPU (NVIDIA / AMD / Intel).",
                  "L'état du pilote est estimé d'après la date — la version exacte est indiquée par l'app de ta carte (NVIDIA / AMD / Intel)."),
    # backup
    "backup":    ("Backup", "Backup", "Copia de seguridad", "Sauvegarde"),
    "d_backup":  ("save and restore your notes and settings",
                  "Notizen und Einstellungen sichern und wiederherstellen",
                  "guarda y restaura tus notas y ajustes",
                  "sauvegarde et restaure tes notes et réglages"),
    "bk_create": ("Create backup", "Backup erstellen", "Crear copia", "Créer une sauvegarde"),
    "bk_restore": ("Restore backup", "Backup wiederherstellen", "Restaurar copia", "Restaurer une sauvegarde"),
    "bk_hint":   ("Saves notes, settings, language and any future data into one .zip file — keep it to carry everything over to the next version.",
                  "Sichert Notizen, Einstellungen, Sprache und künftige Daten in einer .zip-Datei — damit nimmst du alles in die nächste Version mit.",
                  "Guarda notas, ajustes, idioma y datos futuros en un .zip — para llevarlo todo a la próxima versión.",
                  "Enregistre notes, réglages, langue et données futures dans un .zip — pour tout garder dans la prochaine version."),
    "bk_restore_hint": ("Pick a backup .zip to bring your notes and settings back.",
                  "Wähle eine Backup-.zip, um Notizen und Einstellungen zurückzuholen.",
                  "Elige un .zip de copia para recuperar tus notas y ajustes.",
                  "Choisis un .zip de sauvegarde pour récupérer tes notes et réglages."),
    "bk_save":   ("Save backup", "Backup speichern", "Guardar copia", "Enregistrer"),
    "bk_pick":   ("Choose backup file", "Backup-Datei wählen", "Elegir archivo", "Choisir un fichier"),
    "bk_done":   ("backup saved: {}", "Backup gespeichert: {}", "copia guardada: {}", "sauvegarde enregistrée : {}"),
    "bk_restored": ("restored {} item(s) — restart the app to apply",
                  "{} Einträge wiederhergestellt — starte das Programm neu, damit alles übernommen wird",
                  "{} elementos restaurados — reinicia la app para aplicar",
                  "{} éléments restaurés — redémarre l'app pour appliquer"),
    "bk_none":   ("nothing to back up yet", "noch nichts zu sichern", "nada que respaldar aún", "rien à sauvegarder pour l'instant"),
    "bk_bad":    ("not a valid l53s backup", "keine gültige l53s-Sicherung", "copia l53s no válida", "sauvegarde l53s non valide"),
    "bk_confirm": ("Restore this backup? Your current notes and settings will be overwritten.",
                  "Dieses Backup wiederherstellen? Aktuelle Notizen und Einstellungen werden überschrieben.",
                  "¿Restaurar esta copia? Tus notas y ajustes actuales se sobrescribirán.",
                  "Restaurer cette sauvegarde ? Tes notes et réglages actuels seront écrasés."),
    "bk_restart": ("Restored. Please restart the Multitool so everything is loaded.",
                  "Wiederhergestellt. Bitte starte das Multitool neu, damit alles geladen wird.",
                  "Restaurado. Reinicia el Multitool para que todo se cargue.",
                  "Restauré. Redémarre le Multitool pour tout charger."),
    # system info: usage + temperatures
    "usage":     ("Usage", "Auslastung", "Uso", "Utilisation"),
    "temps":     ("Temperatures", "Temperaturen", "Temperaturas", "Températures"),
    "temp_na":   ("n/a", "n/v", "n/d", "n/d"),
    "temp_note": ("Windows exposes only some temperatures without admin rights; parts shown as n/a can't be read here.",
                  "Windows gibt ohne Adminrechte nur manche Temperaturen frei; mit n/v markierte Teile lassen sich hier nicht auslesen.",
                  "Windows solo expone algunas temperaturas sin permisos de admin; las partes con n/d no se pueden leer aquí.",
                  "Windows n'expose que certaines températures sans droits admin ; les parties en n/d ne sont pas lisibles ici."),
    "drv_check": ("newest version: check your GPU app (NVIDIA / AMD / Intel)",
                  "neueste Version: in der App deiner Grafikkarte prüfen (NVIDIA / AMD / Intel)",
                  "versión más reciente: revísala en la app de tu GPU (NVIDIA / AMD / Intel)",
                  "dernière version : à vérifier dans l'app de ta carte (NVIDIA / AMD / Intel)"),
    # download retry hint
    "dl_retry":  ("Some links fail on the first try (YouTube throttling). Just press Download again — a second or third try usually works.",
                  "Manche Links klappen beim ersten Versuch nicht (YouTube-Drosselung). Einfach nochmal auf Download klicken — beim zweiten oder dritten Mal geht es meist.",
                  "Algunos enlaces fallan al primer intento (límite de YouTube). Pulsa Descargar otra vez — al segundo o tercer intento suele funcionar.",
                  "Certains liens échouent au premier essai (limitation YouTube). Reclique sur Télécharger — au deuxième ou troisième essai ça marche en général."),
    # settings: autostart, updates, uninstall
    "autostart": ("Start with Windows", "Mit Windows starten", "Iniciar con Windows", "Démarrer avec Windows"),
    "check_updates": ("Check for updates", "Nach Updates suchen", "Buscar actualizaciones", "Chercher des mises à jour"),
    "update_now": ("Update now", "Jetzt aktualisieren", "Actualizar ahora", "Mettre à jour"),
    "checking":  ("checking …", "prüfe …", "comprobando …", "vérification …"),
    "update_available": ("update available: {}", "Update verfügbar: {}", "actualización disponible: {}", "mise à jour disponible : {}"),
    "up_to_date": ("you have the latest version ({})", "du hast die neueste Version ({})", "tienes la última versión ({})", "tu as la dernière version ({})"),
    "update_fail": ("could not check for updates", "Update-Prüfung fehlgeschlagen", "no se pudo comprobar", "échec de la vérification"),
    "update_page": ("opening the download page …", "öffne die Download-Seite …", "abriendo la página de descarga …", "ouverture de la page de téléchargement …"),
    "update_banner": ("Update available: {}", "Update verfügbar: {}", "Actualización disponible: {}", "Mise à jour disponible : {}"),
    "uninstall": ("Uninstall", "Deinstallieren", "Desinstalar", "Désinstaller"),
    "uninstall_q": ("Delete the entire Multitool folder and ALL its data (settings, notes)? Backups you saved elsewhere are kept. This closes the app and cannot be undone.",
                  "Den kompletten Multitool-Ordner und ALLE Daten (Einstellungen, Notizen) löschen? Woanders gespeicherte Backups bleiben. Das schließt die App und lässt sich nicht rückgängig machen.",
                  "¿Eliminar toda la carpeta del Multitool y TODOS sus datos (ajustes, notas)? Las copias guardadas en otro lugar se conservan. Cierra la app y no se puede deshacer.",
                  "Supprimer tout le dossier du Multitool et TOUTES ses données (réglages, notes) ? Les sauvegardes ailleurs sont conservées. Ferme l'app, irréversible."),
    "danger_zone": ("Danger zone", "Gefahrenzone", "Zona de peligro", "Zone de danger"),
    "lightmode": ("Light mode (white)", "Heller Modus (Weiß)", "Modo claro (blanco)", "Mode clair (blanc)"),
    "d_settings": ("colors, language, updates and more", "Farben, Sprache, Updates und mehr", "colores, idioma, updates y más", "couleurs, langue, mises à jour et plus"),
    "loading": ("loading", "lädt", "cargando", "chargement"),
    "apply": ("Apply", "Übernehmen", "Aplicar", "Appliquer"),
    "apply_hint": ("Pick your settings above, then press Apply — nothing changes until you do.",
                  "Oben alles einstellen, dann Übernehmen drücken — vorher ändert sich nichts.",
                  "Elige los ajustes arriba y pulsa Aplicar — nada cambia hasta entonces.",
                  "Choisis tes réglages ci-dessus puis appuie sur Appliquer — rien ne change avant."),
    # what's new (bell)
    "whatsnew":     ("What's new", "Neuheiten", "Novedades", "Nouveautés"),
    "whatsnew_sub": ("everything new in v{}", "alles Neue in v{}", "todo lo nuevo en v{}", "tout le nouveau en v{}"),
    "whatsnew_body": (
        "White mode (light theme) that works with all 13 color schemes\n"
        "Expanded system info: GPU + driver, live CPU/RAM usage and temperatures\n"
        "Settings now live inside the menu — no extra window\n"
        "One-click updates: check and auto-update right here, plus a start-up notice\n"
        "Apply button: changes only take effect once you press it\n"
        "Smooth slide-in animation on every menu switch\n"
        "Start with Windows (autostart) and a clean uninstall\n"
        "Faster builds: ffmpeg is bundled into the app and cached\n"
        "Fixes: driver status, white-mode background, hidden tabs, loading screen",
        "Heller Modus (White-Mode) für alle 13 Farbschemata\n"
        "Erweiterte System-Infos: GPU + Treiber, CPU-/RAM-Auslastung und Temperaturen\n"
        "Einstellungen jetzt direkt im Menü — kein extra Fenster\n"
        "Ein-Klick-Updates: hier prüfen und automatisch aktualisieren, plus Hinweis beim Start\n"
        "Übernehmen-Button: Änderungen greifen erst auf Klick\n"
        "Sanfte Slide-in-Animation bei jedem Menüwechsel\n"
        "Mit Windows starten (Autostart) und sauberes Deinstallieren\n"
        "Schnellere Builds: ffmpeg ist in die App eingebettet und gecacht\n"
        "Fixes: Treiber-Status, White-Mode-Hintergrund, unsichtbare Reiter, Ladescreen",
        "Modo claro (white mode) para los 13 esquemas de color\n"
        "Info del sistema ampliada: GPU + driver, uso de CPU/RAM y temperaturas\n"
        "Los ajustes ahora están dentro del menú — sin ventana extra\n"
        "Actualización con un clic: comprobar y actualizar aquí, más aviso al iniciar\n"
        "Botón Aplicar: los cambios solo se aplican al pulsarlo\n"
        "Animación suave de entrada en cada cambio de menú\n"
        "Iniciar con Windows (autoarranque) y desinstalación limpia\n"
        "Compilaciones más rápidas: ffmpeg incluido en la app y en caché\n"
        "Arreglos: estado del driver, fondo del modo claro, pestañas, pantalla de carga",
        "Mode clair (white mode) pour les 13 palettes de couleurs\n"
        "Infos système étendues : GPU + pilote, utilisation CPU/RAM et températures\n"
        "Les réglages sont maintenant dans le menu — sans fenêtre séparée\n"
        "Mise à jour en un clic : vérifier et mettre à jour ici, plus un avis au démarrage\n"
        "Bouton Appliquer : les changements ne s'appliquent qu'après l'avoir pressé\n"
        "Animation d'entrée fluide à chaque changement de menu\n"
        "Démarrer avec Windows (autostart) et désinstallation propre\n"
        "Builds plus rapides : ffmpeg intégré à l'app et mis en cache\n"
        "Corrections : état du pilote, fond du mode clair, onglets, écran de chargement",
    ),
    # sort
    "sort_now":  ("Sort now", "Jetzt sortieren", "Ordenar ahora", "Trier"),
    "nosort":    ("No files to sort.", "Keine Dateien zum Sortieren.", "No hay archivos para ordenar.", "Aucun fichier à trier."),
    "nfiles":    ("{} file(s)", "{} Datei(en)", "{} archivo(s)", "{} fichier(s)"),
    "move_q":    ("Move {} files?", "{} Dateien verschieben?", "¿Mover {} archivos?", "Déplacer {} fichiers ?"),
    "sorted":    ("{} files sorted.", "{} Dateien sortiert.", "{} archivos ordenados.", "{} fichiers triés."),
    "c_img":     ("Images", "Bilder", "Imágenes", "Images"),
    "c_vid":     ("Videos", "Videos", "Vídeos", "Vidéos"),
    "c_mus":     ("Music", "Musik", "Música", "Musique"),
    "c_doc":     ("Documents", "Dokumente", "Documentos", "Documents"),
    "c_tab":     ("Spreadsheets", "Tabellen", "Hojas de cálculo", "Tableurs"),
    "c_ppt":     ("Presentations", "Präsentationen", "Presentaciones", "Présentations"),
    "c_zip":     ("Archives", "Archive", "Comprimidos", "Archives"),
    "c_exe":     ("Programs", "Programme", "Programas", "Programmes"),
    "c_code":    ("Code", "Code", "Código", "Code"),
    "c_other":   ("Other", "Sonstiges", "Otros", "Autres"),
    # duplicates / biggest
    "nodupes":   ("No duplicates found.", "Keine Duplikate gefunden.", "No se encontraron duplicados.", "Aucun doublon trouvé."),
    "wasted":    ("{} groups · wasted space: {}", "{} Gruppen · verschwendeter Platz: {}", "{} grupos · espacio desperdiciado: {}", "{} groupes · espace perdu : {}"),
    "sel_dupes": ("Select dupes", "Duplikate wählen", "Elegir duplicados", "Choisir doublons"),
    "sel_none":  ("Select none", "Nichts wählen", "Ninguno", "Aucun"),
    "del_sel":   ("Recycle Bin", "Papierkorb", "Papelera", "Corbeille"),
    "selected":  ("{} selected · {}", "{} ausgewählt · {}", "{} seleccionados · {}", "{} sélectionnés · {}"),
    "keepone":   ("Keep at least one file of each group.", "Behalte mindestens eine Datei pro Gruppe.", "Conserva al menos un archivo de cada grupo.", "Gardez au moins un fichier par groupe."),
    "del_q":     ("Move {} files ({}) to the Recycle Bin?", "{} Dateien ({}) in den Papierkorb verschieben?", "¿Mover {} archivos ({}) a la papelera?", "Mettre {} fichiers ({}) à la corbeille ?"),
    "deleted":   ("{} files moved to the Recycle Bin.", "{} Dateien in den Papierkorb verschoben.", "{} archivos movidos a la papelera.", "{} fichiers mis à la corbeille."),
    "toomany":   ("showing the {} largest groups", "die {} größten Gruppen werden angezeigt", "se muestran los {} grupos más grandes", "affichage des {} plus grands groupes"),
    "oldest":    ("oldest", "älteste", "más antiguo", "le plus ancien"),
    "howmany":   ("top", "Top", "top", "top"),
    # hash
    "pickfile":  ("Choose file", "Datei wählen", "Elegir archivo", "Choisir"),
    "compute":   ("Compute", "Berechnen", "Calcular", "Calculer"),
    "expected":  ("expected", "erwartet", "esperado", "attendu"),
    "hmatch":    ("[+] MATCH – file is unchanged", "[+] TREFFER – Datei ist unverändert", "[+] COINCIDE – archivo sin cambios", "[+] OK – fichier inchangé"),
    "hnomatch":  ("[-] NO MATCH", "[-] KEINE ÜBEREINSTIMMUNG", "[-] NO COINCIDE", "[-] NE CORRESPOND PAS"),
    # network
    "myip":      ("My IPs", "Meine IPs", "Mis IP", "Mes IP"),
    "speed":     ("Speed test", "Speedtest", "Velocidad", "Débit"),
    "checkport": ("Check port", "Port prüfen", "Puerto", "Port"),
    "local":     ("local", "lokal", "local", "locale"),
    "public":    ("public", "öffentlich", "pública", "publique"),
    "na":        ("unavailable", "nicht verfügbar", "no disponible", "indisponible"),
    "p_open":    ("port {} on {} is OPEN", "Port {} auf {} ist OFFEN", "puerto {} en {} ABIERTO", "port {} sur {} OUVERT"),
    "closed":    ("port {} on {} is closed or filtered", "Port {} auf {} ist geschlossen oder gefiltert", "puerto {} en {} cerrado o filtrado", "port {} sur {} fermé ou filtré"),
    "dl":        ("downloading test file …", "lade Testdatei …", "descargando archivo de prueba …", "téléchargement du fichier test …"),
    # cleanup
    "emptyf":    ("Empty folders", "Leere Ordner", "Carpetas vacías", "Dossiers vides"),
    "tempf":     ("Temp files > 24 h", "Temp-Dateien > 24 h", "Temporales > 24 h", "Fichiers temp > 24 h"),
    "remove":    ("Remove", "Entfernen", "Borrar", "Supprimer"),
    "clean":     ("Clean", "Leeren", "Limpiar", "Nettoyer"),
    "noempty":   ("No empty folders.", "Keine leeren Ordner.", "No hay carpetas vacías.", "Aucun dossier vide."),
    "rm_q":      ("Remove {} empty folders?", "{} leere Ordner entfernen?", "¿Borrar {} carpetas vacías?", "Supprimer {} dossiers vides ?"),
    "removed":   ("{} folders removed.", "{} Ordner entfernt.", "{} carpetas borradas.", "{} dossiers supprimés."),
    "tempinfo":  ("{} files · {}", "{} Dateien · {}", "{} archivos · {}", "{} fichiers · {}"),
    "temp_q":    ("Permanently delete {} temp files ({})?", "{} Temp-Dateien ({}) endgültig löschen?", "¿Borrar definitivamente {} archivos temporales ({})?", "Supprimer définitivement {} fichiers temp ({}) ?"),
    "freed":     ("{} freed (locked files skipped).", "{} freigegeben (gesperrte Dateien übersprungen).", "{} liberados (archivos bloqueados omitidos).", "{} libérés (fichiers verrouillés ignorés)."),
})
