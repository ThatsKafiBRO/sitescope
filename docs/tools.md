# SiteScope araç listesi

Ekibin kararı (4 Aralık 2026). "Kesin" mimari belgeden ya da ekip kararından gelir. "Öneri" ADR-0001'de kesinleşir. "Ek" ise listede yok ama uygulama için gerekli (gerekçesi ADR-0001'de).

## Dil ve çalışma ortamı

| Araç | Ne için | Karar |
|---|---|---|
| Python 3.12 | Projenin dili | Kesin |
| uv | Paket kurulumu ve sanal ortam | Kesin |
| Git ve GitHub | Sürüm kontrolü, Issue, PR, Milestone, proje panosu | Kesin |

## Web uygulaması

| Araç | Ne için | Karar |
|---|---|---|
| FastAPI | Uç noktalar ve sayfalar | Kesin |
| Uvicorn | Uygulamayı çalıştıran sunucu | Öneri |
| Pydantic ve pydantic-settings | Veri modeli, AI çıktısı doğrulama, ayarlar | Kesin |
| Jinja2 | Sayfa şablonları | Kesin |
| Server-Sent Events | Canlı ilerleme ve aşamalı sonuç | Kesin |
| Tailwind CSS | Arayüz stili | Öneri |
| Chart.js | Trend ve karşılaştırma grafikleri | Öneri |
| Typer | Komut satırı aracı | Öneri |
| sse-starlette | SSE akışının FastAPI'de sunulması | Ek |
| pytailwindcss | Tailwind'i Node olmadan derleme (CSS depoda derlenmiş durur, CDN yok) | Ek |
| PyYAML | Puanlama profilleri (`profiles/*.yaml`) | Ek |

## Sayfa toplama ve ölçüm

| Araç | Ne için | Karar |
|---|---|---|
| Playwright ve Chromium | Sayfaları gerçek tarayıcıda açma, PDF üretimi | Kesin |
| axe-core | Erişilebilirlik bulguları | Kesin |
| httpx2 | robots.txt, site haritası, bağlantı kontrolü, yoklamalar ([ADR-0002](adr/0002-httpx2.md)) | Kesin |
| PageSpeed Insights servisi | Süre ölçümleri (C1 ve C2) | Kesin |
| selectolax ya da BeautifulSoup | İşlenmiş HTML'i ayrıştırma | Öneri |
| Python'un robotparser modülü | robots.txt kurallarını yorumlama | Öneri |

## Yapay zekâ

| Araç | Ne için | Karar |
|---|---|---|
| Gemini API (ücretsiz katman, gemini-3.5-flash-lite) | Standart üyelerde içerik kuralları ve düzeltme planı | Kesin |
| Claude API (Haiku 5.5) | Erişimli hesaplarda seçenek ve yedek | Kesin |
| Sağlayıcıların resmi Python kütüphaneleri | İki adaptörün API çağrıları | Öneri |

## Veri ve hesaplar

| Araç | Ne için | Karar |
|---|---|---|
| PostgreSQL (yayında), SQLite (yerelde) | Veritabanı | Kesin |
| SQLAlchemy (async), asyncpg, aiosqlite | Veritabanı erişimi | Öneri |
| Alembic | Şema değişiklikleri | Kesin |
| Authlib | GitHub ve Google ile giriş | Öneri |
| argon2-cffi | Şifre özeti | Kesin (Argon2), kütüphane öneri |
| aiosmtplib ve bir Gmail hesabı | Doğrulama ve şifre sıfırlama e-postaları | Kesin (SMTP ve Gmail), kütüphane öneri |

## Kalite ve otomasyon

| Araç | Ne için | Karar |
|---|---|---|
| pytest, pytest-asyncio, pytest-cov | Testler ve kapsam ölçümü | Kesin |
| respx | Testlerde HTTP isteklerini taklit etme (httpx2 ile takma ad üzerinden, [ADR-0002](adr/0002-httpx2.md)) | Öneri |
| ruff | Biçim ve kod denetimi | Kesin |
| import-linter | Katman kuralını zorlama: core hiçbir şeyi içe aktaramaz | Kesin |
| mypy | Tip denetimi | Öneri |
| pre-commit | Commit öncesi denetimler, Conventional Commits | Kesin |
| GitHub Actions | Her PR'da test ve denetim | Kesin |
| Dependabot | Bağımlılık güncellemeleri | Kesin |

## Yayın

| Araç | Ne için | Karar |
|---|---|---|
| Docker | Uygulama ve Chromium'u tek imajda paketleme | Kesin |
| Google Cloud Run | Uygulamanın barındırılması | Kesin |
| Cloud SQL for PostgreSQL | Yayındaki veritabanı | Kesin |
| Secret Manager | API anahtarları ve gizli değerler | Öneri |
| gcloud komut satırı aracı | Yayın komutları | Kesin |
