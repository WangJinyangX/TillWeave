FROM python:3.13-alpine3.25@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e
RUN apk add --no-cache --upgrade busybox=1.38.0-r13 busybox-binsh=1.38.0-r13 ssl_client=1.38.0-r13 sqlite-libs=3.54.1-r1
WORKDIR /app
COPY requirements.runtime.txt .
COPY materials.py materials-lock.json qualify_consumer.py /opt/tillweave-build-proof/
RUN --mount=type=bind,from=tw_consumer,source=.,target=/reviewed-consumer,readonly \
    --mount=type=bind,from=tw_public_wheels,source=.,target=/reviewed-public-wheels,readonly \
    python -B /opt/tillweave-build-proof/materials.py verify-build --native /reviewed-consumer --pure /reviewed-public-wheels --notices /usr/share/licenses/tillweave/maintained-pydantic-core > /opt/tillweave-build-proof/maintained-notices.json \
    && python -m pip install --no-cache-dir --disable-pip-version-check --require-hashes --no-index --find-links /reviewed-public-wheels -r requirements.runtime.txt \
    && python -m pip check \
    && python -B /opt/tillweave-build-proof/qualify_consumer.py > /opt/tillweave-build-proof/consumer.json \
    && python -m pip uninstall -y pip
COPY service.py agent/service.py
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1
HEALTHCHECK --interval=15s --timeout=5s --retries=4 CMD ["python", "-c", "import httpx; response = httpx.get('http://127.0.0.1:8000/health'); response.raise_for_status(); assert response.json()['ready']"]
ENTRYPOINT ["python", "-m", "uvicorn", "agent.service:service", "--factory", "--host", "0.0.0.0", "--no-access-log"]
