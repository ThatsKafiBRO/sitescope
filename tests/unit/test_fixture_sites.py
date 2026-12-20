"""The three fixture sites are served locally with their per-site headers."""

import json
from pathlib import Path

import httpx2
import pytest
from selectolax.lexbor import LexborHTMLParser as HTMLParser

SITES_DIR = Path(__file__).parent.parent / "fixtures" / "sites"
SITES = ["good", "flawed", "multipage"]
MULTIPAGE_PATHS = [
    "/",
    "/hakkimizda.html",
    "/hizmetler.html",
    "/iletisim.html",
    "/gizlilik.html",
]


def get(url: str) -> httpx2.Response:
    return httpx2.get(url, trust_env=False)


@pytest.mark.parametrize("site", SITES)
def test_site_serves_its_home_page(fixture_sites: dict[str, str], site: str) -> None:
    response = get(fixture_sites[site] + "/")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert HTMLParser(response.text).css_first("h1") is not None


@pytest.mark.parametrize("site", SITES)
def test_site_sends_the_headers_from_its_headers_json(
    fixture_sites: dict[str, str], site: str
) -> None:
    expected = json.loads(
        (SITES_DIR / site / "headers.json").read_text(encoding="utf-8")
    )

    response = get(fixture_sites[site] + "/")

    assert expected
    for name, value in expected.items():
        assert response.headers[name] == value


@pytest.mark.parametrize("site", SITES)
def test_site_documents_its_deliberate_flaws(site: str) -> None:
    assert (SITES_DIR / site / "README.md").is_file()


def test_good_site_sends_hsts_and_csp(fixture_sites: dict[str, str]) -> None:
    headers = get(fixture_sites["good"] + "/").headers

    assert "max-age=" in headers["strict-transport-security"]
    assert "default-src" in headers["content-security-policy"]


def test_flawed_site_sends_no_hsts_but_keeps_csp(fixture_sites: dict[str, str]) -> None:
    headers = get(fixture_sites["flawed"] + "/").headers

    assert "strict-transport-security" not in headers
    assert "content-security-policy" in headers


def test_server_header_does_not_reveal_a_version(fixture_sites: dict[str, str]) -> None:
    server = get(fixture_sites["good"] + "/").headers.get("server", "")

    assert not any(char.isdigit() for char in server)


def test_good_home_page_has_title_description_and_image_alternatives(
    fixture_sites: dict[str, str],
) -> None:
    tree = HTMLParser(get(fixture_sites["good"] + "/").text)

    title = tree.css_first("title")
    description = tree.css_first('meta[name="description"]')
    assert title is not None and 10 <= len(title.text()) <= 60
    assert description is not None
    assert 50 <= len(description.attributes["content"] or "") <= 160
    assert tree.css("img")
    assert all(img.attributes.get("alt") for img in tree.css("img"))


def test_flawed_home_page_carries_its_markup_flaws(
    fixture_sites: dict[str, str],
) -> None:
    tree = HTMLParser(get(fixture_sites["flawed"] + "/").text)

    title = tree.css_first("title")
    assert title is not None and len(title.text()) > 60
    assert tree.css_first('meta[name="description"]') is None
    assert any("alt" not in img.attributes for img in tree.css("img"))
    assert tree.css_first(".low-contrast") is not None


def test_flawed_stylesheet_has_the_low_contrast_colour(
    fixture_sites: dict[str, str],
) -> None:
    response = get(fixture_sites["flawed"] + "/style.css")

    assert response.headers["content-type"] == "text/css; charset=utf-8"
    assert ".low-contrast" in response.text


@pytest.mark.parametrize("path", MULTIPAGE_PATHS)
def test_multipage_page_is_served_with_the_full_menu(
    fixture_sites: dict[str, str], path: str
) -> None:
    response = get(fixture_sites["multipage"] + path)

    assert response.status_code == 200
    links = {a.attributes["href"] for a in HTMLParser(response.text).css("nav a")}
    assert links == set(MULTIPAGE_PATHS)


def test_multipage_sitemap_lists_the_five_pages_on_the_local_address(
    fixture_sites: dict[str, str],
) -> None:
    base = fixture_sites["multipage"]

    response = get(base + "/sitemap.xml")

    assert response.headers["content-type"] == "application/xml; charset=utf-8"
    locs = [node.text() for node in HTMLParser(response.text).css("loc")]
    assert sorted(locs) == sorted(base + path for path in MULTIPAGE_PATHS)


def test_multipage_robots_txt_points_to_the_sitemap(
    fixture_sites: dict[str, str],
) -> None:
    base = fixture_sites["multipage"]

    response = get(base + "/robots.txt")

    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert f"Sitemap: {base}/sitemap.xml" in response.text.splitlines()


def test_missing_page_gets_the_custom_404_page(fixture_sites: dict[str, str]) -> None:
    response = get(fixture_sites["good"] + "/yok.html")

    assert response.status_code == 404
    assert "Sayfa bulunamadı" in response.text


@pytest.mark.parametrize("name", ["headers.json", "README.md"])
def test_site_metadata_files_are_not_served(
    fixture_sites: dict[str, str], name: str
) -> None:
    assert get(fixture_sites["good"] + "/" + name).status_code == 404


def test_head_request_returns_headers_without_a_body(
    fixture_sites: dict[str, str],
) -> None:
    response = httpx2.head(fixture_sites["good"] + "/", trust_env=False)

    assert response.status_code == 200
    assert int(response.headers["content-length"]) > 0
    assert response.content == b""
