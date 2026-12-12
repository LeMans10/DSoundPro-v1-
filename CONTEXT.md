# DSoundPro — Contexto del Proyecto y Catálogo de Features

> **Versión actual:** `V11.12.26` (versionado basado en fecha `Vdd.mm.yy`; Android `versionCode` `YYMMDD` = `261211`)  
> **Última actualización:** 11 de diciembre de 2026

Documento vivo de referencia técnica y funcional de **DSoundPro**. Resume la arquitectura, todas las funcionalidades implementadas, decisiones de diseño, seguridad, paridad PC/Android y el flujo de compilación y pruebas.

---

## 1. Visión General

**DSoundPro** es una plataforma de música multi-dispositivo **100% local, privada y sin DRM** inspirada en Spotify. Funciona en tres modalidades sincronizadas con la misma interfaz web moderna:

1. **Escritorio Windows (`DSoundPro.exe`)**: Aplicación portable empaquetada con PyInstaller (Python + FastAPI + Uvicorn + FFmpeg + `yt-dlp`), ventana estilo app nativa (`Edge/Chrome --app`) e icono en la bandeja del sistema de Windows (*System Tray*).
2. **Android Independiente (`DSoundPro_Vdd.mm.yy_Android.apk`)**: APK firmado v2 con Python 3.15 embebido vía Chaquopy + servidor HTTP local multihilo + Android WebView + servicio nativo en primer plano, controles de notificación, widget y almacenamiento directo en `Música/DSoundPro`.
3. **Celular / Navegador en red local (LAN + PWA)**: Acceso mediante código QR desde PC en el mismo Wi-Fi con autenticación por token de sesión y soporte PWA offline.

---

## 2. Arquitectura del Repositorio

| Ruta | Responsabilidad |
| --- | --- |
| `run.py` | Lanzador de escritorio: busca puerto libre, imprime banner con versión, abre ventana frameless `--app` e inicia el icono nativo de Windows System Tray (`ctypes` Win32 64-bit safe, sin dependencias externas). |
| `dsoundpro/__init__.py` | Fuente única de verdad de `__version__` (`Vdd.mm.yy`) y `__app_name__`. |
| `dsoundpro/config.py` | Rutas portables (`DATA_DIR`, `DOWNLOADS_DIR`, `STATIC_DIR`), detección `IS_FROZEN` y obtención de IP local. |
| `dsoundpro/database.py` | Base de datos SQLite persistente (modo WAL): perfiles locales aislados, historial, gustos/radio, playlists (con `auto_offline`), descargas, caché de letras, estadísticas locales (`get_listening_stats`), backups JSON y ajustes. |
| `dsoundpro/music_engine.py` | Búsqueda en catálogo HD (Deezer/iTunes), extracción de playlists/álbumes (Spotify, Deezer, YouTube), resolución inteligente de audio YouTube (scoring audio-first, sin censura/censura, preservación de colaboradores/remixes) y letras sincronizadas LRC. |
| `dsoundpro/radio_engine.py` | Motor algorítmico *"A continuación"* (modos `mix`, `discover`, `artist`) con deduplicación canónica, diversidad de artistas y pesos personalizados por perfil. |
| `dsoundpro/downloader.py` | Descarga universal MP3 (320/192/128 kbps) y M4A con carátula HD y etiquetas ID3v2.3/MP4 incrustadas, detección de duplicados y trabajos en segundo plano. |
| `dsoundpro/security.py` | Allowlists HTTPS contra SSRF (YouTube, Spotify, Deezer, URLs de stream/portadas), validación de rutas (prevención de path traversal), sanitización de nombres y validación de rangos. |
| `dsoundpro/server.py` | API REST FastAPI, middleware de autenticación LAN por token, cabeceras de seguridad, proxy de streaming HTTP `Range 206` con caché inteligente LRU en disco (`audio_cache/`), sincronización Wi-Fi y diagnóstico. |
| `static/` | SPA frontend (`index.html`, `css/styles.css`, `js/api.js`, `js/audio_engine.js`, `js/app.js`, `sw.js`, `manifest.json`, iconos y Font Awesome 7.3.1 self-hosted en `vendor/fontawesome/`). |
| `android_app/` | Proyecto Gradle Android nativo (`MainActivity.java`, `AudioKeepAliveService.java`, `DSoundProWidgetProvider.java`, recursos vectoriales/adaptativos) + backend móvil equivalente en `app/src/main/python/mobile_backend.py` + espejo de `static/` en `assets/static/`. |
| `build_exe.py` | Compila `release/DSoundPro.exe`, genera iconos multi-resolución, actualiza versión `Vdd.mm.yy`, crea `DSoundPro_Vdd.mm.yy_Windows.zip`, `LEEME.txt` y `SHA256SUMS.txt`. |
| `build_apk.py` | Sincroniza versión `Vdd.mm.yy` + `versionCode YYMMDD`, genera iconos adaptativos Android, sincroniza `static/`, compila APK Release firmado, verifica firma con `apksigner` y actualiza `LEEME_ANDROID.txt` y `SHA256SUMS.txt`. |
| `tests/test_radio_engine.py` | Suite automatizada (20 pruebas `unittest`) que valida radio, matching YouTube, censura, seguridad, perfiles, caché LRU, endpoints FastAPI y paridad Desktop/Android. |

---

## 3. Inventario Completo de Features

### 3.1 Motor de Audio, Streaming y Matching Inteligente
- **Prioridad "Audio Oficial" sobre Videos Musicales y Versiones Alternativas**: El algoritmo de resolución penaliza videos musicales oficiales y variantes no solicitadas (Demo, Acústica, Orquestal/Synthesis, En vivo, Remix, Cover, etc. con detección por palabra completa) y prioriza canales `Artist - Topic` / estudio. Incluye selector **"Versiones alternativas / Audio"** por canción (menú de 3 puntos de cada fila o del reproductor) que guarda la fuente elegida en SQLite (`pinned_sources`).
- **Sin censura por defecto + Switch de filtro**: Reproduce versiones originales/explícitas por defecto; incluye un interruptor en **Configuración → Audio** para activar el modo censurado (*Clean Version*) cuando el usuario lo desee, con invalidación separada de caché (`:0` / `:1`).
- **Preservación de colaboradores y remixes**: Extrae calificadores obligatorios (`feat.`, `with`, `Remix`, `Acoustic`, `Slowed`, `Live`, etc.) para no confundir remixes/colaboraciones (ej. *Dracula (with JENNIE)*) con la versión original ni sustituir canciones de nombre parecido.
- **Caché inteligente de audio LRU (offline automático)**: Guarda automáticamente en disco los streams completos reproducidos (`audio_cache/`, clave SHA-256 aislada por estado de censura) con soporte `Range 206`, límite configurable (300 MB por defecto), limpieza automática por menos usados recientemente (LRU) y botón manual de limpieza en Configuración.
- **Ecualizador gráfico de 5 bandas + Presets personalizados**: Bandas `60Hz`, `230Hz`, `910Hz`, `3.6kHz`, `14kHz` mediante Web Audio API, presets integrados (*Flat, Bass Boost, Pop, Rock, Electrónica, Vocal, Acústico*) y capacidad de **guardar y eliminar presets propios**. Accesible desde el menú de 3 puntos del reproductor.
- **Reproducción Gapless y Crossfade Dual-Deck**: Pre-carga del buffer de la siguiente pista ~12 s antes de terminar para transición sin micro-silencios, además de crossfade solapado opcional mediante doble deck de audio.
- **Normalización de volumen (Loudness) y Bypass inteligente de batería**: Nivelación dinámica de audio por compresor Web Audio; cuando EQ está en `Flat`, sin crossfade/normalización y en salida predeterminada, omite la creación innecesaria de nodos DSP (`needsWebAudioGraph()`) para ahorrar CPU y batería.
- **Visualizador de espectro en vivo con ahorro de batería**: Se pausa automáticamente cuando la vista está oculta o en segundo plano para ahorrar CPU/batería.
- **Velocidad de reproducción**: Selector `0.75x`, `1x`, `1.15x`, `1.25x`, `1.5x`.
- **Selector de salida de audio (PC y Android)**: Disponible en **Configuración → Audio**. En PC permite elegir entre altavoces, auriculares, monitores HDMI o Bluetooth usando `setSinkId()` (Web Audio + decks `<audio>`) y detección dinámica `devicechange`; en Android APK detecta dispositivos conectados mediante `AudioManager` (`AudioDeviceCallback`), permite cambiar entre altavoz del teléfono, auricular, auriculares con cable, USB o Bluetooth y abrir el selector nativo de salida de Android.
- **Temporizador de apagado (Sleep Timer) con fade-out de 15 s**: Opciones por minutos o *"Al terminar la canción"* con desvanecimiento suave de volumen durante los últimos 15 segundos y restauración automática al pausar o cancelar.

### 3.2 Algoritmo, Privacidad y Personalización
- **Radio algorítmica "A continuación"**: Cola inteligente automática basada en la canción semilla con 3 modos: **Mix**, **Descubrir** y **Más del artista**.
- **Aprendizaje local de gustos**: Registra señales implícitas (reproducciones completadas, saltos tempranos, Me Gusta, descartes) y las guarda exclusivamente en el SQLite local del usuario.
- **Perfiles locales aislados**: Soporte para múltiples perfiles en el mismo dispositivo (cada perfil tiene su propio historial, algoritmo de gustos, playlists, Me Gusta y configuración). Al compartir el ejecutable o APK nadie hereda tus gustos.
- **Backup y migración JSON**: Exportación e importación de perfiles/playlists en archivo JSON portátil.
- **Tu Resumen Musical y Playlists Inteligentes automáticas**: En **Tu Biblioteca**, la pestaña **Resumen** muestra reproducciones, tiempo, racha diaria y Top 5; y **Playlists Inteligentes** genera dinámicamente *Favoritas del Mes*, *Olvidadas que te encantaban*, *Listo para Viaje (Offline)* y *Descubrimientos Recientes*.
- **Búsqueda por letra y Modo Karaoke**: Pestaña **Por Letra** en Búsqueda (LRCLIB + catálogo HD) para encontrar canciones recordando solo un verso, más **Modo Karaoke** en el reproductor a pantalla completa.
- **Cola y Playlists interactivas**: Reordenación por **Drag & Drop** (además de botones `↑ / ↓`), guardado de toda la cola en 1 petición (*batch*) y limpieza rápida de cola.
- **Gestión de descargas y editor de metadatos**: Reintento o descarte directo de descargas fallidas, reutilización instantánea de `audio_cache/` al convertir a MP3 y editor de Título/Artista/Álbum para canciones locales.

### 3.3 Descargas, Playlists y Gestión Offline
- **Descarga universal sin DRM (MP3 / M4A)**: Exportación con carátula en alta resolución y metadatos ID3/MP4 incrustados, compatible con VLC, auto/USB, Samsung Music, Poweramp y cualquier reproductor.
- **Detección de duplicados**: Evita descargar o duplicar canciones ya presentes en la biblioteca o playlist.
- **Playlists "Disponible sin conexión" (Auto-Offline)**: Interruptor por playlist que descarga automáticamente todas las canciones faltantes y mantiene descargadas las nuevas que se agreguen.
- **Importación de playlists y álbumes por URL y CSV/Texto (hasta 300 canciones)**: Soporte nativo para enlaces HTTPS de **Spotify**, **Deezer** y **YouTube**, además de pestaña **Archivo CSV / Texto** (Exportify/Spotify CSV o líneas `Artista - Canción`) sin límites por cuenta Free.
- **Escaneo de música local e importación**: Sube archivos `.mp3`, `.m4a`, `.wav`, `.flac`, `.ogg` o escanea música del dispositivo (MediaStore en Android / carpeta local en PC).
- **Reordenación, filtrado y búsqueda en colecciones**: Ordenar y filtrar dentro de Me Gusta, Descargas y Playlists, además de historial de búsquedas recientes.
- **Sincronización Wi-Fi PC ↔ Android**: Transferencia directa de MP3 y metadatos entre el ordenador y el teléfono en la misma red local.

### 3.4 UI/UX, Navegación Táctil y Accesibilidad
- **6 Temas de color configurables**: **Azul Índigo intenso** (predeterminado), Verde Spotify, Rosa Pastel, Morado Real, Rojo YouTube y Amarillo Sol.
- **Identidad visual nativa**: Logo oficial **"D"** con resplandor ambiental, favicons sin caché obsoleta e iconos adaptativos Android (`mdpi` → `xxxhdpi`).
- **Iconografía profesional offline**: Font Awesome 7.3.1 Free self-hosted (sin dependencia de CDN).
- **Animaciones fluidas**: Botón play/pausa con transición morfológica, ondas animadas en el logo, ecualizador animado en pista activa y transiciones suaves entre pestañas.
- **Gestos táctiles móviles completos**:
  - Swipe horizontal en el mini-reproductor para pasar a la canción siguiente/anterior con animación.
  - Swipe horizontal entre **Portada / Letra / A continuación** y entre secciones principales.
  - Swipe hacia abajo desde el reproductor a pantalla completa (con *drag handle pill*) para volver a la vista anterior.
- **Letras sincronizadas interactivas (Tap-to-Seek)**: Prefetch y caché offline de letras; tocar cualquier verso salta directamente a ese segundo de la canción.
- **Pulido visual (Bloque B)**:
  - *Skeleton loaders* durante cargas de vistas.
  - Tarjetas de error contextuales con botón de reintento (sin alertas molestas durante buffering normal).
  - Tarjeta héroe **"Continuar escuchando"** en Inicio y reanudación de sesión tras cerrar la app.
  - **Configuración organizada en 4 pestañas** (*Apariencia, Audio, Perfil y Sistema*).
  - Accesibilidad con `:focus-visible` y soporte para `prefers-reduced-motion`.

### 3.5 Integración Nativa Windows y Android
- **Windows System Tray**: Icono propio en el área de notificación al iniciar `DSoundPro.exe` (auto-oculta la consola en modo compilado), clic izquierdo para abrir la ventana y menú contextual (*Abrir DSoundPro*, *Mostrar/Ocultar consola*, *Salir*) con limpieza automática al cerrar.
- **Android Foreground Service y Notificación enriquecida**:
  - Reproducción continua con pantalla apagada sin conflictos de `AudioFocus` (pausa automática al desconectar auriculares vía `ACTION_AUDIO_BECOMING_NOISY`).
  - Botones nativos en la notificación: Anterior, Play/Pausa, Siguiente, **Me Gusta (❤️)** y **Temporizador** con iconos vectoriales que muestran el estado/minutos activos (`15`, `30`, `45`, `60`, `Fin`) sin toasts invasivos.
  - Temporizador Android resistente a Doze mediante `AlarmManager`.
  - Portadas reescaladas y cacheadas para evitar exceso de memoria en notificaciones.
- **Widget de pantalla de inicio Android**: Control rápido de reproducción desde el escritorio del teléfono con estado persistido en `SharedPreferences`.
- **Navegación y hápticos nativos**: Soporte del botón físico/gesto Atrás de Android y vibración háptica sutil al interactuar.

### 3.6 Seguridad y Rendimiento
- Protección contra **SSRF** mediante allowlists de dominios HTTPS en proxies y extractores de URL.
- Prevención de **Path Traversal** en descargas, archivos locales y recursos estáticos.
- Autenticación LAN por **token de sesión** (`SESSION_TOKEN`) y cabeceras HTTP de seguridad.
- Conexiones SQLite persistentes + pool HTTP reutilizable (`httpx.AsyncClient` / `requests.Session`), inserciones por lotes en 1 transacción (`add_tracks_to_playlist_batch`) y locks por canción en `resolve_stream` para deduplicar `yt-dlp`.
- Calentamiento automático en segundo plano del caché LRU (`_schedule_audio_cache_warm`) compatible con peticiones `Range` parciales, importación diferida de `yt-dlp` en Android (`_get_yt_dlp`), Service Worker **Cache-First** para `/static/` y renderizado progresivo (`IntersectionObserver`) en listas largas (+60 pistas).

---

## 4. Convenciones, Versionado y Flujo de Desarrollo

- **Versionado**: Formato de fecha `Vdd.mm.yy` (ej. `V11.12.26`). Los scripts `build_exe.py` y `build_apk.py` calculan la fecha actual automáticamente, sincronizan `dsoundpro/__init__.py`, `mobile_backend.py` y `android_app/app/build.gradle` (`versionCode = YYMMDD`), y eliminan artefactos de versiones anteriores en `release/`.
- **Regla de paridad**: Cualquier cambio en `static/` debe reflejarse en `android_app/app/src/main/assets/static/`, y cualquier feature de backend en `dsoundpro/` debe mantener paridad con `android_app/app/src/main/python/mobile_backend.py`.
- **Comandos clave**:
  - Ejecutar app local: `.\.venv\Scripts\python.exe run.py`
  - Correr suite de pruebas: `.\.venv\Scripts\python.exe -m unittest tests/test_radio_engine.py -v`
  - Compilar Windows EXE + ZIP: `.\.venv\Scripts\python.exe build_exe.py`
  - Compilar Android APK firmado: `.\.venv\Scripts\python.exe build_apk.py`
  - Verificar JS: `node --check static/js/app.js`
