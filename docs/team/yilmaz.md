# Yılmaz Şanlı

| Alan | Değer |
|---|---|
| Ad | Yılmaz Şanlı |
| Rol | 3. Kurallar ve profiller |

Kaynak: [mimari belge, "Beş rol"](../architecture.md#beş-rol). Bu kart o tablonun özetidir; çelişki olursa mimari belge geçerlidir.

## Sahip olunan modüller

| Modül | İçerik |
|---|---|
| `core/rules/` (21 kod kuralı) | A, B, C ve D kategorileri ile E3 ve E5; her kuralın hesap açıklaması |
| `core/profile.py` | Eşikler ve profil |
| `profiles/` | Varsayılan profil |

## Teslimatlar

A, B, C ve D kategorileri ile E3 ve E5; eşikler ve varsayılan profil; her kuralın hesap açıklaması.

## Teslim noktaları

| Veren | Alan | Teslim edilen |
|---|---|---|
| Rol 1 | Herkes | `core/models.py` ve `ports/` içindeki tanımlar; ilk hafta sabitlenir |
| Rol 2 | Rol 3, Rol 4 | `PageSnapshot` ve `SiteSnapshot`; örnek kayıtlı anlık görüntüler ilk hafta verilir |
| Rol 3, Rol 4 | Rol 1 | `RuleResult` döndüren kurallar |

## Savunmada cevaplanacak soru

Bir kuralın ölçtüğü değer puana nasıl çevrilir ve sayfa puanları site puanına nasıl birleşir?
