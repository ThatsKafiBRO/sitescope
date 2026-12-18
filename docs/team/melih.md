# Melih Adıgüzel

| Alan | Değer |
|---|---|
| Ad | Melih Adıgüzel |
| Rol | 4. AI ve rapor |

Kaynak: [mimari belge, "Beş rol"](../architecture.md#beş-rol). Bu kart o tablonun özetidir; çelişki olursa mimari belge geçerlidir.

## Sahip olunan modüller

| Modül | İçerik |
|---|---|
| `ports/llm.py` | LLMClient tanımı |
| `adapters/llm/` | Beş adaptör: Gemini, Claude, yedekleme, mock, kapalı |
| `app/tasks/` | Üç AI görevi ve prompt'lar |
| `core/rules/` (E1, E2, E4) | AI ile değerlendirilen üç kural |
| `adapters/report/` | PDF ve Markdown rapor |
| `eval/` | Referans seti ve uyum ölçümü |

## Teslimatlar

LLMClient ve beş adaptör (Gemini, Claude, yedekleme, mock, kapalı), üç AI görevi, düzeltme planı, PDF ve Markdown rapor, referans seti ve uyum raporu, AI kota ve harcama takibi.

## Teslim noktaları

| Veren | Alan | Teslim edilen |
|---|---|---|
| Rol 1 | Herkes | `core/models.py` ve `ports/` içindeki tanımlar; ilk hafta sabitlenir |
| Rol 2 | Rol 3, Rol 4 | `PageSnapshot` ve `SiteSnapshot`; örnek kayıtlı anlık görüntüler ilk hafta verilir |
| Rol 3, Rol 4 | Rol 1 | `RuleResult` döndüren kurallar |

## Savunmada cevaplanacak soru

Modelin değerlendirmesinin doğruluğu nasıl ölçüldü ve sayfa içeriği modeli neden yönlendiremez?
