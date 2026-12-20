# Kural eşikleri: ilk ayar

Kural eşikleri `sitescope/profiles/default.yaml` dosyasında durur; başlangıç değerleri
[mimari belgenin](architecture.md) "Kural parametreleri" tablosundan gelir. Bu belge, eşiklerin örnek
sitelerle ilk kez gözden geçirilmesinin kaydıdır.

## Sonuç

**Hiçbir eşik değiştirilmedi.** Örnek sitelerde eşiğinden kaynaklanan mantıksız bir sonuç görülmedi.

| Kural | Parametre | Eski değer | Yeni değer | Gerekçe | Hangi örnekle görüldü |
|---|---|---|---|---|---|
| – | – | – | – | Değişiklik yok | – |

Neden değişiklik yok:

- Kusursuz sitelerde (`good`, `multipage`) eşikli kuralların hepsi tam puan verdi; tek istisna C5'tir ve
  nedeni eşik değil, yerel sunucudur (aşağıda).
- Kusurlu sitede (`flawed`) puan kaybeden kurallar tam olarak sitenin bilerek taşıdığı beş kusura denk
  geldi; başka bir kuralda kayıp çıkmadı.
- Örnek siteler küçüktür (sayfa başına 1 görsel, 4–8 bağlantı metni, 3 istek). Bu kadar az veriyle bir eşiği
  oynatmak, onu örnek siteye uydurmak olur. Eşiklerin gerçek sitelerle ayarı ayrı bir iştir:
  `TODO (Y87: eşiklerin gerçek sitelerle kalibrasyonu)`.

## Nasıl bakıldı

- Üç örnek site (`tests/fixtures/sites/` altındaki `good`, `flawed`, `multipage`) yerel sunucudan yayınlandı ve
  gerçek Chromium ile, mobil ve masaüstü görünümde, bütün kategorilerle denetlendi (9 Aralık 2026).
- Kayıtlı anlık görüntüler (`tests/fixtures/snapshots/`) üzerinde kayıtlı bütün kod kuralları çalıştırıldı.
  Bu kayıtlarda erişilebilirlik taraması, kaynak listesi ve çerezler yoktur; A1–A5, C3–C5 ve D3 orada
  "uygulanamaz" döner. Bu kurallar için canlı denetimin sonuçlarına bakıldı.
- Mobil ve masaüstü denetimleri aynı oranları verdi.

## Örnek sitelerde görülenler

Eşikli kuralların başlangıç sayfasındaki sonuçları:

| Kural | Site | Ölçülen | Oran | Değerlendirme |
|---|---|---|---|---|
| A1 | `flawed` | 1 öğeden 1'inde alternatif metin yok (%0) | 0,00 | Beklenen: sayfadaki tek görsel kusurlu |
| A1 | `good` | 1 öğeden 0'ı kusurlu (%100) | 1,00 | Beklenen |
| A2 | `flawed` | 9 metin öğesinden 1'inde kontrast yetersiz (%89) | 0,63 | Makul: tek kusur puanın üçte birini götürüyor, sıfırlamıyor |
| A2 | `good` | 9 metin öğesinden 0'ı kusurlu | 1,00 | Beklenen |
| B1 | `flawed` | Başlık 95 karakter (10–60), açıklama yok (50–160) | 0,00 | Beklenen: iki madde de sağlanmıyor |
| B1 | `good` | Başlık 40, açıklama 106 karakter | 1,00 | Beklenen |
| B2 | hepsi | Denetlenen iç bağlantıların (2 ya da 5) hiçbiri kırık değil (%0) | 1,00 | Beklenen |
| C3 | hepsi | 3 istek, 3,1–3,6 kB | 1,00 | Beklenen; eşiklerin (1,5 MB, 50 istek) çok altında |
| C4 | hepsi | 1 görselden 0'ı kusurlu | 1,00 | Beklenen |
| C5 | hepsi | Statik dosyaların hiçbiri uygun değil (%0) | 0,00 | Eşik sorunu değil; aşağıya bakın |
| D5 | hepsi | Sürüm açıklayan 0 başlık | 1,00 | Beklenen |
| E3 | hepsi | 4–8 bağlantı metninden 0'ı kusurlu | 1,00 | Beklenen |

Ölçülemeyenler (eşikleri bu sitelerle sınanamadı):

| Kural | Neden |
|---|---|
| A3 | Örnek sitelerde form alanı yok |
| B4 (dokunma hedefleri) | Tarayıcı hedef boyutlarını ve taşmayı artık ölçüyor, ama kayıtlı anlık görüntüler bu ölçümden önce alındı ve yenilenmedi |
| C1, C2 | Yerel adresler PageSpeed ile ölçülemez. Tarayıcının yerel süreleri yalnızca bilgidir, eşik için kullanılmaz. Eşikler Google'ın yayımladığı sınırlardır |
| D3 | Örnek siteler çerez kullanmıyor |
| D4 | Yerel sunucu düz HTTP ile yayın yapar; kural yalnızca HTTPS sayfalarda ölçülür |
| E1, E2, E4 | AI kuralları; kod kuralı olarak kayıtlı değiller |

Madde sayan kuralların (A4, A5, B3, D1, D2, E5) eşiği yoktur; bu ayarın konusu değildir.

### C5 kusursuz sitede neden sıfır

`good` sitesi `Cache-Control: public, max-age=3600` gönderir, yani önbellek koşulu sağlanır. Ama yerel test
sunucusu yanıtları sıkıştırmaz; sayfanın iki statik dosyası (`style.css`, `logo.svg`) metin biçimindedir ve
sıkıştırılmadan geldiği için ikisi de kusurlu sayılır. Bu, örnek sitenin belgelenmiş bir sınırıdır
(`tests/fixtures/sites/good/README.md`). `zero_ratio` hangi değere çekilirse çekilsin %0 uygunluk sıfır puan
verir; eşik değiştirmek sonucu düzeltmez.

## Uç durumlar: az öğeli sayfalar

Oran kuralları küçük sayılarda sert davranır; çünkü tek bir kusur büyük bir yüzde eder. Örnek sitelerdeki öğe
sayılarıyla, tek kusurun bugünkü eşiklerle vereceği oran (oran = (doğru oranı − sıfır eşiği) / (tam eşiği − sıfır eşiği)):

| Kural | Sıfır eşiği | Durum | Doğru oranı | Oran |
|---|---|---|---|---|
| A1 | %50 | 2 görselden 1'i kusurlu | %50 | 0,00 |
| A1 | %50 | 3 görselden 1'i kusurlu | %67 | 0,33 |
| A2 | %70 | 9 metin öğesinden 1'i kusurlu (`flawed`, ölçüldü) | %89 | 0,63 |
| E3 | %70 | 4 bağlantı metninden 1'i belirsiz (`good` ana sayfasının sayısı) | %75 | 0,17 |
| E3 | %70 | 7 bağlantı metninden 1'i belirsiz (`multipage` ana sayfasının sayısı) | %86 | 0,52 |
| B2 | %10 kırık | 5 iç bağlantıdan 1'i kırık (`multipage`'in sayısı) | %20 kırık | 0,00 (yalnızca beşinci madde) |
| D4 | 3 ihlal | 1 ihlal | – | 0,67 |
| D5 | 2 başlık | 1 başlık | – | 0,50 |

Bu sonuçlar serttir ama tutarsız değildir: az bağlantılı bir sayfada dört bağlantıdan birinin "tıklayın" olması
gerçekten yüksek bir kusur oranıdır, ve B2'de kırık bağlantı beş maddeden yalnızca biridir. Bunları yumuşatmak
için elde gerçek bir site ölçümü yok; karar gerçek sitelerle yapılacak ayara bırakıldı
(`TODO (Y87: az öğeli sayfalarda oran eşiklerinin gerçek sitelerdeki dağılımı)`).

## Testler

Eşik değişmediği için kural testlerinde güncellenecek bir beklenti yoktur. Profildeki her sayısal eşiğin
kuralın sonucunu değiştirdiğini `tests/unit/rules/test_explanations.py` denetler; bir eşik değiştiğinde aynı
commit'te bu belgeye bir satır eklenir.

## Gerçek sitelerle kalibrasyon

**Durum: yapılmadı.** Site listesi henüz seçilmedi ve hiçbir gerçek site denetlenmedi; bu yüzden
`sitescope/profiles/default.yaml` içindeki hiçbir eşik değişmedi. Aşağıdaki tablolar ölçümle doldurulacak.

### Nasıl çalıştırılır

1. `eval/calibration/sites.txt` dosyasına en az 10 site yazılır: satır başına bir adres, `#` ile başlayan satır
   yorumdur. Siteler bot koruması olmayan ve robots.txt'i izin veren sitelerden seçilir.
2. Önce `bash eval/calibration/check.sh` çalıştırılır; betiği sahte bir denetimle, ağa çıkmadan sınar ve `ok` yazar.
3. `bash eval/calibration/run.sh` her site için `sitescope audit <adres> --pages 5 --json` çalıştırır ve sonucu
   `eval/calibration/results/<site>.json` dosyasına yazar. Başarısız denetimin hata çıktısı `<site>.err` olur.
4. Siteler sırayla denetlenir; ikisi arasında 30 saniye beklenir. Sayfa sayısı `CALIBRATION_PAGES`, bekleme
   `CALIBRATION_DELAY` ortam değişkeniyle değişir. Bu iki varsayılan ölçüm değil, seçimdir.

### Denetlenen siteler

| # | Site | Tarih | Sayfa | Puan | Mantıksız görünen kural |
|---|---|---|---|---|---|
| 1–10 | TODO (Y87: site listesi) | TODO | TODO | TODO | TODO |

### Eşik önerileri

| Kural | Parametre | Eski değer | Önerilen değer | Gerekçe | Hangi sitelerde görüldü | Onay |
|---|---|---|---|---|---|---|
| TODO (Y87: mantıksız puan veren eşikler) | TODO | TODO | TODO | TODO | TODO | TODO |

Bakılacaklar:

- Yukarıdaki "Uç durumlar" tablosundaki oran kurallarının (A1, A2, E3, B2) gerçek sitelerdeki dağılımı.
- Örnek sitelerle sınanamayan eşikler: A3, B4 (dokunma hedefleri), C1, C2, D3, D4.
- Bir eşik değişirse aynı commit'te profil, bu tablo ve kural testlerindeki beklentiler birlikte güncellenir.
