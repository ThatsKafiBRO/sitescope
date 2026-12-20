"""The text a page gives the AI: main content only, cut at the limit, images apart."""

from sitescope.adapters.browser.text_extract import extract_text

NO_LIMIT = 10_000

PAGE = """
<body>
  <a class="skip" href="#icerik">İçeriğe atla</a>
  <header><p>Site başlığı</p><nav><a href="/">Ana sayfa</a></nav></header>
  <main id="icerik">
    <h1>El yapımı mobilya</h1>
    <nav><a href="#a">Sayfa içi menü</a></nav>
    <p>Masa ve <strong>sandalye</strong> üretiyoruz.</p>
    <aside>Kampanya kutusu</aside>
  </main>
  <footer><p>İletişim bilgisi</p></footer>
</body>
"""


def test_only_the_main_content_is_kept() -> None:
    page = extract_text(PAGE, NO_LIMIT)

    assert page.text == "El yapımı mobilya Masa ve sandalye üretiyoruz."
    assert not page.truncated


def test_a_page_without_main_gives_its_articles() -> None:
    html = """
    <header>Üst bilgi</header>
    <article><header><h2>Birinci yazı</h2></header><p>Metin bir.</p>
      <article>Yorum.</article></article>
    <article><p>Metin iki.</p></article>
    <footer>Alt bilgi</footer>
    """

    # An article keeps its own header; a nested article is read once, with its parent.
    assert (
        extract_text(html, NO_LIMIT).text == "Birinci yazı Metin bir. Yorum. Metin iki."
    )


def test_a_page_without_main_or_article_loses_menu_header_and_footer() -> None:
    html = """
    <div role="banner">Logo yazısı</div>
    <header>Üst bilgi</header>
    <div role="navigation">Menü</div>
    <p>Asıl metin.</p>
    <div role="complementary">Yan kutu</div>
    <div role="contentinfo">Telif</div>
    <footer>Alt bilgi</footer>
    """

    assert extract_text(html, NO_LIMIT).text == "Asıl metin."


def test_hidden_elements_are_left_out() -> None:
    html = """
    <main>
      <p>Görünen.</p>
      <p hidden>Gizli bir.</p>
      <div style="color: red; DISPLAY : none"><p>Gizli iki.</p></div>
      <span style="visibility:hidden">Gizli üç.</span>
      <script>var gizli;</script>
    </main>
    """

    assert extract_text(html, NO_LIMIT).text == "Görünen."


def test_a_long_page_is_cut_at_the_limit_and_marked() -> None:
    html = "<main><p>" + "kelime " * 100 + "</p></main>"

    page = extract_text(html, 18)

    # Whole words only: a word cut in half would read as a spelling mistake.
    assert page.text == "kelime kelime"
    assert page.truncated


def test_a_page_exactly_at_the_limit_is_not_marked() -> None:
    page = extract_text("<main>bir iki</main>", 7)

    assert (page.text, page.truncated) == ("bir iki", False)


def test_a_single_word_longer_than_the_limit_is_cut_inside() -> None:
    assert extract_text("<main>upuzunkelime</main>", 4).text == "upuz"


def test_images_are_collected_apart_from_the_text_wherever_they_are() -> None:
    html = """
    <header><a href="/"><img src="/img/logo.svg?v=2" alt="Atölye logosu"> Atölye</a></header>
    <main><p>Yeni masa. <img src="masa.jpg" alt="Meşe masa"></p><img src="x.png"></main>
    """

    page = extract_text(html, 4)

    # The limit is for the text; every described image stays, also outside the main part.
    assert [(i.file_name, i.alt, i.context) for i in page.images] == [
        ("logo.svg", "Atölye logosu", "Atölye"),
        ("masa.jpg", "Meşe masa", "Yeni masa."),
    ]
    assert page.text == "Yeni"
