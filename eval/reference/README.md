# Referans seti

Bu klasör, insan puanlı referans setini tutar. Metinler elle yazılmaz ve üretilmez: `sources.txt`
içindeki herkese açık, lisansı alıntıya uygun sayfalardan `eval/collect.py` ile toplanır.

| Dosya | İçerik | Durum |
|---|---|---|
| `sources.txt` | Kaynak sayfalar: satır başına adres ve lisans notu | TODO: kaynaklar seçilecek |
| `paragraphs.jsonl` | 50 paragraf ve puanları | TODO: toplanacak ve puanlanacak |
| `alt_texts.jsonl` | 50 alternatif metin ve puanları | TODO: toplanacak ve puanlanacak |

## Toplama

```
uv run python eval/collect.py
```

- Sayfalar sırayla, tek tek istenir; robots.txt'in izin vermediği sayfa atlanır ve nedeni yazılır.
- Başka bir alan adına yönlenen kaynak atlanır; yönlendiği adres `sources.txt`'ye yazılabilir.
- Kayıtlar kaynaklardan sırayla birer birer alınır; böylece tek bir sayfa seti doldurmaz.
- 200 karakterden kısa paragraflar ve alternatif metni boş (dekoratif) görseller alınmaz.
- Var olan `paragraphs.jsonl` ya da `alt_texts.jsonl` dosyasının üzerine **yazılmaz** (içinde puan olabilir);
  yeniden toplamak için iki dosyayı da elle silmek gerekir.

## Kayıt şeması

Her satır bir JSON nesnesidir. Şemanın kaynağı `eval/collect.py` içindeki `ParagraphRecord` ve `AltTextRecord` modelleridir.

Ortak alanlar:

| Alan | Tür | Açıklama |
|---|---|---|
| `id` | metin | `p01`…`p50` (paragraf), `a01`…`a50` (alternatif metin) |
| `source_url` | metin | Metnin alındığı sayfa |
| `license` | metin | `sources.txt`'deki lisans notu |
| `score_melih` | puan ya da `null` | Birinci puanlayıcının bağımsız puanı |
| `score_yilmaz` | puan ya da `null` | İkinci puanlayıcının bağımsız puanı |
| `score_agreed` | puan ya da `null` | Uzlaşılan puan |

Paragraf kaydı: `text` (paragraf metni); puanlar `0`–`3` arası tam sayıdır (okunabilirlik).

Alternatif metin kaydı: `alt` (alternatif metin), `context` (görselin çevresindeki metin, en çok 300 karakter),
`file_name` (görselin dosya adı); puanlar `true` (yeterli) ya da `false` (yetersiz).

Puanlama ölçütleri ve bağımsız puanlama adımları: [../GUIDE.md](../GUIDE.md).
