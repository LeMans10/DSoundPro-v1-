"""Build script to package DSoundPro into a clean, standalone, safely shareable Windows executable."""

from __future__ import annotations

import ctypes
import hashlib
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
ICONS_DIR = STATIC_DIR / "icons"
RELEASE_DIR = ROOT / "release"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"


def compute_date_version() -> str:
    """Return date-based version tag in Vyyyy.mm.dd format (e.g. V2026.12.12)."""
    return f"V{datetime.now().strftime('%Y.%m.%d')}"


def sync_version_metadata(version_tag: str) -> None:
    """Keep dsoundpro/__init__.py in sync with the date-based release version."""
    init_file = ROOT / "dsoundpro" / "__init__.py"
    if init_file.is_file():
        src = init_file.read_text(encoding="utf-8")
        updated = re.sub(r'__version__\s*=\s*"[^"]*"', f'__version__ = "{version_tag}"', src, count=1)
        if updated != src:
            init_file.write_text(updated, encoding="utf-8")


def generate_icons() -> Path:
    """Create sleek native multi-resolution PNG and ICO icons from official D logo."""
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    logo_src = ICONS_DIR / "logo.png"

    def _make_radial_bg(size: int) -> Image.Image:
        bg = Image.new("RGBA", (size, size), (8, 10, 18, 255))
        glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        cx, cy = size // 2, int(size * 0.46)
        r = int(size * 0.46)
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(36, 54, 130, 165))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=size * 0.16))
        bg.alpha_composite(glow)
        return bg

    def _render(size: int) -> Image.Image:
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        pad = int(size * 0.03)
        radius = int(size * 0.225)

        bg = _make_radial_bg(size)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (pad, pad, size - pad, size - pad), radius=radius, fill=255
        )
        canvas.paste(bg, (0, 0), mask)

        # Subtle glass inner rim highlight
        rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        ImageDraw.Draw(rim).rounded_rectangle(
            (pad + 1, pad + 1, size - pad - 1, size - pad - 1),
            radius=radius,
            outline=(255, 255, 255, 34),
            width=max(1, int(size * 0.008)),
        )
        canvas.alpha_composite(rim)

        if logo_src.is_file():
            logo = Image.open(logo_src).convert("RGBA")
            inner = int(size * 0.70)
            logo = logo.resize((inner, inner), Image.Resampling.LANCZOS)
            offset = (size - inner) // 2

            # Soft neon ambient back-glow matching logo colors
            halo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            halo.paste(logo, (offset, offset), logo)
            halo = halo.filter(ImageFilter.GaussianBlur(radius=max(3, size * 0.035)))
            r_ch, g_ch, b_ch, a_ch = halo.split()
            a_ch = a_ch.point(lambda v: int(v * 0.55))
            halo = Image.merge("RGBA", (r_ch, g_ch, b_ch, a_ch))
            canvas.alpha_composite(halo)
            canvas.alpha_composite(logo, (offset, offset))
        return canvas

    img_512 = _render(512)
    img_512.save(ICONS_DIR / "icon-512.png", format="PNG")
    img_512.resize((192, 192), Image.Resampling.LANCZOS).save(ICONS_DIR / "icon-192.png", format="PNG")

    ico_path = ICONS_DIR / "dsoundpro.ico"
    img_512.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"[OK] Icono generado: {ico_path}")
    return ico_path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_friend_readme(dest: Path, exe_hash: str, version_tag: str) -> None:
    text = f"""============================================================
          DSoundPro {version_tag} — Tu Música Sin Límites
============================================================

¡Hola! Gracias por probar DSoundPro.
Esta es una aplicación 100% portable: NO necesita instalar Python,
FFmpeg ni ningún programa adicional.

CÓMO USARLO EN TU ORDENADOR (WINDOWS)
------------------------------------------------------------
1. Extrae esta carpeta completa (o copia DSoundPro.exe en una
   carpeta propia, por ejemplo en tu Escritorio o Documentos).
2. Haz doble clic en "DSoundPro.exe".
3. Si Windows SmartScreen muestra "Windows protegió su PC"
   (es normal en apps nuevas sin firma comercial):
   -> Pulsa "Más información" y luego "Ejecutar de todas formas".
4. Se abrirá una ventana negra pequeña (el servidor local) y en
   2 segundos se abrirá la app de DSoundPro automáticamente.
   * Mantén la ventana negra abierta mientras escuchas música.
   * Cuando quieras cerrar DSoundPro, simplemente cierra esa ventana.

CÓMO USARLO EN TU CELULAR (ANDROID / IPHONE)
------------------------------------------------------------
1. Con DSoundPro abierto en el ordenador, pulsa el botón
   "Conectar Celular (QR)" dentro de la app.
2. Escanea el código QR con la cámara de tu teléfono (conectado
   al mismo Wi-Fi).
3. Opcional: pulsa "Instalar aplicación" (Android) o
   "Añadir a pantalla de inicio" (iPhone) para tenerlo como app.

DESCARGAS MP3 PARA OTROS REPRODUCTORES
------------------------------------------------------------
- Todas las canciones que descargues se guardan en formato MP3/M4A
  estándar con portada y metadatos en la carpeta "downloads/"
  junto a DSoundPro.exe.
- Puedes copiarlas a un USB, reproducirlas en VLC, tu auto o tu
  celular sin internet y sin restricciones.

VERIFICACIÓN DE SEGURIDAD (SHA-256)
------------------------------------------------------------
Para confirmar que el archivo no fue modificado en el envío,
puedes verificar su huella SHA-256 en PowerShell con:
    Get-FileHash DSoundPro.exe -Algorithm SHA256

SHA-256 esperado de DSoundPro.exe:
{exe_hash}
"""
    dest.write_text(text, encoding="utf-8")


def main() -> None:
    version_tag = compute_date_version()
    sync_version_metadata(version_tag)
    print(f"[INFO] Versión de compilación: {version_tag}")
    ico_path = generate_icons()

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "DSoundPro",
        "--icon",
        str(ico_path),
        "--add-data",
        f"{STATIC_DIR};static",
        "--collect-data",
        "imageio_ffmpeg",
        "--collect-data",
        "certifi",
        "--collect-data",
        "webview",
        "--collect-submodules",
        "uvicorn",
        "--hidden-import",
        "webview",
        "--hidden-import",
        "webview.platforms.winforms",
        "--hidden-import",
        "clr",
        "--hidden-import",
        "clr_loader",
        "--hidden-import",
        "pythonnet",
        "--hidden-import",
        "bottle",
        "--hidden-import",
        "proxy_tools",
        "--hidden-import",
        "dsoundpro.win_taskbar",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "multipart",
        "--hidden-import",
        "python_multipart",
        "--hidden-import",
        "mutagen.mp3",
        "--hidden-import",
        "mutagen.mp4",
        "--hidden-import",
        "mutagen.id3",
        "--hidden-import",
        "mutagen.flac",
        "--hidden-import",
        "mutagen.oggvorbis",
        "--hidden-import",
        "yt_dlp",
        str(ROOT / "run.py"),
    ]

    print("[INFO] Compilando DSoundPro.exe con PyInstaller...")
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        raise SystemExit(f"PyInstaller falló con código {proc.returncode}")

    built_exe = DIST_DIR / "DSoundPro.exe"
    if not built_exe.is_file():
        raise SystemExit("No se encontró dist/DSoundPro.exe")

    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    final_exe = RELEASE_DIR / "DSoundPro.exe"
    shutil.copy2(built_exe, final_exe)

    # Notify Windows Shell to invalidate cached icon for DSoundPro.exe
    if sys.platform == "win32":
        try:
            SHCNE_UPDATEITEM = 0x00002000
            SHCNE_ASSOCCHANGED = 0x08000000
            SHCNF_PATHW = 0x0005
            SHCNF_FLUSH = 0x1000
            shell32 = ctypes.windll.shell32
            shell32.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW | SHCNF_FLUSH, str(final_exe), None)
            shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_FLUSH, None, None)
        except Exception:
            pass

    exe_hash = sha256_file(final_exe)
    readme_path = RELEASE_DIR / "LEEME.txt"
    write_friend_readme(readme_path, exe_hash, version_tag)

    zip_name = f"DSoundPro_{version_tag}_Windows.zip"
    # Remove older Windows release ZIPs so release/ stays clean
    for old_zip in RELEASE_DIR.glob("DSoundPro_*_Windows.zip"):
        if old_zip.name != zip_name:
            old_zip.unlink(missing_ok=True)

    checksum_path = RELEASE_DIR / "SHA256SUMS.txt"
    other_checksum_lines: list[str] = []
    if checksum_path.is_file():
        other_checksum_lines = [
            ln
            for ln in checksum_path.read_text(encoding="utf-8").splitlines()
            if ln.strip()
            and "DSoundPro.exe" not in ln
            and "_Windows.zip" not in ln
        ]

    # Temporary single-exe checksum for inside the Windows ZIP
    zip_checksum_text = f"{exe_hash}  DSoundPro.exe\n"

    # Package clean ZIP ready to share safely (contains zero personal data)
    zip_path = RELEASE_DIR / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(final_exe, "DSoundPro/DSoundPro.exe")
        zf.write(readme_path, "DSoundPro/LEEME.txt")
        zf.writestr("DSoundPro/SHA256SUMS.txt", zip_checksum_text)

    zip_hash = sha256_file(zip_path)
    all_lines = [
        f"{exe_hash}  DSoundPro.exe",
        f"{zip_hash}  {zip_name}",
        *other_checksum_lines,
    ]
    checksum_path.write_text("\n".join(all_lines) + "\n", encoding="utf-8")

    exe_mb = final_exe.stat().st_size / (1024 * 1024)
    zip_mb = zip_path.stat().st_size / (1024 * 1024)
    print("\n============================================================")
    print(f"[OK] Ejecutable listo : {final_exe} ({exe_mb:.1f} MB)")
    print(f"[OK] ZIP para compartir: {zip_path} ({zip_mb:.1f} MB)")
    print(f"[OK] SHA-256 EXE      : {exe_hash}")
    print(f"[OK] SHA-256 ZIP      : {zip_hash}")
    print("============================================================\n")


if __name__ == "__main__":
    main()
