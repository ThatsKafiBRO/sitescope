# Yayın ayarları: giriş, e-posta, izin listesi

Bu belge, yayındaki SiteScope'un hesap özellikleri için gereken ayarları anlatır: uygulamanın açık adresi,
GitHub ve Google ile girişin dönüş adresleri, e-posta hesabı ve izin listesi. Servisin kendisinin kurulumu
[cloudrun.md](cloudrun.md) belgesindedir; güvenlik gerekçeleri [mimari belgede](../docs/architecture.md) durur.

## Ayarlar ve saklandıkları kayıtlar

Her değer Secret Manager'da ayrı bir kayıttır. Kaydın adı, uygulamanın okuduğu ortam değişkeninin adıyla aynıdır.
Kişisel adres içeren ya da açık adrese bağlı olan değerler de gizli olmasalar bile aynı yoldan verilir; böylece
hiçbiri depoya ya da betiğe yazılmaz.

| Kayıt ve ortam değişkeni | İçerik | Gizli mi |
|---|---|---|
| `SITESCOPE_PUBLIC_URL` | Uygulamanın açık adresi (köken), sonda `/` olmadan: `https://…` | Hayır |
| `SITESCOPE_GITHUB_CLIENT_ID` | GitHub OAuth uygulamasının istemci kimliği | Hayır |
| `SITESCOPE_GITHUB_CLIENT_SECRET` | GitHub OAuth uygulamasının gizli anahtarı | Evet |
| `SITESCOPE_GOOGLE_CLIENT_ID` | Google OAuth istemcisinin kimliği | Hayır |
| `SITESCOPE_GOOGLE_CLIENT_SECRET` | Google OAuth istemcisinin gizli anahtarı | Evet |
| `SITESCOPE_SMTP_USERNAME` | E-postaların gönderildiği Gmail adresi | Hayır |
| `SITESCOPE_SMTP_PASSWORD` | O hesabın uygulama şifresi (hesabın kendi şifresi değil) | Evet |
| `SITESCOPE_ALLOWLIST` | Erişimli hesapların e-posta adresleri, virgülle ayrılmış | Kişisel veri |

`SITESCOPE_SMTP_HOST` (`smtp.gmail.com`) ve `SITESCOPE_SMTP_PORT` (`587`) varsayılan değerleriyle çalışır; başka
bir sağlayıcı kullanılmadıkça verilmez.

| Alan | Değer |
|---|---|
| Yayındaki açık adres | TODO (Y84: kurulumdan sonra `setup.sh` çıktısındaki adres) |

## Açık adres ve köken

`SITESCOPE_PUBLIC_URL`, ziyaretçinin tarayıcısında gördüğü adrestir. Üç yerde kullanılır:

- E-postadaki doğrulama ve şifre sıfırlama bağlantıları bu adresle başlar. Bağlantı, isteğin `Host` başlığından
  üretilmez; o başlığı istemci yazar.
- Sağlayıcıya gönderilen dönüş adresi bu adresten kurulur.
- Sağlayıcıyla giriş bitince ziyaretçi bu adresin ana sayfasına döner.

Köken denetimi için ayrı bir ayar yoktur. Durum değiştiren her istekte tarayıcının gönderdiği `Origin` başlığının
alan adı, isteğin geldiği alan adıyla karşılaştırılır; uyuşmazsa istek 403 ile reddedilir. Oturum çerezi
`HttpOnly`, `Secure` ve `SameSite=Lax` olarak yazılır; bu yüzden yayındaki adres `https` olmalıdır.

Değer verilmezse uygulama yerel geliştirme adresini (`http://localhost:8000`) varsayar. Yayında mutlaka verilir;
yoksa bağlantılar ve dönüş adresleri yerel adresi gösterir.

## Sağlayıcıyla giriş

İki sağlayıcının konsolunda birer uygulama açılır ve dönüş adresi **harfi harfine** şu biçimde girilir:

| Sağlayıcı | Dönüş adresi | İstenen izin |
|---|---|---|
| GitHub (OAuth App) | `<açık adres>/auth/github/callback` | `user:email` |
| Google (OAuth istemcisi, "Web uygulaması") | `<açık adres>/auth/google/callback` | `openid`, `email` |

Uygulama yalnızca kimlik ve e-posta ister; sağlayıcının verdiği belirteç saklanmaz. İstemci kimliği ya da gizli
anahtarı eksik olan sağlayıcı hiç bağlanmaz: uç noktası açılmaz ve giriş sayfasında düğmesi görünmez.

### Dönüş adresi yanlışsa

Sağlayıcı, uygulamanın gönderdiği dönüş adresini kendi konsolunda kayıtlı olanla karşılaştırır. Uyuşmazsa girişi
kendi hata sayfasında reddeder ve ziyaretçiyi uygulamaya geri göndermez; oturum açılmaz. Karşılaştırma birebirdir:
`http` yerine `https`, sondaki `/`, farklı bir alan adı ya da yol uyuşmazlık sayılır. Bu denetim, giriş kodunun
başka bir adrese gönderilmesini önler. En sık nedenler:

- `SITESCOPE_PUBLIC_URL` ile konsoldaki adres farklı (servis adresi değişti ya da değer boş bırakıldı).
- Konsola yalnızca alan adı yazıldı, `/auth/<sağlayıcı>/callback` yolu eklenmedi.

## E-posta

Doğrulama ve şifre sıfırlama e-postaları Gmail'in SMTP sunucusundan, STARTTLS ile gönderilir. Gmail hesap
şifresiyle SMTP girişine izin vermez; hesapta iki adımlı doğrulama açılır ve bir **uygulama şifresi** üretilir.
Gönderen satırı `SiteScope <hesap adresi>` olur.

| Durum | Davranış |
|---|---|
| Kullanıcı adı ve uygulama şifresi verilmiş | E-postalar SMTP ile gönderilir |
| Verilmemiş, açık adres yerel | E-posta gönderilmez, konsola yazdırılır (geliştirme) |
| Verilmemiş, açık adres yayın adresi | Hiç e-posta gitmez; belirteç loga düşmesin diye yazdırılmaz |

Üçüncü durumda yeni hesaplar adreslerini doğrulayamaz ve denetim başlatamaz. E-posta, yanıt gönderildikten sonra
arka planda yollanır; SMTP hatası kullanıcıya yansımaz, yalnızca sunucu logunda görünür.

## İzin listesi

`SITESCOPE_ALLOWLIST` içindeki adresler erişimli hesaptır (ekip ve hoca): site ve sayfa sınırı yoktur, Claude
seçilebilir. Adresler virgülle ayrılır; büyük-küçük harf ve baştaki, sondaki boşluklar önemsizdir. Listedeki bir
adres ancak **doğrulanmışsa** erişimli sayılır; doğrulanmamış bir adresle kayıt olmak erişim kazandırmaz.

| Alan | Değer |
|---|---|
| Listedeki adresler | TODO (Y85: ekip üyelerinin ve hocanın adresleri; yalnızca Secret Manager'da durur, depoya yazılmaz) |

## Değerleri girme

Açık adres ancak servis ilk kez yayınlandıktan sonra bilinir; bu yüzden bu kayıtlar kurulumdan sonra açılır.
Her kayıt için (örnek: açık adres):

```bash
printf '%s' 'https://<servis adresi>' | gcloud secrets create SITESCOPE_PUBLIC_URL --replication-policy=automatic --data-file=-
gcloud secrets add-iam-policy-binding SITESCOPE_PUBLIC_URL \
  --member="serviceAccount:sitescope-run@$PROJECT_ID.iam.gserviceaccount.com" --role=roles/secretmanager.secretAccessor
```

Bütün kayıtlar açılınca servis yeniden yayınlanır; betik var olan kayıtları kendiliğinden servise bağlar:

```bash
deploy/setup.sh deploy
```

Bir değer sonradan değişirse kayda yeni sürüm eklenir ve aynı komut yeniden çalıştırılır; çalışan örnek eski
değeri tutar:

```bash
printf '%s' '<yeni değer>' | gcloud secrets versions add SITESCOPE_ALLOWLIST --data-file=-
```

## Yayında deneme

| Adım | Beklenen | Sonuç |
|---|---|---|
| E-posta ve şifreyle kayıt | Doğrulama e-postası gelir; bağlantısı açık adresle başlar | TODO (Y85: yayında denenecek) |
| E-postadaki bağlantıyla doğrulama, sonra giriş | Hesap doğrulanır, denetim başlatılabilir | TODO (Y85: yayında denenecek) |
| GitHub ile giriş | GitHub onayından sonra ana sayfaya oturum açık dönülür | TODO (Y85: yayında denenecek) |
| Google ile giriş | Google onayından sonra ana sayfaya oturum açık dönülür | TODO (Y85: yayında denenecek) |
| Şifre sıfırlama | Sıfırlama e-postası gelir, yeni şifreyle giriş yapılır | TODO (Y85: yayında denenecek) |
| Listedeki adresle giriş | Hesap sayfasında "Erişimli hesap" yazar | TODO (Y85: yayında denenecek) |

## Bilinen sınırlar

- Kayıt ve giriş denemesi sınırları istemcinin IP adresine göre sayılır. Cloud Run'ın arkasında uygulamanın
  her ziyaretçiyi ayrı adresle görüp görmediği: TODO (Y85: yayında iki ayrı ağdan kayıt denenerek doğrulanacak).
- Deneme sayaçları, e-posta belirteçleri ve sağlayıcı kimlik eşleşmeleri çalışan örneğin belleğindedir. Yeni
  sürüm yayınlanınca açık bağlantılar geçersiz olur (kullanıcı yenisini ister); sağlayıcıyla giren kullanıcı
  doğrulanmış e-postasından yeniden bulunur.
