# Karar kayıtları

Karar kaydı (ADR), mimariyi ya da yığını etkileyen bir seçimi, o günkü gerekçesiyle birlikte saklar. Tasarımın bütünü [mimari belgede](../architecture.md) durur; buradaki kayıtlar tek tek kararların neden öyle alındığını anlatır.

## Kayıtlar

| No | Başlık | Durum |
|---|---|---|
| [0001](0001-teknoloji-yigini.md) | Teknoloji yığını | Kabul edildi (httpx seçiminin yerini 0002 aldı) |
| [0002](0002-httpx2.md) | httpx yerine httpx2 | Kabul edildi |
| [0003](0003-gemini-modeli.md) | Varsayılan Gemini modeli gemini-3.5-flash-lite | Kabul edildi |

## Ne zaman yeni kayıt açılır

- Yeni bir kütüphane, servis ya da barındırma seçeneği eklenirken ya da değiştirilirken.
- Mimari belgedeki bir karar değişirken (katmanlar, arayüzler, veri modeli, puanlama).
- Birden fazla makul seçenek varken biri seçildiğinde ve seçimi geri almak pahalıysa.

Hata düzeltmeleri, eşik ayarları ve tek modülü ilgilendiren küçük seçimler kayıt gerektirmez.

## Yeni kayıt nasıl eklenir

1. Sıradaki numarayı al ve `docs/adr/NNNN-baslik.md` dosyasını oluştur: dört haneli numara, küçük harf, Türkçe karakter yok, kelimeler tireyle ayrılır (ör. `0002-pdf-uretimi.md`).
2. Dosyayı şu dört bölümle yaz:
   - **Bağlam:** kararı gerektiren durum ve kısıtlar.
   - **Karar:** seçilen yol ve değerlendirilen alternatifler.
   - **Sonuçlar:** kararın getirdiği kolaylıklar, sınırlar ve yapılacak işler.
   - **Durum:** `Önerildi`, `Kabul edildi`, `Reddedildi` ya da `Yerini NNNN aldı`.
3. Yukarıdaki tabloya bir satır ekle.
4. Kabul edilmiş bir kaydın içeriği değiştirilmez. Karar değişirse yeni kayıt açılır ve eski kaydın durumu `Yerini NNNN aldı` yapılır.

Ölçülmemiş değer yazılmaz; bilinmeyen yerde `TODO` kalır.
