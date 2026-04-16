# STT gRPC Module

Bu proje mobil uygulamalar icin hazirlanmis streaming STT servisidir. Ana iletisim katmani RabbitMQ veya HTTP degil, **bidirectional streaming gRPC**'dir.

Mobil client ses chunk'larini raw bytes olarak yollar. Sunucu chunk'lari session bazli isler, `whisper.cpp` ile transcript uretir ve partial/final transcript event'lerini ayni gRPC stream uzerinden geri doner.

## Mimari

- `stt-grpc`: gRPC STT server ve yardimci health/debug HTTP endpointleri
- `whisper.cpp`: container icinde `whisper-server` olarak calisir
- FastAPI: sadece `GET /health` ve `GET /debug/recent` icin kullanilir
- RabbitMQ: tamamen kaldirildi

Ana portlar:

- gRPC: `localhost:50051`
- Debug HTTP: `http://localhost:8000`
- Health: `http://localhost:8000/health`
- Debug events: `http://localhost:8000/debug/recent`

## Calistirma

```bash
docker compose up --build
```

Docker image build sirasinda resmi `whisper.cpp` kaynagindan `whisper-server` derlenir ve varsayilan `tiny` model image icine indirilir.

## Proto

Ana sozlesme `stt.proto` dosyasindadir.

Servisler:

```proto
service SpeechToText {
  rpc StreamRecognize(stream AudioChunk) returns (stream TranscriptEvent);
  rpc Recognize(AudioChunk) returns (TranscriptEvent);
}
```

`StreamRecognize` mobil canli konusma icin ana yoldur. `Recognize` tek parca ses dosyasi veya fallback kullanim icindir.

## Streaming RPC Akisi

1. Mobil client `StreamRecognize` stream'i acar.
2. Her ses parcasini `AudioChunk` olarak yollar.
3. Tum chunk'lar ayni `session_id` ile gelmelidir.
4. `chunk_index` artan sirada olmalidir.
5. Sunucu her uygun chunk icin transcript event doner.
6. `is_final_chunk=true` gelen chunk final transcript olarak isaretlenir ve stream kapanir.
7. Client baglantiyi keserse session temizlenir ve `stream_closed` debug eventi yazilir.

`AudioChunk` alanlari:

- `session_id`
- `chunk_index`
- `is_final_chunk`
- `audio_bytes`
- `audio_format`
- `sample_rate`
- `language`

`TranscriptEvent` alanlari:

- `session_id`
- `chunk_index`
- `text`
- `is_partial`
- `is_final`
- `processing_ms`
- `error_code`
- `error_message`

## Partial ve Final Farki

- `is_partial=true`: Konusma devam ederken uretilen ara transcript.
- `is_final=true`: Client son chunk'i yolladiginda uretilen final transcript.
- Hata eventlerinde `text` bos olur, `error_code` ve `error_message` dolu gelir.

Bu implementasyon her chunk'i dusuk gecikme icin sirali olarak isler. Mobil tarafta chunk boyutunu kucuk tutmak gecikmeyi azaltir, ama cok kucuk veya decode edilemeyen audio parcalari whisper tarafinda hata uretebilir.

## Unary Fallback

`Recognize` tek `AudioChunk` alir ve tek `TranscriptEvent` doner. Server bu istegi final transcript gibi isaretler. Mobil tarafta streaming desteklenmiyorsa veya kayit bittikten sonra tek dosya gonderilecekse kullanilabilir.

## Hata Kodlari

Beklenen hata kodlari:

- `INVALID_CHUNK`: Zorunlu alan eksik, chunk cok buyuk veya mesaj modeli gecersiz.
- `SESSION_MISMATCH`: Ayni stream icinde farkli `session_id` geldi.
- `OUT_OF_ORDER_CHUNK`: `chunk_index` artan sirada gelmedi.
- `UNSUPPORTED_MEDIA_TYPE`: `audio_format` desteklenmiyor.
- `EMPTY_AUDIO`: `audio_bytes` bos veya 0 byte.
- `DECODE_ERROR`: Ses decode/normalize edilemedi.
- `TRANSCRIPTION_ERROR`: whisper.cpp transcript uretemedi.
- `TRANSIENT_PROCESSING_ERROR`: whisper.cpp gecici olarak ulasilamaz veya istek basarisiz.
- `RESOURCE_EXHAUSTED`: Concurrency limiti dolu.

Invalid chunk durumunda server hata event'i doner ve stream'i kontrollu kapatir.

## Timeout, Cancellation ve Backpressure

- `MAX_CONCURRENT_STREAMS` ayni anda kac stream islenecegini sinirlar.
- Limit doluysa server `RESOURCE_EXHAUSTED` event'i doner.
- gRPC native flow control backpressure saglar; server chunk'lari ayni stream icinde sirali isler.
- Client baglantiyi kapatirsa coroutine cancel edilir, session slot'u serbest birakilir.
- `WHISPER_CPP_REQUEST_TIMEOUT_SECONDS` whisper inference timeout degeridir.
- `WHISPER_CPP_STARTUP_TIMEOUT_SECONDS` whisper-server startup timeout degeridir.

## Desteklenen Audio Formatlari

Varsayilan:

```text
wav,mp3,m4a,webm,ogg,flac
```

`SUPPORTED_AUDIO_FORMATS` env degeri ile degistirilebilir. Bos audio chunk kabul edilmez. Desteklenmeyen formatlar acik hata event'i uretir.

## whisper.cpp Davranisi

- Python binding kullanilmaz.
- `whisper-server` subprocess olarak baslatilir.
- Binary ve model path startup sirasinda kontrol edilir.
- Binary veya model yoksa servis fail-fast davranir.
- Model her request'te yuklenmez; server process yasadigi surece model bellekte kalir.

Varsayilan path'ler:

- Binary: `/opt/whisper.cpp/bin/whisper-server`
- Model: `/opt/whisper.cpp/models/ggml-tiny.bin`

Env ile degistirilebilir:

- `WHISPER_CPP_BINARY_PATH`
- `STT_MODEL_PATH`
- `WHISPER_CPP_SERVER_HOST`
- `WHISPER_CPP_SERVER_PORT`
- `WHISPER_CPP_INFERENCE_PATH`
- `WHISPER_CPP_STARTUP_TIMEOUT_SECONDS`
- `WHISPER_CPP_REQUEST_TIMEOUT_SECONDS`

## Debug Events

Son 100 olay memory icinde tutulur ve `GET /debug/recent` ile gorulur.

Event tipleri:

- `stream_started`
- `chunk_received`
- `invalid_chunk`
- `empty_audio`
- `transcription_partial`
- `transcription_final`
- `stream_closed`
- `transcription_error`

## Local Gelistirme

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.server
```

Lokal calistirmada `WHISPER_CPP_BINARY_PATH` ve `STT_MODEL_PATH` gercek dosyalari gostermelidir. Docker disinda bu dosyalar yoksa servis startup'ta fail-fast durur.

## Mobil Client Notlari

- gRPC target: `localhost:50051` veya cihaz/emulator icin host makinenin IP adresi.
- Her stream tek session temsil etmelidir.
- Chunk'lari sirali `chunk_index` ile gonderin.
- `audio_bytes` base64 degildir; direkt raw bytes alanidir.
- Son chunk'ta `is_final_chunk=true` gonderin.
- Hata event'i alindiginda stream'i kapatip yeni session baslatin.

## Eski RabbitMQ Mimarisi ile Fark

Eski yapida API ses mesajini RabbitMQ `stt.input` queue'suna yaziyor, worker kuyruktan okuyup sonucu `stt.output` queue'suna publish ediyordu. Bu yeni yapida queue yok: mobil client server ile direkt gRPC stream aciyor, chunk'lar anlik isleniyor ve partial/final transcript ayni stream uzerinden geri donuyor.
