# Kayıtlı AI yanıtları

`MockClient` bu klasörden okur; testler hiçbir zaman gerçek modele istek atmaz.

- Dosya: `<görev>/<özet>.json`. Özet, prompt sürümü ile görev içeriğinin SHA-256 özetinin ilk 16 hanesidir
  (`sitescope.adapters.llm.mock.recording_path`). Prompt sürümü ya da içerik değişirse kayıt adı da değişir.
- İçerik: görevin çıktı modeline uyan tek bir JSON nesnesi.
- Buradaki kayıtlar elle yazılmış örnek yanıtlardır; gerçek bir modelin çıktısı ya da kalite ölçümü değildir.
- Kaydı olmayan bir içerik `MissingRecording` hatası verir; hata mesajı beklenen dosya yolunu yazar.
