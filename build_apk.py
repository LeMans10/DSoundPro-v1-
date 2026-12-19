"""Build script to compile, sign, and verify DSoundPro_Vdd.mm.yy_Android.apk with embedded Python 3.15."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent
ANDROID_DIR = ROOT / "android_app"
APP_MAIN = ANDROID_DIR / "app" / "src" / "main"
STATIC_SRC = ROOT / "static"
ASSETS_STATIC = APP_MAIN / "assets" / "static"
SHARED_PYTHON_DST = APP_MAIN / "python" / "dsoundpro_shared"
RES_DIR = APP_MAIN / "res"
KEYSTORE = ANDROID_DIR / "app" / "dsoundpro-release.jks"
RELEASE_DIR = ROOT / "release"

SDK_ROOT = Path.home() / ".dsoundpro_sdk"
JDK_DIR = SDK_ROOT / "jdk17"
GRADLE_DIR = SDK_ROOT / "gradle89"
ANDROID_SDK = SDK_ROOT / "android-sdk"


def find_java_home() -> Path:
    for p in JDK_DIR.rglob("javac.exe"):
        return p.parent.parent
    raise SystemExit("JDK 17 no encontrado en ~/.dsoundpro_sdk/jdk17")


def find_gradle_bat() -> Path:
    for p in GRADLE_DIR.rglob("gradle.bat"):
        return p
    raise SystemExit("Gradle no encontrado en ~/.dsoundpro_sdk/gradle89")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _paste_logo_with_glow(canvas: Image.Image, inner: int, glow_strength: float = 0.52) -> None:
    logo_src = STATIC_SRC / "icons" / "logo.png"
    if not logo_src.is_file():
        return
    size = canvas.width
    logo = Image.open(logo_src).convert("RGBA").resize((inner, inner), Image.Resampling.LANCZOS)
    offset = (size - inner) // 2
    halo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    halo.paste(logo, (offset, offset), logo)
    halo = halo.filter(ImageFilter.GaussianBlur(radius=max(2, size * 0.032)))
    r_ch, g_ch, b_ch, a_ch = halo.split()
    a_ch = a_ch.point(lambda v: int(v * glow_strength))
    halo = Image.merge("RGBA", (r_ch, g_ch, b_ch, a_ch))
    canvas.alpha_composite(halo)
    canvas.alpha_composite(logo, (offset, offset))


def render_adaptive_foreground(size: int) -> Image.Image:
    """Render Android Adaptive Icon foreground layer (108dp canvas, logo within 66% safe zone)."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    _paste_logo_with_glow(canvas, inner=int(size * 0.56), glow_strength=0.48)
    return canvas


def render_icon(size: int, round_mask: bool = False) -> Image.Image:
    """Render legacy pre-API-26 launcher icon with smooth midnight-indigo radial backdrop."""
    bg = Image.new("RGBA", (size, size), (8, 10, 18, 255))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy = size // 2, int(size * 0.46)
    r = int(size * 0.46)
    gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(36, 54, 130, 165))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(2, size * 0.16)))
    bg.alpha_composite(glow)

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    pad = int(size * 0.04)
    if round_mask:
        ImageDraw.Draw(mask).ellipse((pad, pad, size - pad, size - pad), fill=255)
    else:
        ImageDraw.Draw(mask).rounded_rectangle(
            (pad, pad, size - pad, size - pad), radius=int(size * 0.22), fill=255
        )
    canvas.paste(bg, (0, 0), mask)
    _paste_logo_with_glow(canvas, inner=int(size * (0.64 if round_mask else 0.68)), glow_strength=0.52)
    return canvas


def generate_launcher_icons() -> None:
    densities = {
        "mipmap-mdpi": (48, 108),
        "mipmap-hdpi": (72, 162),
        "mipmap-xhdpi": (96, 216),
        "mipmap-xxhdpi": (144, 324),
        "mipmap-xxxhdpi": (192, 432),
    }
    for folder, (legacy_size, fg_size) in densities.items():
        d = RES_DIR / folder
        d.mkdir(parents=True, exist_ok=True)
        render_icon(legacy_size, round_mask=False).save(d / "ic_launcher.png", format="PNG")
        render_icon(legacy_size, round_mask=True).save(d / "ic_launcher_round.png", format="PNG")
        render_adaptive_foreground(fg_size).save(d / "ic_launcher_foreground.png", format="PNG")
    print("[OK] Iconos Android adaptativos y legacy generados (mdpi -> xxxhdpi).")


def sync_static_assets() -> None:
    if ASSETS_STATIC.exists():
        shutil.rmtree(ASSETS_STATIC)
    shutil.copytree(
        STATIC_SRC,
        ASSETS_STATIC,
        ignore=shutil.ignore_patterns("*.ico"),
    )
    print(f"[OK] Assets web sincronizados en {ASSETS_STATIC}")


def sync_shared_python() -> None:
    if SHARED_PYTHON_DST.exists():
        shutil.rmtree(SHARED_PYTHON_DST)
    SHARED_PYTHON_DST.mkdir(parents=True, exist_ok=True)
    (SHARED_PYTHON_DST / "__init__.py").write_text(
        '"""Shared pure-Python modules synced from dsoundpro/ by build_apk.py."""\n',
        encoding="utf-8",
    )
    shutil.copy2(ROOT / "dsoundpro" / "security.py", SHARED_PYTHON_DST / "security.py")
    print(f"[OK] Módulos Python compartidos sincronizados en {SHARED_PYTHON_DST}")


def ensure_keystore(java_home: Path) -> None:
    if KEYSTORE.is_file():
        print(f"[OK] Keystore existente: {KEYSTORE.name}")
        return
    props_file = ANDROID_DIR / "keystore.properties"
    ks_pass = os.environ.get("DSOUNDPRO_KS_PASS", "").strip()
    if not ks_pass and props_file.is_file():
        for ln in props_file.read_text(encoding="utf-8").splitlines():
            if ln.startswith("storePassword="):
                ks_pass = ln.split("=", 1)[1].strip()
                break
    if not ks_pass:
        ks_pass = secrets.token_urlsafe(20)
        props_file.write_text(
            f"storeFile=dsoundpro-release.jks\nstorePassword={ks_pass}\nkeyAlias=dsoundpro\nkeyPassword={ks_pass}\n",
            encoding="utf-8",
        )
    keytool = java_home / "bin" / "keytool.exe"
    cmd = [
        str(keytool),
        "-genkeypair",
        "-v",
        "-keystore",
        str(KEYSTORE),
        "-storetype",
        "PKCS12",
        "-keyalg",
        "RSA",
        "-keysize",
        "2048",
        "-validity",
        "10000",
        "-alias",
        "dsoundpro",
        "-storepass",
        ks_pass,
        "-keypass",
        ks_pass,
        "-dname",
        "CN=DSoundPro, OU=Audio, O=DSoundPro, L=Local, ST=Local, C=ES",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise SystemExit(f"Error creando keystore:\n{res.stdout}\n{res.stderr}")
    print(f"[OK] Keystore de firma creado: {KEYSTORE.name}")


def compute_date_version() -> tuple[str, int]:
    """Return (Vyyyy.mm.dd, yymmdd_int) for Android versionName and monotonic versionCode."""
    now = datetime.now()
    return f"V{now.strftime('%Y.%m.%d')}", int(now.strftime("%y%m%d"))


def sync_android_version(version_tag: str, version_code: int) -> None:
    """Sync versionName/versionCode in build.gradle and APP_VERSION in mobile_backend.py."""
    gradle_file = ANDROID_DIR / "app" / "build.gradle"
    if gradle_file.is_file():
        src = gradle_file.read_text(encoding="utf-8")
        src = re.sub(r'versionCode\s+\d+', f'versionCode {version_code}', src, count=1)
        src = re.sub(r'versionName\s+"[^"]*"', f'versionName "{version_tag}"', src, count=1)
        gradle_file.write_text(src, encoding="utf-8")

    backend_file = APP_MAIN / "python" / "mobile_backend.py"
    if backend_file.is_file():
        src = backend_file.read_text(encoding="utf-8")
        updated = re.sub(r'APP_VERSION\s*=\s*"[^"]*"', f'APP_VERSION = "{version_tag}"', src, count=1)
        if updated != src:
            backend_file.write_text(updated, encoding="utf-8")

    init_file = ROOT / "dsoundpro" / "__init__.py"
    if init_file.is_file():
        src = init_file.read_text(encoding="utf-8")
        updated = re.sub(r'__version__\s*=\s*"[^"]*"', f'__version__ = "{version_tag}"', src, count=1)
        if updated != src:
            init_file.write_text(updated, encoding="utf-8")


def main() -> None:
    version_tag, version_code = compute_date_version()
    sync_android_version(version_tag, version_code)
    print(f"[INFO] Versión Android: {version_tag} (versionCode {version_code})")

    java_home = find_java_home()
    gradle_bat = find_gradle_bat()

    generate_launcher_icons()
    sync_static_assets()
    sync_shared_python()
    ensure_keystore(java_home)

    # Write local.properties for Gradle Android plugin
    sdk_escaped = str(ANDROID_SDK).replace("\\", "\\\\")
    (ANDROID_DIR / "local.properties").write_text(f"sdk.dir={sdk_escaped}\n", encoding="utf-8")

    # Find base Python 3.15 executable (Chaquopy needs base python or venv python)
    build_py = sys.executable

    env = os.environ.copy()
    env["JAVA_HOME"] = str(java_home)
    env["ANDROID_HOME"] = str(ANDROID_SDK)
    env["ANDROID_SDK_ROOT"] = str(ANDROID_SDK)
    env["DSOUNDPRO_BUILD_PYTHON"] = build_py
    env["PATH"] = f"{java_home / 'bin'};{ANDROID_SDK / 'platform-tools'};{env.get('PATH', '')}"

    print("[BUILD] Compilando DSoundPro APK (Release firmado con Python 3.15 embebido)...")
    proc = subprocess.run(
        [str(gradle_bat), "assembleRelease", "--no-daemon"],
        cwd=str(ANDROID_DIR),
        env=env,
    )
    if proc.returncode != 0:
        raise SystemExit(f"Gradle assembleRelease falló con código {proc.returncode}")

    apk_built = ANDROID_DIR / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
    if not apk_built.is_file():
        raise SystemExit(f"No se encontró el APK compilado en {apk_built}")

    # Verify APK signature with official Android apksigner
    apksigner = ANDROID_SDK / "build-tools" / "34.0.0" / "apksigner.bat"
    ver = subprocess.run(
        [str(apksigner), "verify", "--verbose", str(apk_built)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    print(ver.stdout)
    if ver.returncode != 0:
        raise SystemExit("La verificación de firma APK falló.")

    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    apk_name = f"DSoundPro_{version_tag}_Android.apk"
    for old_apk in RELEASE_DIR.glob("DSoundPro_*_Android.apk"):
        if old_apk.name != apk_name:
            old_apk.unlink(missing_ok=True)

    final_apk = RELEASE_DIR / apk_name
    shutil.copy2(apk_built, final_apk)
    apk_hash = sha256_file(final_apk)
    apk_mb = final_apk.stat().st_size / (1024 * 1024)

    # Update SHA256SUMS.txt cleanly
    sums_file = RELEASE_DIR / "SHA256SUMS.txt"
    existing_lines = []
    if sums_file.is_file():
        existing_lines = [
            ln for ln in sums_file.read_text(encoding="utf-8").splitlines()
            if ln.strip() and "_Android.apk" not in ln
        ]
    existing_lines.append(f"{apk_hash}  {apk_name}")
    sums_file.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")

    # Write Android friend guide
    guide = f"""============================================================
       DSoundPro {version_tag} para Android (APK Independiente)
============================================================

Esta app funciona 100% independiente en tu teléfono Android
(NO necesita ordenador encendido).

CÓMO INSTALAR EN TU CELULAR ANDROID
------------------------------------------------------------
1. Copia "{apk_name}" a tu celular (por WhatsApp,
   Telegram, Google Drive o cable USB).
2. Toca el archivo APK en tu teléfono para instalarlo.
3. Si Android pregunta por "Instalar apps desconocidas", habilita
   el permiso para tu navegador / gestor de archivos y continúa.
4. Abre "DSoundPro" — la primera vez tarda ~2 segundos en iniciar
   su motor interno de Python y luego abre la interfaz completa.

CARACTERÍSTICAS EN ANDROID
------------------------------------------------------------
- Reproducción en segundo plano (sigue sonando con pantalla apagada).
- Descargas universales guardadas directamente en:
    Música / DSoundPro
  con carátula y metadatos incrustados para usarlas en Samsung Music,
  VLC, Poweramp, Musicolet o cualquier reproductor del teléfono.
- Ecualizador de 5 bandas, visualizador en vivo, letras sincronizadas,
  playlists e importación de MP3/M4A locales.

VERIFICACIÓN DE SEGURIDAD (SHA-256)
------------------------------------------------------------
SHA-256 de {apk_name}:
{apk_hash}
"""
    (RELEASE_DIR / "LEEME_ANDROID.txt").write_text(guide, encoding="utf-8")

    print("\n============================================================")
    print(f"[OK] APK Android listo : {final_apk} ({apk_mb:.1f} MB)")
    print(f"[OK] SHA-256 APK       : {apk_hash}")
    print("============================================================\n")


if __name__ == "__main__":
    main()
