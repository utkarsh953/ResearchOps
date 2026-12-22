"""T3.1: SSRF-safe fetching (S3.6). No real network: DNS is a fake resolver (socket.getaddrinfo
is patched) and HTTP goes through httpx.MockTransport."""
import math
import socket

import httpx
import pytest

from researchops.tools.fetch import MAX_BYTES, UnsafeURL, check_url, fetch_text

PUBLIC = "93.184.216.34"          # a public address (example.org's, historically)

# What the fake DNS answers. IP literals resolve to themselves; unknown names fail.
FAKE_DNS = {
    "example.org": [PUBLIC],
    "news.example.org": [PUBLIC],
    "localhost": ["127.0.0.1", "::1"],
    "sneaky.example.org": [PUBLIC, "10.0.0.7"],   # one public, one private address
}


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        try:
            ips = [str(__import__("ipaddress").ip_address(host))]      # an IP literal
        except ValueError:
            if host not in FAKE_DNS:
                raise socket.gaierror(socket.EAI_NONAME, "Name or service not known") from None
            ips = FAKE_DNS[host]
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "",
                 (ip, port or 0)) for ip in ips]
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


# ---------- check_url ----------

BLOCKED = [
    "http://127.0.0.1/",                              # loopback
    "http://localhost/admin",                         # name that resolves to loopback
    "http://169.254.169.254/latest/meta-data/",       # AWS EC2 metadata (instance credentials)
    "http://169.254.170.2/v2/credentials",            # AWS ECS task metadata
    "http://10.0.0.5/",                               # private network
    "http://192.168.1.1/",                            # private network (home router)
    "http://[::1]/",                                  # IPv6 loopback
    "http://[::ffff:10.0.0.1]/",                      # IPv4 10.0.0.1 disguised as IPv6
    "file:///etc/passwd",                             # not http(s)
    "ftp://example.org/file.txt",                     # not http(s)
    "http://example.org:6379/",                       # Redis port
]


@pytest.mark.parametrize("url", BLOCKED)
async def test_unsafe_urls_are_blocked(url):
    # Acceptance (T3.1), criterion 1.
    with pytest.raises(UnsafeURL):
        await check_url(url)


async def test_public_url_is_allowed():
    await check_url("https://example.org/article")          # no exception
    await check_url("http://example.org:443/x")              # explicit 443 is fine


async def test_any_private_address_blocks_the_host():
    # "Only public" means ALL addresses: an attacker's DNS can return a mix.
    with pytest.raises(UnsafeURL, match="non-public"):
        await check_url("https://sneaky.example.org/")


async def test_unresolvable_host_is_blocked():
    with pytest.raises(UnsafeURL, match="cannot resolve"):
        await check_url("https://no-such-host.invalid/")


# ---------- fetch_text ----------

ARTICLE = """<html><head><title>T</title></head><body>
<nav><ul><li><a href="/">Home</a></li><li><a href="/shop">Shop now</a></li></ul></nav>
<article><h1>How mRNA vaccines work</h1>
<p>mRNA vaccines give cells instructions to make a harmless piece of the spike protein. The immune
system then learns to recognise it, so it can react quickly if the real virus appears later.</p>
<p>The mRNA is wrapped in lipid nanoparticles, tiny fat bubbles that protect it and help it enter
cells. Once the protein is made, the cell breaks the mRNA down within days.</p>
<p>The mRNA never enters the cell nucleus and does not change DNA. Clinical trials with tens of
thousands of people showed high efficacy against severe disease.</p>
</article>
<footer>Copyright 2026 Example Corp. Subscribe to our newsletter.</footer></body></html>"""


class Server:
    """Fake web server: url -> response factory. Records every URL actually requested."""

    def __init__(self, routes):
        self.routes, self.requested = routes, []

    def client(self):
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            self.requested.append(url)
            return self.routes[url]()
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)


def html(body=ARTICLE):
    return lambda: httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"},
                                  text=body)


def redirect(to):
    return lambda: httpx.Response(302, headers={"location": to})


async def test_redirect_to_metadata_address_is_blocked():
    # Acceptance (T3.1), criterion 2: a public page redirects to the cloud metadata service.
    server = Server({"https://example.org/a": redirect("http://169.254.169.254/latest/meta-data/")})
    async with server.client() as client:
        with pytest.raises(UnsafeURL):
            await fetch_text("https://example.org/a", client=client)
    assert server.requested == ["https://example.org/a"]     # the metadata URL was never called


async def test_safe_redirect_is_followed():
    server = Server({"https://example.org/old": redirect("/new"),           # relative location
                     "https://example.org/new": html()})
    async with server.client() as client:
        text = await fetch_text("https://example.org/old", client=client)
    assert "lipid nanoparticles" in text
    assert server.requested == ["https://example.org/old", "https://example.org/new"]


async def test_too_many_redirects_raise():
    server = Server({f"https://example.org/{i}": redirect(f"https://example.org/{i + 1}")
                     for i in range(10)})
    async with server.client() as client:
        with pytest.raises(UnsafeURL, match="too many redirects"):
            await fetch_text("https://example.org/0", client=client)
    assert len(server.requested) == 4                         # 1 + MAX_REDIRECTS hops


class CountingBody(httpx.AsyncByteStream):
    """A streamed body that counts how many chunks the client actually read."""

    def __init__(self, chunk: bytes, n: int):
        self.chunk, self.n, self.read = chunk, n, 0

    async def __aiter__(self):
        for _ in range(self.n):
            self.read += 1
            yield self.chunk


async def test_pdf_returns_empty_without_downloading_the_body():
    # Acceptance (T3.1), criterion 3.
    body = CountingBody(b"%PDF-1.7 ...", 100)
    server = Server({"https://example.org/paper.pdf":
                     lambda: httpx.Response(200, headers={"content-type": "application/pdf"},
                                            stream=body)})
    async with server.client() as client:
        assert await fetch_text("https://example.org/paper.pdf", client=client) == ""
    assert body.read == 0


async def test_trafilatura_extracts_article_text():
    # Acceptance (T3.1), criterion 4: main text kept, menu and footer dropped.
    server = Server({"https://news.example.org/story": html()})
    async with server.client() as client:
        text = await fetch_text("https://news.example.org/story", client=client)
    assert "How mRNA vaccines work" in text
    assert "does not change DNA" in text
    assert "Shop now" not in text and "Copyright" not in text


async def test_download_stops_at_max_bytes():
    chunk = b"<p>" + b"a" * 99_997 + b"</p>"                  # about 100 KB
    body = CountingBody(chunk, 100)                            # 10 MB offered
    server = Server({"https://example.org/huge":
                     lambda: httpx.Response(200, headers={"content-type": "text/html"},
                                            stream=body)})
    async with server.client() as client:
        await fetch_text("https://example.org/huge", client=client)
    # It reads until the body is over MAX_BYTES, then stops: 20 of the 100 chunks.
    assert body.read == math.ceil((MAX_BYTES + 1) / len(chunk)) == 20


async def test_http_error_raises():
    # A 404 raises; the Week 3 researcher fetches with return_exceptions, so one bad page
    # just keeps its search snippet.
    server = Server({"https://example.org/gone": lambda: httpx.Response(404)})
    async with server.client() as client:
        with pytest.raises(httpx.HTTPStatusError):
            await fetch_text("https://example.org/gone", client=client)
