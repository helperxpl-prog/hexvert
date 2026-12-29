"""scripts/legal_files.py — The licence, privacy notice and third-party notices that go into a build.

    python scripts/legal_files.py FOLDER     write the files for a build into FOLDER
    python scripts/legal_files.py --list     renew legal/THIRD_PARTY_NOTICES.txt

legal/settings.ini decides which licence a build carries. It is always exactly one.
"""
from __future__ import annotations

import argparse
import configparser
import importlib.metadata
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGAL = ROOT / "legal"
PROJECT_PAGE = "https://github.com/helperxpl-prog/hexvert/issues"

# Tools that build the app but are not part of it
_BUILD_ONLY = {"pip", "setuptools", "wheel", "pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "macholib",
               "pefile", "pywin32-ctypes", "nuitka", "ordered-set", "zstandard"}
_LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice|copyright)", re.I)

# Packages whose files bring no licence text along: the text we add
_ADDED_TEXTS = {"pyside6-essentials": ("LGPL-3.0-only", "GPL-3.0-only"), "shiboken6": ("LGPL-3.0-only", "GPL-3.0-only"),
                "edge-tts": ("GPL-3.0-only",), "flatbuffers": ("Apache-2.0",), "certifi": ("MPL-2.0",),
                "primp": ("MIT",), "nvidia-ml-py": ("BSD-3-Clause",)}

_INTRO = f"""HEXVERT: SOFTWARE BY OTHERS

Hexvert contains the software listed here. Each part belongs to its authors and is under its own licence. The texts of
the licences are at the end.

Hexvert is based on the "Mark" assistant by FatihMakes (https://github.com/FatihMakes).

LIBRARIES UNDER THE GNU LGPL

Qt, PySide6 and Shiboken (The Qt Company Ltd. and others), edge-tts (rany), python-xlib (Linux), and the FFmpeg and Qt 5
libraries inside OpenCV are used under the GNU Lesser General Public License. They are separate files in the app's
folder (on a Mac: inside Hexvert.app). You may replace them with your own changed versions, and take Hexvert apart as
far as that is needed to find faults in such changes. Their source code is available at:

  Qt, PySide6, Shiboken   https://download.qt.io/official_releases/
  edge-tts                https://github.com/rany2/edge-tts
  python-xlib             https://github.com/python-xlib/python-xlib
  OpenCV, FFmpeg          https://github.com/opencv/opencv-python and https://ffmpeg.org

If you cannot get the source code there, ask for it at {{contact}}
Qt itself contains further software: https://doc.qt.io/qt-6/licenses-used-in-qt.html

MODELS AND PICTURES

  Face detection (YuNet)          MIT License, Copyright (c) 2020 Shiqi Yu <shiqi.yu@gmail.com>
  Face recognition (SFace)        Apache License 2.0, from OpenCV Zoo, by Yaoyao Zhong and others
  Hand tracking (MediaPipe)       Apache License 2.0, by Google
  Speech model for "Hey Hexvert"  Apache License 2.0, by Alpha Cephei; not included, fetched when switched on
  Tux, the Linux penguin          by Larry Ewing (lewing@isc.tamu.edu) and The GIMP

OTHER PARTS

  Python                          Python Software Foundation License
  Vosk                            Apache License 2.0, by Alpha Cephei; contains Kaldi (Apache License 2.0) and
                                  OpenFst (Apache License 2.0)
  PortAudio                       MIT License, Copyright (c) 1999-2006 Ross Bencina and Phil Burk
  SQLite                          public domain
"""

_LINUX = """
SYSTEM LIBRARIES IN THE LINUX PACKAGE

The Linux package also carries libraries of the Linux system it was built on, unchanged. Their source code is available
from that distribution and from the projects themselves.

  GTK, GLib, GDK-Pixbuf, Pango, ATK, AT-SPI, JSON-GLib,
  TinySPARQL, libcloudproviders, libthai, libdatrie, FriBidi,
  systemd, JACK, ALSA, libmount and libblkid, glibc parts      GNU LGPL 2.1 or later
  Cairo                                                        GNU LGPL 2.1 or MPL 1.1
  Glycin                                                       MPL 2.0 or GNU LGPL 2.1 or later
  GCC runtime (libgcc, libstdc++, libgfortran, libquadmath)    GNU GPL 3 with the GCC Runtime Library Exception
  D-Bus                                                        Academic Free License 2.1 or GNU GPL 2 or later
  OpenSSL                                                      Apache License 2.0
  X11 and XCB libraries, Wayland, libxkbcommon, Expat, libffi,
  HarfBuzz, PipeWire, Pixman, libepoxy, Kerberos, Brotli       MIT and similar licences
  FreeType, Fontconfig, ICU, libpng, zlib, bzip2, Zstandard,
  PCRE2, util-linux libuuid, libmpdec, XZ                      BSD, zlib and similar licences
"""


def settings() -> dict[str, str]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(LEGAL / "settings.ini", encoding="utf-8")
    values = {key: parser.get("legal", key, fallback="").strip() for key in ("edition", "contact", "country")}
    if values["edition"] not in ("free", "paid"):
        raise SystemExit("legal/settings.ini: edition must be free or paid")
    if values["edition"] == "paid" and not (values["contact"] and values["country"]):
        raise SystemExit("legal/settings.ini: the paid edition needs contact and country")
    return values


def _filled(name: str, values: dict[str, str]) -> str:
    text = (LEGAL / name).read_text(encoding="utf-8")
    text = re.sub(r"\A> NOT IN FORCE YET.*\n+", "", text)
    return text.replace("{contact}", values["contact"] or PROJECT_PAGE).replace("{country}", values["country"])


def licence(values: dict[str, str]) -> str:
    if values["edition"] == "paid":
        return _filled("TERMS.md", values)
    return (ROOT / "LICENSE").read_text(encoding="utf-8")


def readme(values: dict[str, str]) -> str:
    """The readme for a build: the files it links to sit next to it there."""
    text = (ROOT / "readme.md").read_text(encoding="utf-8")
    if values["edition"] == "paid":
        text = re.sub(r"<!-- licence:start -->.*?<!-- licence:end -->",
                      "Hexvert is made by helperXpl and is based on the **Mark** assistant by "
                      "[FatihMakes](https://github.com/FatihMakes). Its licence and terms of use are in "
                      "[LICENSE.txt](LICENSE.txt).", text, flags=re.S)
    return (text.replace("(LICENSE)", "(LICENSE.txt)").replace("(legal/PRIVACY.md)", "(PRIVACY.txt)")
            .replace("(legal/THIRD_PARTY_NOTICES.txt)", "(THIRD_PARTY_NOTICES.txt)"))


def _licence_name(meta) -> str:
    named = meta.get("License-Expression")
    if not named:
        classes = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
        named = ", ".join(c for c in classes if c != "OSI Approved") or (meta.get("License") or "").strip().split("\n")[0]
    return named[:90] or "see its project page"


def _texts(package) -> list[tuple[str, str]]:
    found = []
    for file in package.files or []:
        path = str(file).replace("\\", "/")
        inside = ".dist-info/licenses/" in path or ".dist-info/license_files/" in path
        if not (inside or _LICENCE_FILE.search(file.name)) or path.endswith((".py", ".pyc", ".pyi")):
            continue
        try:
            text = file.locate().read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if text:
            found.append((path.split(".dist-info/")[-1], text))
    return found


def _wanted() -> set[str]:
    """What requirements.txt brings along. Other things in the same Python are not in the app."""
    names = re.findall(r"(?m)^([A-Za-z0-9][\w.-]*)", (ROOT / "requirements.txt").read_text(encoding="utf-8"))
    seen: set[str] = set()
    todo = [_plain(name) for name in names]
    while todo:
        name = todo.pop()
        if name in seen or name in _BUILD_ONLY:
            continue
        try:
            needs = importlib.metadata.requires(name) or []
        except importlib.metadata.PackageNotFoundError:
            continue
        seen.add(name)
        todo += [_plain(re.match(r"[\w.-]+", need).group(0)) for need in needs if "extra ==" not in need]
    return seen


def _plain(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def notices(with_texts: bool = True) -> str:
    packages = {}
    for package in importlib.metadata.distributions():
        name = _plain(package.metadata["Name"] or "")
        if name:
            packages.setdefault(name, package)
    chosen = [packages[name] for name in sorted(_wanted() & set(packages))]

    lines = [_INTRO.replace("{contact}", settings()["contact"] or PROJECT_PAGE) + (_LINUX if sys.platform.startswith("linux") else ""), "\nPYTHON PACKAGES\n"]
    known: dict[str, str] = {}
    sections = []
    for package in chosen:
        meta = package.metadata
        name, title = _plain(meta["Name"]), f"{meta['Name']} {package.version}"
        lines.append(f"  {title:<34} {_licence_name(meta)}")
        texts = _texts(package)
        for path, text in texts:
            key = " ".join(text.split())
            if key in known:
                sections.append((f"{title}: {path}", f"The same text as under \"{known[key]}\"."))
            else:
                known[key] = f"{title}: {path}"
                sections.append((known[key], text))
        for which in _ADDED_TEXTS.get(name, ()):
            author = meta.get("Author") or meta.get("Author-email") or "its authors"
            sections.append((title, f"By {author}. See the text \"{which}\" below."))
        if not texts and name not in _ADDED_TEXTS:
            author = meta.get("Author") or meta.get("Author-email") or "its authors"
            page = meta.get("Home-page") or next(iter(meta.get_all("Project-URL") or []), "").split(",")[-1].strip()
            sections.append((title, f"By {author}. {_licence_name(meta)}. {page}\nThe package came without a licence text."))
    if not with_texts:
        return "\n".join(lines) + "\n\nEvery build of Hexvert carries this list with the texts of all the licences.\n"
    sections += [(file.stem, file.read_text(encoding="utf-8").strip()) for file in sorted((LEGAL / "texts").iterdir())]
    body = [f"\n\n{'=' * 100}\n{title}\n{'=' * 100}\n\n{text}" for title, text in sections]
    return "\n".join(lines) + "\n\n\nLICENCE TEXTS" + "".join(body) + "\n"


def write(folder: Path) -> None:
    values = settings()
    folder.mkdir(parents=True, exist_ok=True)
    files = {"LICENSE.txt": licence(values), "PRIVACY.txt": _filled("PRIVACY.md", values),
             "THIRD_PARTY_NOTICES.txt": notices(), "README.md": readme(values)}
    for name, text in files.items():      # the mark at the start tells Windows and its setup program that this is UTF-8
        (folder / name).write_text(text, encoding="utf-8-sig" if name.endswith(".txt") else "utf-8")
    print(f"[Legal] {values['edition']} edition: {', '.join(files)} -> {folder}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path)
    parser.add_argument("--list", action="store_true")
    chosen = parser.parse_args()
    if chosen.list:
        (LEGAL / "THIRD_PARTY_NOTICES.txt").write_text(notices(with_texts=False), encoding="utf-8")
    elif chosen.folder:
        write(chosen.folder)
    else:
        parser.error("name a folder, or use --list")
