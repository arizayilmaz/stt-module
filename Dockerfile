FROM python:3.11-slim AS whisper-builder

ARG WHISPER_CPP_VERSION=v1.8.4
ARG WHISPER_MODEL=tiny

RUN apt-get update \
    && apt-get install -y --no-install-recommends git cmake build-essential curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --depth 1 --branch ${WHISPER_CPP_VERSION} https://github.com/ggml-org/whisper.cpp.git /tmp/whisper.cpp \
    && cmake -S /tmp/whisper.cpp -B /tmp/whisper.cpp/build \
    && cmake --build /tmp/whisper.cpp/build -j --config Release --target whisper-server \
    && mkdir -p /opt/whisper.cpp/bin /opt/whisper.cpp/models /opt/whisper.cpp/lib \
    && cp /tmp/whisper.cpp/build/bin/whisper-server /opt/whisper.cpp/bin/whisper-server \
    && cp /tmp/whisper.cpp/build/src/libwhisper.so* /opt/whisper.cpp/lib/ \
    && cp /tmp/whisper.cpp/build/ggml/src/libggml*.so* /opt/whisper.cpp/lib/ \
    && /tmp/whisper.cpp/models/download-ggml-model.sh ${WHISPER_MODEL} /opt/whisper.cpp/models

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LD_LIBRARY_PATH=/opt/whisper.cpp/lib

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY --from=whisper-builder /opt/whisper.cpp /opt/whisper.cpp
COPY app ./app
COPY stt.proto ./stt.proto
COPY .env.example ./.env.example
COPY README.md ./README.md

RUN python -m grpc_tools.protoc \
    --proto_path=/app \
    --python_out=/app/app/generated \
    --grpc_python_out=/app/app/generated \
    /app/stt.proto

EXPOSE 50051
EXPOSE 8000

CMD ["python", "-m", "app.server"]
