"""Generate the deterministic synthetic image corpus for C13 eval.

Creates 12 PNG images in eval/synthetic/ using PIL/Pillow. Each image is
deterministic (same pixels every run) so the eval is reproducible.

Images contain actual visual content (colored shapes, text, simple charts)
so that alt-text judgments are meaningful rather than judging blank rectangles.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

SYNTHETIC_DIR = Path(__file__).resolve().parent.parent.parent.parent / "eval" / "synthetic"


def _make_image(
    path: Path,
    size: tuple[int, int] = (200, 150),
    bg: str = "#ffffff",
    draw_fn=None,
) -> None:
    """Create a PNG, optionally drawing custom content via draw_fn(draw, size)."""
    img = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(img)
    if draw_fn is not None:
        draw_fn(draw, size)
    img.save(path)


def _draw_rectangle(draw: ImageDraw.ImageDraw, size: tuple[int, int], color: str) -> None:
    w, h = size
    draw.rectangle([w * 0.25, h * 0.25, w * 0.75, h * 0.75], fill=color)


def _draw_circle(draw: ImageDraw.ImageDraw, size: tuple[int, int], color: str) -> None:
    w, h = size
    draw.ellipse([w * 0.2, h * 0.2, w * 0.8, h * 0.8], fill=color)


def _draw_bar_chart(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    w, h = size
    # Title
    draw.text((w * 0.25, h * 0.05), "Quarterly Revenue", fill="#000000")
    # Bars
    bars = [60, 100, 70, 90]
    labels = ["Q1", "Q2", "Q3", "Q4"]
    bar_w = (w - 100) / len(bars)
    for i, (val, label) in enumerate(zip(bars, labels, strict=False)):
        x = 50 + i * bar_w
        bar_h = val * 1.2
        draw.rectangle([x, h - 40 - bar_h, x + bar_w - 10, h - 40], fill="#2563eb")
        draw.text((x + 2, h - 35), label, fill="#000000")


def _draw_line_graph(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    w, h = size
    draw.text((w * 0.2, h * 0.05), "Sales Growth 2023-2024", fill="#000000")
    points = [(50, h - 40), (100, h - 80), (150, h - 60), (200, h - 100)]
    draw.line(points, fill="#dc2626", width=3)
    for i, (x, y) in enumerate(points):
        draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill="#dc2626")
        draw.text((x - 4, y - 12), str(i + 1), fill="#000000")


def _draw_text_banner(draw: ImageDraw.ImageDraw, size: tuple[int, int], text: str) -> None:
    w, h = size
    draw.rectangle([0, 0, w, h], fill="#f3f4f6")
    draw.text((w * 0.2, h * 0.4), text, fill="#000000")


def _draw_shopping_cart(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    w, h = size
    draw.text((w * 0.2, h * 0.3), "CART", fill="#000000", font_size=60)


def _draw_magnifying_glass(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    w, h = size
    draw.ellipse([w * 0.3, h * 0.3, w * 0.7, h * 0.7], outline="#000000", width=4)
    draw.line([w * 0.7, h * 0.7, w * 0.85, h * 0.85], fill="#000000", width=4)


def generate_all() -> None:
    """Generate all 12 synthetic images."""
    SYNTHETIC_DIR.mkdir(parents=True, exist_ok=True)

    images = [
        ("missing_alt.png", (200, 150), "#ffffff", lambda d, s: _draw_circle(d, s, "#dc2626")),
        ("decorative_empty.png", (200, 150), "#f0f0f0", draw_divider),
        ("filename_alt.png", (200, 150), "#ffffff", lambda d, s: _draw_square(d, s, "#3b82f6")),
        ("generic_alt.png", (200, 150), "#ffffff", lambda d, s: _draw_triangle(d, s, "#22c55e")),
        ("descriptive_alt.png", (200, 150), "#ffffff", lambda d, s: _draw_pie_chart(d, s)),
        (
            "text_in_image.png",
            (300, 200),
            "#ffffff",
            lambda d, s: _draw_text_banner(d, s, "SALE 50% OFF"),
        ),
        ("complex_chart.png", (300, 200), "#ffffff", _draw_bar_chart),
        ("link_descriptive.png", (200, 150), "#ffffff", _draw_shopping_cart),
        ("ambiguous_short.png", (200, 150), "#ffffff", lambda d, s: _draw_dot(d, s, "#64748b")),
        (
            "no_alt_non_decorative.png",
            (200, 150),
            "#ffffff",
            lambda d, s: _draw_button(d, s, "#ef4444"),
        ),
        ("link_file_name.png", (200, 150), "#ffffff", _draw_magnifying_glass),
        ("detailed_alt.png", (300, 200), "#ffffff", _draw_line_graph),
    ]

    for filename, size, bg, draw_fn in images:
        _make_image(SYNTHETIC_DIR / filename, size=size, bg=bg, draw_fn=draw_fn)

    print(f"Generated {len(images)} synthetic images in {SYNTHETIC_DIR}")


def draw_divider(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    """Gray divider line for decorative images."""
    w, h = size
    draw.line([w * 0.1, h / 2, w * 0.9, h / 2], fill="#9ca3af", width=4)


def _draw_square(draw: ImageDraw.ImageDraw, size: tuple[int, int], color: str) -> None:
    w, h = size
    draw.rectangle([w * 0.3, h * 0.3, w * 0.7, h * 0.7], fill=color)


def _draw_triangle(draw: ImageDraw.ImageDraw, size: tuple[int, int], color: str) -> None:
    w, h = size
    draw.polygon([(w * 0.5, h * 0.2), (w * 0.2, h * 0.8), (w * 0.8, h * 0.8)], fill=color)


def _draw_pie_chart(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    w, h = size
    cx, cy = w / 2, h / 2
    r = min(w, h) * 0.35
    draw.pieslice([cx - r, cy - r, cx + r, cy + r], 0, 120, fill="#2563eb")
    draw.pieslice([cx - r, cy - r, cx + r, cy + r], 120, 240, fill="#dc2626")
    draw.pieslice([cx - r, cy - r, cx + r, cy + r], 240, 360, fill="#f59e0b")


def _draw_dot(draw: ImageDraw.ImageDraw, size: tuple[int, int], color: str) -> None:
    w, h = size
    draw.ellipse([w * 0.45, h * 0.45, w * 0.55, h * 0.55], fill=color)


def _draw_button(draw: ImageDraw.ImageDraw, size: tuple[int, int], color: str) -> None:
    w, h = size
    draw.rounded_rectangle([w * 0.25, h * 0.35, w * 0.75, h * 0.65], radius=8, fill=color)


if __name__ == "__main__":
    generate_all()
