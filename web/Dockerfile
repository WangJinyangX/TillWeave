FROM rust:1.101.0-slim-bookworm@sha256:caa025454039d15b7ee1b7b546feda744fd691614fb9a9299c92b33459e0d7de AS css-gnu
RUN apt-get update && apt-get install --no-install-recommends -y python3 build-essential ca-certificates && rm -rf /var/lib/apt/lists/*
ENV RUSTUP_TOOLCHAIN=1.101.0 CARGO_HOME=/build/cargo CARGO_TARGET_DIR=/build/target CARGO_INCREMENTAL=0
WORKDIR /build
COPY native-css/build_binding.py native-css/materials.json /recipe/
ADD --checksum=sha256:8f27a76a106ad68aea996451551a0952b48113b9971eff580b49d730689a5a2d https://codeload.github.com/parcel-bundler/lightningcss/zip/1d680fa14e9a089c92dc0929f869d6757ae91c30 /build/source.zip
RUN python3 /recipe/build_binding.py /build/source.zip /build/source --abi gnu --evidence /out/proof --output /out/lightningcss.node && rm -rf /build/target

FROM rust:1.101.0-alpine3.24@sha256:35e1d77c3d3b5ba76e45a220f399bb331f6fdec5542b902bbbf76f4cd5c925ac AS css-musl
RUN apk add --no-cache python3 build-base ca-certificates
# A shared Node-API library must use the dynamic musl runtime, not static crt.
ENV RUSTUP_TOOLCHAIN=1.101.0 CARGO_HOME=/build/cargo CARGO_TARGET_DIR=/build/target CARGO_INCREMENTAL=0 CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_RUSTFLAGS="-C target-feature=-crt-static"
WORKDIR /build
COPY native-css/build_binding.py native-css/materials.json /recipe/
ADD --checksum=sha256:8f27a76a106ad68aea996451551a0952b48113b9971eff580b49d730689a5a2d https://codeload.github.com/parcel-bundler/lightningcss/zip/1d680fa14e9a089c92dc0929f869d6757ae91c30 /build/source.zip
RUN python3 /recipe/build_binding.py /build/source.zip /build/source --abi musl --evidence /out/proof --output /out/lightningcss.node && rm -rf /build/target

FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS build
RUN apk add --no-cache nodejs=24.24.0-r0 python3 ca-certificates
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
