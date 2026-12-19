# Mürsel Debbağ

| Alan | Değer |
|---|---|
| Ad | Mürsel Debbağ |
| Rol | 5. Hesaplar ve arayüz |

Kaynak: [mimari belge, "Beş rol"](../architecture.md#beş-rol). Bu kart o tablonun özetidir; çelişki olursa mimari belge geçerlidir.

## Sahip olunan modüller

| Modül | İçerik |
|---|---|
| `web/auth.py` | Üç giriş yöntemi, oturum |
| `adapters/mail/` | E-posta doğrulama ve şifre sıfırlama iletileri |
| `web/pages.py` | Sayfa uç noktaları |
| `web/templates/` | Hesap ve kota ekranları, denetim seçenekleri formu, Dashboard, sayfa ayrıntısı, trend ve karşılaştırma sayfaları |
| `web/static/` | Arayüzün durağan dosyaları |
| `README.md` | README |

## Teslimatlar

Üç giriş yöntemi, e-posta doğrulama ve şifre sıfırlama, hesap ve kota ekranları, denetim seçenekleri formu, Dashboard, sayfa ayrıntısı, trend ve karşılaştırma sayfaları, README.

## Teslim noktaları

| Veren | Alan | Teslim edilen |
|---|---|---|
| Rol 1 | Herkes | `core/models.py` ve `ports/` içindeki tanımlar; ilk hafta sabitlenir |
| Rol 1 | Rol 5 | `AuditResult` JSON'u ve SSE olayları; örnek bir JSON dosyası ilk hafta verilir |
| Rol 5 | Rol 1 | Oturumdaki kullanıcı ve erişim düzeyi; kota kontrolü bunu kullanır |

## Savunmada cevaplanacak soru

Üç giriş yöntemi tek hesapta nasıl birleşir ve şifreler nasıl saklanır?
