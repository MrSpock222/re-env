"""Download one asset of a GitHub release while the image is built.

  fetch_release.py OWNER/REPO TAG|latest REGEX DEST [--sha256 HEX]

REGEX may hold alternatives separated by " || ", tried in order (e.g. an Ubuntu 24.04
package first, a Debian 12 one second). With --sha256 the file must match. A GitHub
token (build secret "gh", mounted at /run/secrets/gh) avoids the anonymous rate limit.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path


def _req(url: str) -> urllib.request.Request:
    r = urllib.request.Request(url, headers={"User-Agent": "re-env-gui-build", "Accept": "application/vnd.github+json"})
    tok = Path("/run/secrets/gh")
    if tok.is_file() and tok.read_text().strip() and "api.github.com" in url:
        r.add_header("Authorization", "Bearer " + tok.read_text().strip())
    return r


def main() -> int:
    a = sys.argv[1:]
    sha = None
    if "--sha256" in a:
        i = a.index("--sha256")
        sha = a[i + 1].lower() or None
        del a[i:i + 2]
    if len(a) != 4:
        print(__doc__)
        return 2
    repo, tag, pattern, dest = a
    api = f"https://api.github.com/repos/{repo}/releases/" + ("latest" if tag == "latest" else f"tags/{tag}")
    with urllib.request.urlopen(_req(api), timeout=60) as r:
        rel = json.load(r)
    assets = rel.get("assets", [])
    pick = None
    for alt in pattern.split(" || "):
        rx = re.compile(alt)
        pick = next((x for x in assets if rx.search(x["name"])), None)
        if pick:
            break
    if not pick:
        print(f"{repo} {rel.get('tag_name')}: no asset matches {pattern!r}; assets: "
              + ", ".join(x["name"] for x in assets))
        return 1
    print(f"{repo} {rel.get('tag_name')}: {pick['name']}")
    h = hashlib.sha256()
    with urllib.request.urlopen(_req(pick["browser_download_url"]), timeout=600) as r, open(dest, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            h.update(b)
            f.write(b)
    if sha and h.hexdigest() != sha:
        print(f"SHA-256 mismatch: {h.hexdigest()} != {sha}")
        Path(dest).unlink(missing_ok=True)
        return 1
    Path(dest + ".name").write_text(pick["name"], encoding="utf-8")   # .deb or .AppImage
    print(f"ok {h.hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
