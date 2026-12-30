"""Generate 2x PNG charts styled with BrandTheme tokens (weekly 'Loudest vs actually adopted')."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from newsletter.render.theme import BrandTheme, load_brand_theme


def render_loudest_vs_adopted_chart(
    entries: list[dict[str, Any]],
    output_path: Path,
    *,
    theme: BrandTheme | None = None,
) -> tuple[Path, str]:
    """Render a 2x horizontal grouped bar chart PNG and return `(path, descriptive_alt)`."""
    t = theme or load_brand_theme()
    if not entries:
        raise ValueError("Cannot render chart with empty hindsight entries.")

    labels = [str(e.get("title", ""))[:32] for e in entries[:6]]
    launch = [float(e.get("launch_score", 0)) for e in entries[:6]]
    adopted = [float(e.get("hindsight_score", 0)) for e in entries[:6]]

    ink = str(t.colors.get("ink", "#26215C"))
    accent = str(t.colors.get("accent", "#534AB7"))
    teal = t.category_style("Open Source").fg
    text_col = str(t.colors.get("text", "#1A1A1A"))
    border = str(t.colors.get("border", "#E2E2DE"))

    fig, ax = plt.subplots(figsize=(6.0, max(2.6, 0.72 * len(labels) + 1.0)), dpi=200)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")

    y = list(range(len(labels)))
    bar_h = 0.34
    ax.barh([i + bar_h / 2 for i in y], launch, height=bar_h, color=ink, label="Launch Noise")
    ax.barh([i - bar_h / 2 for i in y], adopted, height=bar_h, color=teal, label="Adopted (Hindsight)")

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.5, color=text_col)
    ax.invert_yaxis()
    ax.set_xlim(0, 108)
    ax.xaxis.grid(True, linestyle="--", linewidth=0.6, color=border)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(border)
    ax.tick_params(axis="x", labelsize=8, colors=text_col)
    ax.set_title("Loudest vs. Actually Adopted (0–100)", loc="left", fontsize=11, fontweight="bold", color=accent, pad=10)
    ax.legend(frameon=False, fontsize=8, loc="upper right", ncol=2)

    plt.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, format="png", dpi=200, bbox_inches="tight")
    plt.close(fig)

    summary_parts = [f"{lbl}: launch {int(lv)} vs adopted {int(av)}" for lbl, lv, av in zip(labels, launch, adopted, strict=True)]
    alt_text = "Bar chart comparing launch noise to actual adoption — " + "; ".join(summary_parts)
    return output_path, alt_text
