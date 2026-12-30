# Licences of what is inside the applications

Mechdraw itself is under the MIT licence. The applications for Mac and Windows also contain Python, the packages that Mechdraw needs, and the
libraries that these bring along. Their licences allow passing them on. This page says which licence belongs to what.

| Name on this page | In the Mac application | In the application for Windows |
| --- | --- | --- |
| This folder | `Contents/Resources/licences` | `licences` |
| `site-packages`, the packages | `Contents/Resources/python/lib/python3.13/site-packages` | `python\Lib\site-packages` |
| `kernel`, the libraries of the geometry kernel | `site-packages/OCP/.dylibs` | `site-packages\cadquery_ocp_novtk.libs` |

## Libraries under the LGPL, and FreeImage

| Library | Files | Licence | Source |
| --- | --- | --- | --- |
| Open CASCADE 7.9.3, the geometry kernel | `kernel`, names with `TK` | LGPL 2.1 ([`LGPL-2.1.txt`](LGPL-2.1.txt)) with the [Open CASCADE exception](OpenCASCADE-exception.txt) | [Open CASCADE](https://github.com/Open-Cascade-SAS/OCCT/tree/V7_9_3), with the changes and the build recipe of [ocp-build-system](https://github.com/CadQuery/ocp-build-system/tree/v7.9.3.1.1) |
| GEOS 3.14.1 | `site-packages`, `shapely/.dylibs` or `shapely.libs` | LGPL 2.1 | [GEOS](https://download.osgeo.org/geos/geos-3.14.1.tar.bz2) |
| LibRaw 0.21.5 | `kernel`, names with `raw` | LGPL 2.1 or CDDL 1.0 ([`LibRaw.txt`](LibRaw.txt)) | [LibRaw](https://github.com/LibRaw/LibRaw/tree/0.21.5), [recipe](https://github.com/conda-forge/libraw-feedstock) |
| FreeImage 3.18.0 | `kernel`, names with `freeimage` | FreeImage Public License 1.0 ([`FreeImage.txt`](FreeImage.txt)) | [FreeImage](https://freeimage.sourceforge.io), [changes and recipe](https://github.com/conda-forge/freeimage-feedstock) |

The source of these versions is also next to each download of the applications, in `Mechdraw-<version>-library-sources.zip` on the
[releases page](https://github.com/SakethGG/Drawings-for-Mechanical-Engineers/releases). All four are separate files, so you can put a version of
your own in their place. On a Mac, sign the application again after that: `codesign --force --deep --sign - Mechdraw.app`.

## The other libraries of the geometry kernel

| Library | Licence |
| --- | --- |
| OCP, the connection between Python and Open CASCADE | Apache 2.0 ([`Apache-2.0.txt`](Apache-2.0.txt)) |
| OpenEXR (with Iex and IlmThread), Imath | BSD ([`OpenEXR.txt`](OpenEXR.txt), [`Imath.txt`](Imath.txt)) |
| OpenJPEG, OpenJPH, jxrlib (on a Mac also as jpegxr, on Windows inside of FreeImage) | BSD ([`OpenJPEG.txt`](OpenJPEG.txt), [`OpenJPH.txt`](OpenJPH.txt), [`jxrlib.txt`](jxrlib.txt)) |
| libwebp (with webpmux and sharpyuv), Zstandard | BSD ([`libwebp.txt`](libwebp.txt), [`zstd.txt`](zstd.txt)) |
| libjpeg-turbo | BSD and IJG ([`libjpeg-turbo.txt`](libjpeg-turbo.txt), [`libjpeg-turbo-IJG.txt`](libjpeg-turbo-IJG.txt)) |
| FreeType | FreeType licence ([`FreeType.txt`](FreeType.txt)) |
| libpng, libtiff, zlib | their own, like MIT ([`libpng.txt`](libpng.txt), [`libtiff.txt`](libtiff.txt), [`zlib.txt`](zlib.txt)) |
| Little CMS, libdeflate | MIT ([`LittleCMS.txt`](LittleCMS.txt), [`libdeflate.txt`](libdeflate.txt)) |
| Lerc | Apache 2.0 ([`Lerc.txt`](Lerc.txt)) |
| liblzma | 0BSD ([`xz.txt`](xz.txt)) |
| libc++, on a Mac | Apache 2.0 with the LLVM exception ([`libcxx.txt`](libcxx.txt)) |

## Python

Python is under the PSF licence, in `LICENSE.txt` in its folder (on a Mac in `lib/python3.13`). It contains OpenSSL (Apache 2.0, [`Apache-2.0.txt`](Apache-2.0.txt)), expat
([`expat.txt`](expat.txt)), bzip2 ([`bzip2.txt`](bzip2.txt)), liblzma ([`xz.txt`](xz.txt)), libffi ([`libffi.txt`](libffi.txt)), mpdecimal ([`mpdecimal.txt`](mpdecimal.txt)), zlib
([`zlib.txt`](zlib.txt)) and SQLite, which is in the public domain. On a Mac there are also libedit ([`libedit.txt`](libedit.txt)) and ncurses ([`ncurses.txt`](ncurses.txt)).

## The packages

The licence of each package is in its folder `site-packages/<package>.dist-info`, with those of the libraries that are part of it. These come without one:

| Package | Licence |
| --- | --- |
| cadquery_ocp_novtk, cadquery_ocp_proxy | OCP, see above |
| pyobjc_core, pyobjc_framework_security, pyobjc_framework_uniformtypeidentifiers | MIT, the text is in `site-packages/pyobjc_framework_cocoa-*.dist-info` |
| proxy_tools | BSD ([`proxy_tools.txt`](proxy_tools.txt)) |

## Files of Microsoft, on Windows

| Files | Licence |
| --- | --- |
| WebView2 for programs, `site-packages\webview\lib` | BSD ([`WebView2.txt`](WebView2.txt)) |
| The C++ runtime: `python\msvcp140*.dll`, `vcruntime140*.dll`, `vcomp140.dll` and others next to them, and copies in the folders of packages | Microsoft allows programs to bring these files along, unchanged. Its text is in `site-packages\msvc_runtime-*.dist-info\licenses` |

## What some licences ask to be said

- This software uses the FreeImage open source image library. See http://freeimage.sourceforge.net for details. FreeImage is used under the FIPL, version 1.0.
- Portions of this software are copyright © The FreeType Project (www.freetype.org). All rights reserved.
- This software is based in part on the work of the Independent JPEG Group.
