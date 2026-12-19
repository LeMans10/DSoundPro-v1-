# DSoundPro — Plan de Auditoría Técnica y Arquitectura

> **Rama:** `chore/repo-cleanup-token-optimization`  
> **Alcance:** Motor de audio y segundo plano Android, backend Desktop vs. Mobile y seguridad, frontend (`index.html`, `api.js`, `sw.js`, mapa de `app.js`/`styles.css`), pruebas y calidad de build.  
> **Nota:** Esta auditoría no modifica código fuente. Cada hallazgo identifica archivo, rango de líneas y causa raíz.

---

## 1. Hallazgos (14 en total)

### Crítico

#### [C1] Corte de reproducción en segundo plano y fuga de `WebView` en Android
- **Archivo:** `android_app/app/src/main/java/com/dsoundpro/app/MainActivity.java` (L888–900)
- **Causa raíz:** `onDestroy()` llama incondicionalmente a `stopService(new Intent(this, AudioKeepAliveService.class))` sin comprobar `isFinishing()`, y nunca destruye el `WebView`. Si Android recrea `MainActivity` por cambio de configuración (rotación, tema, multiventana) o presión de memoria mientras el audio suena en segundo plano, el servicio foreground se detiene de golpe.

#### [C2] Carrera multi-hilo en `AudioKeepAliveService` y `PendingIntent.getService` en Android O+
- **Archivo:** `android_app/app/src/main/java/com/dsoundpro/app/AudioKeepAliveService.java` (L310–318, L512–520)
- **Causa raíz:**
  1. `fetchCoverArtAsync()` ejecuta `updateSessionMetadata()` y `publishNotification()` desde el hilo secundario `artExecutor`, accediendo a campos mutables del hilo principal (`isForeground`, `currentTitle`, `currentArtist`, `defaultArtBitmap`) sin sincronización ni despacho al `MainLooper`.
  2. `serviceActionIntent()` crea `PendingIntent.getService(...)` en lugar de `PendingIntent.getForegroundService(...)` en API 26+. Si el sistema detiene el servicio y el usuario pulsa Play/Next desde la notificación/lockscreen, Android 8+ lanza `IllegalStateException`.

#### [C3] Bypass de protección SSRF por redirecciones HTTP y validación DNS incompleta
- **Archivos:** `dsoundpro/security.py` (L89–91), `dsoundpro/downloader.py` (L117), `android_app/app/src/main/python/mobile_backend.py` (L646–663)
- **Causa raíz:**
  1. `is_safe_external_url()` en `security.py` devuelve `True` ante `socket.gaierror` (fail-open).
  2. `_is_safe_external_url()` en `mobile_backend.py` omite por completo la resolución DNS (`socket.getaddrinfo`), permitiendo hostnames que resuelvan a `127.0.0.1` o red interna.
  3. `httpx.Client(follow_redirects=True)` en `downloader.py` (y clientes HTTP equivalentes) sigue redirecciones `302` hacia destinos internos sin revalidar la URL de salto.

#### [C4] `SESSION_TOKEN` aceptado por query string en cualquier endpoint LAN
- **Archivo:** `dsoundpro/server.py` (L249–278)
- **Causa raíz:** `security_and_lan_auth_middleware()` admite `q_token` (`?token=...`) en todas las rutas además de `/` (donde hace el intercambio seguro a cookie `HttpOnly`). Esto permite que el token quede expuesto en historial del navegador, logs o cabeceras `Referer` en clientes LAN.

---

### Alto impacto

#### [A1] Duplicación masiva (~80%) entre `dsoundpro/` y `mobile_backend.py` con deriva activa
- **Archivo:** `android_app/app/src/main/python/mobile_backend.py` (4,339 líneas) vs. `dsoundpro/{security,database,music_engine,radio_engine,downloader,ytdlp_updater}.py`
- **Causa raíz:** Toda la lógica de dominio pura en Python se mantuvo como copia manual dentro de un solo archivo para Chaquopy en lugar de importar módulos compartidos de `dsoundpro/`. Ya existe deriva real (ej. `_is_safe_external_url` sin chequeo DNS, `sanitize_filename` con distinto límite de longitud, esquemas/métodos que deben parchearse dos veces).

#### [A2] El visualizador anula el bypass de batería `needsWebAudioGraph()`
- **Archivo:** `static/js/audio_engine.js` (L511–686, L1362–1385)
- **Causa raíz:** `registerVisualizer()` y `_syncVisualizerState()` invocan `this.ensureGraph()` siempre que haya un `<canvas>` registrado y el audio esté activo. `ensureGraph()` construye de golpe toda la cadena DSP (20 `BiquadFilter` + 3 `DynamicsCompressor` + `ConvolverNode` + 2 `DelayNode` con lazo de feedback + `AudioWorklet`), anulando el ahorro de CPU/batería diseñado en `needsWebAudioGraph()`.

#### [A3] Race condition en `handoffToFadeDeck` y audio mudo al reanudar desde MediaSession
- **Archivos:** `static/js/audio_engine.js` (L1087–1137), `static/js/app.js` (L3390–3395)
- **Causa raíz:**
  1. `handoffToFadeDeck()` programa un timeout de seguridad de 1800 ms en `this._fadeCleanupTimer`, pero `startOverlap()` sobrescribe `this._fadeCleanupTimer` sin cancelar el timeout previo; además cambios rápidos de pista pueden dejar listeners `loadedmetadata` pendientes.
  2. `app.js` registra `play: () => audio.play().catch(() => {})` en `updateMediaSession()` sin llamar a `audioEngine.ensureGraph()` / `ctx.resume()`, pudiendo reanudar `<audio>` con un `AudioContext` suspendido en lockscreen/Bluetooth.

#### [A4] Errores reales de reproducción silenciados en `playTrack()`
- **Archivo:** `static/js/app.js` (L3399–3413)
- **Causa raíz:** El bloque `catch (err)` de `playTrack()` solo muestra feedback para `NotAllowedError` y `state.isOffline`. Cualquier error real de backend (ej. HTTP 502 en `/api/tracks/prepare` o fallo de stream) apaga el spinner silenciosamente sin notificar al usuario.

#### [A5] Parsing frágil de cabecera `Range` y desconexiones parciales en `mobile_backend.py`
- **Archivo:** `android_app/app/src/main/python/mobile_backend.py` (L3610–3639)
- **Causa raíz:** `_serve_file_with_range()` hace `int(parts[0])` y `int(parts[1])` sin manejar rangos sufijo (`bytes=-500`), valores inválidos (`ValueError`) ni `start >= size` (debería responder `416 Range Not Satisfiable`). Además, el bucle de escritura solo captura `BrokenPipeError` y no `ConnectionResetError`.

#### [A6] Colisión de nombres al descargar y fallos de etiquetado ID3/MP4 silenciados
- **Archivo:** `dsoundpro/downloader.py` (L195, L319–322)
- **Causa raíz:** `final_path = DOWNLOADS_DIR / f"{safe_name}.{fmt}"` puede sobrescribir otra canción distinta con mismo `Artista - Título` (o truncada a 120 chars). Además, `_embed_metadata()` está envuelto en `except Exception: pass`, marcando la descarga como `"completed"` aunque falle la escritura de tags o carátula.

---

### Mejora deseable

#### [M1] Monolito `app.js` (7,434 líneas) con 54 `addEventListener` / 0 `removeEventListener`
- **Archivo:** `static/js/app.js` (L1–7434) y `static/index.html` (L400–403)
- **Causa raíz:** 111 funciones globales mezclan estado, UI de 10+ vistas, reproductor/cola, letras, estudio EQ, modales y eventos en un solo archivo sin encapsulación. Propuesta sin bundler: migrar incrementalmente a **ES Modules nativos** (`<script type="module" src="/static/js/main.js">`) en 6 módulos:
  - `state.js` (estado reactivo + persistencia de sesión/búsqueda)
  - `player.js` (reproducción, cola, radio, MediaSession)
  - `views_catalog.js` (Home, Search, Artist, Album, Library)
  - `views_collections.js` (Liked, Playlists, Downloads, Settings)
  - `studio_lyrics.js` (panel derecho, letras sincronizadas, EQ Studio)
  - `modals_events.js` (modales, menú contextual, delegación global con `AbortController`)

#### [M2] Versionado manual de caché y fallback offline en `sw.js`
- **Archivo:** `static/sw.js` (L1, L60–71)
- **Causa raíz:** `CACHE_NAME = "dsoundpro-shell-v37"` se actualiza manualmente y `caches.match(event.request)` en el fallback offline no usa `{ ignoreSearch: true }` para la navegación raíz (`/?token=...`), pudiendo fallar el arranque offline tras un login por QR.

#### [M3] Fallback roto al navegador si `pywebview` falla en Windows
- **Archivo:** `run.py` (L554–605)
- **Causa raíz:** Si `webview.start()` lanza una excepción en `_run_native_windows_app()`, el bloque `finally:` marca `server.should_exit = True` y espera al hilo del servidor; luego `main()` cae al fallback y vuelve a invocar `server.run()` sobre la misma instancia de `uvicorn.Server` ya terminada.

#### [M4] Dependencias sin fijar y cobertura de tests concentrada en un solo archivo
- **Archivos:** `requirements.txt` (L1–11), `android_app/app/build.gradle` (L64–68), `tests/`
- **Causa raíz:** Todas las dependencias usan `>=` sin archivo lock, y `tests/` solo contiene `test_radio_engine.py`. Faltan pruebas automatizadas para `downloader.py`, `mobile_backend.py` (Range/SSRF), `run.py` y lógica crítica de `audio_engine.js`.

---

## 2. Plan de Ejecución por Bloques (Tickets Independientes)

| Estado | Bloque | Ticket | Hallazgos | Archivos exactos | Comando de verificación |
| --- | --- | --- | --- | --- | --- |
| [x] | **B1** | Corregir ciclo de vida y concurrencia Android (`compileReleaseJavaWithJavac --no-daemon`: BUILD SUCCESSFUL) | C1, C2 | `android_app/app/src/main/java/com/dsoundpro/app/MainActivity.java`, `AudioKeepAliveService.java` | `.\.venv\Scripts\python.exe build_apk.py` (o `gradle compileReleaseJavaWithJavac`) |
| [x] | **B2** | Endurecer SSRF, redirecciones y auth LAN (`unittest discover -s tests -q`: 38 tests OK) | C3, C4 | `dsoundpro/security.py`, `dsoundpro/server.py`, `dsoundpro/downloader.py`, `android_app/app/src/main/python/mobile_backend.py` | `.\.venv\Scripts\python.exe -m unittest tests/test_radio_engine.py -v` + nuevo test SSRF/auth |
| [x] | **B3** | Estabilizar `audio_engine.js` y `playTrack` (`node --check` + runtime smoke OK: minimal core sin DSP para visualizador, DSP lazy on-demand, cleanup fadeDeck) | A2, A3, A4 | `static/js/audio_engine.js`, `static/js/app.js` | `node --check static/js/audio_engine.js` y `node --check static/js/app.js` |
| [x] | **B4** | Hardening de Range en Android y descargas seguras (`unittest discover -s tests -q`: 45 tests OK — Range 206/suffix/416/ConnectionResetError, colisiones `(2)` y `metadata_warning`) | A5, A6 | `android_app/app/src/main/python/mobile_backend.py`, `dsoundpro/downloader.py` | `.\.venv\Scripts\python.exe -m unittest tests/test_downloader_and_range.py -v` |
| [x] | **B5** | Corregir fallback de `run.py` y caché offline en `sw.js` (`py_compile run.py`, `node --check static/sw.js`, `unittest`: 45 tests OK — nueva instancia `uvicorn.Server(config)` en fallback, `dsoundpro-shell-v38`, sin cachear `?token=` y fallback offline `ignoreSearch`/`"/"`) | M2, M3 | `run.py`, `static/sw.js` | `.\.venv\Scripts\python.exe -m py_compile run.py` y `node --check static/sw.js` |
| [x] | **B6** | Compartir núcleo Python entre Desktop y Android (`py_compile`, `sync_shared_python()`, fallback + `dsoundpro_shared.security`, `unittest`: 45 tests OK — `dsoundpro/security.py` sincronizado en `dsoundpro_shared/` e ignorado en Git; `radio_engine.py` sigue acoplado a `Database`/`MusicEngine`) | A1 | `dsoundpro/security.py`, `dsoundpro/radio_engine.py`, `build_apk.py`, `android_app/app/src/main/python/mobile_backend.py` | `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` |
| [x] | **B7** | Modularizar `app.js` a ES Modules nativos (incremental: 11 helpers puros en `static/js/modules/helpers.js`, `<script type="module">`, `window.navigate`/`window.closeModal` expuestos, `dsoundpro-shell-v39`; ESM parse + smoke OK, `unittest`: 45 tests OK) | M1 | `static/index.html`, `static/sw.js`, `static/js/modules/helpers.js`, `static/js/app.js` | `node --check static/sw.js` + ESM import/parse `helpers.js` y `app.js` + `unittest` |
| [x] | **B8** | Ampliar suite de pruebas y fijar dependencias (`requirements.txt` fijado con `==` para los 11 paquetes desde `.venv`, añadidos tests de `run.py` y `build_apk.sync_shared_python` en `tests/test_launcher_and_shared.py`; `unittest discover -s tests -q`: 48 tests OK) | M4 | `requirements.txt`, `tests/test_launcher_and_shared.py` | `.\.venv\Scripts\python.exe -m unittest discover -s tests -q` |
