#!/usr/bin/python3
"""Compile every template and draw its preview."""
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

import engine
import templates

HEIGHT, GAP = 400, 8        # twice the size on the screen


def paint(template):
    with tempfile.TemporaryDirectory() as tmp:
        main = templates.create(template, Path(tmp) / "paper")
        result = engine.Compiler().compile(main)
        if not result.ok or result.notes:
            return f"{template.name}: {result.notes}"
        images = []
        for page in template.pages:
            subprocess.run(["pdftoppm", "-r", "110", "-f", str(page), "-l", str(page), "-singlefile", "-png", result.pdf,
                            f"{tmp}/{page}"], check=True)
            images.append(Image.open(f"{tmp}/{page}.png").convert("RGB"))
    if len(images) == 4:        # slides: a large one with three small ones below
        w = 540
        small = (w - 2 * GAP) // 3
        h, s = round(w * 9 / 16), round(small * 9 / 16)
        out = Image.new("RGBA", (w, h + GAP + s))
        out.paste(images[0].resize((w, h), Image.LANCZOS), (0, 0))
        for i, image in enumerate(images[1:]):
            out.paste(image.resize((small, s), Image.LANCZOS), (i * (small + GAP), h + GAP))
    else:
        images = [i.resize((round(i.width * HEIGHT / i.height), HEIGHT), Image.LANCZOS) for i in images]
        out = Image.new("RGBA", (sum(i.width + GAP for i in images) - GAP, HEIGHT))
        x = 0
        for image in images:
            out.paste(image, (x, 0))
            x += image.width + GAP
    path = Path(templates.picture(template))
    path.parent.mkdir(exist_ok=True)
    out.quantize(128, method=Image.Quantize.FASTOCTREE).save(path, optimize=True)
    return None


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        bad = [b for b in pool.map(paint, templates.ALL) if b]
    sys.exit("\n".join(bad) or None)
