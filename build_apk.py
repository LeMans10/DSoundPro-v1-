"""Build script to compile, sign, and verify DSoundPro_v1.0_Android.apk with embedded Python 3.15."""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
ANDROID_DIR = ROOT / "android_app"
APP_MAIN = ANDROID_DIR / "app" / "src" / "main"
STATIC_SRC = ROOT / "static"
ASSETS_STATIC = APP_MAIN / "assets" / "static"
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


def render_icon(size: int, round_mask: bool = False) -> Image.Image:
    logo_src = STATIC_SRC / "icons" / "logo.png"
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = int(size * (0.04 if round_mask else 0.06))
    if round_mask:
        draw.ellipse(
            (pad, pad, size - pad, size - pad),
            fill=(10, 12, 20, 255),
            outline=(43, 89, 255, 200),
            width=max(2, int(size * 0.02)),
        )
    else:
        draw.rounded_rectangle(
            (pad, pad, size - pad, size - pad),
            radius=int(size * 0.22),
            fill=(10, 12, 20, 255),
            outline=(43, 89, 255, 200),
            width=max(2, int(size * 0.02)),
        )
    if logo_src.is_file():
        logo = Image.open(logo_src).convert("RGBA")
        inner = int(size * (0.72 if round_mask else 0.76))
        logo = logo.resize((inner, inner), Image.Resampling.LANCZOS)
        offset = (size - inner) // 2
        img.paste(logo, (offset, offset), logo)
    return img


def generate_launcher_icons() -> None:
    densities = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    for folder, size in densities.items():
        d = RES_DIR / folder
        d.mkdir(parents=True, exist_ok=True)
        render_icon(size, round_mask=False).save(d / "ic_launcher.png", format="PNG")
        render_icon(size, round_mask=True).save(d / "ic_launcher_round.png", format="PNG")
    print("[OK] Iconos Android generados (mdpi -> xxxhdpi).")


def sync_static_assets() -> None:
    if ASSETS_STATIC.exists():
        shutil.rmtree(ASSETS_STATIC)
    shutil.copytree(
        STATIC_SRC,
        ASSETS_STATIC,
        ignore=shutil.ignore_patterns("*.ico"),
    )
    print(f"[OK] Assets web sincronizados en {ASSETS_STATIC}")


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


def main() -> None:
    java_home = find_java_home()
    gradle_bat = find_gradle_bat()

    generate_launcher_icons()
    sync_static_assets()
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
    final_apk = RELEASE_DIR / "DSoundPro_v1.0_Android.apk"
    shutil.copy2(apk_built, final_apk)
    apk_hash = sha256_file(final_apk)
    apk_mb = final_apk.stat().st_size / (1024 * 1024)

    # Update SHA256SUMS.txt cleanly
    sums_file = RELEASE_DIR / "SHA256SUMS.txt"
    existing_lines = []
    if sums_file.is_file():
        existing_lines = [
            ln for ln in sums_file.read_text(encoding="utf-8").splitlines()
            if ln.strip() and "DSoundPro_v1.0_Android.apk" not in ln
        ]
    existing_lines.append(f"{apk_hash}  DSoundPro_v1.0_Android.apk")
    sums_file.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")

    # Write Android friend guide
    guide = f"""============================================================
       DSoundPro v1.0 para Android (APK Independiente)
============================================================

Esta app funciona 100% independiente en tu teléfono Android
(NO necesita ordenador encendido).

CÓMO INSTALAR EN TU CELULAR ANDROID
------------------------------------------------------------
1. Copia "DSoundPro_v1.0_Android.apk" a tu celular (por WhatsApp,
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
SHA-256 de DSoundPro_v1.0_Android.apk:
{apk_hash}
"""
    (RELEASE_DIR / "LEEME_ANDROID.txt").write_text(guide, encoding="utf-8")

    print("\n============================================================")
    print(f"[OK] APK Android listo : {final_apk} ({apk_mb:.1f} MB)")
    print(f"[OK] SHA-256 APK       : {apk_hash}")
    print("============================================================\n")


if __name__ == "__main__":
    main()
