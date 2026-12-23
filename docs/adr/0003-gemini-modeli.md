# ADR-0003: Varsayılan Gemini modeli gemini-3.5-flash-lite

23 Aralık 2026 · Ekip kararı

## Bağlam

[ADR-0001](0001-teknoloji-yigini.md) yapay zekâ kuralları için Gemini API'nin ücretsiz katmanını seçmiş, model adını açık bırakmıştı. Kod, sağlayıcı kütüphanesinin örneklerindeki `gemini-3.8-flash` adıyla yazıldı. Bu modelle yapılan ilk canlı çağrılar şemaya uyan cevap verdi ama 17 ile 62 saniye sürdü; çağrı başına 60 saniyelik sınır aşıldığında kural "uygulanamaz" kalıyordu.

Model seçimi için iki ölçüm yapıldı; ikisi de 23 Aralık 2026 tarihli ve projenin ücretsiz anahtarıyladır.

**Ölçüm 1: cevap süresi.** Tek kelimelik istek, model başına iki deneme:

| Model | Sonuç (iki deneme) |
|---|---|
| gemini-3.8-flash | 429 (günlük kota dolu) |
| gemini-3.6-flash | 39,9 sn ve 13,1 sn |
| gemini-3.5-flash | 13,1 sn ve 8,5 sn |
| gemini-3.5-flash-lite | 0,89 sn ve 0,74 sn |
| gemini-2.5-flash | 404 |

**Ölçüm 2: ücretsiz katman sınırları.** AI Studio'da projenin sayfasından okundu:

| Model | Dakikada istek | Dakikada token | Günde istek |
|---|---|---|---|
| Gemini 3.8 Flash | 5 | 250.000 | 20 |
| Gemini 3.6 Flash | 5 | 250.000 | 20 |
| Gemini 3.5 Flash Lite | 15 | 250.000 | 500 |

Bir denetim 3–4 çağrı yapar. Günde 20 istek beş altı denetime yeter; günde 500 istek yüzden fazlasına.

## Karar

Varsayılan model `gemini-3.5-flash-lite` olur (`SITESCOPE_GEMINI_MODEL`). Ölçülen modeller içinde bir saniyenin altında cevap veren ve ücretsiz sınırı en geniş olan odur.

Kararın ardından, aynı gün ve aynı anahtarla, ürünün kendi çağrıları bu modelle denendi:

| Çağrı | Sonuç | Süre |
|---|---|---|
| İçerik incelemesi (2 sayfa) | Şemaya uyan cevap | 0,85 sn |
| Metin alternatifi incelemesi | Şemaya uyan cevap | 6,41 sn |
| Düzeltme planı | Şemaya uyan cevap | 1,93 sn |
| İçerik incelemesi, beş sayfalık grup (13.311 karakter; 4.230 girdi, 260 çıktı tokeni) | Şemaya uyan cevap, beş inceleme | 1,41 sn |

Süreler birer çağrının süresidir. Beş sayfalık grubun ilk denemesi 503 ile reddedildi, ikinci deneme yukarıdaki cevabı verdi.

Değerlendirilen alternatifler:

| Seçenek | Neden seçilmedi |
|---|---|
| gemini-3.8-flash, gemini-3.6-flash | Günde 20 istek; ölçümde biri kotası dolu olduğu için cevap vermedi, öteki 13–40 saniye sürdü |
| gemini-3.5-flash | 8,5–13 saniye: bir denetimin dört çağrısı 34–52 saniye tutar |
| gemini-2.5-flash | 404: bu anahtarla çağrılamıyor |

## Sonuçlar

- Çağrı başına 60 saniyelik sınır (`SITESCOPE_LLM_TIMEOUT_SECONDS`) değişmedi; ölçülen en uzun çağrı 6,41 saniyedir.
- Sıcaklık ayarı gönderilmez. Sağlayıcının belgesi (23 Aralık 2026'da okundu) Gemini 3.5 Flash-Lite ve sonraki modellerde `temperature`, `top_p` ve `top_k` parametrelerinin kullanımdan kalktığını, isteklerden çıkarılmasını söyler; tutarlılık için önerdiği yol, kuralları açık yazılmış sistem talimatıdır.
- Fiyat tablosunda model 0 dolarla yer alır: ücretsiz katmanda çağrı ücreti yoktur. Ücretli katmana geçilirse tablo güncellenir.
- Modelin insan puanlarıyla uyumu ölçülmedi: `TODO` (uyum raporu). Küçük model olduğu için E1 ve E2 puanlarının isabeti ayrıca görülmelidir; oran hedefin altında kalırsa bu karar yeniden ele alınır.
- Sınırlar projeye ve zamana göre değişir; AI Studio'daki değerler değişirse ayarlar güncellenir.

## Durum

Kabul edildi.
