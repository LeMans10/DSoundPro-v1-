# Guía de Despliegue del Servidor de Telemetría DSoundPro (GlitchTip en VPS)

Esta guía explica cómo desplegar el servidor de telemetría autoalojado (**GlitchTip + PostgreSQL + Valkey + Cloudflare Tunnel**) en tu VPS o PC Linux usando **únicamente Docker Compose, un archivo `.env` y (opcionalmente) un token de lectura de GitHub Packages (`read:packages`)**, sin abrir puertos en el firewall ni configurar proxies inversos.

---

## 1. Requisitos previos

- Una VPS (o PC Linux) con **Docker** y **Docker Compose v2** instalados (~1 GB RAM mínimo).
- Un dominio propio administrado en **Cloudflare**.
- *(Opcional si usas tu paquete privado en GHCR)*: un **Personal Access Token (classic)** de GitHub con el permiso **`read:packages`**.

---

## 2. Configurar el Túnel HTTPS en Cloudflare Zero Trust (sin abrir puertos)

1. Entra a [Cloudflare Zero Trust](https://one.dash.cloudflare.com/) → **Networks → Tunnels → Create a tunnel**.
2. Elige **Cloudflared**, ponle un nombre (ej. `dsoundpro-telemetry`) y guarda.
3. Copia el **Token** del túnel (la cadena larga que sigue a `--token ...`). Lo usarás como `CLOUDFLARE_TUNNEL_TOKEN` en `.env`.
4. En la pestaña **Public Hostname → Add a public hostname**, configura:
   - **Subdomain:** `telemetry` (o el subdominio que prefieras)
   - **Domain:** tu dominio propio (ej. `tudominio.com`)
   - **Service Type:** `HTTP`
   - **URL:** `web:8000` *(nombre interno del servicio GlitchTip en Docker Compose)*
5. Guarda. Cloudflare gestionará automáticamente el certificado TLS/HTTPS para `https://telemetry.tudominio.com`.

---

## 3. Desplegar en la VPS (3 pasos)

### Paso 3.1 — Crear carpeta de despliegue y copiar archivos

En tu VPS solo necesitas **dos archivos** (`docker-compose.yml` y `.env`):

```bash
mkdir -p ~/dsoundpro-telemetry
cd ~/dsoundpro-telemetry
```

Copia `telemetry_server/docker-compose.yml` y `telemetry_server/.env.example` (renombrándolo a `.env`) dentro de `~/dsoundpro-telemetry/`.

### Paso 3.2 — Autenticarte en GitHub Packages (si usas tu imagen empaquetada en GHCR)

El workflow [`.github/workflows/publish-telemetry-image.yml`](../.github/workflows/publish-telemetry-image.yml) construye y publica automáticamente la imagen `ghcr.io/<tu-usuario>/dsoundpro-telemetry:latest` al hacer push.

Si vas a usar tu imagen publicada en GHCR, inicia sesión en la VPS con tu token de solo lectura (`read:packages`):

```bash
echo "TU_GITHUB_PAT_READ_PACKAGES" | docker login ghcr.io -u TU_USUARIO_GITHUB --password-stdin
```

> **Nota:** Si todavía no publicaste la imagen en GHCR, puedes dejar `TELEMETRY_IMAGE=glitchtip/glitchtip:latest` en `.env` (valor por defecto) y funciona de inmediato sin login.

### Paso 3.3 — Completar `.env` y levantar el stack

Genera claves seguras en la VPS:

```bash
openssl rand -hex 32   # Úsala para SECRET_KEY
openssl rand -hex 20   # Úsala para POSTGRES_PASSWORD
```

Edita `.env` con tus valores reales:

```dotenv
TELEMETRY_IMAGE=ghcr.io/<tu-usuario>/dsoundpro-telemetry:latest
# (o glitchtip/glitchtip:latest si no usas GHCR)

GLITCHTIP_DOMAIN=https://telemetry.tudominio.com
CLOUDFLARE_TUNNEL_TOKEN=eyJhIjoi...TU_TOKEN_DE_CLOUDFLARE...

SECRET_KEY=clave_generada_de_64_caracteres
POSTGRES_DB=glitchtip
POSTGRES_USER=glitchtip
POSTGRES_PASSWORD=password_seguro_generado

LOCAL_PORT=8000
ENABLE_USER_REGISTRATION=False
ENABLE_ORGANIZATION_CREATION=False
GLITCHTIP_MAX_EVENT_LIFE_DAYS=30
DEFAULT_FROM_EMAIL=telemetry@tudominio.com
EMAIL_URL=consolemail://
```

Descarga las imágenes y levanta todo en segundo plano:

```bash
docker compose pull
docker compose up -d
```

Verifica que todos los contenedores estén activos (`web`, `worker`, `postgres`, `redis`, `cloudflared` en estado `Up`, y `migrate` en `Exited (0)`):

```bash
docker compose ps
```

---

## 4. Inicializar GlitchTip y obtener el DSN

1. **Crea tu usuario administrador** (ya que el registro público está desactivado por seguridad):
   ```bash
   docker compose exec web ./manage.py createsuperuser
   ```
2. Abre **`https://telemetry.tudominio.com`** en tu navegador e inicia sesión con el usuario recién creado.
3. Crea una organización (ej. `DSoundPro`) y dentro un proyecto llamado **`dsoundpro`** (plataforma: *Python / FastAPI*).
4. Entra a **Settings → Projects → dsoundpro → Client Keys (DSN)** y copia el **DSN**, que tendrá el formato:
   ```text
   https://<clave_publica>@telemetry.tudominio.com/1
   ```
5. *(Recomendado)* Configura alertas automáticas en **Settings → Projects → dsoundpro → Alerts** añadiendo un Webhook de **Discord** o **Telegram** para recibir avisos cuando aparezca un error nuevo o un pico de fallos de `yt-dlp`.

---

## 5. Probar todo el flujo end-to-end con DSoundPro

### En Linux (tu PC actual)

1. Crea el entorno virtual e instala dependencias (incluyendo `sentry-sdk[fastapi]`):
   ```bash
   cd /home/gardic/Documentos/GitHub/Proyecto/DSoundPro-v1-
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
2. Inicia DSoundPro en Linux:
   ```bash
   ./iniciar_dsoundpro.sh
   ```
   *(También puedes inyectar el DSN desde el arranque con `DSOUNDPRO_TELEMETRY_DSN="https://<clave>@telemetry.tudominio.com/1" ./iniciar_dsoundpro.sh`)*
3. Al abrir la app por primera vez verás el **modal de aviso de telemetría (Beta)** con la telemetría activada por defecto y botones para **mantenerla activa** o **desactivarla**.
4. Ve a **Configuración → Sistema → Telemetría y Reporte de Errores**:
   - Pega tu **DSN** y pulsa **Guardar DSN**.
   - Pulsa **Probar telemetría** → debe confirmar `✓ Evento recibido por GlitchTip (ID: ...)`.
   - Pulsa **Reportar bug**, escribe una prueba y envíalo.
   - *(Opcional)* Abre las DevTools del navegador (`F12`) y ejecuta `setTimeout(() => { throw new Error("Prueba de error frontend DSoundPro"); }, 0)` para verificar la captura automática de `window.onerror` + *breadcrumbs*.
5. Revisa `https://telemetry.tudominio.com` → **Issues**: verás los eventos agrupados por patrón con los tags `platform=Linux`, `app_version=V11.12.26`, `yt_dlp_version`, `channel=beta` y sin rutas personales ni tokens.

### En Windows y Android

- **Windows:** Instala `requirements.txt` (o compila con `build_exe.py`), pega el mismo DSN HTTPS en **Configuración → Sistema** y pulsa **Probar telemetría**. En GlitchTip aparecerá etiquetado como `platform=Windows`.
- **Android APK:** Compila el APK con `build_apk.py` (ya incluye `sentry-sdk` en Chaquopy y los archivos sincronizados en `assets/static/`), configura el mismo DSN HTTPS en **Configuración → Sistema** y prueba el envío. Aparecerá como `platform=Android`.

---

## 6. Cambio a Modo Producción (cuando publiques la app)

Para que las builds de producción vengan con la telemetría **desactivada por defecto** (y el modal inicial pida consentimiento *opt-in* al usuario), solo configura la variable de entorno antes de ejecutar/compilar (o cambia el valor por defecto de `TELEMETRY_RELEASE_CHANNEL` en `dsoundpro/telemetry.py` y `mobile_backend.py`):

```bash
export DSOUNDPRO_CHANNEL=prod
export DSOUNDPRO_TELEMETRY_DSN="https://<clave_publica>@telemetry.tudominio.com/1"
```

---

## 7. Mantenimiento en VPS

- **Actualizar contenedor:**
  ```bash
  cd ~/dsoundpro-telemetry
  docker compose pull
  docker compose up -d
  ```
- **Ver logs en vivo:**
  ```bash
  docker compose logs -f web worker cloudflared
  ```
- **Respaldo de base de datos PostgreSQL:**
  ```bash
  docker compose exec postgres pg_dump -U glitchtip glitchtip > backup_$(date +%F).sql
  ```
