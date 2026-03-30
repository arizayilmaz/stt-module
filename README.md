# STT Worker Module

Bu proje queue tabanli bir STT yapisi sunar. API ve worker ayni kod tabanini paylasir ama ayri process olarak calisir. STT engine olarak `whisper.cpp` tabanli `pywhispercpp` kullanilir.

## Runtime Ayrimi

1. API app
   FastAPI sadece `GET /health`, `GET /debug/recent` ve `POST /test/publish-audio` endpointlerini sunar.
   Input queue'ya publish eder.
   Consumer calistirmaz.

2. STT worker
   RabbitMQ input queue'yu dinler.
   Startup'ta `whisper.cpp` modelini bir kez yukler.
   Mesaj gelince `audio_b64` decode eder, gerekirse sesi normalize eder, transcript uretir, sonucu output queue'ya publish eder.
   Publish edilen output payload'i ortak debug store'a yazar.

## Mimari Akis

1. Dis servis veya test endpoint'i `stt.input` queue'suna JSON mesaj publish eder.
2. Worker bu queue'yu `prefetch_count=1` ile dinler.
3. Worker mesaji dogrular ve `audio_b64` alanini decode eder.
4. STT service WAV sesi 16 kHz mono PCM'e normalize eder. WAV disi formatlarda `ffmpeg` kullanir.
5. STT service `whisper.cpp` ile transcript uretir.
6. Sonuc `stt.output` queue'suna publish edilir.
7. Son output payload `debug_recent.json` icinde tutulur.

## Kurulum

```bash
.venv311\Scripts\activate
pip install -r requirements.txt
```

Windows PowerShell icin aktivasyon komutu:

```powershell
.\.venv311\Scripts\Activate.ps1
```

`.env.example` dosyasini `.env` olarak kopyalayin ve gerekirse guncelleyin.

Bu proje `pywhispercpp` kullanir. Bu paket `whisper.cpp` backend'ini Python icinden kullanir. Varsayilan model `tiny` olup ilk worker startup'inda indirilebilir.

Resmi `whisper.cpp` kaynak: https://github.com/ggml-org/whisper.cpp

`wav` disi formatlari kullanacaksaniz sistemde `ffmpeg` bulunmalidir.

## RabbitMQ Calistirma

```bash
docker compose up -d
```

RabbitMQ AMQP portu: `5672`

RabbitMQ management UI: `http://localhost:15672`

## API App Calistirma

```bash
python -m uvicorn app.main:app --reload
```

## Worker Calistirma

```bash
python -m app.worker
```

Worker hazir oldugunda su logu gorursunuz:

```text
WORKER READY - listening on stt.input
```

## STT Ayarlari

- `STT_MODEL_NAME`: `tiny`, `base`, `small` gibi model adi
- `STT_MODEL_PATH`: local ggml model dosyasi. Doluysa bu kullanilir
- `WHISPER_CPP_THREADS`: transcribe thread sayisi

## API Endpointleri

- `GET /health`: API runtime durumu ve Rabbit baglantisi
- `GET /debug/recent`: worker tarafindan yazilan son output payloadlar
- `POST /test/publish-audio`: multipart audio dosyasini input queue'ya publish eder

## Test Publish Ornegi

```bash
curl -X POST "http://127.0.0.1:8000/test/publish-audio" \
  -F "file=@sample.wav" \
  -F "session_id=session-demo" \
  -F "chunk_index=0" \
  -F "is_final_chunk=true" \
  -F "audio_format=wav" \
  -F "sample_rate=16000" \
  -F "language=tr"
```

## Ornek Output Mesaji

```json
{
  "session_id": "session-123",
  "chunk_index": 0,
  "text": "Merhaba dunya",
  "is_partial": false,
  "is_final_chunk": true,
  "processing_ms": 184.23,
  "published_at": "2026-03-29T12:00:00.000000+00:00"
}
```

## Notlar

- API app consumer baslatmaz; `/docs`, `/health` ve `/debug/recent` rahat erisilebilir kalir.
- Worker tarafinda ayni anda tek transcription calisir.
- Invalid message `requeue=False` ile dusurulur.
- Kalici isleme hatalari `requeue=False` ile dusurulur. Gecici hatalar yeniden denenir.
- En sorunsuz giris formati `wav` dosyalaridir. WAV disi formatlar icin sistemde `ffmpeg` bulunmasi gerekir.
