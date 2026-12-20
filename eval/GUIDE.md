# Referans seti puanlama kılavuzu

Referans seti, modelin değerlendirmesini insan değerlendirmesiyle karşılaştırmak için kullanılır:
50 paragraf ve 50 alternatif metin iki kişi tarafından **birbirinden bağımsız** puanlanır, sonra
uzlaşılır. Ölçütler modele verilen talimatlardaki ölçütlerle aynıdır; böylece insan puanı ile model
puanı doğrudan karşılaştırılabilir.

Dosyalar ve alanlar için: [reference/README.md](reference/README.md).

## Paragraflar: okunabilirlik (0–3)

Yalnızca metnin ne kadar kolay okunduğunu puanla; konunun doğruluğunu, önemini ya da üslubun
hoşuna gidip gitmediğini değil. Genel bir okuru düşün, konunun uzmanını değil.

| Puan | Anlamı |
|---|---|
| 3 | Açık, kısa cümleler; genel bir okur tek okumada anlar. |
| 2 | Çoğunlukla açık; birkaç uzun ya da ağır cümle var. |
| 1 | Takip etmesi zor; çok sayıda uzun cümle, jargon ya da belirsiz ifade. |
| 0 | Anlaşılmıyor ya da anlamlı bir metin yok. |

Örnekler (bu kılavuz için yazıldı; referans setinde yer almaz ve kimse tarafından puanlanmış kayıt değildir):

| Metin | Puan | Neden |
|---|---|---|
| "Kütüphane hafta içi 09.00'da açılır. Üye olmak için kimliğinizle danışmaya gelmeniz yeterlidir." | 3 | İki kısa cümle, tek okumada anlaşılıyor. |
| "Kütüphane hafta içi 09.00'da açılır; üyelik için kimlikle danışmaya gelinmesi yeterli olup, üyelik işleminin tamamlanmasının ardından ödünç alma hakkı aynı gün içinde tanımlanır." | 2 | Anlaşılıyor ama tek cümleye çok şey sığdırılmış. |
| "Üyelik tesisine müteakip ödünç verme prosedürünün işletilmesine ilişkin usul ve esasların, ilgili yönerge hükümleri çerçevesinde ve birim amirliğince uygun görülecek takvim dâhilinde uygulanması öngörülmektedir." | 1 | Uzun, edilgen, jargon dolu; kimin ne yapacağı ikinci okumada çıkıyor. |
| "Üyelik ödünç hakkında için tarih danışma olarak ve." | 0 | Anlamlı bir cümle yok. |

Kararsız kaldığında:

- İki puan arasında kalırsan düşük olanı değil, tabloya en çok uyanı seç; "ortalama" diye 2 verme.
- Yazım hatası tek başına puanı düşürmez; okumayı zorlaştırıyorsa düşürür.
- Paragraf başka bir dildeyse de aynı ölçütle puanla.

## Alternatif metinler: yeterli / yetersiz

Görselin kendisine **bakma**: model de görseli görmez, yalnızca alternatif metni (`alt`), dosya
adını (`file_name`) ve çevredeki metni (`context`) okur. Aynı bilgiyle karar ver.

- **Yeterli (`true`)**: alternatif metin, görseli göremeyen bir okura görselin ne gösterdiğini ya da
  bu bağlamda ne işe yaradığını söylüyor.
- **Yetersiz (`false`)**: yer tutucu ("resim", "image", "foto"), dosya adı, yinelenen anahtar
  kelimeler ya da bağlama uymayan metin.

Örnekler (bu kılavuz için yazıldı; referans setinde yer almaz):

| `alt` | `file_name` | `context` | Karar | Neden |
|---|---|---|---|---|
| "Okuma salonunda masalarda çalışan öğrenciler" | salon.jpg | "Okuma salonumuz 120 kişiliktir." | yeterli | Ne gösterdiğini söylüyor, bağlama uyuyor. |
| "resim" | IMG_0412.jpg | "Okuma salonumuz 120 kişiliktir." | yetersiz | Yer tutucu. |
| "IMG_0412.jpg" | IMG_0412.jpg | "Okuma salonumuz 120 kişiliktir." | yetersiz | Dosya adı. |
| "kütüphane kütüphane kitap kitap ödünç kitap" | banner.png | "Çalışma saatleri" | yetersiz | Anahtar kelime yığını. |

Kararsız kaldığında: bağlam görselin ne olduğunu hiç söylemiyorsa yalnızca alternatif metnin
kendi başına anlamlı bir betimleme olup olmadığına bak.

## Bağımsız puanlama

1. Her puanlayıcı `paragraphs.jsonl` ve `alt_texts.jsonl` dosyalarının **kendi kopyasında** çalışır
   ve yalnızca kendi alanını (`score_melih` ya da `score_yilmaz`) doldurur.
2. İki puanlayıcı, ikisi de bitirene kadar birbirinin puanını görmez ve örnekler hakkında konuşmaz.
3. Puanlarken yapay zekâya sorulmaz: ölçülen şey modelin kendisidir.
4. İkisi de bitince puanlar depodaki dosyalarda birleştirilir (kayıtlar `id` ile eşleşir) ve uyum hesaplanır:

   ```
   python eval/agreement.py eval/reference/paragraphs.jsonl
   python eval/agreement.py eval/reference/alt_texts.jsonl
   ```

   Çıktıdaki tam uyum oranı ve Cohen kappa, uzlaşmadan **önceki** bağımsız puanlara aittir; rapora bu değerler yazılır.
5. Uzlaşma: puanların aynı olduğu kayıtlarda `score_agreed` o puandır. Farklı olanlar birlikte
   konuşulur ve ortak karar `score_agreed` alanına yazılır; `score_melih` ve `score_yilmaz` değiştirilmez.
6. Puan uydurulmaz ve tahminle doldurulmaz: puanlanmamış kayıt `null` kalır, `agreement.py` böyle
   bir dosyayı kimlikleriyle birlikte reddeder.

## Sonuçlar

TODO (referans seti puanlanınca): kayıt sayıları, tam uyum oranı ve Cohen kappa (paragraflar ve alternatif metinler için ayrı ayrı).
