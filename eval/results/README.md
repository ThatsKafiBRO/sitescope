# Uyum ölçümü sonuçları

Bu klasör, modelin referans setine verdiği puanları tutar. Dosyalar elle yazılmaz: `eval/run.py`
gerçek çağrılarla üretir. Çalıştırılmadıysa burada sonuç dosyası olmaz ve aşağıdaki tablo `TODO` kalır.

## Çalıştırma

Önce referans seti toplanmış, iki kişi tarafından puanlanmış ve uzlaşılmış olmalıdır
(bkz. [../GUIDE.md](../GUIDE.md)); `score_agreed` alanı boş olan kayıt varsa araç kimlikleriyle birlikte reddeder.
Anahtarlar `.env` dosyasından okunur (`SITESCOPE_GEMINI_API_KEY`, `SITESCOPE_ANTHROPIC_API_KEY`); Claude çağrıları ücretlidir.

```
uv run python eval/run.py                      # iki model
uv run python eval/run.py --model gemini       # yalnızca biri
uv run python eval/run.py --pause 10           # her çağrıdan sonra 10 saniye bekle
```

- Çağrılar denetimdekiyle aynıdır: aynı talimatlar, aynı grup büyüklüğü (çağrı başına 5 kayıt), aynı çıktı doğrulaması.
- Anahtarı olmayan model atlanır. Yanıtsız kalan grup `model_score: null` olarak yazılır ve orana girmez;
  hiçbir kayıt yanıtlanmadıysa dosya yazılmaz.
- Var olan sonuç dosyasının üzerine **yazılmaz**; aynı gün yeniden ölçmek için dosya elle silinir.
- Dakikalık sınıra takılan çalıştırmada (`unanswered: … (QuotaExceeded)`) `--pause` ile yeniden denenir.

## Dosyalar

`<model>-<tarih>.jsonl`: her satır bir kayıttır.

| Alan | Açıklama |
|---|---|
| `id` | Referans setindeki kimlik (`p01`…, `a01`…) |
| `kind` | `paragraph` (okunabilirlik, 0–3) ya da `alt_text` (yeterli / yetersiz) |
| `model` | Puanlayan modelin adı |
| `prompt_version` | Kullanılan talimat sürümü |
| `human` | Uzlaşılan insan puanı (`score_agreed`) |
| `model_score` | Modelin puanı; yanıt alınamadıysa `null` |

Tam uyum, yanıtlanan kayıtlarda `human` ile `model_score` değerinin aynı olma oranıdır; araç ayrıca
Cohen kappa değerini yazar. Hedef tam uyumda en az %70'tir (mimari belge, Test ve CI).

## Sonuçlar

| Model | Tarih | Paragraf: tam uyum | Paragraf: kappa | Alternatif metin: tam uyum | Alternatif metin: kappa |
|---|---|---|---|---|---|
| Gemini | TODO (Y73: ölçülecek) | TODO | TODO | TODO | TODO |
| Claude Haiku 5.5 | TODO (Y73: ölçülecek) | TODO | TODO | TODO | TODO |
