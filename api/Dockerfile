FROM maven:3.10.3-eclipse-temurin-21@sha256:f730a52ec8fe6a7d1de467e7e06f5dc002691ef6c631ef6b7fb166f56b6e1ba2 AS build
WORKDIR /app
COPY pom.xml .
COPY src/main src/main
RUN --mount=type=cache,id=tw-test-maven,target=/cache,sharing=locked \
    repo="/cache/$(sha256sum pom.xml | cut -d' ' -f1)" && mkdir -p "$repo" && \
    mvn -B -ntp -Dmaven.repo.local="$repo" -Dmaven.test.skip=true package && \
    mkdir /resolved && cd "$repo" && \
    find . -type f \( -name "*.jar" -o -name "*.pom" \) -exec cp --parents -t /resolved -- {} +

FROM eclipse-temurin:21-jre-alpine@sha256:5d7689f47d670aca766b9503a70bccc2d73b4eb9221ae8f714ae958313c4ce70
RUN apk add --no-cache --upgrade \
    busybox=1.37.0-r35 busybox-binsh=1.37.0-r35 ssl_client=1.37.0-r35 zlib=1.4-r0 \
    openssl=3.5.10-r0 libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 libexpat=2.11.0-r0 sqlite-libs=3.54.1-r2
WORKDIR /app
COPY --from=build /app/target/api-*.jar api.jar
USER 10001
HEALTHCHECK --interval=5s --timeout=3s --retries=30 CMD wget -qO /dev/null http://127.0.0.1:8080/api/health || exit 1
ENTRYPOINT ["java", "-jar", "/app/api.jar"]
