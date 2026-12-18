# ADR-0001: Teknoloji yığını

4 Aralık 2026 · Duhan Kaan Şenol

## Bağlam

[Mimari belge](../architecture.md) yığının ana parçalarını belirler: FastAPI, gerçek tarayıcı, iki LLM sağlayıcısı, Cloud Run. [Araç listesi](../tools.md) bu parçaları tek tek sayar ve her birine üç etiketten birini verir:

- **Kesin:** mimari belgeden ya da ekip kararından gelir, burada tartışılmaz.
- **Öneri:** işi yapacak birden fazla araç vardır; seçim bu kayıtla kesinleşir.
- **Ek:** listede adı geçmeyen ama uygulama için gereken kütüphane; gerekçesi bu kayıttadır.

Seçimlerde dört ölçüt kullanıldı:

- Mimari belgedeki kısıtlara uyar: async tek süreç, tek Cloud Run örneği, 2 GiB bellek, CDN yok.
- Dış bağımlılık bir arayüzün (port) arkasında kalır; çekirdeğe sızmaz.
- Testler ağa çıkmadan çalışır.
- Yeni bağımlılık ancak standart kütüphane ya da kurulu bir paket işi görmüyorsa eklenir.

### Kesin olanlar

Bunlar yalnızca listelenir; gerekçeleri mimari belgenin ilgili bölümündedir.

| Araç | Mimari belgedeki yeri |
|---|---|
| Python 3.12, uv, Git ve GitHub | Ekip kararı ([araç listesi](../tools.md)) |
| FastAPI, Jinja2, Server-Sent Events | [Kısıtlar ve kararlar](../architecture.md#kısıtlar-ve-kararlar) |
| Pydantic ve pydantic-settings | [Çekirdek: veri modeli, kurallar, puanlama](../architecture.md#çekirdek-veri-modeli-kurallar-puanlama), [Veri, API ve AI görevleri](../architecture.md#veri-api-ve-ai-görevleri) |
| Playwright ve Chromium, axe-core, httpx, PageSpeed Insights servisi | [Sayfa toplama](../architecture.md#sayfa-toplama) |
| Gemini API (ücretsiz katman), Claude API (Haiku 5.5) | [LLM, barındırma ve performans](../architecture.md#llm-barındırma-ve-performans) |
| PostgreSQL (yayında), SQLite (yerelde), Alembic | [Veri, API ve AI görevleri](../architecture.md#veri-api-ve-ai-görevleri), [İşletim ayrıntıları](../architecture.md) |
| Argon2 şifre özeti, SMTP ve Gmail hesabı | [Güvenlik ve kotalar](../architecture.md#güvenlik-ve-kotalar), [LLM, barındırma ve performans](../architecture.md#llm-barındırma-ve-performans) |
| pytest, pytest-asyncio, pytest-cov, ruff, import-linter, pre-commit, GitHub Actions, Dependabot | [Test ve CI](../architecture.md#test-ve-ci) |
| Docker, Google Cloud Run, Cloud SQL for PostgreSQL, gcloud | [LLM, barındırma ve performans](../architecture.md#llm-barındırma-ve-performans) |

## Karar

Araç listesindeki her "Öneri" ve "Ek" satırı aşağıdaki gibi kesinleşti.

### Web uygulaması

| Araç | Bağlam | Karar | Alternatif | Sonuç |
|---|---|---|---|---|
| Uvicorn (Öneri) | FastAPI bir ASGI sunucusu ister; işler ve tarayıcı bellekte yaşadığı için tek süreç çalışır | Uvicorn, tek işçiyle | Hypercorn; Gunicorn + Uvicorn işçileri (çok süreç, tek örnek kuralına aykırı) | Süreç yöneticisi yok; konteynerin giriş komutu doğrudan Uvicorn'dur |
| Tailwind CSS (Öneri) | Beş kişinin yazdığı şablonlarda tutarlı stil ve erişilebilir bileşenler gerekir | Tailwind CSS, derlenmiş tek dosya olarak | Elle yazılmış CSS; Bootstrap; Tailwind'in CDN betiği (CDN yok kuralına aykırı) | Derlenmiş `web/static/app.css` depoda durur; şablon değişince yeniden derlenir |
| pytailwindcss (Ek) | Tailwind'in derleyicisi Node ister; depo ve imaj yalnızca Python'dur | pytailwindcss ile Tailwind'in bağımsız derleyicisi `uv run` üzerinden çalışır | Node ve npm kurmak; derlemeyi imaj içinde yapmak | Geliştirme bağımlılığıdır; yayın imajına girmez |
| Chart.js (Öneri) | Trend ve karşılaştırma sayfaları çizgi ve çubuk grafik ister | Chart.js, sabit sürüm `web/static/vendor/` altında | Sunucuda SVG üretmek; D3 (bu iş için fazla düşük seviye); Plotly (büyük paket) | Grafik verisi JSON uç noktasından gelir |
| Typer (Öneri) | `sitescope audit <adres>` komutu web'siz ikinci giriş kapısıdır | Typer | argparse (standart kütüphane, daha çok elle kod); Click (Typer'ın altındaki kütüphane) | Seçenekler tip ipuçlarından üretilir; CLI çekirdeği web ile aynı yoldan çağırır |
| sse-starlette (Ek) | SSE beş olay türü taşır ve 15 saniyede bir canlı tutma satırı gönderir | sse-starlette'in `EventSourceResponse` sınıfı | FastAPI `StreamingResponse` ile olay biçimini, canlı tutmayı ve kopan bağlantıyı elle yönetmek | Olay biçimi ve canlı tutma kütüphanededir; `web/events.py` yalnızca olay üretir |
| PyYAML (Ek) | Ağırlıklar ve eşikler `profiles/*.yaml` dosyalarında durur ve elle düzenlenir | PyYAML, yalnızca `safe_load` ile; içerik Pydantic modeliyle doğrulanır | TOML (`tomllib` standart kütüphanede, ama mimari belge YAML profil tanımlar); JSON (yorum satırı yok) | Profil dosyasında eşiklerin yanına açıklama yazılabilir; geçersiz profil açılışta reddedilir |

### Sayfa toplama ve ölçüm

| Araç | Bağlam | Karar | Alternatif | Sonuç |
|---|---|---|---|---|
| selectolax (Öneri) | Kurallar her sayfanın işlenmiş HTML'ini CSS seçicileriyle okur; denetim başına çok sayıda belge ayrıştırılır | selectolax | BeautifulSoup: daha yaygın ve belgesi daha zengin, ama saf Python katmanı daha yavaştır ve ayrıca bir ayrıştırıcı (lxml ya da html.parser) seçmeyi gerektirir | Ayrıştırma C ile yazılmış motorda yapılır; API'si daha dardır, kurallar yalnızca CSS seçicisi ve öznitelik okuma kullanır. Hız farkı bu depoda ölçülmedi |
| `urllib.robotparser` (Öneri) | Keşif robots.txt yasaklarına uymak zorundadır | Standart kütüphanenin `urllib.robotparser` modülü | Protego; kendi ayrıştırıcımızı yazmak | Yeni bağımlılık yok. Bilinen sınır: yol kalıplarındaki `*` ve `$` joker karakterlerini yorumlamaz; örnek sitelerde yetersiz kalırsa yeni bir karar kaydıyla değiştirilir |

### Yapay zekâ

| Araç | Bağlam | Karar | Alternatif | Sonuç |
|---|---|---|---|---|
| google-genai ve anthropic (Öneri) | İki sağlayıcı adaptörü şemaya uyan çıktı, kota hatası ayrımı ve token sayısı ister | Sağlayıcıların resmi Python kütüphaneleri | httpx ile doğrudan REST çağrısı (hata türleri ve şema desteği elle yazılır); LiteLLM ya da LangChain (tek arayüz zaten `LLMClient`, ikinci bir soyutlama gereksiz) | İki kütüphane yalnızca `adapters/llm/` altında içe aktarılır; testler `MockClient` kullanır, CI ücretli çağrı yapmaz |

### Veri ve hesaplar

| Araç | Bağlam | Karar | Alternatif | Sonuç |
|---|---|---|---|---|
| SQLAlchemy 2 (async), asyncpg, aiosqlite (Öneri) | Aynı depolama kodu yayında PostgreSQL, yerelde ve testte SQLite ile çalışır; uygulama tek async süreçtir | SQLAlchemy 2 async; sürücüler asyncpg ve aiosqlite | Eşzamanlı SQLAlchemy (olay döngüsünü bloklar); SQLModel (ek katman); doğrudan asyncpg (SQLite'ta çalışmaz, SQL elle yazılır) | Tek `SqlStorage` iki veritabanını kapsar; Alembic aynı modelleri kullanır; bağlantı havuzu mimari belgedeki gibi 5 ile sınırlanır |
| Authlib (Öneri) | GitHub ve Google ile giriş `state` doğrulaması ve belirteç değişimi ister | Authlib'in Starlette istemcisi | httpx ile OAuth akışını elle yazmak (güvenlik hatasına açık); fastapi-users (kendi kullanıcı modelini ve oturumunu getirir, tasarımdaki tablolarla çakışır) | Sağlayıcı belirteci saklanmaz; oturum sunucu taraflı kalır |
| argon2-cffi (Kesin Argon2, kütüphane öneri) | Şifre özeti Argon2 ile tutulur | argon2-cffi, Argon2id ve kütüphanenin varsayılan parametreleri | passlib (bakımı yavaşlamış bir sarmalayıcı); bcrypt (Argon2 kararına aykırı) | Parametreler özetin içinde saklandığı için ileride yükseltilebilir |
| aiosmtplib (Kesin SMTP ve Gmail, kütüphane öneri) | Doğrulama ve sıfırlama e-postaları async süreçten SMTP ile gider | aiosmtplib | Standart `smtplib` (bloklar, iş parçacığına sarmak gerekir); sağlayıcı HTTP API'leri (alan adı alınırsa yeniden değerlendirilir) | `Mailer` arayüzü arkasındadır; geliştirmede ve testte `ConsoleMailer` kullanılır |

### Kalite ve otomasyon

| Araç | Bağlam | Karar | Alternatif | Sonuç |
|---|---|---|---|---|
| respx (Öneri) | Testler ve CI gerçek sitelere istek atmaz; httpx çağrılarının taklidi gerekir | respx | pytest-httpx; `httpx.MockTransport` ile elle taklit | httpx kullanan adaptör testleri yönlendirme, zaman aşımı ve hata durumlarını ağsız dener |
| mypy (Öneri) | Katmanlar arası sözleşmeler `Protocol` ve Pydantic modelleriyle tanımlıdır | mypy, `sitescope/` paketi üzerinde, Pydantic eklentisiyle | pyright (Node ister); tip denetimi yapmamak | pre-commit ve CI'da çalışır; yeni kod tip ipuçsuz bırakılmaz |

### Yayın

| Araç | Bağlam | Karar | Alternatif | Sonuç |
|---|---|---|---|---|
| Secret Manager (Öneri) | API anahtarları, OAuth sırları, SMTP şifresi ve veritabanı şifresi depoya ve imaja girmemelidir | Secret Manager; değerler Cloud Run'a ortam değişkeni olarak bağlanır | Cloud Run'da düz ortam değişkeni (konsolda ve yayın komutlarında açık görünür); imaja gömülü `.env` | Uygulama kodu değişmez, yalnızca `SITESCOPE_` ortam değişkenlerini okur. Servis hesabına veritabanı bağlantısına ek olarak yalnızca bu gizli değerleri okuma yetkisi verilir |

## Sonuçlar

- Yığın kesinleşti; listede olmayan bir kütüphane eklenirse gerekçesi o değişikliğin commit gövdesine yazılır, kapsamı büyükse yeni bir karar kaydı açılır.
- Dış kütüphanelerin hepsi adaptörlerde ya da giriş kapılarında kalır; `core/` içinde `httpx`, `playwright`, `sqlalchemy` ve `fastapi` içe aktarılmaz. import-linter bunu denetler.
- Tarayıcıya giden bütün dosyalar (derlenmiş CSS, Chart.js, axe-core) sabit sürümle depoda durur; çalışma anında CDN'e gidilmez.
- Kabul edilen sınırlar: selectolax'ın dar API'si, `urllib.robotparser`'ın joker karakter desteği olmaması, Tailwind için elle yeniden derleme adımı.
- Bu kayıtta ölçüm yoktur; hız ve bellek değerleri ilgili dilimlerde gerçek çalıştırmayla ölçülür.

## Durum

Kabul edildi.
