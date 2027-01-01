FROM rust:1.101.0-slim-bookworm@sha256:caa025454039d15b7ee1b7b546feda744fd691614fb9a9299c92b33459e0d7de AS css-gnu
RUN apt-get update && apt-get install --no-install-recommends -y python3 build-essential ca-certificates && rm -rf /var/lib/apt/lists/*
ENV RUSTUP_TOOLCHAIN=1.101.0 CARGO_HOME=/build/cargo CARGO_TARGET_DIR=/build/target CARGO_INCREMENTAL=0
WORKDIR /build
COPY native-css/build_binding.py native-css/materials.json /recipe/
ADD --checksum=sha256:8f27a76a106ad68aea996451551a0952b48113b9971eff580b49d730689a5a2d https://codeload.github.com/parcel-bundler/lightningcss/zip/1d680fa14e9a089c92dc0929f869d6757ae91c30 /build/source.zip
RUN python3 /recipe/build_binding.py /build/source.zip /build/source --abi gnu --evidence /out/proof --output /out/lightningcss.node && rm -rf /build/target

FROM rust:1.101.0-alpine3.24@sha256:35e1d77c3d3b5ba76e45a220f399bb331f6fdec5542b902bbbf76f4cd5c925ac AS css-musl
RUN apk add --no-cache python3 build-base ca-certificates
RUN set -eu; \
    mkdir /tmp/tw-css-alpine324-six /tmp/tw-css-alpine324-six/apk; \
    for name in busybox-1.37.0-r35.apk busybox-binsh-1.37.0-r35.apk libcrypto3-3.5.10-r0.apk libssl3-3.5.10-r0.apk ssl_client-1.37.0-r35.apk zlib-1.4-r0.apk; do wget -O "/tmp/tw-css-alpine324-six/apk/$name" "https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/$name"; done; \
    printf '%s\n' 'a3b1ce37f7196f6996a01815b530cbabbef2240880d453302b5a6e5bc9f24dc2  /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk' 'be137b9cc3e728ce2535d1f32eaeb7700865e7595562c61a2962913e21bf7b6e  /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk' '4d83ddbbfb98473a7a203abcef0388a1ded210d9e08d9605cc3efb1f5904c817  /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk' 'f854b75592662f5cf4057386deda2af70b88cf24c688ab516c45bb08039534a4  /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk' '80d68aab6e9dbab419e3c0b1db4ad09ba3bd383fcb70661508fc2f1a2625bbcf  /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk' '7b05bc778b8b25cd880835b40114182bd4d1581717504d0129c810c0a14291cb  /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk' | sha256sum -c -; \
    apk verify /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk; \
    apk info -v > /tmp/tw-css-alpine324-six/before.unsorted; LC_ALL=C sort /tmp/tw-css-alpine324-six/before.unsorted > /tmp/tw-css-alpine324-six/before; \
    printf '%s\n' 'busybox-1.37.0-r31' 'busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r31' 'busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.9-r0' 'libcrypto3-3.5.10-r0' 'libssl3-3.5.9-r0' 'libssl3-3.5.10-r0' 'ssl_client-1.37.0-r31' 'ssl_client-1.37.0-r35' 'zlib-1.3.2-r1' 'zlib-1.4-r0' > /tmp/tw-css-alpine324-six/allowed; \
    for pair in 'busybox-1.37.0-r31|busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r31|busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.9-r0|libcrypto3-3.5.10-r0' 'libssl3-3.5.9-r0|libssl3-3.5.10-r0' 'ssl_client-1.37.0-r31|ssl_client-1.37.0-r35' 'zlib-1.3.2-r1|zlib-1.4-r0'; do old=$(printf '%s' "$pair" | cut -d '|' -f 1); new=$(printf '%s' "$pair" | cut -d '|' -f 2); if grep -Fxq "$old" /tmp/tw-css-alpine324-six/before; then if grep -Fxq "$new" /tmp/tw-css-alpine324-six/before; then exit 1; fi; else grep -Fxq "$new" /tmp/tw-css-alpine324-six/before; fi; done; \
    grep -Fvx -f /tmp/tw-css-alpine324-six/allowed /tmp/tw-css-alpine324-six/before > /tmp/tw-css-alpine324-six/other-before; \
    apk add --no-network --no-cache /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk; \
    apk info -v > /tmp/tw-css-alpine324-six/after.unsorted; LC_ALL=C sort /tmp/tw-css-alpine324-six/after.unsorted > /tmp/tw-css-alpine324-six/after; \
    for pkg in 'busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.10-r0' 'libssl3-3.5.10-r0' 'ssl_client-1.37.0-r35' 'zlib-1.4-r0'; do grep -Fx "$pkg" /tmp/tw-css-alpine324-six/after; done; \
    for pair in 'busybox-1.37.0-r31|busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r31|busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.9-r0|libcrypto3-3.5.10-r0' 'libssl3-3.5.9-r0|libssl3-3.5.10-r0' 'ssl_client-1.37.0-r31|ssl_client-1.37.0-r35' 'zlib-1.3.2-r1|zlib-1.4-r0'; do old=$(printf '%s' "$pair" | cut -d '|' -f 1); if grep -Fxq "$old" /tmp/tw-css-alpine324-six/after; then exit 1; fi; done; \
    grep -Fvx -f /tmp/tw-css-alpine324-six/allowed /tmp/tw-css-alpine324-six/after > /tmp/tw-css-alpine324-six/other-after; \
    cmp /tmp/tw-css-alpine324-six/other-before /tmp/tw-css-alpine324-six/other-after; \
    rm /tmp/tw-css-alpine324-six/before.unsorted /tmp/tw-css-alpine324-six/before /tmp/tw-css-alpine324-six/allowed /tmp/tw-css-alpine324-six/other-before /tmp/tw-css-alpine324-six/after.unsorted /tmp/tw-css-alpine324-six/after /tmp/tw-css-alpine324-six/other-after; \
    rm /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk; rmdir /tmp/tw-css-alpine324-six/apk /tmp/tw-css-alpine324-six
# A shared Node-API library must use the dynamic musl runtime, not static crt.
ENV RUSTUP_TOOLCHAIN=1.101.0 CARGO_HOME=/build/cargo CARGO_TARGET_DIR=/build/target CARGO_INCREMENTAL=0 CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_RUSTFLAGS="-C target-feature=-crt-static"
WORKDIR /build
COPY native-css/build_binding.py native-css/materials.json /recipe/
ADD --checksum=sha256:8f27a76a106ad68aea996451551a0952b48113b9971eff580b49d730689a5a2d https://codeload.github.com/parcel-bundler/lightningcss/zip/1d680fa14e9a089c92dc0929f869d6757ae91c30 /build/source.zip
RUN python3 /recipe/build_binding.py /build/source.zip /build/source --abi musl --evidence /out/proof --output /out/lightningcss.node && rm -rf /build/target

FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS build
RUN apk add --no-cache nodejs=24.24.0-r0 python3 ca-certificates
RUN set -eu; \
    mkdir /tmp/tw-css-alpine324-six /tmp/tw-css-alpine324-six/apk; \
    for name in busybox-1.37.0-r35.apk busybox-binsh-1.37.0-r35.apk libcrypto3-3.5.10-r0.apk libssl3-3.5.10-r0.apk ssl_client-1.37.0-r35.apk zlib-1.4-r0.apk; do wget -O "/tmp/tw-css-alpine324-six/apk/$name" "https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/$name"; done; \
    printf '%s\n' 'a3b1ce37f7196f6996a01815b530cbabbef2240880d453302b5a6e5bc9f24dc2  /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk' 'be137b9cc3e728ce2535d1f32eaeb7700865e7595562c61a2962913e21bf7b6e  /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk' '4d83ddbbfb98473a7a203abcef0388a1ded210d9e08d9605cc3efb1f5904c817  /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk' 'f854b75592662f5cf4057386deda2af70b88cf24c688ab516c45bb08039534a4  /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk' '80d68aab6e9dbab419e3c0b1db4ad09ba3bd383fcb70661508fc2f1a2625bbcf  /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk' '7b05bc778b8b25cd880835b40114182bd4d1581717504d0129c810c0a14291cb  /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk' | sha256sum -c -; \
    apk verify /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk; \
    apk info -v > /tmp/tw-css-alpine324-six/before.unsorted; LC_ALL=C sort /tmp/tw-css-alpine324-six/before.unsorted > /tmp/tw-css-alpine324-six/before; \
    printf '%s\n' 'busybox-1.37.0-r31' 'busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r31' 'busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.9-r0' 'libcrypto3-3.5.10-r0' 'libssl3-3.5.9-r0' 'libssl3-3.5.10-r0' 'ssl_client-1.37.0-r31' 'ssl_client-1.37.0-r35' 'zlib-1.3.2-r1' 'zlib-1.4-r0' > /tmp/tw-css-alpine324-six/allowed; \
    for pair in 'busybox-1.37.0-r31|busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r31|busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.9-r0|libcrypto3-3.5.10-r0' 'libssl3-3.5.9-r0|libssl3-3.5.10-r0' 'ssl_client-1.37.0-r31|ssl_client-1.37.0-r35' 'zlib-1.3.2-r1|zlib-1.4-r0'; do old=$(printf '%s' "$pair" | cut -d '|' -f 1); new=$(printf '%s' "$pair" | cut -d '|' -f 2); if grep -Fxq "$old" /tmp/tw-css-alpine324-six/before; then if grep -Fxq "$new" /tmp/tw-css-alpine324-six/before; then exit 1; fi; else grep -Fxq "$new" /tmp/tw-css-alpine324-six/before; fi; done; \
    grep -Fvx -f /tmp/tw-css-alpine324-six/allowed /tmp/tw-css-alpine324-six/before > /tmp/tw-css-alpine324-six/other-before; \
    apk add --no-network --no-cache /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk; \
    apk info -v > /tmp/tw-css-alpine324-six/after.unsorted; LC_ALL=C sort /tmp/tw-css-alpine324-six/after.unsorted > /tmp/tw-css-alpine324-six/after; \
    for pkg in 'busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.10-r0' 'libssl3-3.5.10-r0' 'ssl_client-1.37.0-r35' 'zlib-1.4-r0'; do grep -Fx "$pkg" /tmp/tw-css-alpine324-six/after; done; \
    for pair in 'busybox-1.37.0-r31|busybox-1.37.0-r35' 'busybox-binsh-1.37.0-r31|busybox-binsh-1.37.0-r35' 'libcrypto3-3.5.9-r0|libcrypto3-3.5.10-r0' 'libssl3-3.5.9-r0|libssl3-3.5.10-r0' 'ssl_client-1.37.0-r31|ssl_client-1.37.0-r35' 'zlib-1.3.2-r1|zlib-1.4-r0'; do old=$(printf '%s' "$pair" | cut -d '|' -f 1); if grep -Fxq "$old" /tmp/tw-css-alpine324-six/after; then exit 1; fi; done; \
    grep -Fvx -f /tmp/tw-css-alpine324-six/allowed /tmp/tw-css-alpine324-six/after > /tmp/tw-css-alpine324-six/other-after; \
    cmp /tmp/tw-css-alpine324-six/other-before /tmp/tw-css-alpine324-six/other-after; \
    rm /tmp/tw-css-alpine324-six/before.unsorted /tmp/tw-css-alpine324-six/before /tmp/tw-css-alpine324-six/allowed /tmp/tw-css-alpine324-six/other-before /tmp/tw-css-alpine324-six/after.unsorted /tmp/tw-css-alpine324-six/after /tmp/tw-css-alpine324-six/other-after; \
    rm /tmp/tw-css-alpine324-six/apk/busybox-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/busybox-binsh-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/libcrypto3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/libssl3-3.5.10-r0.apk /tmp/tw-css-alpine324-six/apk/ssl_client-1.37.0-r35.apk /tmp/tw-css-alpine324-six/apk/zlib-1.4-r0.apk; rmdir /tmp/tw-css-alpine324-six/apk /tmp/tw-css-alpine324-six
WORKDIR /app
COPY package*.json ./
COPY locked-tool/ locked-tool/
COPY native-css/materials.json native-css/install_binding.py native-css/check_binding.mjs native-css/
COPY --from=css-musl /out /opt/css
RUN mkdir /proof && node locked-tool/platform.mjs > /proof/platform.json && python3 locked-tool/install.py --project /app --platform /proof/platform.json --work /proof/materials --inventory /proof/upstream.json && python3 native-css/install_binding.py /app /opt/css/lightningcss.node /opt/css/proof /proof/upstream.json /proof/modified.json && node native-css/check_binding.mjs /app/node_modules/lightningcss-linux-x64-musl/lightningcss.linux-x64-musl.node > /proof/native-cases.json
COPY index.html tsconfig.json vite.config.js ./
COPY src src
RUN node locked-tool/run.mjs build

FROM nginx:stable-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
RUN apk add --no-cache --upgrade busybox=1.37.0-r35 busybox-binsh=1.37.0-r35 ssl_client=1.37.0-r35 zlib=1.4-r0
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /app/dist /srv
USER nginx
HEALTHCHECK --interval=5s --timeout=3s --retries=12 CMD wget -qO /dev/null http://127.0.0.1:8080/api/health || exit 1
ENTRYPOINT ["nginx", "-g", "daemon off;"]
