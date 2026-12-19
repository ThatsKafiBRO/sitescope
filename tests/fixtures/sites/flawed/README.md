# flawed – bilerek kusurlu örnek site

`good` sitesinin kopyasıdır; yalnızca aşağıdaki **beş kusur** bilerek eklenmiştir. Testler tam olarak
bunları bekler; başka bir bulgu çıkarsa ya site ya kural yanlıştır.

| # | Kusur | Nerede | İlgili kural |
|---|---|---|---|
| 1 | Başlık uzun: 95 karakter (sınır 60) | `index.html`, `<title>` | B1 |
| 2 | Meta açıklama yok | `index.html` | B1 |
| 3 | HSTS başlığı yok | `headers.json` (`Strict-Transport-Security` satırı yok) | D1 |
| 4 | Alternatif metni eksik görsel | `index.html`, `<img src="/logo.svg">` | A1 |
| 5 | Düşük kontrast: `#999999` metin, `#ffffff` zemin, 2,85:1 (normal metin için en az 4,5:1 gerekir) | `index.html`, `p.low-contrast`; renk `style.css` içinde | A2 |

Diğer her şey `good` ile aynıdır: `gizlilik.html`, `404.html`, `robots.txt`, `sitemap.xml` ve kalan
güvenlik başlıkları kusursuzdur. Açıklama olmadığı için `og:description` etiketi de yoktur (2. kusurun sonucu).

Yerel sunucunun sınırları için `good/README.md` dosyasına bakın.
