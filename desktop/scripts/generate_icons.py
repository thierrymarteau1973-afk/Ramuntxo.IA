"""Génère les icônes Windows (.ico) et PWA (.png 192x192, 512x512, 180x180) à partir du logo Ramuntxo."""
from __future__ import annotations

from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent.parent
SRC_JPG = ROOT / "assets" / "ramuntxo.jpg"
OUT_PNG = ROOT / "assets" / "ramuntxo.png"
OUT_ICO = ROOT / "assets" / "ramuntxo.ico"
PWA_ICONS = ROOT / "pwa" / "icons"


def main() -> None:
    if not SRC_JPG.exists():
        raise FileNotFoundError(f"Logo introuvable : {SRC_JPG}")

    PWA_ICONS.mkdir(parents=True, exist_ok=True)
    img = Image.open(SRC_JPG).convert("RGBA")

    # Recadrage carré centré si nécessaire
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    square = img.crop((left, top, left + side, top + side))

    # PNG haute définition (512x512) pour l'app desktop et la PWA
    img_512 = square.resize((512, 512), Image.Resampling.LANCZOS)
    img_512.save(OUT_PNG, format="PNG")
    img_512.save(PWA_ICONS / "ramuntxo.png", format="PNG")
    img_512.save(PWA_ICONS / "icon-512.png", format="PNG")

    # Icône PWA 192x192
    img_192 = square.resize((192, 192), Image.Resampling.LANCZOS)
    img_192.save(PWA_ICONS / "icon-192.png", format="PNG")

    # Icône Apple Touch 180x180 (iOS / iPadOS)
    img_180 = square.resize((180, 180), Image.Resampling.LANCZOS)
    img_180.save(PWA_ICONS / "apple-touch-icon.png", format="PNG")

    # Icône Windows multi-résolutions (.ico)
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    square.save(OUT_ICO, format="ICO", sizes=ico_sizes)

    print("Icônes générées avec succès :")
    for p in [OUT_PNG, OUT_ICO, PWA_ICONS / "icon-192.png", PWA_ICONS / "icon-512.png", PWA_ICONS / "apple-touch-icon.png"]:
        print(f"  - {p} ({p.stat().st_size} octets)")


if __name__ == "__main__":
    main()
