# Changelog

Bu projedeki kayda değer bütün değişiklikler bu dosyada tutulur.

Biçim [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) temellidir ve proje
[Semantic Versioning](https://semver.org/spec/v2.0.0.html) kullanır.

## [Unreleased]

## [1.0.0] - 2026-12-23

Yayın: internette çalışan, ölçülmüş sürüm.

### Added

- Cloud Run ve Cloud SQL kurulumu; veritabanı geçişleri uygulama açılırken çalışır.
- Giriş, e-posta ve erişim listesi ayarlarının belgeleri.
- Hız ölçümleri, gerçek sitelerle eşik ayarlama betiği ve AI uyum raporu.
- Sunum metni ve denetlenecek örnek sitelerin listesi.
- Ekran görüntüleri, yöntem ve sınırlarla tamamlanmış İngilizce README.

### Changed

- Sonuç, form, ilerleme, hesap, trend ve karşılaştırma sayfaları onaylanan tasarıma geçti.
- Varsayılan Gemini modeli `gemini-3.5-flash-lite` oldu.
- CI'da istenen en düşük test kapsamı %70'e çıktı.

### Fixed

- B4 yatay taşmayı ve dokunma hedeflerinin boyutunu, C4 görsel boyutunu ve geç yüklemeyi, A5 odak göstergesini
  değerlendirir.
- PageSpeed anahtarı verildiğinde denetimde gerçekten kullanılır.
- Vekil sunucu arkasında ziyaretçinin adresi ve isteğin şeması doğru okunur.
- Gemini çağrıları ücretsiz katmanın sınırlarına göre sayılır; çıktı şeması JSON Schema olarak gönderilir.
- AI'lı ve AI'sız sonuçlar önbellekte ayrı tutulur.

## [0.7.0] - 2026-12-22

Çıktılar: rapor, trend, karşılaştırma.

### Added

- Markdown ve PDF olarak denetim raporu.
- Bir sitenin görünüm ve kategoriye göre puan trendi.
- Birden çok siteyi tek seferde denetleme, karşılaştırma tablosu ve CSV olarak dışa aktarma.
- İki denetim arasında değişen kuralların özeti; 2 puanın altındaki fark değişiklik sayılmaz.

### Changed

- Kısa bir denetim, uzun bir denetimin sayfaları arasında çalışabilir.

## [0.6.0] - 2026-12-22

AI: 100 puanlık tam kart ve düzeltme planı.

### Added

- Gemini ve Claude istemcileri; erişimli hesaplarda Gemini kotası dolunca Claude'a geçiş.
- AI ile değerlendirilen kurallar: okunabilirlik, metin alternatifleri ve dil.
- Seçilen kategoriler için öncelik sırasına konmuş düzeltme planı.
- Referans setinin Gemini ve Claude ile uyum ölçümü.

### Security

- Sayfa içeriği AI'ya güvenilmeyen veri olarak gönderilir ve her AI yanıtı doğrulanır.

## [0.5.0] - 2026-12-22

Hesaplar ve kotalar.

### Added

- E-posta, GitHub ve Google ile kayıt ve giriş; e-posta doğrulama ve şifre sıfırlama.
- Ziyaretçi, üye ve erişimli hesap için ayrı denetim kotaları ve sayfa sınırları.
- Hesap ve gizlilik sayfaları, hesap silme.
- Gemini kotası bittiğinde denetimin AI olmadan tamamlanması.

### Changed

- HTTP istemcisi `httpx`'ten `httpx2`'ye geçti.

### Fixed

- Yeniden başlatmada yarım kalan denetimler "Yarıda kaldı" olarak işaretlenir.
- Bir saat içinde yinelenen denetim önbellekten yanıtlanır.

### Security

- Denetim silme ve site geçmişi yalnızca sahibine açıktır.
- Bütün sayfalar güvenlik başlıklarıyla gönderilir.

## [0.4.0] - 2026-12-22

İşler ve kalıcılık: web'den denetim.

### Added

- Denetim formu ve canlı ilerleme sayfası.
- Denetim uç noktaları, ilerleme olay akışı ve sıra numaralı iş kuyruğu.
- Sonuçların veritabanında saklanması ve sonuç önbelleği.
- Mobil ve masaüstü görünümün iki bağlı denetim olarak çalıştırılması.
- Site başına on dakikada bir tarama sınırı ve denetim süresi sınırı.

## [0.3.0] - 2026-12-22

Kod kuralları: AI'siz tam kapsamlı kart.

### Added

- SEO (B1–B4), performans (C1–C5), güvenlik (D2–D5) ve içerik (E3, E5) kuralları.
- PageSpeed istemcisi, site içi bağlantı denetimi; kaynak, çerez ve konsol iletisi toplama.
- Puan kartı, kategori ayrıntısı ve sayfa ayrıntısı ekranları.
- AI uyumunu ölçmek için referans seti toplayıcısı ve puanlama rehberi.

### Changed

- Site puanında başlangıç sayfası iki kat ağırlık alır.

## [0.2.0] - 2026-12-22

Tarayıcı ve tarama: çok sayfalı toplama.

### Added

- Sayfaları Playwright ile gerçek tarayıcıda açma ve axe-core denetimi.
- Erişilebilirlik kuralları (A1–A5).
- robots.txt ve site haritasına uyan tarama planı.
- Çerez onayı pencerelerini kapatma ve bot koruması sayfalarını tanıma.
- Sonuç sayfasında her sayfanın kendi puanı.
- Kapsayıcı imajı.

### Security

- Tarayıcının her isteği adres denetiminden geçer.

## [0.1.0] - 2026-12-22

İnce hat: komut satırından tek sayfa denetimi.

### Added

- `sitescope audit` komutu.
- İlk iki kural: başlık ve açıklama uzunluğu (B1), HTTPS yönlendirmesi, sertifika ve HSTS (D1).
- Denetim veri modeli, kural arayüzü, varsayılan profil ve puan kartı.
- Sonuç sayfasının iskeleti.
- Mimari belge, katkı rehberi, CI ve pre-commit kancaları.

### Security

- Adres normalleştirme ve iç ağ adreslerini engelleyen adres denetimi.

[Unreleased]: https://github.com/ThatsKafiBRO/sitescope/compare/v1.0.0...main
[1.0.0]: https://github.com/ThatsKafiBRO/sitescope/compare/v0.7.0...v1.0.0
[0.7.0]: https://github.com/ThatsKafiBRO/sitescope/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/ThatsKafiBRO/sitescope/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/ThatsKafiBRO/sitescope/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/ThatsKafiBRO/sitescope/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/ThatsKafiBRO/sitescope/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/ThatsKafiBRO/sitescope/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/ThatsKafiBRO/sitescope/releases/tag/v0.1.0
