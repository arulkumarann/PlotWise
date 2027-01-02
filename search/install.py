"""Installs PlotWise's own web search (SearXNG + Crawl4AI) into data/search. Run it once, with the Python that runs PlotWise:

    python search/install.py

It needs about 1.5 GB of disk and no admin rights. Nothing outside data/search is changed. Running it again repairs or updates it.
"""
from __future__ import annotations

import io
import os
import shutil
import ssl
import subprocess
import sys
import urllib.request
import venv
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("PLOTWISE_SEARCH_HOME") or HERE.parent / "data" / "search")
SEARXNG = "010a6fd67591e78e3f5fa5c31dc0f55d44e81982"  # github.com/searxng/searxng, 2 January 2027
BIN = "Scripts" if os.name == "nt" else "bin"


def run(*cmd: str, **env: str) -> None:
    print("  $", " ".join(cmd)[:150], flush=True)
    subprocess.run(cmd, check=True, env={**os.environ, **env})


def python(name: str) -> str:
    """The Python of one of the two private folders; made when it is not there yet."""
    at = HOME / name
    exe = at / BIN / ("python.exe" if os.name == "nt" else "python")
    if not exe.exists():
        print(f"== making {at}", flush=True)
        venv.create(at, with_pip=True)
    return str(exe)


def certificates() -> ssl.SSLContext:
    """pip's own up-to-date list of certificate authorities: some computers have an expired one in their system list."""
    from pip._vendor import certifi
    return ssl.create_default_context(cafile=certifi.where())


def searxng() -> None:
    at, mark = HOME / "searxng", HOME / "searxng" / ".version"
    if mark.exists() and mark.read_text() == SEARXNG:
        return
    print("== downloading SearXNG", flush=True)
    body = urllib.request.urlopen(f"https://codeload.github.com/searxng/searxng/zip/{SEARXNG}", timeout=120, context=certificates()).read()
    shutil.rmtree(at, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        top = z.namelist()[0].split("/")[0] + "/"
        for n in z.namelist():
            rest = n[len(top):]
            if (rest.startswith("searx/") or rest == "requirements.txt") and not n.endswith("/") and ".." not in rest:
                (at / rest).parent.mkdir(parents=True, exist_ok=True)
                (at / rest).write_bytes(z.read(n))
    if os.name == "nt":  # SearXNG loads this Unix-only module when it starts; it uses it only for a store we do not have
        (at / "pwd.py").write_text("def getpwuid(uid):\n    raise KeyError(uid)\n")
    mark.write_text(SEARXNG)


def main() -> None:
    if sys.version_info < (3, 11):
        sys.exit("SearXNG needs Python 3.11 or newer. Run this again with a newer Python, for example: py -3.12 search/install.py")
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "ready").unlink(missing_ok=True)
    sx = python("venv-searxng")
    run(sx, str(Path(__file__).resolve()), "searxng")  # with that folder's Python, which always has pip's certificates
    print("== SearXNG's packages", flush=True)
    run(sx, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(HOME / "searxng" / "requirements.txt"))
    print("== Crawl4AI", flush=True)
    c4 = python("venv-crawl4ai")
    run(c4, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(HERE / "requirements.txt"))
    print("== the browser Crawl4AI opens pages with", flush=True)
    run(c4, "-m", "playwright", "install", "chromium", "--only-shell", PLAYWRIGHT_BROWSERS_PATH=str(HOME / "browsers"))
    (HOME / "ready").write_text("1")
    print("Installed. PlotWise starts it by itself when it is needed.", flush=True)


if __name__ == "__main__":
    sys.exit(searxng() if sys.argv[1:] == ["searxng"] else main())
