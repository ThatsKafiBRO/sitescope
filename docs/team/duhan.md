# Duhan Kaan Şenol

| Alan | Değer |
|---|---|
| Ad | Duhan Kaan Şenol |
| Rol | 1. Çekirdek ve orkestrasyon (takım lideri) |

Kaynak: [mimari belge, "Beş rol"](../architecture.md#beş-rol). Bu kart o tablonun özetidir; çelişki olursa mimari belge geçerlidir.

## Sahip olunan modüller

| Modül | İçerik |
|---|---|
| `core/models.py`, `core/scoring.py` | Veri modeli ve puanlama |
| `ports/` (`llm.py` dışında) | Arayüz tanımları |
| `app/pipeline.py`, `app/jobs.py`, `app/quotas.py` | Denetim hattı, iş sırası, kota kontrolü |
| `web/api.py`, `web/events.py` | JSON uç noktaları ve SSE |
| `adapters/storage/` | Depolama ve önbellek |
| `main.py`, `cli.py` | Adaptör seçimi ve komut satırı |

## Teslimatlar

Veri modeli ve arayüz tanımları, denetim hattı, iş sırası ve SSE, depolama ve önbellek, karar kayıtları, sürüm etiketleri.

## Teslim noktaları

| Veren | Alan | Teslim edilen |
|---|---|---|
| Rol 1 | Herkes | `core/models.py` ve `ports/` içindeki tanımlar; ilk hafta sabitlenir |
| Rol 3, Rol 4 | Rol 1 | `RuleResult` döndüren kurallar |
| Rol 1 | Rol 5 | `AuditResult` JSON'u ve SSE olayları; örnek bir JSON dosyası ilk hafta verilir |
| Rol 5 | Rol 1 | Oturumdaki kullanıcı ve erişim düzeyi; kota kontrolü bunu kullanır |

## Savunmada cevaplanacak soru

Bir denetim isteği sonuca hangi adımlardan geçer ve bir sayfa açılamazsa ne olur?
