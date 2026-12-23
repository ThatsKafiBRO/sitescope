# Katkı rehberi

SiteScope'a katkı kuralları. Tasarım için [docs/architecture.md](docs/architecture.md), kurulum için
[README.md](README.md#installation).

## Akış

1. Her iş bir Issue ile başlar (Görev ya da Hata şablonu).
2. `main`'den bir dal aç, değişikliği yap, testini aynı dalda ekle.
3. PR aç, review eşleşmendeki üyeden onay al, CI yeşilken merge et.

`main` korumalıdır: doğrudan push yoktur, PR ve 1 onay zorunludur, CI geçmelidir.

## Dal adı

```
feature/<issue#>-<görev>-<kısa-ad>
```

Örnek: `feature/12-Y05-readme-iskeleti`. Sürüm dalları `release/vX.Y.Z` biçimindedir. Merge edilen dal silinir.

## Commit mesajı

[Conventional Commits](https://www.conventionalcommits.org/), İngilizce, emir kipinde:

```
<type>(<scope>): <short summary in imperative mood> [Yxx]

<1–4 lines: what changed and why>

Task: Yxx
Slice: D0 … D7
Owner: <Ad Soyad>
```

- `type`: `feat`, `fix`, `docs`, `test`, `ci`, `build`, `chore`, `refactor`, `perf`.
- Biçimi `commit-msg` kancası denetler; yerelde bir kez `uv run pre-commit install` çalıştır.
- Gizli değer (belirteç, şifre, anahtar, `.env`) asla commit'lenmez.

## Pull request

- PR açılınca [şablon](.github/pull_request_template.md) kendiliğinden gelir: Ne, Neden (`Closes #…`), Nasıl test edildi,
  Kontrol listesi. Hepsini doldur.
- **Squash yok.** Yalnızca merge commit kullanılır; commit geçmişi ve kişi bazlı katkı görünür kalır.
- CI kırmızıyken merge edilmez.

## Review

Review **24 saat içinde** yapılır.

| Yazan | Review eden |
|---|---|
| Duhan Kaan Şenol | Hüseyin Tutak |
| Hüseyin Tutak | Duhan Kaan Şenol |
| Yılmaz Şanlı | Melih Adıgüzel |
| Melih Adıgüzel | Yılmaz Şanlı |
| Mürsel Debbağ | Duhan Kaan Şenol |

## Göndermeden önce

Depoda kod olduğunda PR'dan önce yerelde çalıştır (CI aynılarını çalıştırır):

```bash
uv run ruff check .
uv run ruff format --check .
uv run lint-imports
uv run mypy sitescope
uv run pytest
```

- Şablonlarda Tailwind sınıfı değiştiyse derlenmiş stil dosyasını yenile ve commit'e ekle (CDN kullanılmaz):
  `uv run tailwindcss -i sitescope/web/styles/input.css -o sitescope/web/static/app.css --minify`
- Sonuç sayfasını örnek sonuçla görmek için: `uv run uvicorn sitescope.web.pages:dev_app --factory --reload`,
  ardından `http://127.0.0.1:8000/a/ornek`.
- Tarayıcı testleri gerçek Chromium ister: bir kez `uv run playwright install chromium`, ardından
  `uv run pytest -m browser`. Kayıtlı anlık görüntüleri (`tests/fixtures/snapshots/`) yenilemek için aynı komut
  `SITESCOPE_RECORD_SNAPSHOTS=1` ortam değişkeniyle çalıştırılır.
- Kod ekleyen her değişiklik testini aynı PR'da getirir.
- Testler gerçek sitelere ve ücretli AI servislerine istek atmaz.
- Mimari bağımlılık kuralı korunur: `core` hiçbir şeyi; `ports` yalnızca `core`'u; `adapters`, `app` ve `web` yalnızca
  `core` ve `ports`'u içe aktarır.
- Belgeler Türkçe, kod tanımlayıcıları ve yorumları İngilizce, arayüz Türkçe.
- Kullanıcıyı etkileyen değişiklikler [CHANGELOG.md](CHANGELOG.md) içinde `Unreleased` altına yazılır.
