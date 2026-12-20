# Sunumda denetlenecek siteler

Sunumda canlı denetlenecek sitelerin listesi ve her birinin neden seçildiği. Akış: [script.md](script.md).

**Durum: liste henüz seçilmedi, hiçbir site yayındaki sürümle denenmedi.** Aşağıdaki tablo ekip siteleri seçip
denedikçe doldurulur. Denenmemiş site "denendi" diye yazılmaz; denenmeyen satır `TODO` olarak kalır.

## Seçim ölçütleri

| Ölçüt | Neden |
|---|---|
| Bot koruması yok | Doğrulama sayfası gösteren site puanlanmaz; denetim "bu site otomatik denetime izin vermiyor" açıklamasıyla durur ([mimari belge, "Sayfa anlık görüntüsü"](../architecture.md#sayfa-anlık-görüntüsü)) |
| robots.txt taramaya izin veriyor | Yasaklanan sayfalar denetlenmez; hiç izinli sayfa yoksa denetim açıklamayla durur |
| En az 5 iç sayfa keşfedilebiliyor | Canlı ilerleme ve sayfa puanlarının tek tek gelişi ancak çok sayfalı sitede görünür |
| Sayfalar 15 saniyenin altında açılıyor | Yanıt vermeyen sayfa atlanır; sunumda bekleme olmamalı |
| Giriş gerektirmiyor | Giriş arkasındaki sayfalar denetlenmez |
| İçerik Türkçe ya da İngilizce düz metin içeriyor | Yapay zekâ kuralları (E1, E2, E4) ve düzeltme planı için okunacak metin gerekir |
| Site sahibine yük olmuyor | Site başına 10 dakikada en fazla bir tarama yapılır; sunum günü aynı site art arda taranmaz |

Listede birbirini tamamlayan üç tür site olmalı: puanı yüksek çıkan bir site, belirgin erişilebilirlik ya da
güvenlik başlığı eksiği olan bir site ve yapay zekâ kurallarının anlamlı sonuç verdiği, metni bol bir site.

## Site listesi

| # | Adres | Sunumdaki rolü | Neden seçildi | Bot koruması yok, robots.txt izinli | Yayındaki sürümle denendi (tarih, deneyen) | Sonuç (puan, süre, sorun) |
|---|---|---|---|---|---|---|
| 1 | TODO (Y91: ekip seçer) | Ana gösterim: ziyaretçi olarak 5 sayfalık denetim | TODO | TODO | TODO | TODO |
| 2 | TODO (Y91: ekip seçer) | Üye gösterimi: yapay zekâ kuralları ve düzeltme planı | TODO | TODO | TODO | TODO |
| 3 | TODO (Y91: ekip seçer) | Karşılaştırma: belirgin eksikleri olan site | TODO | TODO | TODO | TODO |
| 4 | TODO (Y91: ekip seçer) | Yedek: ana site açılmazsa | TODO | TODO | TODO | TODO |

## Bir site nasıl denenir

1. Adres yayındaki servisin formuna yazılır (servis adresi: [deploy/cloudrun.md](../../deploy/cloudrun.md), "Yayındaki servis").
2. Sunumda kullanılacak seçeneklerle (kapsam, görünüm, sayfa sayısı, hesap türü) denetim başlatılır.
3. Denetim hatasız bitiyorsa, hiçbir sayfa atlanmıyorsa ve puan kartı açılıyorsa satır doldurulur: tarih, deneyen,
   toplam puan, denetimin süresi ve görülen sorun. Değerler ekrandan okunur, tahmin yazılmaz.
4. Denetim "otomatik denetime izin vermiyor" ya da robots.txt açıklamasıyla durursa site listeden çıkarılır.
5. Son deneme sunumdan bir gün önce tekrarlanır; site o arada koruma eklemiş ya da değişmiş olabilir.

## Yerel yedek

İnternet ya da yayındaki servis çalışmazsa gösterim depodaki örnek siteyle yapılır: `tests/fixtures/sites/multipage`
(5 sayfa) ve `tests/fixtures/sites/flawed` (bilerek kusurlu). README'deki ekran görüntüleri bu siteyle alınmıştır.
Yerel adrese denetim yalnızca yerelde çalışan uygulamada ve `SITESCOPE_ALLOW_PRIVATE_HOSTS=true` ayarıyla yapılır;
yayındaki servis yerel adresleri reddeder. Yedek planın tamamı: [script.md, "Yedek plan"](script.md#yedek-plan).
