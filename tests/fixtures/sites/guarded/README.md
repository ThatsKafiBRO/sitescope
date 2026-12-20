# guarded – çerez penceresi ve doğrulama sayfası örnekleri

Tarayıcının iki davranışını gösteren sayfalar: çerez onay penceresini kapatma denemesi ve bot
korumasının doğrulama sayfasını tanıma. Sayfalar alt klasörlerdedir; sitenin ana sayfası yoktur.

| Adres | İçerik | Beklenen davranış |
|---|---|---|
| `/cerez/` | "Tümünü kabul et" düğmeli çerez penceresi | Düğmeye basılır, pencere kapanır |
| `/cerez-kapanmayan/` | Kabul düğmesi olmayan çerez penceresi | Pencere açık kalır; anlık görüntüye not düşülür |
| `/dogrulama/` | Sahte doğrulama sayfası ("Just a moment..." başlığı) | Sayfa puanlanmaz; denetim açıklamayla durur |

- **`headers.json`:** boştur; sayfalar satır içi betik ve stil kullanır.
- Doğrulama sayfası gerçek bir korumayı taklit etmez; yalnızca tanınan işaretlerden birini taşır.
- Yerel sunucu 403 ve 503 kodu döndüremez; durum koduna bağlı işaretler birim testlerinde denenir.
