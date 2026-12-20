# Yayın kurulumu: Cloud Run ve Cloud SQL

SiteScope, Google Cloud'da tek bir Cloud Run servisi ve tek bir Cloud SQL for PostgreSQL örneği olarak çalışır.
Kurulumun tamamı [`setup.sh`](setup.sh) içindeki `gcloud` komutlarıdır; bu belge o komutların ne yaptığını ve
neden öyle yaptığını anlatır. Tasarım gerekçeleri [mimari belgede](../docs/architecture.md) durur.

## Yayındaki servis

| Alan | Değer |
|---|---|
| Servis adresi | TODO (Y84: kurulumdan sonra `setup.sh` çıktısındaki adres) |
| Aylık tutar tahmini | TODO (Y84: Google Cloud fiyat hesaplayıcısından ya da faturalama sayfasından) |

## Ne kurulur

| Bileşen | Ayar | Neden |
|---|---|---|
| Cloud Run | 1 vCPU, 2 GiB bellek | Chromium aynı konteynerde çalışır |
| Cloud Run | En fazla 1 örnek | İşler, sıra ve tarayıcı bellekte yaşar; ikinci örnek başka bir sıra demektir |
| Cloud Run | En az 1 örnek | Boşta kapanma süren denetimi yarıda keser; ilk istekte bekleme olmaz |
| Cloud Run | İşlemci sürekli (`--no-cpu-throttling`) | Denetim, onu başlatan istek bittikten sonra da sürer; varsayılan modda işlemci yalnızca açık istek varken verilir |
| Cloud Run | İstek zaman aşımı 15 dakika (900 sn) | Canlı ilerleme bağlantısı uzun denetim boyunca açık kalır |
| Cloud SQL | PostgreSQL, `db-f1-micro`, 10 GB SSD | En küçük örnek; uygulamanın bağlantı havuzu 5 ile sınırlıdır |
| Secret Manager | Her gizli değer ayrı bir kayıt | Değerler depoya ve imaja girmez; konteynere ortam değişkeni olarak bağlanır |
| Servis hesabı | `sitescope-run` | Proje düzeyindeki tek rolü `roles/cloudsql.client` |

Uygulama Cloud Run'ın varsayılan hesabıyla değil, bu iş için açılan servis hesabıyla çalışır. Hesabın proje
düzeyindeki tek yetkisi veritabanına bağlanmaktır. Bunun yanında yalnızca kendi gizli değerlerini okuyabilir:
`roles/secretmanager.secretAccessor` proje geneline değil, tek tek o kayıtlara verilir; bu olmadan Cloud Run
değerleri konteynere bağlayamaz.

## Gizli değerler

Kaydın adı, uygulamanın okuduğu ortam değişkeninin adıyla aynıdır.

| Kayıt ve ortam değişkeni | İçerik | Kaynak |
|---|---|---|
| `SITESCOPE_DATABASE_URL` | Veritabanı adresi, şifresiyle birlikte | Betik üretir (şifre rastgele) |
| `SITESCOPE_GEMINI_API_KEY` | Gemini anahtarı | Çalıştıranın ortamındaki `GEMINI_API_KEY` |
| `SITESCOPE_ANTHROPIC_API_KEY` | Claude anahtarı | Çalıştıranın ortamındaki `ANTHROPIC_API_KEY` |
| `SITESCOPE_PAGESPEED_API_KEY` | PageSpeed anahtarı | Çalıştıranın ortamındaki `PAGESPEED_API_KEY` |

Ortamda bulunmayan anahtar için kayıt açılmaz ve servise bağlanmaz; o özellik kapalı kalır. Anahtar sonradan
eklenirse kayıt elle açılır, servis hesabına okuma yetkisi verilir ve `deploy/setup.sh deploy` yeniden çalıştırılır:

```bash
printf '%s' "$GEMINI_API_KEY" | gcloud secrets create SITESCOPE_GEMINI_API_KEY --replication-policy=automatic --data-file=-
gcloud secrets add-iam-policy-binding SITESCOPE_GEMINI_API_KEY \
  --member="serviceAccount:sitescope-run@$PROJECT_ID.iam.gserviceaccount.com" --role=roles/secretmanager.secretAccessor
```

Gizli olmayan iki ayar verilir: `SITESCOPE_LLM` (varsayılan `auto`) ve `SITESCOPE_BEHIND_PROXY=true`. İkincisi
olmadan bütün istekler Cloud Run'ın kendi adresinden gelmiş görünür ve kayıt ile denetim sınırları herkese birden
uygulanır; ayar açıkken uygulama ziyaretçi adresini `X-Forwarded-For` başlığının son değerinden okur (öncekileri
istemci kendisi yazabilir, okunmaz). TODO (Y84: yayında, Cloud Run'ın ziyaretçi adresini son değer olarak eklediği
ve iki ayrı ağdan gelen ziyaretçinin ayrı sayıldığı denenecek).

Aynı ayar şemayı da düzeltir. Cloud Run TLS'i kendisi sonlandırır ve konteynere düz `http` ile gelir; uygulama
şemayı bağlantıdan okursa stil ve betik bağlantılarını `http://` ile yazar, tarayıcı da `https` sayfada bunları
karışık içerik sayıp yüklemez (sayfa stilsiz görünür). Ayar açıkken şema `X-Forwarded-Proto` başlığının son
değerinden okunur; `http` ya da `https` dışındaki değer yok sayılır. Ayar kapalıyken iki başlık da okunmaz.

Öteki ayarlar `.env.example`'daki başlangıç
değerleriyle çalışır; `SITESCOPE_ALLOW_PRIVATE_HOSTS` yayında hiç verilmez.

## Veritabanı bağlantısı

Cloud Run, `--add-cloudsql-instances` ile verilen örneği konteynerde `/cloudsql/<proje>:<bölge>:<örnek>` altında
bir Unix soketi olarak açar; veritabanının dışarıya açık bir adrese ya da izinli IP listesine ihtiyacı olmaz.
Adres şu biçimdedir:

```
postgresql+asyncpg://<kullanıcı>:<şifre>@/<veritabanı>?host=/cloudsql/<proje>:<bölge>:<örnek>
```

## Açılış

Konteyner önce `alembic upgrade head` çalıştırır, sonra sunucuyu başlatır; şema her yayında kendiliğinden
güncellenir. Migration başarısız olursa sunucu hiç başlamaz, Cloud Run yeni sürümü devreye almaz ve eski sürüm
hizmet vermeyi sürdürür. Örnek sayısı 1 olduğu için iki açılış aynı anda migration çalıştırmaz.

`/health` uç noktası `{"status": "ok"}` döndürür; betik kurulumun sonunda bu adresi çağırır.

## Kurulum

Önkoşullar: faturalaması açık bir Google Cloud projesi, oturum açılmış `gcloud`, `openssl` ve `curl`.

```bash
export PROJECT_ID=<proje kimliği>
export GEMINI_API_KEY=...      # isteğe bağlı
export ANTHROPIC_API_KEY=...   # isteğe bağlı
export PAGESPEED_API_KEY=...   # isteğe bağlı
deploy/setup.sh
```

Değişkenler betiğin başındadır; bölge (`REGION`, varsayılan `europe-west1`), servis ve örnek adları ortamdan
değiştirilebilir. Betik sırasıyla şunları yapar:

1. Gerekli servisleri açar (Cloud Run, Cloud SQL Admin, Secret Manager, Cloud Build, Artifact Registry).
2. Varsayılan Compute Engine servis hesabına (`<proje numarası>-compute@developer.gserviceaccount.com`)
   `roles/run.builder` rolünü verir. Kaynak koddan yayın (`gcloud run deploy --source`) derlemeyi bu hesapla
   yapar; rol yoksa derleme 403 ile reddedilir.
3. Servis hesabını açar ve `roles/cloudsql.client` rolünü verir. Yeni açılan hesap IAM'de birkaç saniye sonra
   görünür; o arada yetki verme "Service account … does not exist" hatasıyla döner. Betik bu yüzden yetki
   vermeyi 10 saniye arayla en çok 6 kez dener.
4. Cloud SQL örneğini, veritabanını ve kullanıcısını oluşturur.
5. Gizli değerleri Secret Manager'a yazar ve servis hesabına okuma yetkisi verir.
6. İmajı depodaki `Dockerfile` ile Cloud Build'de derler ve Cloud Run'a yayınlar.
7. Servis adresini yazar ve `/health`'i çağırır.

İlk beş adım bir kez çalışır; betik baştan yeniden çalıştırılmaz (var olan kaynakta durur).
Yeni sürüm yayınlamak için yalnızca son adımlar çalıştırılır:

```bash
deploy/setup.sh deploy
```

Yeni sürüm yayınlanırken süren denetim yarıda kalır; açılışta işaretlenir ve yeniden başlatılabilir.

## Denetim

Kurulumdan sonra ayarların yerinde olduğu şu komutla görülür:

```bash
gcloud run services describe sitescope --region=europe-west1
```

Çıktıda en az ve en fazla örnek sayısı 1, işlemci kısıtlaması kapalı, zaman aşımı 900 saniye ve servis hesabı
`sitescope-run@…` olmalıdır.

## Kaldırma

Deneme kredisi bitmeden ya da teslimden sonra kaynaklar silinir:

```bash
gcloud run services delete sitescope --region=europe-west1
gcloud sql instances delete sitescope-db
```
