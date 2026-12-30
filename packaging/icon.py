"""python packaging/icon.py OUT.icns: the icon of the application from icon.svg, and for small sizes from the bolder icon-small.svg. On a Mac, with pyobjc.
python packaging/icon.py packaging/icon.ico: the same for Windows.

build_mac.py runs it with the Python of the application, so a change of the SVG files counts at the next build. icon.ico is in the repository, because Windows
cannot draw it: make it again after a change."""
import io
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import AppKit
import Foundation

HERE = Path(__file__).resolve().parent


def draw(svg, pixels, box="0 0 1024 1024", colours=None):
    """The picture as PNG. box: the part of it."""
    text = svg.read_text(encoding="utf-8").replace('viewBox="0 0 1024 1024"', f'viewBox="{box}"').encode()
    image = AppKit.NSImage.alloc().initWithData_(Foundation.NSData.dataWithBytes_length_(text, len(text)))
    if not image:
        sys.exit(f"{svg} cannot be read as a picture")
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, pixels, pixels, 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0)
    if colours:
        rep = rep.bitmapImageRepByRetaggingWithColorSpace_(colours)
    AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    image.drawInRect_(Foundation.NSMakeRect(0, 0, pixels, pixels))
    return bytes(rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None))


def icns(to):
    with tempfile.TemporaryDirectory() as d:
        top = Path(d) / "Mechdraw.iconset"
        top.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                (top / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png").write_bytes(draw(HERE / ("icon-small.svg" if size <= 32 else "icon.svg"), size * scale))
        subprocess.run(["iconutil", "-c", "icns", str(top), "-o", to], check=True)


def ico(to):
    """Windows shows an icon without a margin around it. The large one is a PNG and the others are bitmaps, as every program there expects it."""
    from PIL import Image
    frames = []
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        data = draw(HERE / ("icon-small.svg" if size <= 40 else "icon.svg"), size, "94 94 836 836", AppKit.NSColorSpace.sRGBColorSpace())
        if size < 256:
            rows = Image.open(io.BytesIO(data)).convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
            mask = bytes((size + 31) // 32 * 4 * size)
            data = struct.pack("<3I2H6I", 40, size, 2 * size, 1, 32, 0, len(rows) + len(mask), 0, 0, 0, 0) + rows + mask
        frames.append((size, data))
    at, table = 6 + 16 * len(frames), b""
    for size, data in frames:
        table += struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(data), at)
        at += len(data)
    Path(to).write_bytes(struct.pack("<3H", 0, 1, len(frames)) + table + b"".join(d for _, d in frames))


if __name__ == "__main__":
    (ico if sys.argv[1].endswith(".ico") else icns)(sys.argv[1])
