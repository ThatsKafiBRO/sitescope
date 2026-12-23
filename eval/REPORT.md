# Uyum raporu ve model notu

Bu rapor, SiteScope'un yapay zekâ kurallarının (E1 Okunabilirlik, E2 Alternatif metin kalitesi) insan
değerlendirmesiyle ne kadar örtüştüğünü anlatır. Buradaki her sayı depodaki dosyalardan araçla hesaplanır;
elle yazılmaz ve tahmin edilmez.

> Durum: **ölçüm henüz yapılmadı.** Referans seti toplanmadı ve puanlanmadı (`reference/paragraphs.jsonl` ve
> `reference/alt_texts.jsonl` yok), `results/` klasöründe sonuç dosyası yok. Bu yüzden aşağıdaki bütün oranlar
> `TODO`'dur. Yöntem, araçlar ve sayıların nereden geleceği hazırdır.

## Referans seti

| Parça | Hedef | Ölçek | Toplanan |
|---|---|---|---|
| Paragraflar | 50 | Okunabilirlik, 0–3 | TODO (Y41: set toplanacak) |
| Alternatif metinler | 50 | Yeterli / yetersiz | TODO (Y41: set toplanacak) |

- Metinler üretilmez ve elle yazılmaz: [reference/sources.txt](reference/sources.txt) içindeki herkese açık,
  lisansı alıntıya uygun sayfalardan `eval/collect.py` ile toplanır. Kaynak sayfalar: TODO (Y41: seçilecek).
- Kayıtlar kaynaklardan sırayla birer birer alınır; 200 karakterden kısa paragraflar ve alternatif metni boş
  görseller alınmaz.
- Alternatif metinlerde puanlayıcı da model de görseli görmez: yalnızca alternatif metin, dosya adı ve çevredeki
  metin (en çok 300 karakter) okunur.
- Şema ve toplama adımları: [reference/README.md](reference/README.md). Puanlama ölçütleri: [GUIDE.md](GUIDE.md).

## Puanlayıcılar arası uyum

İki puanlayıcı (Melih Adıgüzel, Yılmaz Şanlı) seti birbirinden bağımsız puanlar; sonra farklı puanlar konuşulup
uzlaşılır (`score_agreed`). Aşağıdaki değerler uzlaşmadan **önceki** bağımsız puanlara aittir.

| Parça | Kayıt | Tam uyum | Cohen kappa |
|---|---|---|---|
| Paragraflar | TODO | TODO (Y41: puanlanınca) | TODO |
| Alternatif metinler | TODO | TODO (Y41: puanlanınca) | TODO |

Hesap:

```
uv run python eval/agreement.py eval/reference/paragraphs.jsonl
uv run python eval/agreement.py eval/reference/alt_texts.jsonl
```

Bu değer modelin uyumunu yorumlamanın ölçüsüdür: iki insanın anlaşamadığı bir ölçekte modelden daha yüksek uyum
beklenmez.

## Modelin uyumu

Model aynı kayıtları, denetimdekiyle aynı çağrılarla puanlar (aynı talimatlar, çağrı başına 5 kayıt, aynı çıktı
doğrulaması) ve puanı uzlaşılan insan puanıyla karşılaştırılır. Hedef tam uyumda en az %70'tir
([mimari belge, "Test ve CI"](../docs/architecture.md#test-ve-ci)).

| Model | Tarih | Talimat sürümü | Paragraf: tam uyum | Paragraf: kappa | Alternatif metin: tam uyum | Alternatif metin: kappa | Hedef (%70) |
|---|---|---|---|---|---|---|---|
| Gemini | TODO (Y73: ölçülecek) | TODO | TODO | TODO | TODO | TODO | TODO |
| Claude Haiku 5.5 | TODO (Y73: ölçülecek) | TODO | TODO | TODO | TODO | TODO | TODO |

Yanıtlanan kayıt sayıları (yanıtsız kalan kayıt orana girmez): TODO (Y73: ölçülecek).

Hesap ve ham sonuçlar:

```
uv run python eval/run.py
```

- Araç her model için `results/<model>-<tarih>.jsonl` dosyasını yazar ve tam uyum ile Cohen kappa değerini basar;
  tablodaki değerler yalnızca bu çıktıdan alınır. Ayrıntı: [results/README.md](results/README.md).
- **Tam uyum**, yanıtlanan kayıtlarda model puanının insan puanıyla aynı olma oranıdır. **Cohen kappa**, bu oranı
  şansla beklenen uyuma göre düzeltir; puanların çoğu tek bir değerde toplandığında tam uyum yüksek, kappa düşük
  çıkabilir. Bu yüzden ikisi birlikte okunur.

### Hedefin altında kalan sonuç ne demektir

Tam uyum %70'in altındaysa model o ölçekte insan puanını yeterince tutturmuyor demektir; sonuç gizlenmez, bu
tabloya olduğu gibi yazılır. O durumda:

- İlgili kuralın (E1 ya da E2) puanı kesin ölçüm değil, **gösterge** olarak okunur; bulgulardaki kanıt (sayfa adresi
  ve metin) kullanıcının kendi kararını vermesini sağlar.
- Önce puanlayıcılar arası uyuma bakılır: o da düşükse sorun modelde değil ölçeğin kendisindedir (ölçütler belirsiz).
- Talimat değiştirilirse talimat sürümü artar ve ölçüm yeniden yapılır; eski sonuç dosyaları silinmez, böylece iki
  sürüm karşılaştırılabilir.

## Bilinen zayıflıklar

Bunlar yöntemin sınırlarıdır; ölçümden bağımsız olarak geçerlidir.

| Zayıflık | Etkisi |
|---|---|
| Set küçük: parça başına 50 kayıt | Tek bir kayıt oranı 2 puan oynatır; küçük farklar anlamlı sayılmaz. |
| İki puanlayıcı, ikisi de ekip üyesi | Uzlaşılan puan iki kişinin görüşüdür; bağımsız bir okur kitlesini temsil etmez. |
| Kaynaklar yalnızca herkese açık, alıntıya uygun lisanslı sayfalar | Set, denetlenen sitelerin türünü ve dilini tam yansıtmayabilir. |
| E4 (dil tutarlılığı) ve düzeltme planı ölçülmüyor | Uyum oranı yalnızca E1 ve E2 için geçerlidir. |
| Alternatif metinde görsel görülmüyor | Metin makul görünüp görseli yanlış anlatıyorsa ne insan ne model bunu yakalar. |
| Tek çalıştırma | Aynı modelin aynı kayda farklı çalıştırmalarda farklı puan verip vermediği ölçülmez. |
| Yanıtsız kayıtlar orana girmez | Kota ya da geçersiz çıktı yüzünden yanıtsız kalan kayıt çoksa oran daha az kayda dayanır; sayı tabloda yazılır. |
| Tam uyum yakın puanı ödüllendirmez | 0–3 ölçeğinde 2 yerine 3 vermek ile 0 vermek aynı sayılır. |

Ölçümden çıkan zayıflıklar (modelin sistematik olarak yüksek ya da düşük puanladığı metin türleri):
TODO (Y73: sonuç dosyalarından yazılacak).

## Model notu

| Model | Kullanım | Ayardaki ad |
|---|---|---|
| Gemini (ücretsiz katman) | Varsayılan; giriş yapmış her kullanıcı | `SITESCOPE_GEMINI_MODEL` (varsayılan `gemini-3.5-flash-lite`, [ADR-0003](../docs/adr/0003-gemini-modeli.md)) |
| Claude Haiku 5.5 | Yalnızca erişimli hesaplar; seçenek ve kota hatasında yedek | `SITESCOPE_CLAUDE_MODEL` |

- Sonuç dosyasındaki `model` alanı ölçümde kullanılan modelin tam adıdır; uyum oranı o modele ve o talimat sürümüne
  aittir. Model adı ya da talimat değişirse ölçüm yenilenir.
- Denetimde kullanılan model sonuçla birlikte kaydedilir ve raporda yazar; farklı modellerle alınan AI puanları
  trendde işaretlenir. İki modelin uyum oranları farklıysa aynı sitenin E puanı modele göre değişebilir.
- Ücretsiz katmanın sınırları projeye göre değişir; ölçüm dakikalık sınıra takılırsa `--pause` ile yeniden yapılır.
- Ücretsiz katmanda gönderilen içerik Google tarafından ürün geliştirmede kullanılabilir. Referans seti de
  denetimler de yalnızca herkese açık sayfa içeriği gönderir.
- Sayfa içeriği modele güvenilmeyen veri olarak işaretlenerek gider; içindeki talimatlar yok sayılır.
- Seçim kuralları: [mimari belge, "Model seçimi"](../docs/architecture.md#model-seçimi).
- İki modelin karşılaştırması ve hangisinin hangi ölçekte daha uyumlu olduğu: TODO (Y73: ölçülecek).
