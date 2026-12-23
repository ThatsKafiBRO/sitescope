# SiteScope Mimari Tasarımı

29 Kasım 2026 · Duhan Kaan Şenol

## Özet

SiteScope, bir web sitesinin kalitesini ve erişilebilirliğini denetleyen bir FastAPI uygulamasıdır. Bir adres alır, sayfayı toplar, kuralları çalıştırır ve 100 üzerinden kanıtlı bir puan kartı ile yapay zekâ destekli düzeltme önerileri üretir.

Tasarım üç fikre dayanır:

- Sayfa bir kez toplanır, bütün kurallar aynı anlık görüntüyü okur. Sitenin birkaç sayfası gerçek tarayıcıda açılır; her sayfanın HTML'i, yanıt başlıkları ve ölçümleri bir PageSnapshot nesnesinde birleşir; hiçbir kural ağa çıkmaz.
- Her ölçüm bir kuraldır. Kurallar aynı arayüzü uygular ve 0 ile 1 arasında bir başarı oranı döndürür. Puan, bu oranın profil dosyasındaki ağırlıkla çarpımıdır.
- Çekirdek bir kütüphanedir. Denetim motoru FastAPI'yi tanımaz. Web arayüzü ve komut satırı aracı aynı çekirdeği kullanan iki giriş kapısıdır.

Yapının büyük kısmı GitPulse için hazırlanan tasarımdan taşınır: hexagonal katmanlar, kural ve puanlama motoru, iş yöneticisi, canlı ilerleme ve kota mantığı.

## Kısıtlar ve kararlar

Dört yeni karar tasarımı belirliyor: her denetim site taramasıdır, sayfalar gerçek tarayıcıda açılır, üç giriş yöntemi vardır ve beş kategori eşit ağırlıktadır.

| Konu | Karar | Tasarıma etkisi |
|---|---|---|
| Kapsam | Her denetim site taraması | Sayfa keşfi, sayfa sınırı ve hedef siteye karşı nezaket kuralları gerekir |
| Sayfa toplama | Gerçek tarayıcı (Playwright ve Chromium) | Sunucuda en az 2 GB bellek; Heroku Basic yetmez, barındırma Cloud Run'a taşınır |
| Giriş | GitHub, Google ve e-posta ile şifre | Kullanıcı, kimlik ve oturum tabloları; e-posta doğrulama ve şifre sıfırlama |
| Ağırlıklar | Dengeli: beş kategori 20'şer puan | Hiçbir kategori tek başına sonucu belirlemez |
| Erişilebilirlik motoru | Açık kaynak axe-core, sayfanın içinde çalıştırılır | Bulgular element seçicisiyle gelir; kurallar bu bulguları gruplandırır |
| Güvenlik denetimi | Yalnızca pasif: başlıklar, çerezler, HTTPS | Siteye saldırı denemesi yapılmaz; başkasının sitesini denetlemek güvenlidir |
| Önbellek | Süre bazlı: aynı site için 1 saat | Site içeriği değiştiği için sürüm kimliği yoktur; hedef siteyi ayrıca site başına tarama sınırı korur |

GitPulse tasarımından değişmeden taşınanlar:

| Karar | Seçilen |
|---|---|
| Web çatısı | FastAPI |
| Kod yapısı | Hexagonal: saf çekirdek, dış bağımlılıklar arayüz arkasında |
| Ölçümler | Ortak arayüzlü kurallar; puan = oran × ağırlık |
| İş çalıştırma | Uygulama içi asyncio iş yöneticisi |
| İlerleme | Server-Sent Events, aşamalı sonuç |
| Sonuç saklama | Puanlar sütun, ayrıntılar JSON |
| Arayüz | Jinja sayfa kabuğu ve JSON uç noktaları |
| LLM | Gemini ücretsiz katmanı (gemini-3.5-flash-lite), yedek olarak Claude Haiku 5.5; LLMClient arayüzü arkasında |
| Kota mantığı | Hesap başına site sayısı; erişimli hesaplarda sınır yok |

## Sistem görünümü

Sistem iki katman ve altı arayüzden oluşur; bağımlılıklar hep içe, çekirdeğe doğru akar.

![Sistem mimarisi: 2 giriş kapısı, 2 katman, 6 arayüz](img/system-architecture.png)

Uygulama katmanı sayfaları arayüzler üzerinden toplar, çekirdekteki kuralları çalıştırır ve sonucu yine arayüzler üzerinden yazar. Çekirdek hiçbir adaptörü tanımaz.

### Klasör yapısı

```
sitescope/
├── core/                # saf kod: ağ, tarayıcı, veritabanı, FastAPI yok
│   ├── models.py        # veri modeli
│   ├── rules/           # kural başına bir dosya + registry.py
│   ├── crawl.py         # keşif mantığı, tarama planı, robots kuralları
│   ├── urlguard.py      # adres normalleştirme ve güvenlik denetimi
│   ├── profile.py       # profil modeli ve doğrulama
│   └── scoring.py       # sayfadan siteye birleştirme, puan kartı
├── ports/               # browser.py, http.py, perflab.py, llm.py, storage.py, mailer.py
├── adapters/
│   ├── browser/         # Playwright, axe-core, performans ölçümleri
│   ├── http/            # httpx2 istemcisi
│   ├── perflab/         # PageSpeed istemcisi
│   ├── llm/             # gemini.py, claude.py, fallback.py, mock.py, off.py
│   ├── storage/         # sql.py, memory.py
│   ├── mail/            # smtp.py, console.py
│   └── report/          # pdf.py, markdown.py
├── app/                 # pipeline.py, jobs.py, quotas.py, tasks/ (AI görevleri ve prompt'lar)
├── web/                 # api.py, pages.py, events.py, auth.py, templates/, static/
├── profiles/            # default.yaml
├── cli.py
└── main.py              # adaptörleri seçip bağlayan tek yer
tests/                   # fixtures/sites/ (örnek siteler), birim ve uçtan uca testler
eval/                    # referans seti ve uyum ölçümü
docs/                    # mimari belge, karar kayıtları
```

Bağımlılık kuralı tek cümledir: core hiçbir şeyi içe aktarmaz; ports yalnızca core'u; adapters, app ve web ise core ve ports'u içe aktarır.

## Sayfa toplama

Toplama iki aşamalıdır: önce hangi sayfaların denetleneceği belirlenir, sonra her sayfa gerçek tarayıcıda açılıp tek bir anlık görüntüye dönüştürülür.

### Keşif

- robots.txt ve sitemap.xml düz HTTP ile okunur.
- Başlangıç sayfası açılır; aynı alan adındaki bağlantılar toplanır.
- Tarama planı kurulur: önce başlangıç sayfası, sonra menü bağlantıları, sonra site haritasındaki sayfalar; derinlik en fazla 2.
- Plan, hesabın sayfa sınırında kesilir (Kotalar bölümü).

Hedef siteye karşı nezaket kuralları: robots.txt yasaklarına uyulur, sayfalar sırayla, tek sekmede açılır, istekler kendini "SiteScope" olarak tanıtır, aynı site, seçimlerden bağımsız olarak 10 dakikada en fazla bir kez taranır.

### Sayfa anlık görüntüsü

Her sayfa için tarayıcıdan toplananlar:

| Veri | Kaynağı | Kullanan kategori |
|---|---|---|
| Son adres, yönlendirme zinciri, durum kodu | Tarayıcı gezinmesi | SEO, güvenlik |
| Yanıt başlıkları ve çerezler | Ana belge yanıtı | Güvenlik, performans |
| İşlenmiş HTML | JavaScript çalıştıktan sonraki belge | SEO, içerik |
| Erişilebilirlik bulguları | Sayfaya eklenen axe-core | Erişilebilirlik |
| Yüklenme ölçümleri: en büyük içeriğin çizimi, düzen kayması, engelleme süresi | Tarayıcının performans arayüzleri | Performans |
| Kaynak listesi: tür, boyut, önbellek ve sıkıştırma başlıkları | Ağ olayları | Performans, güvenlik |
| Konsol hataları | Tarayıcı konsolu | İçerik |

Bellek sınırlı olduğu için tek bir tarayıcı süreci çalışır; her denetim kendi yalıtılmış bağlamını alır ve işi bitince kapatılır. Sayfa 15 saniyede tam yüklenmezse ama belge oluşmuşsa o ana kadar toplanan veriyle puanlanır ve raporda işaretlenir; hiç yanıt gelmezse sayfa atlanır.

Toplamanın güvenilir sonuç vermesi için altı kural uygulanır:

- Sayfalar sırayla, tek sekmede açılır. Paralel açılış ölçümleri birbirine karıştırır ve belleği zorlar.
- Önbellek kapalıdır. Her sayfa ilk ziyaret gibi ölçülür; ortak dosyalar sonraki sayfaları olduğundan hafif göstermez.
- Sayfa sonuna kadar kaydırılır. Sonradan yüklenen görsel ve bölümler geldikten sonra kurallar çalışır.
- Çerez onay pencereleri kapatılmaya çalışılır. Yaygın onay düğmeleri denenir; kapatılamazsa raporda belirtilir.
- Bot koruması tanınır. Site doğrulama sayfası gösteriyorsa o sayfa puanlanmaz; denetim "bu site otomatik denetime izin vermiyor" açıklamasıyla durur.
- Sayfa listesi sabittir. Bir sitenin ilk denetimindeki sayfa listesi saklanır ve sonraki denetimlerde aynı liste kullanılır; trend böylece site değişmedikçe oynamaz. Kullanıcı listeyi yeniden keşfettirebilir.

Denetim sayfanın açılış hâlini kapsar: tıklamayla ortaya çıkan menü, sekme ve pencereler denetlenmez ve bu sınır raporun yöntem bölümünde yazar.

### Ek kaynaklar

- İç bağlantı kontrolü: Toplanan iç bağlantıların en fazla 50'si düz HTTP ile yoklanır; kırık olanlar bulgu olur.
- PageSpeed servisi: Süre ölçümleri (C1 ve C2) buradan gelir, çünkü kendi sunucumuzdaki süre ölçümü ortamdan etkilenir. Başlangıç sayfası ve en çok bağlantı verilen iki sayfa, seçilen görünümle ölçülür; çağrılar tarama sürerken paralel yapılır. Başlangıç sayfası üç kez ölçülür ve ortanca değer alınır. Servis ücretsizdir ve günlük sınırı 25.000 istektir (kaynak).
- Servis cevap vermezse: C1 ve C2 "uygulanamaz" sayılır; kendi tarayıcımızın ölçtüğü süreler puansız, bilgi olarak gösterilir.
- Gerçek kullanıcı verisi: Servis site için gerçek ziyaretçi ölçümleri döndürürse puana katılmadan gösterilir.

Site kapsamlı üç kural için düz HTTP ile ek yoklama yapılır: http adresine istek (HTTPS'e yönlendirme), sertifikanın geçerliliği ve var olmayan bir adrese istek (özel 404 sayfası).

## Çekirdek: veri modeli, kurallar, puanlama

Çekirdek ağa, tarayıcıya, veritabanına ve FastAPI'ye dokunmayan saf Python kodudur.

### Veri modeli

| Model | Ne taşır | Kim üretir |
|---|---|---|
| SiteRef | Normalleştirilmiş alan adı ve başlangıç adresi | Kullanıcı girdisi |
| CrawlPlan | Denetlenecek sayfaların sıralı listesi, robots kuralları | Keşif |
| PageSnapshot | Bir sayfanın toplanan bütün verisi | Tarayıcı adaptörü |
| SiteSnapshot | Sayfa anlık görüntüleri, site haritası, bağlantı kontrolü ve yoklama sonuçları, PageSpeed ölçümleri | Toplama adımı |
| Finding | Bulgu: kural, önem, sayfa adresi, element seçicisi ya da başlık adı, kod parçası, açıklama | Kurallar |
| RuleResult | Durum, başarı oranı, ölçülen değerler, açıklama, bulgular | Kurallar |
| ScoreCard | Site puanı, kategori ve kural puanları, sayfa bazlı puanlar, ölçülebilir en yüksek puan | Puanlama |
| AuditResult | İstek, tarama planı, puan kartı, bulgular, AI çıktıları, sürüm bilgileri | Denetim hattı |

Her bulgu kanıt taşır: sayfa adresi ile birlikte bir element seçicisi, başlık adı ya da kaynak adresi. Kanıtsız Finding oluşturulamaz.

### Kural kataloğu

24 kural 100 puan eder; her kategori 20 puandır. AI kullanan üç kural 15 puandır, AI'siz modda ölçülebilir en yüksek puan 85'tir.

| Kural | Ne ölçer | Kapsam | Puan |
|---|---|---|---|
| A1 Metin alternatifleri | Görsellerde ve ikon düğmelerinde alternatif metin | Sayfa | 5 |
| A2 Renk kontrastı | Metin ve arka plan arasındaki kontrast oranı | Sayfa | 4 |
| A3 Formlar | Giriş alanlarının etiketleri ve hata mesajları | Sayfa | 4 |
| A4 Yapı | Başlık sırası, sayfa bölgeleri, belge dili | Sayfa | 4 |
| A5 Klavye ve odak | Klavyeyle erişim, odak görünürlüğü, içeriğe atlama bağlantısı | Sayfa | 3 |
| B1 Başlık ve açıklama | Sayfa başlığı ve meta açıklamanın varlığı, uzunluğu, sayfalar arası tekilliği | Sayfa ve site | 5 |
| B2 Taranabilirlik | robots.txt, site haritası, canonical, yanlışlıkla kapatılmış dizinleme, kırık iç bağlantılar | Site | 6 |
| B3 Yapısal veri | Sosyal paylaşım önizleme etiketleri ve yapısal veri | Sayfa | 4 |
| B4 Mobil uyum | Görünüm alanı etiketi, yatay taşma, dokunma hedeflerinin boyutu | Sayfa | 5 |
| C1 Yüklenme | En büyük içeriğin çizilme süresi | Sayfa | 6 |
| C2 Kararlılık ve tepki | Düzen kayması ve ana iş parçacığını engelleme süresi | Sayfa | 5 |
| C3 Sayfa ağırlığı | Toplam aktarım boyutu ve istek sayısı | Sayfa | 4 |
| C4 Görseller | Modern biçim, gösterilen boyuta uygunluk, gecikmeli yükleme | Sayfa | 3 |
| C5 Önbellek ve sıkıştırma | Statik kaynaklarda önbellek başlıkları ve sıkıştırma | Sayfa | 2 |
| D1 HTTPS | HTTPS'e yönlendirme, geçerli sertifika ve HSTS başlığı | Site | 6 |
| D2 Güvenlik başlıkları | İçerik güvenlik politikası, çerçeveleme, içerik türü ve referrer başlıkları | Sayfa | 6 |
| D3 Çerezler | Secure, HttpOnly ve SameSite bayrakları | Sayfa | 3 |
| D4 Karışık içerik | HTTPS sayfada HTTP kaynaklar, güvensiz adrese gönderilen formlar | Sayfa | 3 |
| D5 Bilgi sızıntısı | Sunucu ve çatı sürümünü açıklayan başlıklar | Site | 2 |
| E1 Okunabilirlik | Metnin açıklığı, cümle uzunluğu, anlaşılırlık (AI) | Sayfa | 7 |
| E2 Alternatif metin kalitesi | Var olan alternatif metinlerin görseli gerçekten anlatıp anlatmadığı (AI) | Sayfa | 5 |
| E3 Bağlantı metinleri | "Tıklayın", "buradan" gibi bağlamı olmayan bağlantı ve düğme metinleri | Sayfa | 3 |
| E4 Dil tutarlılığı | Yazım hataları ve karışık dil kullanımı (AI) | Sayfa | 3 |
| E5 Güven unsurları | İletişim bilgisi, gizlilik politikası, özel 404 sayfası | Site | 2 |

Puan dışında bir üreteç vardır: en çok puan kazandıracak düzeltmeleri sıralayan ve örnek kod veren düzeltme planı. AI gerektirir.

### Kural parametreleri

Her kural ölçümünü üç yöntemden biriyle orana çevirir: doğru olanların oranı, iki eşik arasında doğrusal ölçek ya da sağlanan madde sayısı. Aşağıdaki eşikler başlangıç değerleridir, profil dosyasında durur ve son dilimde gerçek sitelerle ayarlanır; C1 ve C2 eşikleri Google'ın yayımladığı sınırlardır.

| Kural | Tam puan | Sıfır puan |
|---|---|---|
| A1 Metin alternatifleri | Öğelerin %100'ünde var | %50 ve altı |
| A2 Renk kontrastı | Metinlerin %100'ü yeterli | %70 ve altı |
| A3 Formlar | Alanların %100'ü etiketli | %50 ve altı |
| A4 Yapı | 4 madde: tek ana başlık, atlamayan sıra, ana bölge, belge dili | Hiçbiri |
| A5 Klavye ve odak | 3 madde: sıra bozan öğe yok, odak göstergesi var, içeriğe atlama yolu var. Odak göstergesi: Tab ile ilk 10 odaklanabilir öğe gezilir; gösterge outline, gölge, kenarlık ya da arka plan değişimidir; 10 öğenin en az 4'ünde (%40) varsa madde sağlanır. Gezinti toplamanın son adımıdır ve 2 saniyeyle sınırlıdır | Hiçbiri |
| B1 Başlık ve açıklama | 3 madde: başlık 10–60 karakter, açıklama 50–160 karakter, başlıklar benzersiz | Hiçbiri |
| B2 Taranabilirlik | 5 madde; beşincisi kırık iç bağlantı oranıdır ve %0'da tam sayılır | Hiçbiri; kırık bağlantı %10 ve üstü |
| B3 Yapısal veri | 4 madde: paylaşım başlığı, açıklaması, görseli, yapısal veri | Hiçbiri |
| B4 Mobil uyum | Görünüm alanı etiketi var, taşma yok (sayfa görünüm alanından geniş değil), hedeflerin %100'ü en az 24×24 CSS pikseli (WCAG 2.2 AA). Hedef: görünen bağlantı, düğme ve form alanı; metin içi bağlantılar ve görünmeyen öğeler sayılmaz | Hiçbiri; hedeflerde %70 ve altı |
| C1 Yüklenme | 2,5 saniye ve altı | 4 saniye ve üstü |
| C2 Kararlılık ve tepki | Düzen kayması 0,1 ve altı; engelleme 200 ms ve altı | 0,25 ve üstü; 600 ms ve üstü |
| C3 Sayfa ağırlığı | 1,5 MB ve altı; 50 istek ve altı | 5 MB ve üstü; 150 istek ve üstü |
| C4 Görseller | Görsellerin %100'ü uygun. Uygun görsel, kendisine uygulanan ölçütlerin hepsini sağlar: modern biçim; doğal genişlik gösterilen genişliğin en çok 2 katı; ilk ekranın altındaysa gecikmeli yükleme (ilk ekrandaki görselde gecikmeli yükleme kusur değildir). CSS arka plan görselleri sayılmaz | %30 ve altı |
| C5 Önbellek ve sıkıştırma | Dosyaların %100'ü | %50 ve altı |
| D1 HTTPS | 3 madde: yönlendirme, geçerli sertifika, HSTS | Hiçbiri |
| D2 Güvenlik başlıkları | 4 başlık da var | Hiçbiri |
| D3 Çerezler | Çerezlerin %100'ünde üç bayrak tam | %0 |
| D4 Karışık içerik | 0 ihlal | 3 ihlal ve üstü |
| D5 Bilgi sızıntısı | Sürüm açıklayan başlık yok | 2 başlık |
| E1 Okunabilirlik | AI puanı 3 | AI puanı 0 |
| E2 Alternatif metin kalitesi | Metinlerin %100'ü yeterli | %40 ve altı |
| E3 Bağlantı metinleri | Metinlerin %100'ü anlaşılır | %70 ve altı |
| E4 Dil tutarlılığı | 1.000 kelimede 1 hata ve altı | 10 hata ve üstü |
| E5 Güven unsurları | 3 madde: iletişim, gizlilik politikası, özel 404 | Hiçbiri |

### Kural arayüzü

```
class Rule(Protocol):
    id: str                          # "A2"
    title: str
    category: Literal["A", "B", "C", "D", "E"]   # kapsam seçimi buna göre süzer
    scope: Literal["page", "site"]
    needs: frozenset[Need]           # DOM, HEADERS, AXE, PERF, RESOURCES, LINKS, PROBES, LLM

    async def evaluate(self, ctx: RuleContext) -> RuleResult: ...

class RuleResult(BaseModel):
    rule_id: str
    page_url: str | None             # site kapsamlı kurallarda boş
    status: Literal["scored", "not_applicable", "error"]
    ratio: float | None              # 0.0–1.0 arası başarı oranı
    measured: dict[str, float]
    explanation: str
    findings: list[Finding]
```

### Puanlama

- Sayfa kuralları her sayfada ayrı çalışır. Kuralın site oranı, sayfa oranlarının ortalamasıdır; başlangıç sayfası iki kat ağırlıklıdır.
- Site kuralları bir kez çalışır.
- Puan = site oranı × ağırlık. Ağırlıklar ve eşikler profiles/*.yaml dosyalarında durur.
- "Uygulanamaz" puanı sıfırlamaz. Formu olmayan sayfada A3, çerezi olmayan sitede D3, AI yokken E1, E2 ve E4 uygulanamaz; ağırlıkları en yüksek puandan düşülür.
- Her kural hesabını gösterir. Örnek: "12 görselin 5'inde alternatif metin yok; 5 üzerinden 2,9".

İki kural bu genel düzenden ayrılır:

- C1 ve C2 yalnızca ölçülen sayfalar üzerinden ortalanır. PageSpeed üç sayfayı ölçer; diğer sayfalarda bu iki kural "uygulanamaz" olur ve o sayfaların en yüksek puanı buna göre düşer. Sonuçları sayfa puanından sonra, ayrı bir rule olayıyla eklenir.
- B1 iki kural nesnesidir. Uzunluk denetimi sayfa kapsamında, benzersizlik denetimi site kapsamında çalışır; 5 puan aralarında paylaşılır.

## Denetim seçenekleri

Kullanıcı denetimi başlatırken üç seçim yapar; her seçim hem toplanan veriyi hem puanı belirler.

| Seçenek | Değerler | Etkisi |
|---|---|---|
| Kapsam | Beş kategoriden biri ya da birkaçı; varsayılan hepsi | Yalnızca seçilen kategorilerin kuralları çalışır; en yüksek puan seçilenlerin toplamıdır |
| Görünüm | Mobil (varsayılan), masaüstü, ikisi birden | Tarayıcı ve PageSpeed seçilen ekran boyutuyla çalışır; "ikisi birden" sayfaları iki kez açar ve sonuçları yan yana gösterir |
| Model | Otomatik (varsayılan), Gemini, Claude | AI kurallarını hangi sağlayıcının çalıştıracağını belirler |

Formda bir dördüncü alan da vardır: denetlenecek sayfa sayısı. Standart üye en fazla 15 girebilir, erişimli hesapta sınır yoktur.

Kapsam seçimi toplamayı da daraltır, çünkü her kural ihtiyaç duyduğu veriyi bildirir:

| Seçilmeyen kategori | Atlanan iş |
|---|---|
| Erişilebilirlik | axe-core'un sayfaya eklenip çalıştırılması ve odak gezintisi |
| SEO | Site haritası okuma ve bağlantı kontrolü |
| Performans | PageSpeed çağrıları |
| İçerik | İçerik kurallarının model çağrıları; düzeltme planı seçilen kategoriler için yine üretilir |

Seçimlerin sonuca etkisi üç kuralla sınırlanır:

- Kısmi denetim site puanı gibi gösterilmez. Kategori puanları öne çıkar ve üstünde kapsam yazar: "Kapsam: Güvenlik, Erişilebilirlik".
- Trend kategori ve görünüm bazında tutulur. Genel puan trendi yalnızca tam denetimlerden çizilir; mobil ve masaüstü ayrı çizgilerdir. İki denetim arasında 2 puandan az fark "değişmedi" sayılır.
- Masaüstü denetiminde B4'ün mobil kısımları "uygulanamaz" olur. Dokunma hedefi ve taşma denetimi yalnızca mobil görünümde anlamlıdır.

"İki görünüm birden" ve model seçimi giriş yapmış kullanıcılara açıktır; Claude seçeneği yalnızca erişimli hesaplardadır.

"İki görünüm birden" tek denetim değil, birbirine bağlı iki denetimdir: her görünümün kendi kaydı, puan kartı, önbellek girdisi ve trend çizgisi vardır; ikisi ortak bir grup kimliği taşır ve arayüzde yan yana gösterilir. Süre sınırı ve PageSpeed çağrı sayısı ikiye katlanır; kota açısından tek denetim sayılır.

## Denetim akışı

Bir denetim yedi adımdan oluşur; sonuç sayfalar toplandıkça ekrana gelir, kullanıcı denetimin bitmesini beklemez.

- İstek. Adres normalleştirilir ve güvenlik denetiminden geçer. Kapsam, görünüm ve model seçimi alınır; kota kontrol edilir. Aynı seçimlerle 1 saatten yeni sonuç varsa o döner.
- Keşif. robots.txt ve site haritası okunur; site daha önce denetlendiyse saklanan sayfa listesi kullanılır, yoksa tarama planı kurulur.
- Toplama. Sayfalar tarayıcıda sırayla açılır; her sayfa bittiğinde bir olay yayınlanır. PageSpeed çağrıları bu sırada paralel yürür.
- Sayfa kuralları. Bir sayfa toplandığı anda o sayfanın kod kuralları çalışır ve sayfa puanı ekrana eklenir.
- Site kuralları. Bütün sayfalar bitince site kapsamlı kurallar ve bağlantı kontrolü çalışır; AI dışındaki kart tamamlanır.
- AI. İçerik kuralları ve düzeltme planı üretilir; sonuçlar hazır oldukça eklenir.
- Kayıt. Sonuç saklanır, tarayıcı bağlamı kapatılır.

Hata davranışı:

| Durum | Sonuç |
|---|---|
| Başlangıç sayfası açılamıyor | Denetim başarısız olur; neden kullanıcıya bildirilir |
| Bir alt sayfa açılamıyor ya da 15 saniyede hiç yanıt vermiyor | O sayfa atlanır ve raporda belirtilir; diğerleri devam eder |
| Tek bir kural hata verir | O kural "hata" olarak işaretlenir, ağırlığı en yüksek puandan düşülür |
| LLM erişilemez ya da geçersiz çıktı verir | Bir kez yeniden denenir; olmazsa AI kuralları "uygulanamaz" sayılır |
| Site robots.txt ile taramayı yasaklıyor | Yalnızca izin verilen sayfalar denetlenir; hiçbiri yoksa denetim açıklamayla durur |
| Bağlantı kopuyor ya da sunucu yeniden başlıyor | İstemci yeniden bağlanır; yarıda kalan denetim açılışta işaretlenir ve yeniden başlatılabilir |

SSE beş olay türü taşır: step, page (bir sayfa toplandı ve puanlandı), rule, done ve error. Bağlantıyı canlı tutmak için 15 saniyede bir boş satır gönderilir.

## Arayüzler ve adaptörler

Altı dış bağımlılık arayüz arkasındadır; hangi adaptörün kullanılacağına yalnızca main.py karar verir.

| Arayüz | İşi | Adaptörler |
|---|---|---|
| Browser | Bir sayfayı açar ve PageSnapshot döndürür | PlaywrightBrowser; testlerde kayıtlı anlık görüntüleri veren FakeBrowser |
| Http | robots.txt, site haritası ve bağlantı yoklaması için düz istek | HttpxClient, FakeHttp |
| PerfLab | Süre ölçümleri: başlangıç sayfası ve iki sayfa için | PageSpeedClient, NoPerfLab |
| LLMClient | Bir görevi çalıştırır, şemaya uyan sonucu döndürür | GeminiClient, ClaudeClient, FallbackClient, MockClient, OffClient |
| Storage | Kullanıcılar, oturumlar, denetimler, kotalar | SqlStorage (SQLite ve PostgreSQL), MemoryStorage |
| Mailer | Doğrulama ve şifre sıfırlama e-postaları | SMTP adaptörü; geliştirmede konsola yazan ConsoleMailer |

```
class Browser(Protocol):
    async def open_context(self, viewport="mobile", collect=None) -> BrowserSession: ...
    # denetim başına yalıtılmış bağlam; collect: kuralların okuyacağı veriler (boşsa hepsi),
    # erişilebilirlik yoksa axe-core sayfaya eklenmez
    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot: ...
    async def close_context(self, session: BrowserSession) -> None: ...
    async def render_pdf(self, html: str) -> bytes: ...                    # rapor; adrese gitmez

class Http(Protocol):
    async def get_text(self, url: str, max_bytes: int) -> HttpText | None: ...
    async def probe(self, urls: list[str]) -> dict[str, int]: ...         # adres -> durum kodu

class LLMClient(Protocol):
    async def run(self, task: LLMTask[T]) -> T: ...
    # LLMTask: ad, prompt sürümü, sistem metni, içerik, çıktı modeli
```

Browser ve Http adaptörleri her isteği göndermeden önce adres güvenlik denetimini çağırır; adres aralığı denetimi çekirdekte saf bir fonksiyondur, alan adını çözme işi adaptördedir; ayrıntı Güvenlik bölümündedir.

## Veri, API ve AI görevleri

Sekiz tablo vardır: dördü hesaplar, dördü denetimler için.

| Tablo | İçerik |
|---|---|
| users | E-posta, görünen ad, şifre özeti (yalnızca e-postayla kayıtta), e-posta doğrulandı mı, erişim düzeyi |
| identities | Bir kullanıcının GitHub ya da Google kimliği: sağlayıcı ve sağlayıcıdaki kullanıcı numarası |
| sessions | Oturum kimliği, kullanıcı, bitiş zamanı |
| email_tokens | Doğrulama ve şifre sıfırlama için tek kullanımlık, süreli belirteçler |
| audits | Site, durum, kapsam (seçilen kategoriler), görünüm, kullanılan model, toplam ve kategori puanları (sütun), ayrıntılı sonuç (JSON), isteyen kullanıcı, token ve maliyet, tarihler |
| audit_pages | Denetim başına sayfa: adres, sayfa puanı, bulgular (JSON) |
| user_sites | Kullanıcının denetlediği farklı siteler ve her sitenin sabit sayfa listesi; kota buradan sayılır |
| batches | Çoklu site karşılaştırması: isteyen, siteler |

Aynı e-posta adresi üç giriş yöntemini tek hesapta birleştirir: GitHub ya da Google'dan gelen doğrulanmış e-posta mevcut bir kullanıcıyla eşleşirse yeni hesap açılmaz, kimlik o hesaba bağlanır.

Hesap birleştirmenin bir koruması vardır: eşleşen hesabın e-postası doğrulanmamışsa eski şifresi geçersiz kılınır. Aksi hâlde biri başkasının e-postasıyla önceden hesap açıp sonradan o hesaba girebilirdi.

İki tanım kotayı ve önbelleği belirler:

- Aynı site: Alan adı küçük harfe çevrilir ve başındaki www. atılır; http ile https aynı sitedir, alt alan adları ayrı sitedir. Başlangıç adresi başka bir alan adına yönlenirse yeni alan adı denetlenir ve raporda belirtilir.
- Önbellek anahtarı: site, sayfa listesi, kapsam, görünüm, profil ve motor sürümü. Daha geniş kapsamlı bir sonuç varsa dar kapsamlı istek ondan karşılanır; tersi olmaz.

### Uç noktalar

| Uç nokta | İşi |
|---|---|
| POST /api/audits | Denetim başlatır; 1 saatten yeni sonuç varsa onu döndürür |
| GET /api/audits/{id} | Durum ve sonuç |
| GET /api/audits/{id}/events | SSE ilerleme akışı |
| GET /api/audits/{id}/pages/{n} | Tek sayfanın ayrıntılı bulguları |
| GET /api/audits/{id}/report.pdf, report.md | Rapor |
| DELETE /api/audits/{id} | Sonucu siler |
| GET /api/sites/{host}/history | Trend verisi |
| POST /api/batches, GET /api/batches/{id}, GET /api/batches/{id}/export.csv | Çoklu site karşılaştırması |
| /auth/github, /auth/google ve dönüş adresleri | Sağlayıcıyla giriş |
| /auth/register, /auth/login, /auth/verify, /auth/reset, /auth/logout | E-postayla kayıt, giriş, doğrulama, şifre sıfırlama, çıkış |
| /, /a/{id}, /sites/{host}, /batches/{id}, /account | Sayfalar |

Bunlara ek olarak DELETE /api/account hesabı ve bütün denetimlerini siler; /privacy hangi verinin saklandığını anlatır.

### AI görevleri

| Görev | Girdi | Çıktı |
|---|---|---|
| content_review | Bir sayfanın görünür metni | Okunabilirlik puanı (0–3), sorunlu cümleler, yazım ve dil tutarsızlıkları |
| alt_review | Görsellerin alternatif metni, dosya adı ve çevresindeki metin | Her alternatif metin için yeterli mi, değilse öneri |
| fix_plan | En çok puan kaybettiren bulgular | Öncelik sıralı düzeltme planı, her madde için örnek kod, eksik meta açıklama önerileri |

Ortak kurallar: sayfa içeriği güvenilmeyen veri olarak etiketlenir ve içindeki talimatlar yok sayılır; çıktı Pydantic modeliyle doğrulanır; her prompt sürüm numarası taşır. alt_review görselin kendisini değil çevresindeki metni okur; görsel göndermek maliyeti kat kat artırır.

## Güvenlik ve kotalar

En büyük risk, sunucunun kullanıcının verdiği adrese gerçek bir tarayıcıyla gitmesidir; bu yüzden her istek gönderilmeden önce adres denetiminden geçer.

| Nokta | Tehdit | Önlem |
|---|---|---|
| Adres | Sunucunun iç ağa ya da bulut yönetim adreslerine istek atması | Yalnızca http ve https, 80 ve 443 portları; alan adı çözülür, özel ve yerel adres aralıkları reddedilir; tarayıcının her isteği yakalanıp çözülen adres yeniden denetlenir; bulut yönetim adresi her durumda engellenir; servis hesabının tek yetkisi veritabanına bağlanmaktır |
| Sayfa | Kötü niyetli sayfanın sunucuyu yorması ya da dışarı çıkması | Yalıtımı konteyner sağlar ve tarayıcı yetkisiz kullanıcıyla çalışır (Chromium'un kendi korumalı alanının Cloud Run'da çalışıp çalışmadığı Dilim 1'de denenir); denetim başına yalıtılmış bağlam; indirme, izin isteği ve iletişim kutuları reddedilir; sayfa başına süre ve boyut sınırı |
| Hedef site | SiteScope'un bir siteyi yormak için kullanılması | robots.txt'e uyum, sayfalar sırayla açılır, site başına 10 dakikada en fazla bir tarama |
| Şifreler | Veritabanı sızıntısı, deneme saldırısı | Argon2 özeti; giriş denemesi sınırı; sıfırlama belirteçleri tek kullanımlık ve süreli |
| Sağlayıcıyla giriş | Oturum ele geçirme, fazla yetki | state doğrulaması; yalnızca kimlik ve e-posta izni; sağlayıcı belirteci saklanmaz |
| Oturum | Çerez hırsızlığı, sahte istek | Sunucu taraflı oturum; HttpOnly, Secure, SameSite çerez; durum değiştiren isteklerde köken denetimi |
| Sonuçlar | Başkasının denetimini silme ya da geçmişini görme | Sonuç sayfası tahmin edilemez kimlikli bağlantıyla açılır; silme, geçmiş ve karşılaştırma yalnızca sahibine açıktır |
| Saklanan veri | Sayfa içeriğinin birikmesi | Sayfa metni saklanmaz; yalnızca puanlar, bulgular ve kısa kod parçaları saklanır |

### Erişim düzeyleri

Sınır hesap başına site sayısına konur; erişimli hesaplarda site sınırı yoktur.

| Hesap | Denetleyebileceği siteler | Denetim başına sayfa | AI |
|---|---|---|---|
| Giriş yapmamış | IP başına saatte 3 denetim | 5 | Yok: yalnızca kod kuralları |
| Standart üye (e-postası doğrulanmış) | Günde en fazla 2, haftada en fazla 4 farklı site; aynı site tekrar denetlenebilir | Formda girilir; en fazla 15 | Var: yalnızca Gemini |
| Erişimli hesap (izin listesi: ekip ve hoca) | Sınırsız; çoklu site karşılaştırması | Formda girilir; sınır yok | Var: Gemini ve Claude, üç model seçeneği |

Genel önlemler:

- AI harcaması: Standart üyede AI yalnızca Gemini'nin ücretsiz kotasıyla çalışır; kota dolunca AI kuralları "uygulanamaz" olur. Claude harcaması yalnızca erişimli hesaplardan gelir.
- Sıra: Tarayıcı aynı anda tek denetim çalıştırır; diğerleri sıraya girer ve sıra numarasını görür. Uzun bir denetim sayfa aralarında sırayı bekleyen kısa denetime bırakır.
- Süre sınırı: sayfa başına 15 saniye çarpı görünüm sayısı; standart üyede en fazla 8 dakika; erişimli hesapta üst sınır yoktur.
- Sağlayıcı tarafı: LLM hesabında 5 dolar ön ödemeli kredi, otomatik yenileme kapalı.

Sayfa sınırları ve süreler başlangıç değerleridir ve ayar dosyasında durur.

## LLM, barındırma ve performans

Gerçek tarayıcı kararı barındırmayı değiştirir: kurulum Google Cloud Run ve Cloud SQL for PostgreSQL'dir; maliyet Google Cloud'un 300 dolarlık deneme kredisinden karşılanır. Fiyat ve sınırlar 29 Kasım 2026'da sağlayıcı sayfalarından alındı.

| Bileşen | Seçim | Maliyet |
|---|---|---|
| Uygulama | Cloud Run: 1 vCPU, 2 GiB bellek, en fazla 1 örnek, işlemcinin sürekli verildiği faturalama modu, istek zaman aşımı 15 dakika | Krediden; kesin tutar kurulumda hesaplanır |
| Veritabanı | Cloud SQL for PostgreSQL: db-f1-micro, 10 GB SSD | Ayda yaklaşık 9–10 dolar; üç ayda yaklaşık 30 dolar, krediden |
| LLM | Gemini ücretsiz katmanı (gemini-3.5-flash-lite); yedek olarak Claude Haiku 5.5 ($0,10 girdi, $0,50 çıktı, 1M token) | Gemini ücretsiz; Claude'a düşen 10 sayfalık denetim yaklaşık 0,01 dolar, 5 dolar ön ödemeyle sınırlı |
| Süre ölçümü | PageSpeed servisi | Ücretsiz |
| E-posta | SMTP üzerinden; başlangıçta bu iş için açılmış bir Gmail hesabı, alan adı alınırsa Resend ya da Brevo |  |

Cloud Run'ın varsayılan modunda işlemci yalnızca açık bir istek varken verilir; kullanıcı sekmeyi kapatırsa denetim durur ve sıradakileri de bekletir. Bu yüzden işlemcinin sürekli verildiği mod seçilir. Bu mod aylık ücretsiz sınıra güvenmez; boşta kalan örnek kapandığı için düşük kullanımda tutar küçüktür.

Cloud Run'ın tasarıma dört etkisi vardır:

- Denetim bağlantıdan bağımsız ilerler. Sekme kapansa da iş sürer; kullanıcı döndüğünde sonucu bulur. Örnek boşta kapanırsa ya da yeni sürüm yayınlanırsa süren denetim yarıda kalır, açılışta işaretlenir ve yeniden başlatılabilir.
- Tek örnek zorunludur. İşler ve tarayıcı bellekte yaşadığı için örnek sayısı 1 ile sınırlanır.
- Veritabanı bağlantı havuzu küçük tutulur. En küçük Cloud SQL örneği az sayıda bağlantı kaldırır; havuz 5 bağlantıyla sınırlanır.
- Değerlendirme döneminde örnek sürekli açık tutulur. En az örnek sayısı 1 yapılır; ilk istekte bekleme olmaz ve boşta kapanma yüzünden denetim yarıda kalmaz.

Deneme hesabının koşulları (kaynak):

- 300 dolar kredi, kayıttan itibaren 90 gün. Kayıtta bir ödeme yöntemi istenir; ücretli hesaba geçilmedikçe para çekilmez.
- Hesap Dilim 1'in sonunda açılır. 90 gün kayıtla başladığı için hesap, tarayıcının Cloud Run'da deneneceği ana kadar açılmaz.
- Deneme bitince kaynaklar durur. Teslim sonrası yayın hedeflenmediği için bu kabul edilmiştir.

Heroku öğrenci kredisi bu tasarıma yetmez: krediyle alınabilen Basic dyno 0,5 GB bellek verir, Chromium ise tek başına bundan fazlasını ister. Kart kullanılamazsa yedek seçenek, kendi yönetilen bir sanal makinedir.

### Model seçimi

İki sağlayıcı adaptörü vardır: varsayılan düzen Gemini'nin ücretsiz katmanını, gemini-3.5-flash-lite modeliyle kullanır ([ADR-0003](adr/0003-gemini-modeli.md)); Claude Haiku 5.5 yalnızca erişimli hesaplarda, yedek ve seçenek olarak çalışır.

| Seçenek | Davranış |
|---|---|
| Otomatik (varsayılan) | Standart üyede yalnızca Gemini; erişimli hesapta önce Gemini, kota hatasında aynı istek Claude Haiku 5.5'e gönderilir |
| Gemini | Yalnızca Gemini; kota dolarsa AI kuralları "uygulanamaz" sayılır |
| Claude | Yalnızca Claude Haiku 5.5; yalnızca erişimli hesaplara açıktır |

- Seçim denetim başlatma formundadır. Otomatik ve Gemini giriş yapmış kullanıcılara, Claude yalnızca erişimli hesaplara sunulur; giriş yapmamış kullanıcıda AI yoktur.
- Kullanılan model sonuçla birlikte kaydedilir. Raporda yazar; farklı modellerle alınan AI puanları trendde işaretlenir.
- Sayfalar gruplanarak gönderilir. Denetim başına 20 yerine 3–4 çağrı yapılır; ücretsiz kotayı korur.
- Ücretsiz katmanın sınırları projeye göre değişir. Değerler AI Studio'dan okunup ayar dosyasına yazılır; Google bunları belgelerinde yayınlamıyor. 23 Aralık 2026'da okunan değerler, gemini-3.5-flash-lite için: dakikada 15 istek, dakikada 250.000 token, günde 500 istek.
- Ücretsiz katmanda gönderilen içerik Google tarafından ürün geliştirmede kullanılabilir. SiteScope yalnızca herkese açık sayfa içeriği gönderdiği için bu kabul edilmiştir.

### Hız hedefleri

10 sayfalık bir denetim için tasarım hedefleri şunlardır; gerçek değerler son dilimde ölçülür.

| An | Hedef |
|---|---|
| İlk sayfanın puanı ekranda | 5–8 saniye |
| Kendi tarayıcımızın kuralları tamam | 40–60 saniye |
| AI sonuçları eklendi | 10–15 saniye daha |
| Önbellekten sonuç | 1 saniyenin altı |
| Uygulama uykudayken ilk istek | 5–10 saniye ek bekleme |

Süre kuralları (C1 ve C2) PageSpeed cevabı geldikçe eklenir; bu çoğu zaman kartın geri kalanından sonra olur. "İki görünüm birden" bütün süreleri ikiye katlar.

Ölçülen değerler ve ölçüm yöntemi [README'nin "Speed" bölümündedir](../README.md#speed): TODO (Y86: yayındaki servis henüz ölçülmedi; değerler gelince bu tabloya ve "Açık konular"daki ilk varsayıma işlenecek).

## İşletim ayrıntıları

Sekiz küçük karar, uygulamanın yayında düzgün davranmasını sağlar.

| Konu | Karar |
|---|---|
| Rapor | PDF, sunucudaki tarayıcının yazdırma özelliğiyle üretilir; ayrı bir PDF kütüphanesi kurulmaz. Rapor HTML'i tarayıcıya doğrudan verilir, bir adrese gidilmez; PDF işleri denetimlerle aynı sıraya girer. Rol 2 bu yeteneği sağlar, Rol 4 kullanır |
| Modele giden metin | Menü ve alt bilgi atılır, ana içerik sayfa başına sınırlanır |
| Sayaçlar | İstek ve kota sayaçları veritabanında tutulur; örnek kapanınca sıfırlanmaz |
| Kayıt | IP başına kayıt sınırı; doğrulanmamış hesap denetim başlatamaz |
| Çoklu site | Karşılaştırmada site başına en fazla 10 sayfa |
| Dil | Arayüz Türkçe; AI çıktısı denetlenen sayfanın dilinde |
| Şema değişiklikleri | Alembic migration'ları |
| İzleme | Yapılandırılmış log; belirteç ve şifreler loglanmaz; /health uç noktası |

## Test ve CI

Testlerin temeli, depoda duran küçük örnek sitelerdir: her biri bilerek tek bir kusur taşır ve testler sırasında yerel bir sunucudan yayınlanır.

| Katman | Nasıl test edilir |
|---|---|
| Kurallar ve puanlama | Kayıtlı PageSnapshot dosyaları: "alternatif metni eksik", "kontrastı düşük", "dizinlemeye kapalı", "karışık içerikli" gibi senaryolar; ağ ve tarayıcı gerekmez |
| Tarayıcı adaptörü | Örnek siteler yerel sunucudan açılır; anlık görüntünün alanları doğrulanır |
| Keşif | Sahte robots.txt ve site haritalarıyla tarama planı |
| Adres güvenliği | İç ağ adresleri, yönlendirme zincirleri ve alışılmadık adres yazımları |
| Hesaplar | Kayıt, doğrulama, sıfırlama, sağlayıcıyla girişte hesap birleştirme |
| LLM | MockClient; geçersiz çıktı ve erişilemezlik senaryoları |
| Uçtan uca | Komut satırı aracıyla örnek sitede tam denetim |

CI her PR'da biçim denetimi, testler ve kapsam eşiğini çalıştırır; ücretli AI çağrısı yapmaz ve gerçek sitelere istek atmaz.

AI kalitesi ayrı ölçülür: 50 paragraf ve 50 alternatif metin elle puanlanır, model aynı örnekleri puanlar ve uyum oranı hesaplanır. Hedef tam uyumda en az %70'tır.

## Beş rol

Roller mimarinin katmanlarını izler: her rol bir katmanın kodunu, testlerini ve belgesini üstlenir.

| Rol | Sahip olduğu modüller | Teslimatlar |
|---|---|---|
| 1. Çekirdek ve orkestrasyon (takım lideri: Duhan Kaan Şenol) | core/models.py, core/scoring.py, app/pipeline.py, app/jobs.py, web/api.py, web/events.py, adapters/storage/, main.py, cli.py, app/quotas.py, ports/ (llm.py dışında) | Veri modeli ve arayüz tanımları, denetim hattı, iş sırası ve SSE, depolama ve önbellek, karar kayıtları, sürüm etiketleri |
| 2. Sayfa toplama ve tarama (Hüseyin Tutak) | adapters/browser/, adapters/http/, adapters/perflab/, core/crawl.py, core/urlguard.py, tests/fixtures/sites/ | Tarayıcı adaptörü ve anlık görüntü, axe-core entegrasyonu, keşif ve tarama planı, adres güvenliği, bağlantı kontrolü, örnek siteler, CI hattı |
| 3. Kurallar ve profiller (Yılmaz Şanlı) | core/rules/ (21 kod kuralı), core/profile.py, profiles/ | A, B, C ve D kategorileri ile E3 ve E5; eşikler ve varsayılan profil; her kuralın hesap açıklaması |
| 4. AI ve rapor (Melih Adıgüzel) | ports/llm.py, adapters/llm/, app/tasks/, core/rules/ (E1, E2, E4), adapters/report/, eval/ | LLMClient ve beş adaptör (Gemini, Claude, yedekleme, mock, kapalı), üç AI görevi, düzeltme planı, PDF ve Markdown rapor, referans seti ve uyum raporu, AI kota ve harcama takibi |
| 5. Hesaplar ve arayüz (Mürsel Debbağ) | web/auth.py, adapters/mail/, web/pages.py, web/templates/, web/static/, README.md | Üç giriş yöntemi, e-posta doğrulama ve şifre sıfırlama, hesap ve kota ekranları, denetim seçenekleri formu, Dashboard, sayfa ayrıntısı, trend ve karşılaştırma sayfaları, README |

Roller arası teslim noktaları:

| Veren | Alan | Teslim edilen |
|---|---|---|
| Rol 1 | Herkes | core/models.py ve ports/ içindeki tanımlar; ilk hafta sabitlenir |
| Rol 2 | Rol 3, Rol 4 | PageSnapshot ve SiteSnapshot; örnek kayıtlı anlık görüntüler ilk hafta verilir |
| Rol 3, Rol 4 | Rol 1 | RuleResult döndüren kurallar |
| Rol 1 | Rol 5 | AuditResult JSON'u ve SSE olayları; örnek bir JSON dosyası ilk hafta verilir |
| Rol 5 | Rol 1 | Oturumdaki kullanıcı ve erişim düzeyi; kota kontrolü bunu kullanır |

Her rolün savunmada açıklayabilmesi gereken soru:

- Rol 1: Bir denetim isteği sonuca hangi adımlardan geçer ve bir sayfa açılamazsa ne olur?
- Rol 2: Sunucu kullanıcının verdiği adrese giderken iç ağa ulaşması nasıl engellenir?
- Rol 3: Bir kuralın ölçtüğü değer puana nasıl çevrilir ve sayfa puanları site puanına nasıl birleşir?
- Rol 4: Modelin değerlendirmesinin doğruluğu nasıl ölçüldü ve sayfa içeriği modeli neden yönlendiremez?
- Rol 5: Üç giriş yöntemi tek hesapta nasıl birleşir ve şifreler nasıl saklanır?

## Yapım sırası

Yapım sekiz dikey dilimle ilerler; her dilimin sonunda uçtan uca çalışan bir ürün vardır ve sürüm etiketi atılır.

| Dilim | Sonunda çalışan | Rol 1 | Rol 2 | Rol 3 | Rol 4 | Rol 5 |
|---|---|---|---|---|---|---|
| 0. İnce hat | Komut satırından tek sayfa, iki kuralla | Veri modeli, arayüzler, hat iskeleti, CLI | Düz HTTP ile sayfa indirme, adres güvenliği, CI | B1 ve D1, profil yükleme | LLMClient tanımı, OffClient | Sonuç sayfası iskeleti |
| 1. Tarayıcı ve tarama | Çok sayfalı toplama, erişilebilirlik bulgularıyla | Sayfa ve site kapsamının hatta işlenmesi, Cloud Run'da ilk deneme | Playwright adaptörü, axe-core, keşif, tarama planı | A kategorisi | MockClient, prompt taslakları | Sayfa listesi görünümü |
| 2. Kod kuralları | AI'siz modda tam kapsamlı kart (en yüksek 85) | Puanlama, sayfadan siteye birleştirme | PageSpeed adaptörü, kaynak listesi, bağlantı kontrolü | B, C, D kategorileri, E3 ve E5 | Referans seti toplama | Puan kartı, kategori ve sayfa ayrıntısı |
| 3. İşler ve kalıcılık | Web'den denetim, aşamalı sonuç, önbellek | İş sırası, SSE, depolama; kapsam ve görünümün hatta ve önbellekte işlenmesi | Zaman aşımı ve yeniden deneme | Eşik ayarı | Maliyet sütunları | Canlı ilerleme arayüzü; kapsam ve görünüm seçimi, iki görünümün yan yana gösterimi |
| 4. Hesaplar ve kotalar | Üç yöntemle giriş, erişim düzeyleri | Kota kontrolü, yetkilendirme | Hesaba göre sayfa sınırı | Güvenlik testlerine destek | AI bütçesi | Kayıt, giriş, doğrulama, sıfırlama, hesap sayfası |
| 5. AI | 100 puanlık tam kart ve düzeltme planı | AI adımlarının hatta bağlanması | Sayfa metninin ayıklanması | Kapsam seçiminde kural süzme testleri | Gemini, Claude ve yedekleme adaptörleri, üç görev | Düzeltme planı görünümü, model seçimi |
| 6. Çıktılar | Rapor, trend, çoklu site karşılaştırması | Toplu çalıştırma uç noktaları | Çoklu sitede sıra yönetimi | Trend için kural özeti | PDF ve Markdown rapor | Trend ve karşılaştırma sayfaları |
| 7. Yayın | İnternette çalışan, ölçülmüş sürüm | Cloud Run ve Cloud SQL kurulumu, son sürüm | Bellek ve süre ölçümü | Eşiklerin gerçek sitelerle kalibrasyonu | Uyum raporu | README, ekran görüntüleri |

Dilim 0 düz HTTP ile başlar, çünkü tarayıcı en riskli parçadır ve geri kalanın ona takılmaması gerekir. Tarayıcının 2 GB bellekte sorunsuz çalıştığı, Dilim 1 biter bitmez Cloud Run'da denenmelidir; sorun çıkarsa barındırma kararı erken değiştirilebilir.

## Açık konular

Karar bekleyen konu kalmadı; dört teknik varsayım denenerek doğrulanacak.

Kotalar, model seçimi, e-posta servisi ve rol dağılımı karara bağlandı ve ilgili bölümlere işlendi.

Denenerek doğrulanacak varsayımlar:

- ☐ Chromium 2 GiB bellekli Cloud Run örneğinde 10 sayfalık denetimi sorunsuz tamamlıyor mu? (Dilim 1)
- ☐ PageSpeed servisi aynı adrese art arda üç istekte üç ayrı ölçüm yapıyor mu, yoksa aynı sonucu mu döndürüyor? (Dilim 2)
- ☑ Gemini ücretsiz katmanının projemizdeki gerçek sınırları kaç? 23 Aralık 2026'da AI Studio'dan okundu: gemini-3.5-flash-lite için dakikada 15 istek, dakikada 250.000 token, günde 500 istek ([ADR-0003](adr/0003-gemini-modeli.md)).
- ☐ İşlemcinin sürekli verildiği modun aylık tutarı ne kadar? (kurulumda hesaplanacak)
