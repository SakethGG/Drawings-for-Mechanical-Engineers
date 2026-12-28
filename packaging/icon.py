"""python packaging/icon.py OUT.icns: the icon of the application from icon.svg, and for small sizes from the bolder icon-small.svg. On a Mac, with pyobjc.

build_mac.py runs it with the Python of the application, so a change of the SVG files counts at the next build."""
import subprocess
import sys
import tempfile
from pathlib import Path

import AppKit
import Foundation

HERE = Path(__file__).resolve().parent


def draw(svg, pixels, to):
    image = AppKit.NSImage.alloc().initWithContentsOfFile_(str(svg))
    if not image:
        sys.exit(f"{svg} cannot be read as a picture")
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, pixels, pixels, 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0)
    AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    image.drawInRect_(Foundation.NSMakeRect(0, 0, pixels, pixels))
    rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None).writeToFile_atomically_(str(to), True)


with tempfile.TemporaryDirectory() as d:
    top = Path(d) / "Mechdraw.iconset"
    top.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            draw(HERE / ("icon-small.svg" if size <= 32 else "icon.svg"), size * scale, top / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png")
    subprocess.run(["iconutil", "-c", "icns", str(top), "-o", sys.argv[1]], check=True)
