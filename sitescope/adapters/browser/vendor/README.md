# Depoya eklenen üçüncü taraf dosyalar

Bu klasördeki dosyalar olduğu gibi (bayt bayt) saklanır; biçimlendirilmez ve elle düzenlenmez.

## axe-core

| Alan | Değer |
|---|---|
| Dosya | `axe.min.js` |
| Sürüm | 4.14.1 |
| Kaynak | npm kayıt defteri: <https://registry.npmjs.org/axe-core/-/axe-core-4.14.1.tgz>, arşivdeki `package/axe.min.js` |
| Lisans | MPL-2.0 (Mozilla Public License 2.0), Deque Systems, Inc.; lisans bildirimi dosyanın başındadır |
| SHA-256 (`axe.min.js`) | `29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c` |
| İndirme tarihi | 4 Aralık 2026 |

Arşivin kendisi indirildiğinde kayıt defterinin yayımladığı özetle (`dist.integrity`, SHA-512) karşılaştırıldı ve eşleşti.

### Sürümü yükseltmek

```bash
curl -sfL -o axe.tgz https://registry.npmjs.org/axe-core/-/axe-core-<sürüm>.tgz
tar -xzf axe.tgz package/axe.min.js
cp package/axe.min.js sitescope/adapters/browser/vendor/axe.min.js
sha256sum sitescope/adapters/browser/vendor/axe.min.js
```

Ardından bu tablodaki sürümü, adresi, özeti ve tarihi güncelleyin. `tests/unit/adapters/test_axe.py` dosyadaki
sürümün ve özetin bu belgede yazanla aynı olduğunu denetler.
