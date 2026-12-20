# SiteScope

Bir web sitesinin kalitesini ve erişilebilirliğini denetleyen FastAPI uygulaması (SENG 461 dönem projesi).

> Durum: iskelet. Proje dilim dilim geliştiriliyor; henüz çalışmayan bölümler aşağıda **yakında** diye işaretlidir.

## Amaç

SiteScope bir adres alır, sitenin sayfalarını toplar, kuralları çalıştırır ve 100 üzerinden **kanıtlı** bir puan kartı ile
yapay zekâ destekli düzeltme önerileri üretir. Üç fikre dayanır:

- Sayfa bir kez toplanır; bütün kurallar aynı anlık görüntüyü okur, hiçbir kural ağa çıkmaz.
- Her ölçüm bir kuraldır; puan, kuralın başarı oranı ile profil dosyasındaki ağırlığın çarpımıdır.
- Çekirdek bir kütüphanedir; web arayüzü ve komut satırı aracı aynı çekirdeği kullanan iki giriş kapısıdır.

## Kapsam

24 kural, 5 kategori; her kategori 20 puan, toplam 100 puan. Her bulgu kanıt taşır (sayfa adresi ile element seçicisi,
başlık adı ya da kaynak adresi).

| Kategori | Kurallar | Puan |
|---|---|---|
| A – Erişilebilirlik | A1 Metin alternatifleri, A2 Renk kontrastı, A3 Formlar, A4 Yapı, A5 Klavye ve odak | 20 |
| B – SEO | B1 Başlık ve açıklama, B2 Taranabilirlik, B3 Yapısal veri, B4 Mobil uyum | 20 |
| C – Performans | C1 Yüklenme, C2 Kararlılık ve tepki, C3 Sayfa ağırlığı, C4 Görseller, C5 Önbellek ve sıkıştırma | 20 |
| D – Güvenlik | D1 HTTPS, D2 Güvenlik başlıkları, D3 Çerezler, D4 Karışık içerik, D5 Bilgi sızıntısı | 20 |
| E – İçerik | E1 Okunabilirlik, E2 Alternatif metin kalitesi, E3 Bağlantı metinleri, E4 Dil tutarlılığı, E5 Güven unsurları | 20 |

- E1, E2 ve E4 yapay zekâ kullanır (15 puan); AI'siz modda ölçülebilir en yüksek puan 85'tir.
- Güvenlik denetimi yalnızca pasiftir (başlıklar, çerezler, HTTPS); siteye saldırı denemesi yapılmaz.
- Hedef siteye nezaket: robots.txt'e uyulur, sayfalar sırayla açılır.

Kuralların ne ölçtüğü ve puanları: [mimari belge, "Kural kataloğu"](docs/architecture.md#kural-kataloğu).

## Kurulum

Gerekenler: Python 3.12 ve [uv](https://docs.astral.sh/uv/).

```bash
git clone <depo adresi>
cd sitescope
uv sync                                 # bağımlılıklar (yakında: pyproject.toml ve uv.lock henüz depoda değil)
uv run playwright install chromium      # denetimde kullanılan tarayıcı (yakında)
uv run pre-commit install               # commit kancaları (katkı verecekler için)
```

Ayarlar `.env` dosyasından okunur; örnek dosya `.env.example` **yakında** eklenecek.

## Kullanım

| Giriş kapısı | Nasıl | Durum |
|---|---|---|
| Komut satırı | `uv run sitescope audit <adres>` | yakında |
| Web arayüzü | Uvicorn ile çalışan FastAPI uygulaması; tarayıcıdan adres girilir, ilerleme canlı izlenir | yakında |
| Rapor (PDF, Markdown) | Denetim sonucundan dışa aktarım | yakında |

Çalıştırma komutları ve ekran görüntüleri ilgili parçalar tamamlandıkça buraya eklenecek.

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

## Mimari

Hexagonal yapı: saf bir çekirdek, dış bağımlılıklar arayüzlerin (port) arkasında. Bağımlılık kuralı: `core` hiçbir şeyi
içe aktarmaz; `ports` yalnızca `core`'u; `adapters`, `app` ve `web` ise `core` ve `ports`'u içe aktarır.

- Tasarımın tek kaynağı: [docs/architecture.md](docs/architecture.md)
- Klasör yapısı: [mimari belge, "Klasör yapısı"](docs/architecture.md#klasör-yapısı)
- Karar kayıtları: [docs/adr/](docs/adr/README.md)
- Araç listesi: [docs/tools.md](docs/tools.md)

## Ekip ve roller

| Üye | Rol | Kart |
|---|---|---|
| Duhan Kaan Şenol | 1. Çekirdek ve orkestrasyon (takım lideri) | [docs/team/duhan.md](docs/team/duhan.md) |
| Hüseyin Tutak | 2. Sayfa toplama ve tarama | [docs/team/huseyin.md](docs/team/huseyin.md) |
| Yılmaz Şanlı | 3. Kurallar ve profiller | [docs/team/yilmaz.md](docs/team/yilmaz.md) |
| Melih Adıgüzel | 4. AI ve rapor | [docs/team/melih.md](docs/team/melih.md) |
| Mürsel Debbağ | 5. Hesaplar ve arayüz | [docs/team/mursel.md](docs/team/mursel.md) |

Katkı kuralları: [CONTRIBUTING.md](CONTRIBUTING.md). Değişiklikler: [CHANGELOG.md](CHANGELOG.md).

## Lisans

TODO (ekip kararı: lisans henüz seçilmedi; seçilince `LICENSE` dosyası eklenecek ve burada belirtilecek).
