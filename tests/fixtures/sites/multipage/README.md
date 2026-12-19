# multipage – beş sayfalı örnek site

Keşif ve tarama testleri içindir. **Bilerek eklenmiş kusuru yoktur**; amaç birden çok sayfanın menü,
site haritası ve robots.txt üzerinden bulunmasıdır.

| Sayfa | Adres |
|---|---|
| Ana sayfa | `/` (`index.html`) |
| Hakkımızda | `/hakkimizda.html` |
| Hizmetler | `/hizmetler.html` |
| İletişim | `/iletisim.html` |
| Gizlilik politikası | `/gizlilik.html` |

- **Menü:** her sayfadaki `<nav>` beş sayfanın hepsine bağlantı verir.
- **`sitemap.xml`:** aynı beş adresi listeler.
- **`robots.txt`:** her şeye izin verir ve site haritasını gösterir.
- **`404.html`:** özel "sayfa bulunamadı" sayfası; menüde ve site haritasında yoktur.
- **`headers.json`:** `good` sitesiyle aynı başlıklar.
- Her sayfanın başlığı ve açıklaması farklıdır.

Yerel sunucunun sınırları için `good/README.md` dosyasına bakın.
