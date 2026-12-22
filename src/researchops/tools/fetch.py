# src/researchops/tools/fetch.py  (Week 3, with SSRF protection)
import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura

MAX_BYTES = 2_000_000            # 2 MB is plenty for an article
MAX_REDIRECTS = 3
ALLOWED_TYPES = ("text/html", "text/plain", "application/xhtml+xml")


class UnsafeURL(Exception):
    """The URL points somewhere our server must never call."""


def _ip_is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped     # ::ffff:10.0.0.1 is really 10.0.0.1
    return addr.is_global and not addr.is_multicast


async def check_url(url: str) -> None:
    """Allow only http(s) URLs whose host resolves ONLY to public IP addresses.
    Blocks localhost, private networks (10.x, 192.168.x...), link-local
    169.254.x.x (cloud metadata service) and other reserved ranges."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL(f"scheme/host not allowed: {url}")
    if parts.port not in (None, 80, 443):
        raise UnsafeURL(f"port not allowed: {url}")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(parts.hostname, None,
                                                             type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise UnsafeURL(f"cannot resolve {parts.hostname}") from e
    ips = {info[4][0] for info in infos}
    if not ips or not all(_ip_is_public(ip) for ip in ips):
        raise UnsafeURL(f"{parts.hostname} resolves to a non-public address")


async def fetch_text(url: str, client: httpx.AsyncClient | None = None) -> str:
    """Download a page safely and return its main text ('' if not usable)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0), follow_redirects=False,
                                         headers={"User-Agent": "ResearchOps/1.0"})
    try:
        for _ in range(MAX_REDIRECTS + 1):
            await check_url(url)                      # re-check EVERY hop
            async with client.stream("GET", url) as resp:
                if resp.is_redirect:
                    url = urljoin(url, resp.headers.get("location", ""))
                    continue
                resp.raise_for_status()
                ctype = resp.headers.get("content-type", "").split(";")[0].strip()
                if ctype not in ALLOWED_TYPES:
                    return ""
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:         # stop huge downloads early
                        break
            html = body.decode(resp.encoding or "utf-8", errors="replace")
            return trafilatura.extract(html) or ""    # strips menus, ads, footers
        raise UnsafeURL("too many redirects")
    finally:
        if own:
            await client.aclose()
