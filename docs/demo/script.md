# Sunum akışı

SiteScope sunumunun dakika dakika akışı, her üyenin anlatacağı bölüm ve rol sorusunun cevabı.
Denetlenecek siteler: [sites.md](sites.md).

**Durum: taslak; ekip provası henüz yapılmadı.** Provada aksayan adımlar bu belgeye işlenir.

| Alan | Değer |
|---|---|
| Sunum tarihi ve saati | TODO (Y91: dersin sunum takviminden) |
| Verilen süre | TODO (Y91: hocadan öğrenilecek). Aşağıdaki akış 15 dakika sunum + sorular varsayımıyla yazıldı; süre farklıysa bölümler oranla kısaltılır |
| Yayındaki servis adresi | TODO (Y84: [deploy/cloudrun.md](../../deploy/cloudrun.md), "Yayındaki servis") |
| Prova tarihi ve katılanlar | TODO (Y91: prova yapılınca) |
| Provada ölçülen toplam süre | TODO (Y91: prova yapılınca) |

## Sunumdan önce

| Ne zaman | Adım | Sorumlu |
|---|---|---|
| Bir gün önce | [sites.md](sites.md) listesindeki her site yayındaki sürümle yeniden denenir | Duhan |
| Bir gün önce | Standart üye ve erişimli hesapla giriş denenir (e-posta, GitHub, Google) | Mürsel |
| Bir gün önce | Yerel yedek kurulur ve örnek siteyle bir denetim çalıştırılır (bkz. [Yedek plan](#yedek-plan)) | Hüseyin |
| 30–60 dakika önce | Üye gösterimi sitesi (2 numara) bir kez denetlenir; sonuç 1 saat önbellekte kalır ve trend sayfasında bir nokta oluşur | Melih |
| 30–60 dakika önce | Ana gösterim sitesi (1 numara) **denetlenmez**: site başına 10 dakikada en fazla bir tarama yapılır ve canlı ilerleme ancak önbellekte sonuç yokken görünür | Duhan |
| Hemen önce | Sekmeler açılır: ana sayfa (çıkış yapılmış), giriş sayfası, önceki bir denetimin puan kartı, depo sayfası | Mürsel |

## Akış

Ekranı tek kişi kullanır (Mürsel); anlatan kişi değiştikçe bilgisayar değişmez.

| Dakika | Anlatan | Ne anlatılır | Ekranda |
|---|---|---|---|
| 0:00–1:00 | Duhan | Sorun ve amaç: bir adres verilir, kanıtlı 100 puanlık kart ve düzeltme önerileri çıkar. Üç fikir: sayfa bir kez toplanır, her ölçüm bir kuraldır, çekirdek bir kütüphanedir | README başı, ana sayfa |
| 1:00–2:30 | Mürsel | Ziyaretçi olarak denetim başlatma: adres, kapsam, görünüm, sayfa sayısı. Ziyaretçinin sınırı (5 sayfa, yapay zekâ yok) | Form, 1 numaralı site, **Denetimi başlat** |
| 2:30–4:30 | Duhan | Denetim sürerken hat: istek, keşif, toplama, sayfa kuralları, site kuralları, AI, kayıt. Sayfa puanları toplandıkça gelir (SSE); tek tarayıcı, sıra, önbellek. **Rol 1 sorusu** | Canlı ilerleme sayfası |
| 4:30–6:00 | Hüseyin | Sayfa nasıl toplanır: gerçek Chromium, axe-core, robots.txt ve tarama planı, nezaket kuralları. Adres güvenliği. **Rol 2 sorusu** | İlerleme sayfası; ardından formda yerel bir adres denenir ve reddedildiği gösterilir |
| 6:00–8:00 | Yılmaz | Puan kartı: 5 kategori, 24 kural. Bir kuralın açıklaması (ölçülen değer, eşik, puan), bulgunun kanıtı, "uygulanamaz" kuralın en yüksek puandan düşmesi. **Rol 3 sorusu** | Puan kartı, kategori ayrıntısı, sayfa ayrıntısı |
| 8:00–9:30 | Mürsel | Hesaplar: üç giriş yöntemi, e-posta doğrulama, hesap ve kota ekranı. **Rol 5 sorusu** | Giriş sayfası, giriş, hesap sayfası |
| 9:30–12:00 | Melih | Üye olarak sonuç: E1, E2, E4 ve düzeltme planı; model seçimi ve yedekleme; PDF ve Markdown rapor; uyum ölçümü. **Rol 4 sorusu** | 2 numaralı sitenin önbellekteki sonucu, düzeltme planı, `report.pdf` |
| 12:00–13:30 | Mürsel, Duhan | Trend ve çoklu site karşılaştırması (erişimli hesap); komut satırı aracı aynı çekirdeği kullanır | `/sites/<alan adı>`, karşılaştırma sayfası; terminalde `sitescope audit` |
| 13:30–15:00 | Duhan | Yayın (Cloud Run, Cloud SQL), testler ve CI, bilinen sınırlar, sekiz dilimlik yapım sırası | README "Yöntem ve sınırlar", depo sayfası |
| Sonrası | Hepsi | Sorular: her üye kendi rolünün sorusunu yanıtlar | – |

Söylenmeyecek şeyler: ölçülmemiş hız, bellek, maliyet ve uyum oranı. Bu değerler README'de `TODO` ise sunumda da
"henüz ölçülmedi" denir; README'nin [Sınırlar](../../README.md#sınırlar) bölümünde yazan eksikler sorulursa olduğu gibi anlatılır.

## Rol soruları ve cevapları

Sorular [mimari belgenin "Beş rol"](../architecture.md#beş-rol) bölümündendir. Cevaplar özet; ayrıntı ilgili bölümde ve üye kartlarında.

| Rol | Üye | Soru | Cevabın özeti | Ayrıntı |
|---|---|---|---|---|
| 1 | Duhan Kaan Şenol | Bir denetim isteği sonuca hangi adımlardan geçer ve bir sayfa açılamazsa ne olur? | Yedi adım: istek (adres normalleştirme, güvenlik denetimi, kota, 1 saatlik önbellek), keşif (robots.txt, site haritası, tarama planı), toplama (sayfalar sırayla), sayfa kuralları (sayfa biter bitmez), site kuralları, AI, kayıt. Başlangıç sayfası açılamazsa denetim başarısız olur ve neden bildirilir; bir alt sayfa açılamaz ya da 15 saniyede hiç yanıt vermezse o sayfa atlanır, raporda belirtilir, diğerleri sürer. Tek kural hata verirse "hata" olarak işaretlenir ve ağırlığı en yüksek puandan düşülür | [Denetim akışı](../architecture.md#denetim-akışı), [kart](../team/duhan.md) |
| 2 | Hüseyin Tutak | Sunucu kullanıcının verdiği adrese giderken iç ağa ulaşması nasıl engellenir? | Yalnızca http ve https, 80 ve 443 portları. Alan adı çözülür; özel ve yerel adres aralıkları reddedilir. Tarayıcının her isteği (yönlendirmeler ve alt kaynaklar dahil) yakalanır ve çözülen adres yeniden denetlenir. Bulut yönetim adresi her durumda, test ayarı açıkken bile engellenir. Servis hesabının tek yetkisi veritabanına bağlanmaktır | [Güvenlik ve kotalar](../architecture.md#güvenlik-ve-kotalar), [kart](../team/huseyin.md) |
| 3 | Yılmaz Şanlı | Bir kuralın ölçtüğü değer puana nasıl çevrilir ve sayfa puanları site puanına nasıl birleşir? | Kural ölçtüğü değeri profildeki eşiklerle 0–1 arası bir orana çevirir; puan = oran × ağırlık. Sayfa kuralları her sayfada ayrı çalışır; kuralın site oranı sayfa oranlarının ortalamasıdır ve başlangıç sayfası iki kat ağırlıklıdır. Site kuralları bir kez çalışır. "Uygulanamaz" kural sıfır sayılmaz, ağırlığı en yüksek puandan düşülür. Eşikler ve ağırlıklar profil dosyasındadır; her kural hesabını açıklamasında gösterir | [Puanlama](../architecture.md#puanlama), [eşikler](../thresholds.md), [kart](../team/yilmaz.md) |
| 4 | Melih Adıgüzel | Modelin değerlendirmesinin doğruluğu nasıl ölçüldü ve sayfa içeriği modeli neden yönlendiremez? | Yöntem: 50 paragraf ve 50 alternatif metin elle puanlanır, model aynı örnekleri puanlar, uyum oranı hesaplanır; hedef tam uyumda en az %70. Ölçülen oranlar: TODO (Y88: rapordaki tablo dolunca buraya değil, sunumda rapordan okunur). Sayfa içeriği modele güvenilmeyen veri olarak etiketlenerek gider ve içindeki talimatlar yok sayılır; çıktı şemaya (Pydantic modeli) göre doğrulanır, şemaya uymayan çıktı bir kez yeniden denenir, olmazsa AI kuralları "uygulanamaz" olur | [AI görevleri](../architecture.md#ai-görevleri), [uyum raporu](../../eval/REPORT.md), [kart](../team/melih.md) |
| 5 | Mürsel Debbağ | Üç giriş yöntemi tek hesapta nasıl birleşir ve şifreler nasıl saklanır? | Hesabın anahtarı e-posta adresidir: GitHub ya da Google'dan gelen doğrulanmış e-posta mevcut bir kullanıcıyla eşleşirse yeni hesap açılmaz, kimlik o hesaba bağlanır. Şifreler Argon2id özeti olarak saklanır, düz metin tutulmaz; giriş denemesi sınırı vardır, sıfırlama belirteçleri tek kullanımlık ve sürelidir. Sağlayıcı belirteci saklanmaz; oturum sunucu taraflıdır | [Güvenlik ve kotalar](../architecture.md#güvenlik-ve-kotalar), [kart](../team/mursel.md) |

## Yedek plan

Sunumda bir site açılmazsa ya da servis yanıt vermezse sırayla:

| Durum | Yapılacak |
|---|---|
| Ana site açılmıyor ya da denetim açıklamayla duruyor | Durma nedeni ekranda okunur (bu da bir özelliktir: bot koruması ve robots.txt tanınır), sonra listedeki yedek siteye (4 numara) geçilir |
| Denetim beklenenden uzun sürüyor | Beklenmez; sunumdan önce alınmış önbellekteki sonuca (2 numaralı site) geçilir ve anlatım oradan sürer |
| Tarayıcı meşgul, denetim sırada bekliyor | Sıra numarası gösterilir ve iş sırası anlatılır; önceden açılmış puan kartı sekmesine geçilir |
| Yapay zekâ yanıt vermiyor ya da kota doldu | E1, E2 ve E4 "uygulanamaz" görünür; kartın AI'siz de üretildiği gösterilir, düzeltme planı önceki denetimin sonucundan anlatılır |
| Yayındaki servis açılmıyor | Yerel yedeğe geçilir: uygulama sunum bilgisayarında çalışır, depodaki örnek site denetlenir |
| İnternet yok | Yerel yedek; o da çalışmazsa README'deki ekran görüntüleri ve önceden indirilmiş PDF rapor üzerinden anlatılır |

Yerel yedeğin kurulumu (sunumdan bir gün önce, sunum bilgisayarında):

```bash
uv sync --locked
uv run playwright install chromium
cp .env.example .env            # SITESCOPE_ALLOW_PRIVATE_HOSTS=true eklenir
uv run alembic upgrade head
python -m http.server 8001 --directory tests/fixtures/sites/multipage   # ayrı terminalde
uv run uvicorn sitescope.main:build_app --factory --port 8000
```

Ardından `http://localhost:8000` formundan `http://localhost:8001/` denetlenir. `http.server` örnek sitenin
`headers.json` dosyasındaki yanıt başlıklarını göndermez; güvenlik başlığı kuralları bu yüzden testlerdekinden farklı
sonuç verebilir. Bu komutlar provada bir kez denenmeden yedek hazır sayılmaz.

## Prova

| Madde | Durum |
|---|---|
| Akış bot koruması olmayan sitelerle baştan sona denendi | TODO (Y91: prova yapılınca tarih ve katılanlar) |
| Her bölüm kendi süresine sığdı | TODO (Y91: provada ölçülen süreler) |
| Her üye rol sorusunu belgeye bakmadan yanıtladı | TODO (Y91) |
| Yedek planın her satırı bir kez denendi | TODO (Y91) |
| Aksayan adımlar ve yapılan düzeltmeler | TODO (Y91: prova notları) |
