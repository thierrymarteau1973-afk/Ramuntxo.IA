"""Génère les icônes Windows (.ico) et PWA (.png) zoomées et très lisibles à partir du logo Ramuntxo."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance

ROOT = Path(__file__).resolve().parent.parent.parent
SRC_JPG = ROOT / "assets" / "ramuntxo.jpg"
OUT_PNG = ROOT / "assets" / "ramuntxo.png"
OUT_ICO = ROOT / "assets" / "ramuntxo.ico"
PWA_ICONS = ROOT / "pwa" / "icons"


def build_readable_square_icon(img: Image.Image) -> Image.Image:
    """Recadre au plus près du personnage + titre Ramuntxo avec cadre doré contrasté pour une lisibilité maximale."""
    rgba = img.convert("RGBA")
    w, h = rgba.size

    # Recadrage centré serré : retire les larges marges bleu nuit vides pour agrandir la mascotte et le nom
    # Dans ramuntxo.jpg (carré), la mascotte + titre occupent environ [11%..89%] en X et [10%..88%] en Y
    crop_box = (
        int(w * 0.10),
        int(h * 0.09),
        int(w * 0.90),
        int(h * 0.89),
    )
    cropped = rgba.crop(crop_box)

    # Renforcement léger du contraste et de la netteté pour les petites tailles d'icône (48x48 / 64x64)
    cropped = ImageEnhance.Contrast(cropped).enhance(1.12)
    cropped = ImageEnhance.Sharpness(cropped).enhance(1.25)

    # Normaliser en 512x512 avec une fine bordure dorée arrondie bien visible sur tout fond d'écran Windows
    size = 512
    canvas = Image.new("RGBA", (size, size), (11, 18, 32, 255))
    inner_margin = 16
    inner_size = size - 2 * inner_margin
    resized = cropped.resize((inner_size, inner_size), Image.Resampling.LANCZOS)

    # Masque aux coins arrondis
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle((4, 4, size - 5, size - 5), radius=84, fill=255)

    canvas.paste(resized, (inner_margin, inner_margin))
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(canvas, (0, 0), mask)

    # Contour doré épais haute visibilité (lisible même en 48x48 sur le Bureau)
    draw = ImageDraw.Draw(out)
    draw.rounded_rectangle((8, 8, size - 9, size - 9), radius=80, outline=(245, 184, 65, 255), width=16)
    return out


def build_mascot_closeup_ico(img: Image.Image) -> Image.Image:
    """Version spéciale ultra-lisible pour le Bureau Windows : zoom fort sur le personnage Ramuntxo + contour doré."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    # Zoom centré sur la mascotte (béret + visage souriant + casque audio + ondes sonores) pour être immédiatement reconnaissable
    crop_box = (
        int(w * 0.14),
        int(h * 0.09),
        int(w * 0.86),
        int(h * 0.81),
    )
    cropped = rgba.crop(crop_box)
    cropped = ImageEnhance.Contrast(cropped).enhance(1.15)
    cropped = ImageEnhance.Sharpness(cropped).enhance(1.30)

    size = 512
    canvas = Image.new("RGBA", (size, size), (11, 18, 32, 255))
    inner_margin = 14
    inner_size = size - 2 * inner_margin
    resized = cropped.resize((inner_size, inner_size), Image.Resampling.LANCZOS)

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((4, 4, size - 5, size - 5), radius=92, fill=255)

    canvas.paste(resized, (inner_margin, inner_margin))
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(canvas, (0, 0), mask)

    # Contour doré contrasté
    ImageDraw.Draw(out).rounded_rectangle((8, 8, size - 9, size - 9), radius=88, outline=(245, 184, 65, 255), width=18)
    return out


def main() -> None:
    if not SRC_JPG.exists():
        raise FileNotFoundError(f"Logo introuvable : {SRC_JPG}")

    PWA_ICONS.mkdir(parents=True, exist_ok=True)
    raw = Image.open(SRC_JPG)

    # Logo complet contrasté (avec titre RAMUNTXO) pour l'en-tête d'interface et la PWA 512
    full_badge = build_readable_square_icon(raw)
    full_badge.save(OUT_PNG, format="PNG")
    full_badge.save(PWA_ICONS / "ramuntxo.png", format="PNG")
    full_badge.save(PWA_ICONS / "icon-512.png", format="PNG")

    # Version zoomée haute lisibilité pour les icônes écran d'accueil mobile (192/180) et le Bureau Windows (.ico)
    desktop_icon = build_mascot_closeup_ico(raw)
    desktop_icon.resize((192, 192), Image.Resampling.LANCZOS).save(PWA_ICONS / "icon-192.png", format="PNG")
    desktop_icon.resize((180, 180), Image.Resampling.LANCZOS).save(PWA_ICONS / "apple-touch-icon.png", format="PNG")

    # Icône Windows .ico haute résolution (16 à 256 px)
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (96, 96), (128, 128), (256, 256)]
    desktop_icon.save(OUT_ICO, format="ICO", sizes=ico_sizes)

    # Aperçu PNG de l'icône Bureau pour vérification visuelle
    desktop_icon.resize((256, 256), Image.Resampling.LANCZOS).save(ROOT / "assets" / "ramuntxo_icon_preview.png", format="PNG")

    print("Icônes haute lisibilité générées avec succès :")
    for p in [OUT_PNG, OUT_ICO, PWA_ICONS / "icon-192.png", PWA_ICONS / "icon-512.png", PWA_ICONS / "apple-touch-icon.png"]:
        print(f"  - {p} ({p.stat().st_size} octets)")


if __name__ == "__main__":
    main()
