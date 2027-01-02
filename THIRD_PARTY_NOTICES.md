# Third-party files in this repository

Mechdraw itself is under the MIT licence, see [`LICENSE`](LICENSE). These files in it come from others:

| File | Origin | Licence |
| --- | --- | --- |
| `mechdraw/fonts/ShareTech-Regular.ttf`, `mechdraw/web/static/fonts/ShareTech-Regular.ttf` | Share Tech, Carrois Type Design, from Google Fonts | SIL Open Font License 1.1, text in `ShareTech-OFL.txt` next to each file |
| `mechdraw/web/static/vendor/three.module.js`, `three.core.js`, `OrbitControls.js`, `TransformControls.js` | three.js | MIT, text in `three-LICENSE.txt` next to the files |

The Python packages in `requirements.txt` are installed from PyPI and are not part of this repository. The geometry kernel
Open CASCADE is LGPL 2.1 with an exception; its Python binding (OCP) is Apache 2.0.

The applications for Mac and Windows ([`docs/APP.md`](docs/APP.md)) do contain them, together with Python. [`packaging/licences`](packaging/licences/README.md) lists what is inside and under
which licence, and where the source of the LGPL libraries is. The same folder is in each application.

The drawings that were studied for `docs/REFERENCE_PATTERNS.md` are linked there, and none of them is included.
