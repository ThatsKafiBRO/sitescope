# good – kusursuz örnek site

Bu site **bilerek hiçbir kusur taşımaz**. Testler burada bulgu çıkmamasını bekler.

| Dosya | İçerik |
|---|---|
| `index.html` | Ana sayfa: 40 karakterlik başlık, 106 karakterlik açıklama, alternatif metinli görsel |
| `gizlilik.html` | Gizlilik politikası |
| `404.html` | Özel "sayfa bulunamadı" sayfası (olmayan her adreste 404 koduyla döner) |
| `robots.txt`, `sitemap.xml` | Taramaya açık; site haritası iki sayfayı listeler |
| `style.css` | Metin `#1a1a1a`, zemin `#ffffff` (kontrast 17,40:1); bağlantılar `#1a4d8f` (8,39:1) |
| `headers.json` | Her yanıta eklenen başlıklar: HSTS, CSP, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control` |

Metin dosyalarındaki `{{BASE_URL}}` yer tutucusu, yayın sırasında sitenin yerel adresiyle değiştirilir.

## Yerel sunucunun sınırları

Site kusursuzdur ama yerel test sunucusu düz HTTP ile yayın yapar. Bu yüzden aşağıdakiler bu siteyle
doğrulanamaz; ilgili kurallar kayıtlı anlık görüntülerle test edilir:

- HTTPS'e yönlendirme ve sertifika geçerliliği (HSTS başlığı gönderilir)
- Yanıt sıkıştırma
- Çerez bayrakları (site çerez kullanmaz)
