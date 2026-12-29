# Licences of what is inside the Mac application

Mechdraw itself is under the MIT licence. The application also contains Python, the packages that Mechdraw needs, and the libraries that these
bring along. Their licences allow passing them on. This page says which licence belongs to what. In the application these files are in
`Contents/Resources/licences`, and the packages in `Contents/Resources/python/lib/python3.13/site-packages`, called `site-packages` below.

## Libraries under the LGPL, and FreeImage

| Library | Files | Licence | Source |
| --- | --- | --- | --- |
| Open CASCADE 7.9.3, the geometry kernel | `site-packages/OCP/.dylibs/libTK*` | LGPL 2.1 ([`LGPL-2.1.txt`](LGPL-2.1.txt)) with the [Open CASCADE exception](OpenCASCADE-exception.txt) | [Open CASCADE](https://github.com/Open-Cascade-SAS/OCCT/tree/V7_9_3), with the changes and the build recipe of [ocp-build-system](https://github.com/CadQuery/ocp-build-system/tree/v7.9.3.1.1) |
| GEOS 3.14.1 | `site-packages/shapely/.dylibs` | LGPL 2.1 | [GEOS](https://download.osgeo.org/geos/geos-3.14.1.tar.bz2) |
| LibRaw 0.21.5 | `site-packages/OCP/.dylibs/libraw*` | LGPL 2.1 or CDDL 1.0 ([`LibRaw.txt`](LibRaw.txt)) | [LibRaw](https://github.com/LibRaw/LibRaw/tree/0.21.5), [recipe](https://github.com/conda-forge/libraw-feedstock) |
| FreeImage 3.18.0 | `site-packages/OCP/.dylibs/libfreeimage*` | FreeImage Public License 1.0 ([`FreeImage.txt`](FreeImage.txt)) | [FreeImage](https://freeimage.sourceforge.io), [changes and recipe](https://github.com/conda-forge/freeimage-feedstock) |

The source of these versions is also next to each download of the application, in `Mechdraw-<version>-library-sources.zip` on the
[releases page](https://github.com/SakethGG/Drawings-for-Mechanical-Engineers/releases). All four are separate files, so you can put a version of
your own in their place. After that, sign the application again: `codesign --force --deep --sign - Mechdraw.app`.

## The other libraries of the geometry kernel

They are in `site-packages/OCP/.dylibs`.

| Library | Licence |
| --- | --- |
| OCP, the connection between Python and Open CASCADE | Apache 2.0 ([`Apache-2.0.txt`](Apache-2.0.txt)) |
| OpenEXR (with Iex and IlmThread), Imath | BSD ([`OpenEXR.txt`](OpenEXR.txt), [`Imath.txt`](Imath.txt)) |
| OpenJPEG, OpenJPH, jxrlib (with jpegxr) | BSD ([`OpenJPEG.txt`](OpenJPEG.txt), [`OpenJPH.txt`](OpenJPH.txt), [`jxrlib.txt`](jxrlib.txt)) |
| libwebp (with webpmux and sharpyuv), Zstandard | BSD ([`libwebp.txt`](libwebp.txt), [`zstd.txt`](zstd.txt)) |
| libjpeg-turbo | BSD and IJG ([`libjpeg-turbo.txt`](libjpeg-turbo.txt), [`libjpeg-turbo-IJG.txt`](libjpeg-turbo-IJG.txt)) |
| FreeType | FreeType licence ([`FreeType.txt`](FreeType.txt)) |
| libpng, libtiff, zlib | their own, like MIT ([`libpng.txt`](libpng.txt), [`libtiff.txt`](libtiff.txt), [`zlib.txt`](zlib.txt)) |
| Little CMS, libdeflate | MIT ([`LittleCMS.txt`](LittleCMS.txt), [`libdeflate.txt`](libdeflate.txt)) |
| Lerc | Apache 2.0 ([`Lerc.txt`](Lerc.txt)) |
| liblzma | 0BSD ([`xz.txt`](xz.txt)) |
| libc++ | Apache 2.0 with the LLVM exception ([`libcxx.txt`](libcxx.txt)) |

## Python

Python is under the PSF licence, in `Contents/Resources/python/lib/python3.13/LICENSE.txt`. It contains OpenSSL (Apache 2.0, [`Apache-2.0.txt`](Apache-2.0.txt)), expat
([`expat.txt`](expat.txt)), bzip2 ([`bzip2.txt`](bzip2.txt)), liblzma ([`xz.txt`](xz.txt)), libffi ([`libffi.txt`](libffi.txt)), mpdecimal ([`mpdecimal.txt`](mpdecimal.txt)), libedit
([`libedit.txt`](libedit.txt)), ncurses ([`ncurses.txt`](ncurses.txt)) and SQLite, which is in the public domain.

## The packages

The licence of each package is in its folder `site-packages/<package>.dist-info`, with those of the libraries that are part of it. These come without one:

| Package | Licence |
| --- | --- |
| cadquery_ocp_novtk, cadquery_ocp_proxy | OCP, see above |
| pyobjc_core, pyobjc_framework_security, pyobjc_framework_uniformtypeidentifiers | MIT, the text is in `site-packages/pyobjc_framework_cocoa-*.dist-info` |
| proxy_tools | BSD ([`proxy_tools.txt`](proxy_tools.txt)) |

## What some licences ask to be said

- This software uses the FreeImage open source image library. See http://freeimage.sourceforge.net for details. FreeImage is used under the FIPL, version 1.0.
- Portions of this software are copyright © The FreeType Project (www.freetype.org). All rights reserved.
- This software is based in part on the work of the Independent JPEG Group.
