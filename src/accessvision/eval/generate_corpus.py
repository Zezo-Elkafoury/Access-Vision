"""Generate the deterministic synthetic image corpus for C13 eval.

Creates 12 PNG images in eval/synthetic/ using PIL/Pillow. Each image is
deterministic (same pixels every run) so the eval is reproducible.

Images are simple: colored rectangles with text labels, simulating common
accessibility scenarios.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

SYNTHETIC_DIR = Path(__file__).resolve().parent.parent.parent.parent / "eval" / "synthetic"


def _make_image(path: Path, size: tuple[int, int] = (200, 150), bg: str = "#ffffff") -> None:
    """Create a simple PNG with a colored rectangle and border."""
    img = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, size[0] - 10, size[1] - 10], outline="#000000", width=2)
    img.save(path)


def generate_all() -> None:
    """Generate all 12 synthetic images."""
    SYNTHETIC_DIR.mkdir(parents=True, exist_ok=True)

    images = [
        ("missing_alt.png", (200, 150), "#ffffff"),
        ("decorative_empty.png", (200, 150), "#f0f0f0"),
        ("filename_alt.png", (200, 150), "#ffffff"),
        ("generic_alt.png", (200, 150), "#ffffff"),
        ("descriptive_alt.png", (200, 150), "#ffffff"),
        ("text_in_image.png", (300, 200), "#ffffff"),
        ("complex_chart.png", (300, 200), "#ffffff"),
        ("link_descriptive.png", (200, 150), "#ffffff"),
        ("ambiguous_short.png", (200, 150), "#ffffff"),
        ("no_alt_non_decorative.png", (200, 150), "#ffffff"),
        ("link_file_name.png", (200, 150), "#ffffff"),
        ("detailed_alt.png", (300, 200), "#ffffff"),
    ]

    for filename, size, bg in images:
        _make_image(SYNTHETIC_DIR / filename, size=size, bg=bg)

    print(f"Generated {len(images)} synthetic images in {SYNTHETIC_DIR}")


if __name__ == "__main__":
    generate_all()
