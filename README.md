# STT Worker Module

Bu proje queue tabanli bir STT akisi sunar:

1. API veya test endpoint'i `stt.input` queue'suna ses mesaji yollar.
2. Worker `stt.input` queue'sunu dinler.
3. Worker `whisper.cpp` tabanli gercek STT yapar.
4. Sonucu `stt.output` queue'suna text olarak publish eder.
5. Basarili ve hatali olaylar `debug_recent.json` icinde tutulur.

## Hizli Baslangic

Tek komut:

```bash
docker compose up --build
```

Docker image build sirasinda resmi `whisper.cpp` kaynagindan `whisper-server` binary derlenir ve varsayilan `tiny` modeli image icine indirilir.

## Servisler ve Portlar

- API: `http://localhost:8000`
- Swagger UI: `http://localhost:8000/docs`
- RabbitMQ AMQP: `localhost:5672`
- RabbitMQ management UI: `http://localhost:15672`

RabbitMQ panel girisi:

- Kullanici: `guest`
- Sifre: `guest`

## Docker Mimarisi

`docker-compose.yml` su servisleri ayaga kaldirir:

- `rabbitmq`
- `api`
- `worker`

`api` ve `worker` ayni kod tabanini ve ayni `Dockerfile`'i kullanir, fakat farkli process/command ile calisir.

RabbitMQ startup'i birkac saniye gecikebilir. Bu nedenle API ve worker ilk baglanti denemesinde cikmaz; `RABBIT_CONNECT_MAX_ATTEMPTS` ve `RABBIT_CONNECT_RETRY_DELAY_SECONDS` ile kontrollu sekilde tekrar dener.

## API Endpointleri

Uygulama tarafinda kullanilan endpointler:

- `GET /health`
- `GET /debug/recent`
- `POST /test/publish-audio`

Swagger UI yalnizca test kolayligi icin aciktir.

## Queue Topolojisi

- Input queue: `stt.input`
- Output queue: `stt.output`
- Error queue: `stt.error`

Tum queue'lar durable olarak declare edilir. Publish edilen mesajlar persistent olarak gonderilir. Worker `prefetch_count=1` ile calisir; gereksiz paralellik acilmaz.

Config tarafinda queue isimleri birbirinden acikca ayridir:

- `INPUT_QUEUE_NAME`
- `OUTPUT_QUEUE_NAME`
- `ERROR_QUEUE_NAME`

## whisper.cpp Entegrasyonu

Bu proje Python binding kullanmaz. Worker icinde resmi `whisper.cpp` `whisper-server` binary'si subprocess olarak baslatilir.

Secilen net yaklasim:

- Worker startup'ta binary path ve model path kontrol edilir.
- Binary veya model yoksa worker fail-fast davranir.
- Worker tek bir `whisper-server` subprocess'i acarak modeli bir kez yukler.
- Her mesajda yeni model yuklenmez.
- Her mesaj tek tek `/inference` endpoint'ine gonderilir.
- Worker ayni anda tek transcription akisi yurutur.

Varsayilan container path'leri:

- Binary: `/opt/whisper.cpp/bin/whisper-server`
- Model: `/opt/whisper.cpp/models/ggml-tiny.bin`

Bu iki path env ile degistirilebilir:

- `WHISPER_CPP_BINARY_PATH`
- `STT_MODEL_PATH`

Ilgili diger env'ler:

- `WHISPER_CPP_SERVER_HOST`
- `WHISPER_CPP_SERVER_PORT`
- `WHISPER_CPP_INFERENCE_PATH`
- `WHISPER_CPP_STARTUP_TIMEOUT_SECONDS`
- `WHISPER_CPP_REQUEST_TIMEOUT_SECONDS`

Docker image build sirasinda varsayilan tiny model image icine konur. Farkli model kullanmak isterseniz:

1. Model dosyasini container icine mount edin veya image'a ekleyin.
2. `STT_MODEL_PATH` env degerini yeni dosya yoluna cekin.
3. Gerekirse `STT_MODEL_NAME` bilgisini dokumantasyon/izleme amaciyla guncelleyin.

## Hata Davranisi

Asagidaki durumlar acikca ele alinir:

- bos ses dosyasi
- 0 byte audio
- `audio_b64` alani bos
- `audio_b64` gecersiz
- zorunlu alanlar eksik
- decode hatasi
- `whisper.cpp` transcription hatasi
- publish hatasi

Kurallar:

- Invalid message `requeue` edilmez.
- Invalid input ve kalici STT hatalari `stt.error` queue'suna structured payload olarak yazilir.
- Transient transcription veya output publish hatalari icin mesaj sinirli sayida input queue'ya tekrar publish edilir.
- Retry sayisi `MAX_TRANSIENT_RETRIES` ile sinirlanir.
- Retry limiti asildiginda mesaj `stt.error` queue'suna gider.
- `stt.error` publish'i bile hata verirse bu durum `publish_error` olarak debug kaydina yazilir.
- Worker bos ses tespit ederse STT'yi cagrimadan mesaji reject eder.
- Queue poison message yuzunden kilitlenmez.

## Debug ve Gorunurluk

`GET /debug/recent` son 100 olayi doner.

Beklenen event tipleri:

- `input_received`
- `invalid_message`
- `empty_audio`
- `transcription_success`
- `publish_success`
- `publish_error`

Gerekirse `transcription_error` ve `transient_retry_scheduled` gibi ek event'ler de gorulebilir.

## Test Audio Gonderme

`POST /test/publish-audio` `multipart/form-data` kabul eder. Bos dosya yuklenirse 4xx doner.

Ornek `curl`:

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

Swagger UI uzerinden de ayni endpoint test edilebilir.

## Output Queue Sonucunu Izleme

RabbitMQ panelinde:

1. `http://localhost:15672` adresine gidin.
2. `Queues and Streams` ekranini acin.
3. `stt.output` queue'sunu secin.
4. `Get messages` ile result payload'larini inceleyin.

Beklenen output payload'i:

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

## Error Queue Kontrolu

Hatali mesajlari kontrol etmek icin RabbitMQ panelinde `stt.error` queue'sunu acin ve `Get messages` kullanin.

Error queue payload'i; `session_id`, `chunk_index`, `error_type`, `error_message`, `event_type`, `source_queue`, `original_payload` ve `failed_at` alanlarini icerir.

## Bos Ses Dosyasi Geldiginde Ne Olur

- API tarafinda bos upload ise istek 4xx ile reddedilir.
- Queue'ya bir sekilde bos veya 0-byte audio gelirse worker bunu `empty_audio` olarak isaretler.
- Mesaj `stt.error` queue'suna yazilir.
- Debug kaydi olusur.
- Mesaj `requeue=False` ile queue'dan cikar.

## Local Gelistirme

`.env.example` dosyasini `.env` olarak kullanabilirsiniz. Lokal calisma icin:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
docker compose up rabbitmq -d
python -m uvicorn app.main:app --reload
python -m app.worker
```

Notlar:

- `wav` disi formatlar icin `ffmpeg` gerekir.
- `whisper-server` worker tarafinda bir kez baslatilir; model startup'ta yuklenir.
- Worker startup sirasinda binary/model yoksa servis bilerek hata verip durur; yari-calir halde beklemez.

## Dosya Degisiklik Ozeti

- `Dockerfile`: resmi `whisper.cpp` kaynagindan `whisper-server` build eden ve tiny modeli image icine koyan ortak image.
- `docker-compose.yml`: `rabbitmq`, `api`, `worker` servisleri, volume ve healthcheck'ler.
- `.env.example`: Docker ve local icin gerekli env degiskenleri.
- `app/rabbit/*`: durable queue, persistent publish, invalid/transient ayrimi ve sinirli retry akisi.
- `app/stt/*`: subprocess tabanli `whisper.cpp` server entegrasyonu, startup validation ve kontrollu transcription akisi.
- `app/core/*`: structured log ve ortak debug event store.
- `app/api/*`: health/debug/test endpointlerinin yeni queue ve log yapisina uyumu.
