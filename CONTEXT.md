# DSoundPro — Mapa de Arquitectura y Contexto

> **Reglas estrictas para agentes (ver `.antigravityignore`)**
> - **NUNCA escanear ni leer:** `static/vendor/`, `android_app/app/src/main/assets/static/` (espejo generado por `build_apk.py`), `android_app/app/src/main/res/mipmap-*`, `release/`, `CHANGELOG.md`, `build/`, `dist/`, `android_app/.gradle/`, `android_app/**/build/`, `.venv/`, `__pycache__/`, `data/`, `downloads/`.
> - **Archivos monolíticos grandes (inspeccionar SOLO por búsqueda + rangos de líneas, nunca completos):**
>   - `static/js/app.js` (~290 KB)
>   - `android_app/app/src/main/python/mobile_backend.py` (~213 KB)
>   - `static/css/styles.css` (~84 KB)
>   - `dsoundpro/music_engine.py` (~75 KB)
>   - `tests/test_radio_engine.py` (~69 KB)
>   - `dsoundpro/database.py` (~68 KB)
>   - `dsoundpro/server.py` (~66 KB)
>   - `static/js/audio_engine.js` (~55 KB)

---

## 1. Resumen del Proyecto

Plataforma de música **100% local, privada y sin DRM** con una sola SPA web (`static/`) servida en 3 modos:
1. **Windows Desktop (`DSoundPro.exe`)**: PyInstaller + FastAPI/Uvicorn + FFmpeg + `yt-dlp` + ventana `--app` + System Tray nativo.
2. **Android APK (`DSoundPro_Vyyyy.mm.dd_Android.apk`)**: Chaquopy (Python 3.15 embebido) + servidor HTTP local multihilo (`mobile_backend.py`) + WebView + Foreground Service + Widget + descargas en `Música/DSoundPro`.
3. **LAN / PWA**: Acceso por QR en red local con `SESSION_TOKEN` y Service Worker Cache-First.

---

## 2. Mapa de Arquitectura

| Ruta | Rol |
| --- | --- |
| `run.py` | Lanzador Windows: puerto libre, ventana Edge/Chrome `--app` e icono System Tray (`ctypes` Win32). |
| `dsoundpro/__init__.py` | Fuente de verdad de `__version__` (`Vyyyy.mm.dd`) y `__app_name__`. |
| `dsoundpro/config.py` | Rutas portables (`DATA_DIR`, `DOWNLOADS_DIR`, `STATIC_DIR`), `IS_FROZEN` e IP local. |
| `dsoundpro/database.py` | SQLite WAL: perfiles aislados, historial, gustos/radio, playlists (`auto_offline`), descargas, caché de letras, estadísticas y backups JSON. |
| `dsoundpro/music_engine.py` | Búsqueda HD (Deezer/iTunes), extracción de playlists/álbumes (Spotify/Deezer/YouTube), resolución audio-first YouTube (`pinned_sources`, filtro censura, colaboradores/remixes) y letras LRC. |
| `dsoundpro/radio_engine.py` | Motor *"A continuación"* (`mix`, `discover`, `artist`) con deduplicación y diversidad por perfil. |
| `dsoundpro/downloader.py` | Descargas MP3/M4A sin DRM con carátula HD y etiquetas ID3v2.3/MP4, detección de duplicados y cola async. |
| `dsoundpro/security.py` | Allowlists HTTPS anti-SSRF, prevención de path traversal y sanitización. |
| `dsoundpro/server.py` | API REST FastAPI, auth LAN por token, cabeceras de seguridad, proxy streaming `Range 206` con caché LRU (`audio_cache/`) y sync Wi-Fi. |
| `dsoundpro/win_taskbar.py` | Integración de controles/progreso en la barra de tareas de Windows. |
| `dsoundpro/ytdlp_updater.py` | Actualización automática / verificación de `yt-dlp`. |
| `static/` | **Única fuente de verdad del frontend**: `index.html`, `css/styles.css`, `js/api.js`, `js/audio_engine.js`, `js/pitch_shifter_worklet.js`, `js/app.js`, `sw.js`, `manifest.json`, `icons/`. |
| `android_app/` | Proyecto Gradle nativo (`MainActivity.java`, `AudioKeepAliveService.java`, `DSoundProWidgetProvider.java`) + `app/src/main/python/mobile_backend.py`. `app/src/main/assets/static/` está en `.gitignore` y lo regenera `build_apk.py`. |
| `build_exe.py` | Compila `release/DSoundPro.exe`, ZIP portable, iconos, `LEEME.txt` y `SHA256SUMS.txt`. |
| `build_apk.py` | Sincroniza versión + `versionCode`, genera iconos `mipmap-*`, copia `static/` → `assets/static/` (sin `*.ico`), compila/firma APK y actualiza `LEEME_ANDROID.txt` y `SHA256SUMS.txt`. |
| `tests/test_radio_engine.py` | Suite `unittest` (radio, matching YouTube, censura, seguridad, perfiles, caché LRU, endpoints FastAPI y paridad PC/Android). |

---

## 3. Reglas de Paridad y Convenciones

- **Frontend único**: Edita solo `static/`. Nunca edites ni trackees en Git `android_app/app/src/main/assets/static/` (se sincroniza automáticamente al ejecutar `build_apk.py`).
- **Paridad de backend**: Cualquier cambio de API o motor en `dsoundpro/` debe mantener paridad con `android_app/app/src/main/python/mobile_backend.py`.
- **Versionado**: `build_exe.py` y `build_apk.py` sincronizan la versión basada en fecha (`Vyyyy.mm.dd` / `versionCode YYMMDD`) en `dsoundpro/__init__.py`, `mobile_backend.py` y `android_app/app/build.gradle`.
- **Seguridad obligatoria**: Toda URL externa pasa por allowlists HTTPS en `security.py`; toda ruta local valida contra path traversal.

---

## 4. Comandos Clave

- **App local (PC)**: `.\.venv\Scripts\python.exe run.py`
- **Tests**: `.\.venv\Scripts\python.exe -m unittest tests/test_radio_engine.py -v`
- **Build Windows EXE + ZIP**: `.\.venv\Scripts\python.exe build_exe.py`
- **Build Android APK firmado**: `.\.venv\Scripts\python.exe build_apk.py`
- **Chequeo sintaxis JS**: `node --check static/js/app.js`

---

## Notas de auditoría

- **Núcleo Python compartido (`dsoundpro_shared/`)**: `build_apk.py` ejecuta `sync_shared_python()` para copiar `dsoundpro/security.py` a `android_app/app/src/main/python/dsoundpro_shared/` (ignorado en `.gitignore` y `.antigravityignore`); `mobile_backend.py` importa de `dsoundpro_shared.security` con fallback a `dsoundpro.security` como única fuente de verdad.
