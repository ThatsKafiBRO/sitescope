# SiteScope

Bir web sitesinin kalitesini ve erişilebilirliğini denetleyen FastAPI uygulaması (SENG 461 dönem projesi).

Yayındaki adres: TODO (Y84: servis yayınlanınca yazılacak; kurulum [deploy/cloudrun.md](deploy/cloudrun.md) içinde).

## Amaç

SiteScope bir adres alır, sitenin sayfalarını gerçek bir tarayıcıda toplar, kuralları çalıştırır ve 100 üzerinden
**kanıtlı** bir puan kartı ile yapay zekâ destekli düzeltme önerileri üretir. Üç fikre dayanır:

- Sayfa bir kez toplanır; bütün kurallar aynı anlık görüntüyü okur, hiçbir kural ağa çıkmaz.
- Her ölçüm bir kuraldır; puan, kuralın başarı oranı ile profil dosyasındaki ağırlığın çarpımıdır.
- Çekirdek bir kütüphanedir; web arayüzü ve komut satırı aracı aynı çekirdeği kullanan iki giriş kapısıdır.

## Özellikler

- **Site taraması:** başlangıç adresinden sayfalar keşfedilir (robots.txt ve site haritasına uyularak) ve sırayla
  Chromium'da açılır.
- **24 kural, 5 kategori:** her kategori 20 puan, toplam 100. Her bulgu kanıt taşır (sayfa adresi ile element
  seçicisi, başlık adı ya da kaynak adresi); her kural ölçtüğü değeri, eşiği ve puanı açıklar.
- **Denetim seçenekleri:** kapsam (kategoriler), görünüm (mobil ya da masaüstü), sayfa sayısı, model.
- **Canlı ilerleme:** sayfaların puanı toplandıkça ekrana gelir; denetim sekme kapansa da sürer.
- **Puan kartı:** toplam, kategori ve sayfa puanları; kategori ve sayfa ayrıntısında kural açıklamaları ve bulgular.
- **Yapay zekâ:** okunabilirlik (E1), alternatif metin kalitesi (E2), dil tutarlılığı (E4) ve düzeltme planı.
  Gemini varsayılan, Claude Haiku 5.5 erişimli hesaplarda seçenek ve yedek. AI kapalıyken kart yine üretilir.
- **Hesaplar:** e-posta ve şifre, GitHub ya da Google ile giriş; e-posta doğrulama ve şifre sıfırlama; hesaba göre
  sayfa ve site kotaları.
- **Çıktılar:** PDF ve Markdown rapor, site başına puan trendi, erişimli hesaplarda çoklu site karşılaştırması
  ve CSV dışa aktarım.
- **Önbellek ve nezaket:** aynı site için sonuç 1 saat önbellekten gelir; bir site 10 dakikada en fazla bir kez taranır.

| Kategori | Kurallar | Puan |
|---|---|---|
| A – Erişilebilirlik | A1 Metin alternatifleri, A2 Renk kontrastı, A3 Formlar, A4 Yapı, A5 Klavye ve odak | 20 |
| B – SEO | B1 Başlık ve açıklama, B2 Taranabilirlik, B3 Yapısal veri, B4 Mobil uyum | 20 |
| C – Performans | C1 Yüklenme, C2 Kararlılık ve tepki, C3 Sayfa ağırlığı, C4 Görseller, C5 Önbellek ve sıkıştırma | 20 |
| D – Güvenlik | D1 HTTPS, D2 Güvenlik başlıkları, D3 Çerezler, D4 Karışık içerik, D5 Bilgi sızıntısı | 20 |
| E – İçerik | E1 Okunabilirlik, E2 Alternatif metin kalitesi, E3 Bağlantı metinleri, E4 Dil tutarlılığı, E5 Güven unsurları | 20 |

Kuralların ne ölçtüğü ve puanları: [mimari belge, "Kural kataloğu"](docs/architecture.md#kural-kataloğu).
Eşiklerin gerekçesi: [docs/thresholds.md](docs/thresholds.md).

## Ekran görüntüleri

Görüntüler yerelde çalışan uygulamadan Playwright ile alındı. Denetlenen site depodaki örnek sitedir
(`tests/fixtures/sites/multipage`, 5 sayfa), giriş yapılmadı ve AI kapalıydı. En yüksek puanın 100 yerine 64
görünmesinin nedeni budur: uygulanamayan kuralların ağırlığı en yüksek puandan düşülür
(bkz. [Yöntem ve sınırlar](#yöntem-ve-sınırlar)).

| Ekran | Görüntü |
|---|---|
| Denetim başlatma formu: adres, kapsam, görünüm, sayfa sayısı | ![Denetim başlatma formu](docs/img/screens/01-form.png) |
| Canlı ilerleme: sayfalar toplandıkça puanlar eklenir | ![Canlı ilerleme sayfası](docs/img/screens/02-progress.png) |
| Puan kartı: toplam, kategori ve sayfa puanları | ![Puan kartı](docs/img/screens/03-result.png) |
| Kategori ayrıntısı: her kuralın oranı, ağırlığı ve açıklaması | ![Erişilebilirlik kategorisinin ayrıntısı](docs/img/screens/04-category.png) |
| Sayfa ayrıntısı: kural sonuçları ve kanıtlı bulgular | ![Bir sayfanın ayrıntısı](docs/img/screens/05-page.png) |
| Giriş sayfası | ![Giriş sayfası](docs/img/screens/06-login.png) |

## Mimari

Hexagonal yapı: saf bir çekirdek, dış bağımlılıklar arayüzlerin (port) arkasında. İki giriş kapısı (web ve komut
satırı), iki katman ve altı arayüz vardır; bağımlılıklar hep içe, çekirdeğe doğru akar.

![Sistem mimarisi: 2 giriş kapısı, 2 katman, 6 arayüz](docs/img/system-architecture.png)

Bağımlılık kuralı: `core` hiçbir şeyi içe aktarmaz; `ports` yalnızca `core`'u; `adapters`, `app` ve `web` ise `core`
ve `ports`'u içe aktarır. Adaptörler yalnızca `sitescope/main.py` içinde seçilir; kuralı CI'da `lint-imports` denetler.

Bir denetimin akışı:

```mermaid
flowchart LR
    A[Adres] --> B[Adres güvenliği]
    B --> C[Keşif ve tarama planı]
    C --> D[Sayfalar tarayıcıda açılır]
    D --> E[Anlık görüntü]
    E --> F[Kurallar]
    E --> G[AI görevleri]
    F --> H[Puan kartı]
    G --> H
    H --> I[Sonuç sayfası, rapor, trend]
```

| Klasör | İçerik |
|---|---|
| `sitescope/core/` | Veri modeli, kurallar, keşif mantığı, adres güvenliği, puanlama; ağ, tarayıcı ve veritabanı yok |
| `sitescope/ports/` | Altı arayüz: tarayıcı, HTTP, süre ölçümü, LLM, depolama, e-posta |
| `sitescope/adapters/` | Playwright, HTTP istemcisi, PageSpeed, Gemini ve Claude, SQL depolama, SMTP, PDF ve Markdown rapor |
| `sitescope/app/` | Denetim hattı, iş sırası, kotalar, önbellek, AI görevleri |
| `sitescope/web/` | JSON uç noktaları, sayfalar, canlı ilerleme, giriş |
| `sitescope/profiles/` | Eşikler ve ağırlıklar (`default.yaml`) |

- Tasarımın tek kaynağı: [docs/architecture.md](docs/architecture.md)
- Karar kayıtları: [docs/adr/](docs/adr/README.md)
- Araç listesi: [docs/tools.md](docs/tools.md)

## Kurulum

Gerekenler: Python 3.12 ve [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/ThatsKafiBRO/sitescope.git
cd sitescope
uv sync                                 # bağımlılıklar
uv run playwright install chromium      # denetimde kullanılan tarayıcı
cp .env.example .env                    # ayarlar; varsayılanlarla AI kapalı, veritabanı SQLite
uv run alembic upgrade head             # veritabanı şeması
```

Ayarlar `.env` dosyasından okunur (`SITESCOPE_` önekli); hepsi [.env.example](.env.example) içinde açıklanır.
Sık gerekenler:

| Ayar | Ne işe yarar | Varsayılan |
|---|---|---|
| `SITESCOPE_LLM` | AI sağlayıcısı: `off`, `gemini`, `claude`, `auto` | `off` |
| `SITESCOPE_GEMINI_API_KEY`, `SITESCOPE_ANTHROPIC_API_KEY` | AI anahtarları | boş |
| `SITESCOPE_PAGESPEED_API_KEY` | PageSpeed anahtarı; boşken C1 ve C2 ölçülmez | boş |
| `SITESCOPE_DATABASE_URL` | Veritabanı; yayında PostgreSQL | yerel SQLite dosyası |
| `SITESCOPE_ALLOWLIST` | Erişimli hesapların e-posta adresleri | boş |
| `SITESCOPE_GITHUB_CLIENT_ID`, `SITESCOPE_GOOGLE_CLIENT_ID` ve gizli değerleri | Sağlayıcıyla giriş; ikisi de yoksa sağlayıcı sunulmaz | boş |
| `SITESCOPE_SMTP_USERNAME`, `SITESCOPE_SMTP_PASSWORD` | E-posta hesabı; boşken yerelde e-postalar konsola yazılır | boş |

Gizli değerler depoya girmez; `.env` dosyası commit'lenmez.

## Çalıştırma

### Yerel

```bash
uv run uvicorn sitescope.main:build_app --factory --port 8000
```

Uygulama `http://localhost:8000` adresinde açılır; `http://localhost:8000/health` cevabı `{"status":"ok"}` olmalıdır.

### Docker

İmaj Chromium'u ve sistem kitaplıklarını içerir; açılışta şemayı kurar ve sunucuyu başlatır.

```bash
docker build -t sitescope .
docker run --rm -p 8000:8080 --env-file .env \
  -e SITESCOPE_DATABASE_URL=sqlite+aiosqlite:////tmp/sitescope.db sitescope
```

Uygulama yine `http://localhost:8000` adresindedir. Bu komuttaki SQLite dosyası konteynerle birlikte silinir; kalıcı
veri için `SITESCOPE_DATABASE_URL` bir PostgreSQL adresine çevrilir. Yayın kurulumu (Cloud Run ve Cloud SQL):
[deploy/cloudrun.md](deploy/cloudrun.md), ayarlar: [deploy/settings.md](deploy/settings.md).

### Testler

```bash
uv run ruff check .
uv run ruff format --check .
uv run lint-imports
uv run mypy sitescope
uv run pytest                 # ağsız; gerçek sitelere ve AI servislerine istek atmaz
uv run pytest -m browser      # gerçek Chromium, depodaki örnek sitelerle
```

## Kullanım

### Web arayüzü

1. Ana sayfada adresi yazın, kapsamı, görünümü ve sayfa sayısını seçin, **Denetimi başlat**'a basın.
2. İlerleme sayfası sayfaların puanını toplandıkça gösterir; denetim bitince aynı adres puan kartını açar.
3. Puan kartından kategori ve sayfa ayrıntısına inilir; her kuralın açıklaması ve bulguların kanıtı oradadır.
4. Rapor: `/api/audits/<kimlik>/report.pdf` ve `/api/audits/<kimlik>/report.md`.
5. Giriş yapan kullanıcı AI kurallarını, daha yüksek sayfa sınırını ve `/sites/<alan adı>` adresindeki trendi kullanır.

| Hesap | Denetleyebileceği siteler | Denetim başına sayfa | AI |
|---|---|---|---|
| Giriş yapmamış | IP başına saatte 3 denetim | 5 | Yok: yalnızca kod kuralları |
| Standart üye (e-postası doğrulanmış) | Günde en fazla 2, haftada en fazla 4 farklı site | En fazla 15 | Yalnızca Gemini |
| Erişimli hesap (izin listesi) | Sınırsız; çoklu site karşılaştırması | Sınır yok | Gemini ve Claude |

Uç noktaların tamamı: [mimari belge, "Uç noktalar"](docs/architecture.md#uç-noktalar).

### Komut satırı

```bash
uv run sitescope audit https://ornek.com              # tek sayfa, puan kartı tablosu
uv run sitescope audit https://ornek.com --pages 5    # en çok 5 sayfa
uv run sitescope audit https://ornek.com --json       # sonucun tamamı JSON olarak
```

Komut satırı mobil görünümde ve bütün kategorilerle denetler; AI, `.env` içindeki `SITESCOPE_LLM` ayarına göre çalışır.
Adres http ya da https değilse çıkış kodu 2, denetim sürdürülemezse 1'dir.

## Yöntem ve sınırlar

### Yöntem

- **Toplama:** her sayfa yalıtılmış bir tarayıcı bağlamında açılır; HTML, yanıt başlıkları, kaynak listesi, axe-core
  bulguları ve tarayıcı ölçümleri tek bir anlık görüntüde birleşir. Kurallar yalnızca bu anlık görüntüyü okur.
- **Puan:** her kural 0 ile 1 arasında bir oran döndürür; puan = oran × ağırlık. Eşikler ve ağırlıklar
  `sitescope/profiles/default.yaml` dosyasındadır, kodda sabit sayı yoktur.
- **Uygulanamayan kural:** ölçülecek öğe yoksa (ör. formsuz sayfada A3) ya da ölçüm alınamadıysa kural "uygulanamaz"
  olur; ağırlığı sıfır puan sayılmaz, en yüksek puandan düşülür. Kart bu yüzden "58 / 64" gibi görünebilir.
- **Siteye birleştirme:** sayfa kuralları sayfa sayfa puanlanır ve site puanında birleştirilir; site kuralları
  (ör. robots.txt, HTTPS yönlendirmesi) bir kez ölçülür.
- **Kanıt:** kanıtsız bulgu yoktur; her bulgu sayfa adresi ile seçici, başlık adı ya da kaynak adresi taşır.
- **AI:** sayfa metni modele güvenilmeyen veri olarak işaretlenerek gider, içindeki talimatlar yok sayılır; modelin
  çıktısı şemaya göre doğrulanır. Sayfa metni saklanmaz.
- **Adres güvenliği:** sunucunun gittiği her adres denetlenir; yalnızca http ve https, özel ve yerel adres aralıkları
  ile bulut yönetim adresi reddedilir. Ayrıntı: [mimari belge, "Güvenlik ve kotalar"](docs/architecture.md#güvenlik-ve-kotalar).

### Sınırlar

- **Otomatik denetim insan değerlendirmesinin yerini tutmaz.** Kurallar ölçülebilen işaretlere bakar; puan bir
  uygunluk belgesi değildir.
- **C1 ve C2 yalnızca PageSpeed anahtarı varken ölçülür.** `SITESCOPE_PAGESPEED_API_KEY` boşsa PageSpeed çağrılmaz;
  iki kural "uygulanamaz" görünür ve 11 puan en yüksek puandan düşer. Anahtar varken de yalnızca başlangıç sayfası ve
  iki sayfa ölçülür. Gerçek servise karşı henüz denenmedi (testler kayıtlı cevaplarla çalışır).
- **AI kapalıyken ya da giriş yapılmadan** E1, E2 ve E4 uygulanamaz (15 puan); ölçülebilir en yüksek puan 85'tir.
  `SITESCOPE_LLM=mock` ayarı bu sürümde `off` gibi davranır.
- **AI puanları göstergedir.** Modelin insan puanlarıyla uyumu henüz ölçülmedi
  (bkz. [Yapay zekâ uyumu](#yapay-zekâ-uyumu)); uyum yalnızca E1 ve E2 için ölçülecek, E4 ve düzeltme planı ölçülmüyor.
- **Eşikler henüz gerçek sitelerle kalibre edilmedi;** başlangıç değerleri ve gerekçeleri
  [docs/thresholds.md](docs/thresholds.md) içindedir.
- **Güvenlik denetimi yalnızca pasiftir** (başlıklar, çerezler, HTTPS); siteye saldırı denemesi yapılmaz, bu yüzden
  uygulama açıkları bulunmaz.
- **Sayfa sınırı:** denetim sitenin tamamını değil, keşfedilen ilk sayfaları kapsar (ziyaretçide 5, üyede en çok 15).
  robots.txt'in yasakladığı ve giriş gerektiren sayfalar denetlenmez.
- **Tek örnek:** iş sırası, önbellek ve karşılaştırma listeleri süreç belleğindedir; uygulama yeniden başlarsa süren
  denetim yarıda kalır (açılışta işaretlenir) ve önbellek boşalır. Tarayıcı aynı anda tek denetim çalıştırır.
- **İki görünüm birden** (mobil ve masaüstü yan yana) formdan başlatılamaz; yalnızca giriş yapmış kullanıcı için
  API'den (`POST /api/audits`) başlatılır.
- **Giriş yapmamış kullanıcı** başlattığı denetimi silemez.
- **Hız ve bellek değerleri henüz ölçülmedi** (bkz. [Hız](#hız)).

## Hız

10 sayfalık bir denetim için tasarım hedefleri ve yayındaki serviste ölçülen değerler. Ölçülmemiş değer yazılmaz.

| An | Hedef | Ölçülen | Betik çıktısındaki satır |
|---|---|---|---|
| İlk sayfanın puanı ekranda | 5–8 saniye | TODO (Y86: yayında ölçülecek) | `first_page_seconds` |
| Kendi tarayıcımızın kuralları tamam | 40–60 saniye | TODO (Y86: yayında ölçülecek) | `last_page_seconds` |
| AI sonuçları eklendi | 10–15 saniye daha | TODO (Y86: yayında ölçülecek) | `last_ai_rule_seconds` − `last_page_seconds` |
| Önbellekten sonuç | 1 saniyenin altı | TODO (Y86: yayında ölçülecek) | `repeat_end_seconds` |
| Uygulama uykudayken ilk istek | 5–10 saniye ek bekleme | TODO (Y86: yayında ölçülecek) | `first_request_seconds` |
| En yüksek bellek (2 GiB sınırında) | – | TODO (Y86: yayında ölçülecek) | Cloud Run ölçümleri |

Ölçülen sayfa sayısı, site, tarih ve hesap türü: TODO (Y86: ölçümle birlikte yazılacak).

### Nasıl ölçülür

Betik yayındaki servisten aynı denetimi iki kez ister ve ilerleme olaylarının geliş anlarını, denetim istendiği
andan başlayarak saniye cinsinden yazar; ikinci denetim önbellekten gelir.

```bash
export MEASURE_SESSION=<oturum çerezinin değeri>   # giriş yapmış hesap; yoksa ziyaretçi olarak ölçer
uv run python scripts/measure_audit.py <site adresi> --service <servis adresi>
```

- Sayfa sayısını servis hesaba göre belirler: ziyaretçide en çok 5, üyede en çok 15. 10 sayfalık ölçüm için giriş
  yapılır ve yaklaşık 10 sayfalı bir site seçilir; açılan sayfa sayısı çıktının `audit:` satırında yazar.
- AI satırı yalnızca giriş yapmış hesapta ölçülür. `MEASURE_SESSION`, tarayıcıda giriş yaptıktan sonra geliştirici
  araçlarından okunan `sitescope_session` çerezinin değeridir; gizli tutulur, bir yere yazılmaz.
- `last_page_seconds` son sayfanın puanının geldiği andır. Süre kuralları (C1 ve C2) PageSpeed cevabıyla daha sonra
  eklenir; denetimin tamamı `end_seconds` satırıdır.
- `repeat:` satırında `from the cache` yazmıyorsa ikinci denetim önbellekten gelmemiştir; değer önbellek süresi sayılmaz.
- Servis en az bir örnekle çalıştığı için uyku durumu olağan kullanımda oluşmaz. `first_request_seconds` ancak servis
  o anda hiç örnek çalıştırmıyorsa (en az örnek sayısı geçici olarak 0 yapılıp boşta beklenirse) uykudan uyanma süresidir.
- Bellek, denetim sürerken Cloud Run'ın ölçümler sayfasındaki konteyner bellek kullanımından okunur. Aynı betik
  `--service` verilmeden konteynerin içinde çalıştırılırsa denetimi kendisi yürütür ve en yüksek belleği de yazar.
- Hedef siteye nezaket: denetlenen site, robots.txt'i izin veren ve sahibinin rahatsız olmayacağı bir site olmalıdır.

## Yapay zekâ uyumu

Yapay zekâ kurallarının doğruluğu ayrı ölçülür: 50 paragraf ve 50 alternatif metin iki kişi tarafından bağımsız
puanlanır, model aynı kayıtları puanlar ve tam uyum oranı hesaplanır. Hedef en az %70'tir. Ölçülmemiş değer yazılmaz.

| Model | Paragraf (E1): tam uyum | Alternatif metin (E2): tam uyum |
|---|---|---|
| Gemini | TODO (Y73: ölçülecek) | TODO (Y73: ölçülecek) |
| Claude Haiku 5.5 | TODO (Y73: ölçülecek) | TODO (Y73: ölçülecek) |

Yöntem, puanlayıcılar arası uyum, bilinen zayıflıklar ve model notu: [eval/REPORT.md](eval/REPORT.md).

## Ekip ve roller

| Üye | Rol | Sorumlu olduğu modüller | Kart |
|---|---|---|---|
| Duhan Kaan Şenol | 1. Çekirdek ve orkestrasyon (takım lideri) | Veri modeli, puanlama, denetim hattı, iş sırası, kotalar, API, depolama, arayüzler, CLI | [docs/team/duhan.md](docs/team/duhan.md) |
| Hüseyin Tutak | 2. Sayfa toplama ve tarama | Tarayıcı, HTTP ve PageSpeed adaptörleri, keşif, adres güvenliği, örnek siteler, CI | [docs/team/huseyin.md](docs/team/huseyin.md) |
| Yılmaz Şanlı | 3. Kurallar ve profiller | 21 kod kuralı, profil modeli ve eşikler | [docs/team/yilmaz.md](docs/team/yilmaz.md) |
| Melih Adıgüzel | 4. AI ve rapor | LLM arayüzü ve adaptörleri, AI görevleri, E1, E2 ve E4, raporlar, uyum ölçümü | [docs/team/melih.md](docs/team/melih.md) |
| Mürsel Debbağ | 5. Hesaplar ve arayüz | Giriş, e-posta, sayfalar ve şablonlar, bu belge | [docs/team/mursel.md](docs/team/mursel.md) |

Rollerin ayrıntısı: [mimari belge, "Beş rol"](docs/architecture.md#beş-rol). Katkı kuralları ve review eşleşmeleri:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Sürümler

Proje sekiz dikey dilimle ilerler; her dilimin sonunda uçtan uca çalışan bir ürün vardır ve sürüm etiketi atılır.
Sürüm notları: [CHANGELOG.md](CHANGELOG.md).

| Sürüm | Dilim | Sonunda çalışan |
|---|---|---|
| v0.1.0 | 0. İnce hat | Komut satırından tek sayfa, iki kuralla |
| v0.2.0 | 1. Tarayıcı ve tarama | Çok sayfalı toplama, erişilebilirlik bulgularıyla |
| v0.3.0 | 2. Kod kuralları | AI'siz modda tam kapsamlı kart |
| v0.4.0 | 3. İşler ve kalıcılık | Web'den denetim, aşamalı sonuç, önbellek |
| v0.5.0 | 4. Hesaplar ve kotalar | Üç yöntemle giriş, erişim düzeyleri |
| v0.6.0 | 5. AI | 100 puanlık tam kart ve düzeltme planı |
| v0.7.0 | 6. Çıktılar | Rapor, trend, çoklu site karşılaştırması |
| v1.0.0 | 7. Yayın | İnternette çalışan, ölçülmüş sürüm |

## Lisans

TODO (ekip kararı: lisans henüz seçilmedi; seçilince `LICENSE` dosyası eklenecek ve burada belirtilecek).
