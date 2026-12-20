import pytest

from sitescope.core.urlguard import check_address, normalize

PUBLIC_IP = "93.184.216.34"

BAD_ADDRESSES = [
    # scheme and port
    ("ftp", "example.com", 443, PUBLIC_IP, "scheme"),
    ("file", "example.com", 443, PUBLIC_IP, "scheme"),
    ("gopher", "example.com", 80, PUBLIC_IP, "scheme"),
    ("http", "example.com", 8080, PUBLIC_IP, "port"),
    ("https", "example.com", 22, PUBLIC_IP, "port"),
    # host spelling
    ("http", "", 80, PUBLIC_IP, "empty_host"),
    ("http", "user@example.com", 80, PUBLIC_IP, "userinfo"),
    ("http", "exa mple.com", 80, PUBLIC_IP, "invalid_host"),
    ("http", "example.com\\evil", 80, PUBLIC_IP, "invalid_host"),
    ("http", "127.0.0.1", 80, "127.0.0.1", "ip_literal_host"),
    ("http", PUBLIC_IP, 80, PUBLIC_IP, "ip_literal_host"),
    ("http", "2130706433", 80, "127.0.0.1", "ip_literal_host"),
    ("http", "0x7f000001", 80, "127.0.0.1", "ip_literal_host"),
    ("http", "0177.0.0.1", 80, "127.0.0.1", "ip_literal_host"),
    ("http", "127.1", 80, "127.0.0.1", "ip_literal_host"),
    ("http", "0x7f.0.0.1", 80, "127.0.0.1", "ip_literal_host"),
    ("http", "0X7F.1", 80, "127.0.0.1", "ip_literal_host"),
    ("http", "::1", 80, "::1", "ip_literal_host"),
    ("http", "[::1]", 80, "::1", "ip_literal_host"),
    ("http", "::ffff:127.0.0.1", 80, "127.0.0.1", "ip_literal_host"),
    # cloud metadata
    ("http", "metadata.google.internal", 80, PUBLIC_IP, "metadata"),
    ("http", "Metadata.Google.Internal.", 80, PUBLIC_IP, "metadata"),
    ("http", "example.com", 80, "169.254.169.254", "metadata"),
    ("http", "example.com", 80, "::ffff:169.254.169.254", "metadata"),
    # resolved address ranges
    ("http", "example.com", 80, "10.0.0.5", "private_ip"),
    ("http", "example.com", 80, "172.16.0.1", "private_ip"),
    ("https", "example.com", 443, "192.168.1.1", "private_ip"),
    ("http", "example.com", 80, "127.0.0.1", "private_ip"),
    ("http", "example.com", 80, "169.254.1.1", "private_ip"),
    ("http", "example.com", 80, "100.64.0.1", "private_ip"),
    ("http", "example.com", 80, "224.0.0.1", "private_ip"),
    ("http", "example.com", 80, "240.0.0.1", "private_ip"),
    ("http", "example.com", 80, "255.255.255.255", "private_ip"),
    ("http", "example.com", 80, "0.0.0.0", "private_ip"),
    ("http", "example.com", 80, "192.0.2.1", "private_ip"),
    ("http", "example.com", 80, "198.18.0.1", "private_ip"),
    ("http", "example.com", 80, "::1", "private_ip"),
    ("http", "example.com", 80, "::", "private_ip"),
    ("http", "example.com", 80, "fe80::1", "private_ip"),
    ("http", "example.com", 80, "fc00::1", "private_ip"),
    ("http", "example.com", 80, "ff02::1", "private_ip"),
    ("http", "example.com", 80, "2001:db8::1", "private_ip"),
    # IPv4 carried inside IPv6
    ("http", "example.com", 80, "::ffff:10.0.0.1", "embedded_ipv4"),
    ("http", "example.com", 80, f"::ffff:{PUBLIC_IP}", "embedded_ipv4"),
    ("http", "example.com", 80, "64:ff9b::a00:1", "embedded_ipv4"),
    ("http", "example.com", 80, "2002:a00:1::", "embedded_ipv4"),
    ("http", "example.com", 80, "2001:0:a00:1::1", "embedded_ipv4"),
    ("http", "example.com", 80, "::169.254.169.254", "metadata"),
    ("http", "example.com", 80, "::ffff:0:169.254.169.254", "metadata"),
    ("http", "example.com", 80, "64:ff9b:1:a9fe:a9:fe00::", "metadata"),
    ("http", "example.com", 80, "::127.0.0.1", "embedded_ipv4"),
    ("http", "example.com", 80, "fec0::1", "private_ip"),
    ("http", "example.com", 80, "fe80::1%eth0", "private_ip"),
    ("http", "[example.com]", 80, PUBLIC_IP, "invalid_host"),
    ("http", "example.com..", 80, PUBLIC_IP, "invalid_host"),
    # not an address at all
    ("http", "example.com", 80, "not-an-ip", "invalid_ip"),
    ("http", "example.com", 80, "", "invalid_ip"),
    ("http", "example.com", 80, "0177.0.0.1", "invalid_ip"),
]

GOOD_ADDRESSES = [
    ("https", "example.com", 443, PUBLIC_IP),
    ("http", "example.com", 80, PUBLIC_IP),
    ("HTTPS", "Sub.Example.co.uk.", 443, "8.8.8.8"),
    ("https", "xn--iek-1lab.com", 443, "1.1.1.1"),
    ("https", "example.com", 443, "2606:2800:220:1:248:1893:25c8:1946"),
    ("http", "my_site.example.com", 80, PUBLIC_IP),
    ("http", "my-site.example.org", 80, "2001:4860:4860::8888"),
]


@pytest.mark.parametrize(("scheme", "host", "port", "ip", "reason"), BAD_ADDRESSES)
def test_check_address_rejects(
    scheme: str, host: str, port: int, ip: str, reason: str
) -> None:
    assert check_address(scheme, host, port, ip) == reason


def test_there_are_enough_bad_examples() -> None:
    assert len(BAD_ADDRESSES) >= 25
    assert len(GOOD_ADDRESSES) >= 5


@pytest.mark.parametrize(("scheme", "host", "port", "ip"), GOOD_ADDRESSES)
def test_check_address_allows_public_sites(
    scheme: str, host: str, port: int, ip: str
) -> None:
    assert check_address(scheme, host, port, ip) is None


@pytest.mark.parametrize(
    ("scheme", "host", "port", "ip"),
    [
        ("http", "127.0.0.1", 8765, "127.0.0.1"),
        ("http", "localhost", 8000, "127.0.0.1"),
        ("http", "localhost", 8000, "::1"),
        ("http", "::1", 8000, "::1"),
        ("http", "fixture.test", 80, "192.168.1.20"),
        ("https", "example.com", 443, PUBLIC_IP),
    ],
)
def test_allow_private_hosts_lets_local_addresses_through(
    scheme: str, host: str, port: int, ip: str
) -> None:
    assert check_address(scheme, host, port, ip, allow_private_hosts=True) is None


@pytest.mark.parametrize(
    ("scheme", "host", "port", "ip", "reason"),
    [
        ("http", "example.com", 80, "169.254.169.254", "metadata"),
        ("http", "169.254.169.254", 80, "169.254.169.254", "metadata"),
        ("http", "169.254.169.254", 80, "127.0.0.1", "metadata"),
        ("http", "metadata.google.internal", 80, "127.0.0.1", "metadata"),
        ("http", "localhost", 80, "::ffff:169.254.169.254", "metadata"),
        ("http", "::ffff:169.254.169.254", 80, "127.0.0.1", "metadata"),
        ("http", "localhost", 80, "64:ff9b::a9fe:a9fe", "metadata"),
        ("http", "localhost", 80, "2002:a9fe:a9fe::", "metadata"),
        ("http", "::a9fe:a9fe", 80, "127.0.0.1", "metadata"),
        # An IPv6 literal that carries an IPv4 address hides where it really points.
        ("http", "::ffff:10.0.0.5", 80, "127.0.0.1", "embedded_ipv4"),
        ("http", "localhost", 80, "64:ff9b:1:a9fe:a9:fe00::", "metadata"),
        ("ftp", "localhost", 21, "127.0.0.1", "scheme"),
        ("http", "", 80, "127.0.0.1", "empty_host"),
        ("http", "user@localhost", 80, "127.0.0.1", "userinfo"),
        ("http", "2130706433", 80, "127.0.0.1", "ip_literal_host"),
        ("http", "0x7f.1", 80, "127.0.0.1", "ip_literal_host"),
        ("http", "localhost", 80, "nope", "invalid_ip"),
    ],
)
def test_allow_private_hosts_still_rejects(
    scheme: str, host: str, port: int, ip: str, reason: str
) -> None:
    assert check_address(scheme, host, port, ip, allow_private_hosts=True) == reason


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://example.com/",
        "https://www.example.com/",
        "HTTPS://WWW.EXAMPLE.COM/Path?x=1#top",
        "http://Www.Example.Com:80/about",
        "https://example.com./",
        "  https://example.com  ",
    ],
)
def test_same_site_spellings_share_a_host(url: str) -> None:
    assert normalize(url).host == "example.com"


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://blog.example.com/", "blog.example.com"),
        ("https://www.blog.example.com/", "blog.example.com"),
        ("https://shop.example.com/", "shop.example.com"),
        ("https://www.com/", "www.com"),
        ("https://wwwexample.com/", "wwwexample.com"),
        ("https://Çiçek.com/", "xn--iek-1lab.com"),
        # full-width digits fold to an IP literal, which check_address then rejects
        ("http://１２７.0.0.1/", "127.0.0.1"),
    ],
)
def test_subdomains_are_separate_sites(url: str, host: str) -> None:
    assert normalize(url).host == host


@pytest.mark.parametrize(
    ("url", "start_url"),
    [
        ("http://example.com", "http://example.com/"),
        (
            "HTTPS://WWW.Example.com:443/Path?q=1#frag",
            "https://www.example.com/Path?q=1",
        ),
        ("http://Example.com:80/a", "http://example.com/a"),
        ("http://localhost:8765/index.html", "http://localhost:8765/index.html"),
    ],
)
def test_start_url_keeps_the_address_to_visit(url: str, start_url: str) -> None:
    assert normalize(url).start_url == start_url


@pytest.mark.parametrize(
    "url",
    [
        "",
        "example.com",
        "/just/a/path",
        "http://",
        "http:///path",
        "ftp://example.com/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://user:pw@example.com/",
        "http://example.com@127.0.0.1/",
        "http://evil.com\\@127.0.0.1/",
        "http://exa mple.com/",
        "http://example.com\\.evil.com/",
        # spellings browsers resolve differently from the standard library
        "http://straße.de/",
        "http://ς.gr/",
        "http://exam‍ple.com/",
        "http://a..b.com/",
        "http://example.com:99999/",
        "http://example.com:abc/",
        "http://[::1]/",
        "http://[not-ipv6]/",
    ],
)
def test_normalize_rejects_what_is_not_a_plain_web_address(url: str) -> None:
    with pytest.raises(ValueError):
        normalize(url)


def test_folded_ip_spelling_is_rejected_after_normalize() -> None:
    site = normalize("http://１２７.0.0.1/")
    assert check_address("http", site.host, 80, "127.0.0.1") == "ip_literal_host"
