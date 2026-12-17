# re-env tool container: Ghidra Live, ImHex and Detect It Easy on a virtual screen that the
# Kontrollzentrale shows in its tool monitor (noVNC). Built by `python re_gui.py build`
# from a small context (re_gui.py copies these files plus patch_pyghidra_gui.py and the
# pyghidra-mcp / mcp pins from requirements.txt). Built for the CPU of the Docker engine
# (re_gui.py passes ARCH): linux/arm64 on Apple Silicon, so Docker Desktop runs it natively
# instead of emulating x86_64; linux/amd64 on a PC.
FROM ubuntu:24.04

ARG ARCH=amd64

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8 TZ=UTC

RUN apt-get update && apt-get install -y --no-install-recommends \
      tigervnc-standalone-server tigervnc-tools openbox novnc python3-websockify \
      xdotool wmctrl x11-utils x11-xserver-utils libgl1-mesa-dri libglx-mesa0 mesa-utils \
      fonts-dejavu-core fonts-noto-core fontconfig libfreetype6 libxext6 libxrender1 libxtst6 libxi6 \
      python3 python3-venv ca-certificates curl unzip procps file dbus-x11 \
 && rm -rf /var/lib/apt/lists/*

# Ghidra 12 needs JDK 25, like the host installers (Microsoft OpenJDK 25)
RUN case "$ARCH" in arm64) j=aarch64 ;; *) j=x64 ;; esac \
 && curl -fsSL --retry 3 -o /tmp/jdk.tgz "https://aka.ms/download-jdk/microsoft-jdk-25-linux-$j.tar.gz" \
 && mkdir -p /opt/jdk && tar xzf /tmp/jdk.tgz -C /opt/jdk --strip-components=1 && rm -f /tmp/jdk.tgz \
 && /opt/jdk/bin/java -version

COPY install_pkg.sh /opt/re-gui/

# same Ghidra as the host installers (install-*.sh/.ps1), checked against the published SHA-256.
# re_gui.py looks up the download URLs of the releases and passes them in (works with the
# classic builder too). Each ARG right before its step: a new version rebuilds only that.
ARG GHIDRA_TAG=Ghidra_12.2_build
ARG GHIDRA_SHA=2c2cd776db3c1f6a097ba418922378ac3649cadd5e844a6f5f088ae628a7be67
ARG GHIDRA_URL
RUN test -n "$GHIDRA_URL" \
 && curl -fsSL --retry 3 -o /tmp/ghidra.zip "$GHIDRA_URL" \
 && echo "$GHIDRA_SHA  /tmp/ghidra.zip" | sha256sum -c - \
 && unzip -q /tmp/ghidra.zip -d /opt && rm -f /tmp/ghidra.zip \
 && mv /opt/ghidra_*_PUBLIC /opt/ghidra
# The release zip ships Linux native tools (decompiler, sleigh, GNU demangler) for x86_64 only:
# on ARM build them from the sources in the zip, like install-macos.sh does on the Mac
RUN if [ "$ARCH" = arm64 ]; then \
      apt-get update && apt-get install -y --no-install-recommends gcc g++ make bison flex \
   && (cd /opt/ghidra/support/gradle && JAVA_HOME=/opt/jdk ./gradlew --no-daemon buildNatives) \
   && test -x /opt/ghidra/Ghidra/Features/Decompiler/build/os/linux_arm_64/decompile \
   && apt-get purge -y gcc g++ make bison flex && apt-get autoremove -y \
   && rm -rf /var/lib/apt/lists/* /root/.gradle /opt/ghidra/support/gradle/.gradle; \
    fi

ARG IMHEX_URL
# the ImHex package does not name libcurl-gnutls and GTK 3 (file dialogs) among its dependencies
RUN apt-get update && apt-get install -y --no-install-recommends libcurl3t64-gnutls libgtk-3-0t64 \
 && bash /opt/re-gui/install_pkg.sh "$IMHEX_URL" imhex
ARG DIE_URL
RUN bash /opt/re-gui/install_pkg.sh "$DIE_URL" die

COPY requirements-gui.txt patch_pyghidra_gui.py patch_pyghidra_paths.py /opt/re-gui/
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir -r /opt/re-gui/requirements-gui.txt \
 && /opt/venv/bin/python -I /opt/re-gui/patch_pyghidra_gui.py \
 && /opt/venv/bin/python -I /opt/re-gui/patch_pyghidra_paths.py

COPY entry.sh ctl.py openbox-rc.xml /opt/re-gui/
COPY kz.html /usr/share/novnc/kz.html

# HOME is a volume (re-env-gui-home): Ghidra and ImHex keep their settings; any user id may write
RUN mkdir -p /home/re && chmod 1777 /home/re && chmod +x /opt/re-gui/entry.sh
# DISPLAY also for `docker exec` (ctl.py: window list, raise, open)
ENV DISPLAY=:1 HOME=/home/re GHIDRA_INSTALL_DIR=/opt/ghidra JAVA_HOME=/opt/jdk GHIDRA_LIVE=/home/re/ghidra-live \
    PATH=/opt/venv/bin:/opt/jdk/bin:$PATH

EXPOSE 6080 8765
ENTRYPOINT ["/opt/re-gui/entry.sh"]
