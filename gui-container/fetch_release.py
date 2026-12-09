"""Find (and download) one asset of a GitHub release. re_gui.py uses it on the host to
pick the URLs the image is built from (the build itself only downloads them).

  fetch_release.py OWNER/REPO TAG|latest REGEX [DEST] [--sha256 HEX]

REGEX may hold alternatives separated by " || ", tried in order (e.g. an Ubuntu 24.04
package first, a Debian 12 one second). Without DEST it prints the URL. GITHUB_TOKEN, when
set, avoids the anonymous API rate limit.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path


def _req(url: str) -> urllib.request.Request:
    r = urllib.request.Request(url, headers={"User-Agent": "re-env-gui-build", "Accept": "application/vnd.github+json"})
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if tok and url.startswith("https://api.github.com/"):
        r.add_header("Authorization", "Bearer " + tok)
    return r


def find_asset(repo: str, tag: str, pattern: str) -> tuple[str, str, str]:
    """(release tag, asset name, download URL) of the first alternative that matches."""
    api = f"https://api.github.com/repos/{repo}/releases/" + ("latest" if tag == "latest" else f"tags/{tag}")
    with urllib.request.urlopen(_req(api), timeout=60) as r:
        rel = json.load(r)
    assets = rel.get("assets", [])
    for alt in pattern.split(" || "):
        rx = re.compile(alt)
        pick = next((x for x in assets if rx.search(x["name"])), None)
        if pick:
            return rel.get("tag_name", tag), pick["name"], pick["browser_download_url"]
    raise LookupError(f"{repo} {rel.get('tag_name')}: no asset matches {pattern!r}; assets: "
                      + ", ".join(x["name"] for x in assets))


def download(url: str, dest: str, sha: str | None = None) -> str:
    h = hashlib.sha256()
    with urllib.request.urlopen(_req(url), timeout=600) as r, open(dest, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            h.update(b)
            f.write(b)
    if sha and h.hexdigest() != sha.lower():
        Path(dest).unlink(missing_ok=True)
        raise ValueError(f"SHA-256 mismatch: {h.hexdigest()} != {sha}")
    return h.hexdigest()


def main() -> int:
    a = sys.argv[1:]
    sha = None
    if "--sha256" in a:
        i = a.index("--sha256")
        sha = a[i + 1] or None
        del a[i:i + 2]
    if len(a) not in (3, 4):
        print(__doc__)
        return 2
    try:
        tag, name, url = find_asset(*a[:3])
        if len(a) == 3:
            print(url)
            return 0
        print(f"{a[0]} {tag}: {name}")
        print("ok", download(url, a[3], sha))
        return 0
    except Exception as e:  # noqa: BLE001
        print(e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
