FROM python:3.15-slim AS build
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.15-slim
ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="flashforge-monitor" \
      org.opencontainers.image.description="Self-hosted web and phone monitor for the FlashForge Adventurer 5M" \
      org.opencontainers.image.source="https://github.com/KennethDale/flashforge-web-monitor" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"
COPY --from=build /install /usr/local
RUN useradd --system --uid 10001 --no-create-home ffm && mkdir /data && chown ffm /data
USER ffm
ENV FFM_DATA_DIR=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"
CMD ["flashforge-monitor", "--host", "0.0.0.0", "--port", "8000"]
