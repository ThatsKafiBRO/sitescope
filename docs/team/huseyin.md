# Hüseyin Tutak

| Alan | Değer |
|---|---|
| Ad | Hüseyin Tutak |
| Rol | 2. Sayfa toplama ve tarama |

Kaynak: [mimari belge, "Beş rol"](../architecture.md#beş-rol). Bu kart o tablonun özetidir; çelişki olursa mimari belge geçerlidir.

## Sahip olunan modüller

| Modül | İçerik |
|---|---|
| `adapters/browser/` | Tarayıcı adaptörü, anlık görüntü ve axe-core entegrasyonu |
| `adapters/http/` | Düz HTTP ile sayfa indirme ve bağlantı kontrolü |
| `adapters/perflab/` | PageSpeed adaptörü |
| `core/crawl.py` | Keşif ve tarama planı |
| `core/urlguard.py` | Adres güvenliği |
| `tests/fixtures/sites/` | Örnek siteler |

## Teslimatlar

Tarayıcı adaptörü ve anlık görüntü, axe-core entegrasyonu, keşif ve tarama planı, adres güvenliği, bağlantı kontrolü, örnek siteler, CI hattı.

## Teslim noktaları

| Veren | Alan | Teslim edilen |
|---|---|---|
| Rol 1 | Herkes | `core/models.py` ve `ports/` içindeki tanımlar; ilk hafta sabitlenir |
| Rol 2 | Rol 3, Rol 4 | `PageSnapshot` ve `SiteSnapshot`; örnek kayıtlı anlık görüntüler ilk hafta verilir |

## Savunmada cevaplanacak soru

Sunucu kullanıcının verdiği adrese giderken iç ağa ulaşması nasıl engellenir?
