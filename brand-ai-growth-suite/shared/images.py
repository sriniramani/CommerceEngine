"""Ad pictures in the sizes each platform asks for. The product photo is padded, never cropped.

python -m shared.images photo.png --name magnesium --folder output/pictures
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageOps

from shared.config import SUITE

SIZES = {"square": (1200, 1200), "wide": (1200, 675), "landscape": (1200, 628)}


def prepare(source: Path, folder: Path, name: str) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    with Image.open(source) as opened:
        photo = ImageOps.exif_transpose(opened).convert("RGBA")
        if min(photo.size) < 600:
            raise ValueError(f"{source.name} is too small. Use at least 600 pixels per side.")
        for label, size in SIZES.items():
            canvas = Image.new("RGBA", size, "white")
            fitted = ImageOps.contain(photo, size, Image.Resampling.LANCZOS)
            at = ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2)
            canvas.alpha_composite(fitted, at)
            path = folder / f"{name}-{label}.png"
            canvas.convert("RGB").save(path, optimize=True)
            out[label] = path
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make the ad pictures from one product photo.")
    parser.add_argument("photo", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--folder", type=Path, default=SUITE / "output" / "pictures")
    a = parser.parse_args(argv)
    try:
        for path in prepare(a.photo, a.folder, a.name).values():
            print(path)
    except (OSError, ValueError) as e:
        print(f"Stopped: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
