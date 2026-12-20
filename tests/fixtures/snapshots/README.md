# Kayıtlı anlık görüntüler

Örnek sitelerin (`tests/fixtures/sites/`) her sayfasının gerçek Chromium ile toplanmış `PageSnapshot` kaydı.
Kural ve AI testleri bunları ağsız ve tarayıcısız okur; `FakeBrowser` bu klasörden döner.

- Dosya: `<site>/<sayfa>.json`; adresler yerel port yerine `http://<site>.test` ile yazılır
  (ör. `http://flawed.test/gizlilik.html`).
- Yalnızca tarayıcının bugün topladığı alanlar doludur; erişilebilirlik bulguları, kaynak listesi, çerezler ve
  konsol hataları toplanana kadar `null` kalır.
- `perf` değerleri kaydı alan makinenin yerel ölçümüdür; eşik ya da beklenen değer olarak kullanılmaz.
- Elle düzenlenmez. Yenilemek için: `SITESCOPE_RECORD_SNAPSHOTS=1` ortam değişkeniyle `uv run pytest -m browser`.
