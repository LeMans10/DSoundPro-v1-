# Changelog / Notas de Parche — DSoundPro

Registro cronológico de versiones, nuevas funciones, mejoras de rendimiento/UI y correcciones de errores de **DSoundPro**.

A partir de **`V2026.12.12`**, el proyecto utiliza versionado basado en fecha **`Vyyyy.mm.dd`** (y `versionCode` numérico `YYMMDD` en Android).

---

## [V2026.12.15] — 2026-12-15

### Añadido
- **Auto-actualización de `yt-dlp` integrada (Windows `.exe` y Android `.apk`)**: Descarga del wheel oficial desde PyPI con verificación SHA-256, protección anti zip-slip, recarga en caliente sin reiniciar la app, comprobación automática cada 24 h y rollback automático (`dsoundpro/ytdlp_updater.py` y paridad en `mobile_backend.py`).
- **Selector de carpetas de música local (Android y PC)**: Modal *"Elegir carpetas"* en **Descargas** (`GET`/`PUT /api/local/folders`) que excluye por defecto audios de WhatsApp/Telegram/grabaciones/tonos en Android y permite filtrar subcarpetas de `~/Music` en Windows.
- **Escáner QR en Sync Wi-Fi + URL manual**: Lector en vivo con cámara (100 % offline con `jsQR.js` + permiso `CAMERA` en Android) y opción desde foto/captura junto al formulario manual.
- **Recomendaciones de Inicio refrescables**: Botón **"Actualizar"** en *Recomendado para ti* (`GET /api/for-you?refresh=1&exclude=...`) en PC y Android.
- **Nuevo color de tema *"Naranja Sospechoso"* (`#FFA31A`)** y balance refinado de acentos del tema en PC y móvil.
- **Ventana nativa de Windows (Edge WebView2) + Controles en la vista previa de la barra de tareas**: Reemplaza el lanzamiento externo del navegador por una ventana propia (`pywebview`) con `ITaskbarList3::ThumbBarAddButtons` (`dsoundpro/win_taskbar.py`) para mostrar botones nativos **Anterior / Reproducir-Pausar / Siguiente** directamente en la miniatura de la barra de tareas de Windows.
- **Velocidad de reproducción con barra deslizable (`0.50x`–`2.00x`) + control de tono**: Slider continuo junto a chips rápidos y casilla *"Ajustar tono al cambiar velocidad"* (`preservesPitch`).
- **Consola de Efectos de Audio (Tab View + Combo Box)**:
  - **Ecualizador de 10 bandas (`60 Hz` a `16 kHz`)** con **Preamp (`-20` a `+20 dB`)**, botón **Habilitar**, modo **Pase 2** (doble cascada), 12 predefiniciones + presets personalizados (migración automática de presets antiguos de 5 bandas) y doble clic para resetear faders.
  - **Compresor dinámico** (7 controles: `RMS/pico`, `Ataque`, `Publicación`, `Umbral`, `Proporción`, `Radio Knee`, `Ganancia de maquillaje`) con limitador de seguridad anticlipping.
  - **Espacializador** (5 controles: `Tamaño`, `Anchura`, `Mojado`, `Seco`, `Húmedo`) mediante convolución acústica estéreo algorítmica en tiempo real.
  - **Ampliador estéreo** (4 controles: `Retraso`, `Retroalimentación`, `Diafonía`, `Mezcla seca`) con grafo nativo Haas + crossfeed L↔R idéntico a VLC.
  - **Avanzado — Ajustar tono (`-12` a `+12` semitonos)** en tiempo real sin alterar la velocidad mediante `AudioWorkletProcessor` (`static/js/pitch_shifter_worklet.js`).
- **Auditoría Bloques A, B y C**:
  - **Bloque A**: persistencia de `auto_update_ytdlp` en `SettingsUpdate`, sincronización en vivo de `state.downloadedIds`, protección de reordenado de playlists con filtro/orden activo, fix de `maybeStartDownloadPolling()` al activar offline en playlists, portada local en `~/Music` de Windows y prefetch gapless ligero por `Range`.
  - **Bloque B**: modales oscuros propios de confirmación (eliminando `confirm()` nativos), cierre global con `Escape`, accesibilidad/zoom móvil sin bloqueo, `color-scheme: dark`, `tabular-nums`, `aria-live="polite"` y estadísticas de portadas al importar playlists.
  - **Bloque C**: toasts con acción **"Deshacer"** (al quitar canciones de playlists o de *A continuación*), portadas en mosaico 2×2 para *Smart Playlists*, sub-pestañas *Canciones / Artistas / Álbumes* en Descargas offline, selección múltiple por lote (*Añadir a playlist / Descargar / Quitar*) y píldora de origen/calidad (*Offline MP3 / Local / Streaming HD*) en el reproductor.

### Mejorado y Corregido
- **Refresco automático de *A continuación***: `openFs()`, `visibilitychange` y `window.focus` ahora actualizan siempre la vista de cola/letra/ecualizador y metadatos al abrir o volver de segundo plano.
- **Sincronización y exportación de Me Gusta + bloqueo de auto-sincronización**: Los backups JSON y Sync Wi-Fi preservan `likes`, orden `liked_at` y `liked_track_ids`; además se bloquea sincronizar un dispositivo consigo mismo mediante verificación de loopback/IP local y `device_id` persistente.
- **Portadas en playlists importadas de Spotify y CSV**: Nuevo emparejamiento con puntuación (`_score_catalog_match`), concurrencia controlada con reintento ante límite de Deezer, fallback a iTunes Search API en PC y Android, rescate de portada por pista con Spotify oEmbed (`spotify:track:<id>`) y eliminación de portadas genéricas de playlist en canciones individuales.
- **Portadas offline/locales y en pantalla de bloqueo Android**: Extracción de carátulas incrustadas (`APIC`/`ID3`, `covr`, `pictures`, `metadata_block_picture`) incluso desde `/storage/emulated/0/...` y soporte completo en `AudioKeepAliveService.java`.
- **Cola aleatoria y selección en *A continuación***: `promoteAndPlayQueueIndex` mueve la canción seleccionada/aleatoria a `queueIndex + 1` sin descartar las canciones previas de la cola.

---

## [V12.12.26] — 2026-12-12

### Añadido
- **Importación de playlists por archivo CSV / Texto (hasta 300 canciones)**: Nueva pestaña en el modal *Importar Playlist* compatible con CSV de Spotify/Exportify y listas `Artista - Canción` (PC y Android, con selector nativo CSV/TXT en `MainActivity.java`).
- **Selector de Versiones Alternativas por canción**: Nueva opción *"Versiones alternativas / Audio"* en el menú de 3 puntos (filas y reproductor) que lista variantes etiquetadas (*Audio Oficial, Estudio, Orquestal/Synthesis, Demo, Acústica, En vivo, Remix, Video Oficial*) y fija la fuente seleccionada por el usuario (`pinned_sources`).
- **Bloque 3 — App Definitiva**:
  - **Playlists Inteligentes Automáticas**: *Favoritas del Mes*, *Olvidadas que te encantaban*, *Listo para Viaje (Offline)* y *Descubrimientos Recientes* en **Tu Biblioteca**.
  - **Búsqueda por Letra (`Por Letra`) + Modo Karaoke** inmersivo en pantalla completa.
  - **Drag & Drop en Cola y Playlists** + guardado de cola por lote (`/tracks/batch`).
  - **Pre-carga Gapless real**, **Reintentar/Descartar descargas fallidas**, **Editor de metadatos** para archivos locales, acceso rápido **Abrir carpeta de descargas** en Windows Tray y **buscador de actualización de `yt-dlp`** en Sistema.

### Mejorado y Corregido
- **Bloque 1 (Optimización y Caché)**: Calentamiento en segundo plano del caché LRU compatible con `Range`, locks anti-duplicados en `resolve_stream`, importación SQLite en 1 sola transacción, reutilización de `audio_cache/` y `pinned_sources` al descargar MP3, carga diferida de `yt-dlp` en Android, Service Worker Cache-First para `/static/` y preservación de `pinned_sources` + `auto_offline` en backups/Sync Wi-Fi (`bee62db`).
- **Bloque 2 (Escalabilidad y Batería)**: Renderizado progresivo por `IntersectionObserver` (lotes de 50 filas) en Playlists, Me Gusta y Descargas, y bypass automático de `AudioContext` cuando EQ está en `Flat` sin efectos activos.
- **Matching estudio-primero mejorado (ej. *Bring Me To Life* de Evanescence)**: Penalización estricta por palabra completa para variantes no solicitadas (`demo`, `synthesis`, `acoustic`, `unplugged`, `orchestral`, `bliss mix`, etc.) y auto-reparación de pistas previamente cacheadas.
- **Nuevo orden en Búsqueda**: Muestra primero las **3 mejores canciones**, luego los **Artistas** y después el **resto de canciones**.
- Corrección en `/api/settings` de escritorio (`SettingsUpdate`) para persistir `censorship_filter`, `audio_cache_mb` y `audio_output_id`.

---

## [V11.12.26] — 2026-12-11

### Añadido (Bloque C — Nuevos Features)
- **Letras interactivas (Tap-to-Seek)**: Toca cualquier línea de letra sincronizada para saltar instantáneamente a ese punto de la canción con reanudación automática y feedback háptico (`de2e0da`).
- **Fade-out suave de 15 s en Sleep Timer**: Desvanecimiento progresivo del volumen durante los últimos 15 segundos antes de pausar, con restauración limpia al cancelar o pausar (`de2e0da`).
- **Caché inteligente de audio LRU (offline automático)**: Almacenamiento local automático de streams reproducidos con límite configurable (300 MB por defecto), limpieza LRU, aislamiento por filtro de censura, estadísticas en Diagnóstico y botón para vaciar caché (`de2e0da`).
- **Importación de playlists y álbumes desde Spotify, Deezer y YouTube**: Soporte multi-plataforma por URL con validación allowlist HTTPS y emparejamiento automático en catálogo HD (`de2e0da`).
- **Tu Resumen Musical (estadísticas locales privadas)**: Nueva pestaña **Resumen** en **Tu Biblioteca** con reproducciones totales, minutos/horas escuchados, racha diaria, Me Gusta, descargas y Top 5 artistas/canciones (`de2e0da`).
- **Playlists "Disponible sin conexión" (Auto-Offline)**: Interruptor por playlist que descarga automáticamente las pistas faltantes y las que se añadan después (`de2e0da`).
- **Bandeja del sistema nativa de Windows (System Tray)**: Icono en el área de notificación al ejecutar `run.py`/`DSoundPro.exe` con auto-ocultado de consola, menú contextual (*Abrir*, *Mostrar/Ocultar consola*, *Salir*) y limpieza al cerrar (`de2e0da`).
- **Versionado automático por fecha (`Vdd.mm.yy`)**: Sincronización automática en PC, Android (`versionName`/`versionCode`), diagnósticos, guías y paquetes de release (`ef471ee`).
- **Selector de salida de audio (PC y Android)**: Nueva opción en **Configuración → Audio** para cambiar entre altavoces, auriculares, USB, HDMI o Bluetooth (en PC vía `AudioContext/HTMLAudio.setSinkId` + `selectAudioOutput`/`enumerateDevices`, y en Android vía puente nativo `AudioManager` + `AudioDeviceCallback` + acceso al selector de salida del sistema).
- **Importación de playlists ampliada a 300 canciones**: Corregidos errores de importación en PC (`self._http`) y Android (`_make_id`), paralelizado el emparejamiento de pistas (100 canciones en ~4–6 s), añadida paginación para Deezer/YouTube/Spotify hasta 300 canciones y ampliado el timeout de importación.

### Mejorado (Bloque B — UI/UX y Accesibilidad)
- **Skeleton loaders** al cargar vistas y **tarjetas de error contextuales** con botón de reintento (`9ae20a8`).
- Tarjeta héroe **"Continuar escuchando"** en la vista de Inicio (`9ae20a8`).
- **Configuración reorganizada en 4 pestañas** (*Apariencia, Audio, Perfil y Sistema*) (`9ae20a8`).
- Indicador táctil (*drag handle pill*) en el reproductor a pantalla completa, soporte de accesibilidad (`:focus-visible`, `prefers-reduced-motion`) y vibración háptica nativa en Android (`9ae20a8`).

### Corregido y Optimizado (Bloque A — Bugs y Rendimiento)
- Eliminado el aviso Toast nativo de Android al cambiar el temporizador desde la notificación (`37ed7fa`).
- Corrección de invalidación de caché de streams (`:0` / `:1` y claves simples) al reintentar o cambiar censura (`24e64d3`).
- Conexiones SQLite persistentes y pool HTTP compartido en PC y Android (`24e64d3`).
- Arranque más rápido en Android mediante sello de assets, reescalado/caché de carátulas de notificación, widget con `getForegroundService` + `SharedPreferences` y temporizador Android resistente a Doze vía `AlarmManager` (`24e64d3`).
- Timeouts de API con `AbortController`, límite acotado en caché de metadatos del frontend y actualizaciones quirúrgicas del DOM (`24e64d3`).

---

## [V10.12.26] — 2026-12-10

### Añadido
- **Iconografía Font Awesome 7.3.1 Free (self-hosted)**: Migración de iconos de la interfaz para funcionamiento 100% offline (`adec33b`, `203a840`).
- **Prioridad a Audio Oficial sobre Videos Musicales**: El motor de resolución penaliza videos musicales con efectos extra y prioriza pistas `Topic` / `Official Audio` (`7486365`).
- **Sin censura por defecto + Toggle de censura**: Reproducción de versiones explícitas/originales por defecto con interruptor opcional en Configuración (`7486365`).
- **Controles avanzados en notificación Android**: Botón de **Me Gusta (❤️)** y **Temporizador** con iconos vectoriales dinámicos que muestran los minutos o modo activo (`15`, `30`, `45`, `60`, `Fin`) directamente en el botón (`7486365`, `adec33b`, `1853a2a`).

---

## [V09.12.26] — 2026-12-09

### Añadido
- **Gesto Swipe-down en reproductor a pantalla completa**: Deslizar hacia abajo permite cerrar la vista del reproductor y regresar a la pantalla anterior (`e2baff0`, `ebea795`, `a273660`).
- **Bloque 1 de estabilidad y audio**: Manejo nativo de `AudioFocus` y pausa al desconectar auriculares (`ACTION_AUDIO_BECOMING_NOISY`), navegación con botón Atrás de Android, reanudación de última sesión, guardado de presets propios en el Ecualizador, prefetch offline de letras y pausa automática del visualizador para ahorrar batería (`a6a15bc`).
- **Bloques 2 y 3**: Historial de búsqueda, filtro/ordenación en colecciones, normalización de volumen, detección de duplicados, escaneo de MediaStore, crossfade dual-deck, widget Android, sincronización Wi-Fi de MP3 y panel de diagnóstico (`26e2aea`, `1880b54`).

### Corregido
- **Bug de pausa instantánea en Android**: Eliminada la solicitud duplicada de `AudioFocus` en `AudioKeepAliveService` que entraba en conflicto con Chromium WebView (`ba442f3`).
- **Matching de remixes y colaboradores**: Preservación obligatoria de calificadores de versión y artistas invitados (ej. *Dracula (with JENNIE)*) al resolver streams en YouTube (`db8be0c`, `7d85a52`).

---

## [V08.12.26] — 2026-12-08

### Añadido y Mejorado
- **Navegación táctil por gestos**: Swipe horizontal en el mini-reproductor con animación para cambiar de pista, swipe entre *Portada / Letra / A continuación* y swipe entre secciones principales (`debfbc1`, `bad61cd`).
- **Reorganización del Ecualizador**: Movido al menú desplegable de 3 puntos del reproductor para una barra superior más limpia (`7ae0734`, `e930542`).

### Corregido
- Corrección de menús en pantalla completa, adaptación responsiva de tarjetas en móvil y ocultado de mensajes falsos de error cuando una pista solo está cargando o cambiando rápido (`debfbc1`).

---

## [V07.12.26] — 2026-12-07

### Añadido
- **App Android independiente (Chaquopy + WebView)**: Código fuente Android nativo, servicio en segundo plano y controles multimedia en notificación (`d73625f`, `8197f88`).
- **Radio algorítmica "A continuación"**: Generación inteligente de cola en PC y Android (`8197f88`).
- **Animaciones de reproducción y logo**: Transición play/pausa, ondas animadas en el logo y estado de ecualizador en pista activa (`7459edc`, `b219183`).
- **Temas y personalización**: Apartado de Configuración con 6 paletas (*Azul Índigo intenso* por defecto, Verde Spotify, Rosa Pastel, Morado Real, Rojo YouTube y Amarillo Sol) y animaciones al cambiar de pestaña (`37076c2`, `ff0727f`, `2897812`, `2ea4246`).
- **Privacidad y perfiles**: Aprendizaje de gustos local, múltiples perfiles aislados, exportación/importación JSON y matching inteligente de YouTube para evitar reproducir canciones equivocadas del mismo artista (`ff0727f`).
- **Nueva identidad visual "D"**: Logo nativo sin texto sobrante, iconos adaptativos Android, favicon sin caché obsoleta y refresco automático del icono en el Explorador de Windows (`2ea4246`, `85807c5`, `2f04678`, `4eb9047`).
- **Header móvil limpio**: Retirados los botones redundantes de QR e Importar en la cabecera móvil (`2ea4246`).

### Seguridad
- Endurecimiento de backends Desktop y Android contra SSRF, path traversal, exposición LAN sin token y cabeceras HTTP inseguras (`d73838f`).

---

## [V22.11.26] — 2026-11-22

### Lanzamiento inicial
- Primera versión funcional de **DSoundPro**: reproductor estilo Spotify en Python (FastAPI + SPA), streaming HD, descargas MP3/M4A sin DRM con metadatos ID3, letras sincronizadas, ecualizador de 5 bandas, playlists y conexión a celular vía código QR (`ee3fe9f`).
