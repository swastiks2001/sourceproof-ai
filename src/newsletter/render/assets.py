"""Generate crisp 2x PNG assets for SourceProof AI (wordmark icon + 6 category banners)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from newsletter.render.theme import BrandTheme, load_brand_theme


def _render_logo_icon(path: Path, theme: BrandTheme) -> None:
    """Draw a minimal, crisp 2x transparent check-seal / receipt icon (works on dark & light)."""
    size = 112  # 4x for ultra-sharp downscaling to 28x28
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    accent = str(theme.colors.get("accent", "#534AB7"))
    white = "#FFFFFF"

    # Receipt card with zig-zag bottom teeth
    x0, y0, x1, y1 = 16, 10, 96, 98
    teeth = [
        (x0, y0),
        (x1, y0),
        (x1, y1 - 12),
        (83, y1),
        (70, y1 - 12),
        (56, y1),
        (42, y1 - 12),
        (29, y1),
        (x0, y1 - 12),
    ]
    draw.polygon(teeth, fill=accent)
    # Subtle inner border highlight
    draw.rounded_rectangle([x0 + 6, y0 + 6, x1 - 6, y1 - 22], radius=8, outline=white, width=3)
    # Crisp check mark inside receipt
    draw.line([(36, 52), (50, 66), (76, 36)], fill=white, width=9, joint="curve")

    path.parent.mkdir(parents=True, exist_ok=True)
    img.resize((56, 56), Image.Resampling.LANCZOS).save(path, "PNG", optimize=True)


def _draw_geometric_banner(
    path: Path,
    *,
    bg_hex: str,
    fg_hex: str,
    accent_hex: str,
    motif: str,
) -> None:
    """Draw a flat, minimal, text-free 2x illustration banner (1088x280 -> rendered 544x140)."""
    w, h = 1088, 280
    img = Image.new("RGB", (w, h), bg_hex)
    draw = ImageDraw.Draw(img)

    # Subtle receipt grid dots on right side
    for gx in range(60, w - 40, 48):
        for gy in range(36, h - 24, 48):
            draw.ellipse([gx - 2, gy - 2, gx + 2, gy + 2], fill=fg_hex if (gx + gy) % 96 == 0 else bg_hex)

    # Soft translucent geometric motif shapes (pure vector-style, ZERO text)
    if motif == "Research":
        draw.ellipse([720, -40, 1020, 260], fill=fg_hex)
        draw.ellipse([660, 50, 840, 230], outline=accent_hex, width=10)
        draw.rectangle([120, 110, 420, 126], fill=fg_hex)
        draw.rectangle([120, 152, 310, 168], fill=accent_hex)
    elif motif == "Open Source":
        for i, offset in enumerate((0, 95, 190)):
            draw.rounded_rectangle([680 + offset, 60 + i * 24, 820 + offset, 190 + i * 24], radius=22, outline=fg_hex, width=10)
        draw.ellipse([760, 116, 800, 156], fill=accent_hex)
        draw.rounded_rectangle([110, 92, 360, 112], radius=10, fill=fg_hex)
        draw.rounded_rectangle([110, 138, 260, 158], radius=10, fill=accent_hex)
    elif motif == "Models & Tools":
        draw.polygon([(830, 30), (960, 140), (830, 250), (700, 140)], outline=fg_hex, width=12)
        draw.ellipse([790, 100, 870, 180], fill=accent_hex)
        draw.rounded_rectangle([110, 100, 400, 118], radius=9, fill=fg_hex)
        draw.rounded_rectangle([110, 144, 290, 162], radius=9, fill=accent_hex)
    elif motif == "Industry & Funding":
        for idx, bh in enumerate((65, 110, 155, 195)):
            x = 690 + idx * 72
            draw.rounded_rectangle([x, 235 - bh, x + 48, 235], radius=8, fill=accent_hex if idx == 3 else fg_hex)
        draw.rounded_rectangle([110, 110, 340, 128], radius=9, fill=fg_hex)
        draw.rounded_rectangle([110, 152, 240, 170], radius=9, fill=accent_hex)
    elif motif == "Policy & Safety":
        draw.polygon([(830, 34), (928, 78), (908, 192), (830, 244), (752, 192), (732, 78)], outline=fg_hex, width=12)
        draw.line([(794, 140), (820, 168), (874, 108)], fill=accent_hex, width=14, joint="curve")
        draw.rounded_rectangle([110, 106, 360, 124], radius=9, fill=fg_hex)
        draw.rounded_rectangle([110, 148, 250, 166], radius=9, fill=accent_hex)
    else:  # Big Stories
        draw.ellipse([740, 50, 920, 230], fill=fg_hex)
        draw.ellipse([830, 90, 970, 230], outline=accent_hex, width=12)
        draw.rounded_rectangle([110, 102, 390, 122], radius=10, fill=fg_hex)
        draw.rounded_rectangle([110, 148, 280, 168], radius=10, fill=accent_hex)

    # Bottom dashed tear-line accent
    for dx in range(40, w - 40, 28):
        draw.rectangle([dx, h - 18, dx + 14, h - 14], fill=fg_hex)

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG", optimize=True)


def generate_brand_assets(site_dir: Path, theme: BrandTheme | None = None) -> list[Path]:
    """Generate logo PNG and all 6 flat category banner PNGs into `site/assets/`."""
    t = theme or load_brand_theme()
    created: list[Path] = []
    logo_path = site_dir / t.logo_png
    _render_logo_icon(logo_path, t)
    created.append(logo_path)

    accent = str(t.colors.get("accent", "#534AB7"))
    for cat_name, style in t.categories.items():
        banner_path = site_dir / style.asset
        _draw_geometric_banner(
            banner_path,
            bg_hex=style.bg,
            fg_hex=style.fg,
            accent_hex=accent,
            motif=cat_name,
        )
        created.append(banner_path)
    return created
