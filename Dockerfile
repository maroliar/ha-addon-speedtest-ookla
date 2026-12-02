FROM ghcr.io/hassio-addons/base:21.0.0

ARG BUILD_ARCH
# Official Ookla Speedtest CLI 1.2.0 (static binary), pinned by checksum
ARG OOKLA_VERSION=1.2.0
RUN case "${BUILD_ARCH}" in \
        amd64)   ARCH=x86_64;  SHA=5690596c54ff9bed63fa3732f818a05dbc2db19ad36ed68f21ca5f64d5cfeeb7 ;; \
        aarch64) ARCH=aarch64; SHA=3953d231da3783e2bf8904b6dd72767c5c6e533e163d3742fd0437affa431bd3 ;; \
        *) echo "unsupported arch ${BUILD_ARCH}" && exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/ookla.tgz \
       "https://install.speedtest.net/app/cli/ookla-speedtest-${OOKLA_VERSION}-linux-${ARCH}.tgz" \
    && echo "${SHA}  /tmp/ookla.tgz" | sha256sum -c - \
    && tar -xzf /tmp/ookla.tgz -C /usr/local/bin speedtest \
    && rm /tmp/ookla.tgz \
    && speedtest --version | head -1

COPY rootfs /

# Windows/Samba shares don't preserve the exec bit or LF endings
RUN sed -i 's/\r$//' /etc/s6-overlay/s6-rc.d/speedtest_ookla/run \
    && chmod +x /etc/s6-overlay/s6-rc.d/speedtest_ookla/run

RUN apk add --no-cache python3 py3-pip

WORKDIR /app

COPY requirements.txt .
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt

COPY ookla.py main.py ./
