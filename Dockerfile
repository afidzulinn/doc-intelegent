# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS frontend
WORKDIR /build/web
COPY web/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS swagger
WORKDIR /build/swagger_portal
COPY swagger_portal/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit --no-fund
COPY swagger_portal/*.js ./

FROM python:3.11-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /srv/docintel
COPY pyproject.toml ./
COPY deploy/requirements.py deploy/
ARG OCR_RUNTIME=onnxruntime
ARG OCR_ACCELERATOR=cpu
RUN --mount=type=cache,target=/root/.cache/pip \
    python deploy/requirements.py "$OCR_RUNTIME" "$OCR_ACCELERATOR" > /tmp/runtime.txt && \
    python -m pip install --prefer-binary -r /tmp/runtime.txt && python -m pip check && \
    python deploy/requirements.py --check "$OCR_RUNTIME" "$OCR_ACCELERATOR" && \
    if [ "$OCR_ACCELERATOR" = gpu ]; then \
        find /usr/local/lib/python3.11/site-packages/nvidia -type d -name lib > /etc/ld.so.conf.d/docintel-cuda.conf && \
        ldconfig && python -c "import ctypes, onnxruntime as ort; ctypes.CDLL('libcudnn.so.9'); ctypes.CDLL('libcudart.so.12'); assert 'CUDAExecutionProvider' in ort.get_available_providers()"; \
    fi
ENV OCR_BACKEND=$OCR_RUNTIME OCR_DEVICE=$OCR_ACCELERATOR OFFLINE_MODE=true USE_EMBEDDED_POSTGRES=false \
    LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True \
    HOME=/tmp/docintel OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
RUN useradd --no-create-home --uid 10001 --shell /usr/sbin/nologin docintel \
    && install -d -m 0700 -o docintel -g docintel /srv/docintel/storage
COPY app/ app/
COPY migrations/ migrations/
COPY alembic.ini ./
COPY deploy/runtime.py deploy/check_stack.py deploy/gpu_probe.py deploy/
COPY --from=frontend /build/app/web_static/ app/web_static/
COPY --from=swagger /build/swagger_portal/*.js swagger_portal/
COPY --from=swagger /build/swagger_portal/node_modules/swagger-editor/dist/ swagger_portal/node_modules/swagger-editor/dist/
COPY --from=swagger /build/swagger_portal/node_modules/swagger-ui-dist/ swagger_portal/node_modules/swagger-ui-dist/
COPY --from=swagger /build/swagger_portal/node_modules/react/umd/ swagger_portal/node_modules/react/umd/
COPY --from=swagger /build/swagger_portal/node_modules/react-dom/umd/ swagger_portal/node_modules/react-dom/umd/
USER docintel
RUN python -c "import cv2, app.api, app.ocr_fast, app.ingest_worker"
EXPOSE 8080
ENTRYPOINT ["python", "-m", "deploy.runtime"]
CMD ["api"]
