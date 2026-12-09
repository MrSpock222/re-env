# syntax=docker/dockerfile:1
# re-env tool container: Ghidra Live, ImHex and Detect It Easy on a virtual screen that the
# Kontrollzentrale shows in its tool monitor (noVNC). Built by `python re_gui.py build`
# from a small context (re_gui.py copies these files plus patch_pyghidra_gui.py and the
# pyghidra-mcp / mcp pins from requirements.txt). linux/amd64: on Apple Silicon Docker
# Desktop runs it with Rosetta.
FROM ubuntu:24.04

# same Ghidra as the host installers (install-*.sh/.ps1), checked against the published SHA-256
ARG GHIDRA_TAG=Ghidra_12.2_build
ARG GHIDRA_SHA=2c2cd776db3c1f6a097ba418922378ac3649cadd5e844a6f5f088ae628a7be67
ARG IMHEX_TAG=latest
ARG DIE_TAG=latest

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8 TZ=UTC

RUN apt-get update && apt-get install -y --no-install-recommends \
      tigervnc-standalone-server tigervnc-tools openbox novnc python3-websockify \
      xdotool wmctrl x11-utils x11-xserver-utils libgl1-mesa-dri libglx-mesa0 mesa-utils \
      fonts-dejavu-core fonts-noto-core openjdk-21-jdk python3 python3-venv \
      ca-certificates curl unzip procps file dbus-x11 \
 && rm -rf /var/lib/apt/lists/* \
 && ln -s "/usr/lib/jvm/java-21-openjdk-$(dpkg --print-architecture)" /opt/jdk

COPY fetch_release.py install_pkg.sh /opt/re-gui/

RUN --mount=type=secret,id=gh \
    python3 /opt/re-gui/fetch_release.py NationalSecurityAgency/ghidra "$GHIDRA_TAG" '_PUBLIC_.*\.zip$' /tmp/ghidra.zip --sha256 "$GHIDRA_SHA" \
 && unzip -q /tmp/ghidra.zip -d /opt && rm -f /tmp/ghidra.zip /tmp/ghidra.zip.name \
 && mv /opt/ghidra_*_PUBLIC /opt/ghidra

RUN --mount=type=secret,id=gh \
    python3 /opt/re-gui/fetch_release.py WerWolv/ImHex "$IMHEX_TAG" \
      'Ubuntu-24\.04-x86_64\.deb$ || x86_64\.AppImage$' /tmp/imhex.pkg \
 && bash /opt/re-gui/install_pkg.sh /tmp/imhex.pkg imhex

RUN --mount=type=secret,id=gh \
    python3 /opt/re-gui/fetch_release.py horsicq/DIE-engine "$DIE_TAG" \
      '[Uu]buntu[_-]24\.04.*amd64\.deb$ || [Dd]ebian[_-]12.*amd64\.deb$ || x86_64\.AppImage$' /tmp/die.pkg \
 && bash /opt/re-gui/install_pkg.sh /tmp/die.pkg die

COPY requirements-gui.txt patch_pyghidra_gui.py patch_pyghidra_paths.py /opt/re-gui/
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir -r /opt/re-gui/requirements-gui.txt \
 && /opt/venv/bin/python -I /opt/re-gui/patch_pyghidra_gui.py \
 && /opt/venv/bin/python -I /opt/re-gui/patch_pyghidra_paths.py

COPY entry.sh ctl.py openbox-rc.xml /opt/re-gui/
COPY kz.html /usr/share/novnc/kz.html

# HOME is a volume (re-env-gui-home): Ghidra and ImHex keep their settings; any user id may write
RUN mkdir -p /home/re && chmod 1777 /home/re && chmod +x /opt/re-gui/entry.sh
ENV HOME=/home/re GHIDRA_INSTALL_DIR=/opt/ghidra JAVA_HOME=/opt/jdk GHIDRA_LIVE=/home/re/ghidra-live \
    PATH=/opt/venv/bin:$PATH

EXPOSE 6080 8765
ENTRYPOINT ["/opt/re-gui/entry.sh"]
