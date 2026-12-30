"""Design tokens loaded from `config/brand.yaml` (single source of truth)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from newsletter.config import get_settings, load_yaml


@dataclass(frozen=True)
class CategoryStyle:
    bg: str
    fg: str
    asset: str


@dataclass(frozen=True)
class SignalStyle:
    fill: str
    bg: str
    fg: str


@dataclass(frozen=True)
class PromiseStyle:
    bg: str
    fg: str
    label: str


@dataclass(frozen=True)
class BrandTheme:
    """Resolved design tokens consumed by MJML templates, charts, and asset generators."""

    name: str
    wordmark_left: str
    wordmark_accent: str
    tagline: str
    logo_png: str
    logo_width: int
    logo_height: int
    from_name: str
    colors: dict[str, Any]
    typography: dict[str, Any]
    layout: dict[str, Any]
    categories: dict[str, CategoryStyle]
    signals: dict[str, SignalStyle]
    promises: dict[str, PromiseStyle]
    stat_tiles: tuple[dict[str, str], ...]

    @property
    def max_html_bytes(self) -> int:
        return int(self.layout.get("max_html_bytes", 90000))

    @property
    def sans(self) -> str:
        return str(self.typography["sans"])

    @property
    def mono(self) -> str:
        return str(self.typography["mono"])

    def category_style(self, category: str) -> CategoryStyle:
        return self.categories.get(
            category,
            next(iter(self.categories.values())),
        )

    def signal_style(self, label: str) -> SignalStyle:
        if label in self.signals:
            return self.signals[label]
        lower = label.lower()
        if "shipped" in lower or "verif" in lower:
            return self.signals["Shipped & verifiable"]
        if "research" in lower:
            return self.signals["Research result"]
        if "announced" in lower:
            return self.signals["Announced, not available"]
        return self.signals["Single-source / rumor"]

    def promise_style(self, status: str) -> PromiseStyle:
        return self.promises.get(status.lower(), self.promises["open"])

    def signal_cells(self, score: int) -> list[dict[str, str]]:
        """Return 5 table-cell dicts representing a 0-100 Signal meter (score / 20)."""
        filled = max(0, min(5, round(score / 20)))
        empty_color = str(self.colors.get("border", "#E2E2DE"))
        return [{"idx": str(i + 1), "filled": "1" if i < filled else "0", "empty": empty_color} for i in range(5)]


def load_brand_theme(config_dir: Path | None = None) -> BrandTheme:
    """Load `config/brand.yaml` into a typed BrandTheme instance."""
    base = config_dir or get_settings().config_dir
    raw = load_yaml(base / "brand.yaml")
    colors = dict(raw.get("colors", {}))
    cats = {
        str(k): CategoryStyle(bg=str(v["bg"]), fg=str(v["fg"]), asset=str(v["asset"]))
        for k, v in colors.get("categories", {}).items()
    }
    sigs = {
        str(k): SignalStyle(fill=str(v["fill"]), bg=str(v["bg"]), fg=str(v["fg"]))
        for k, v in colors.get("signals", {}).items()
    }
    proms = {
        str(k): PromiseStyle(bg=str(v["bg"]), fg=str(v["fg"]), label=str(v["label"]))
        for k, v in colors.get("promises", {}).items()
    }
    tiles = tuple(dict(t) for t in colors.get("stat_tiles", []))
    return BrandTheme(
        name=str(raw.get("name", "SourceProof AI")),
        wordmark_left=str(raw.get("wordmark_left", "SourceProof")),
        wordmark_accent=str(raw.get("wordmark_accent", "AI")),
        tagline=str(raw.get("tagline", "AI news, proven at the source.")),
        logo_png=str(raw.get("logo_png", "assets/logo-wordmark-icon.png")),
        logo_width=int(raw.get("logo_width", 28)),
        logo_height=int(raw.get("logo_height", 28)),
        from_name=str(raw.get("from_name", raw.get("name", "SourceProof AI"))),
        colors=colors,
        typography=dict(raw.get("typography", {})),
        layout=dict(raw.get("layout", {})),
        categories=cats,
        signals=sigs,
        promises=proms,
        stat_tiles=tiles,
    )
