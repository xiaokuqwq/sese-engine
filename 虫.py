import asyncio
import logging
import random
import threading
import time
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

import aiohttp
import httpx
from protego import Protego

import 配置
from 配置 import 爬虫的名字, 爬虫冷却时间

logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)


class LoliError(Exception):
    ...


class _AllowAllRobots:
    def can_fetch(self, url: str, user_agent: str) -> bool:
        return True


_ALLOW_ALL = _AllowAllRobots()


def _should_bypass_proxy(host: str) -> bool:
    h = (host or '').split(':')[0].lower()
    return h in getattr(配置, '代理白名单', ('localhost', '127.0.0.1', '::1'))


_client_lock = threading.Lock()
_sync_client: Optional[httpx.Client] = None
_sync_direct_client: Optional[httpx.Client] = None


def _get_sync_client(host: str = '') -> httpx.Client:
    global _sync_client, _sync_direct_client
    proxy = getattr(配置, '代理', None)
    use_proxy = bool(proxy) and not _should_bypass_proxy(host)
    if use_proxy:
        if _sync_client is None:
            with _client_lock:
                if _sync_client is None:
                    _sync_client = httpx.Client(
                        proxy=proxy,
                        follow_redirects=True,
                        limits=httpx.Limits(max_connections=256, max_keepalive_connections=64),
                        trust_env=False,
                    )
        return _sync_client
    if _sync_direct_client is None:
        with _client_lock:
            if _sync_direct_client is None:
                _sync_direct_client = httpx.Client(
                    follow_redirects=True,
                    limits=httpx.Limits(max_connections=256, max_keepalive_connections=64),
                    trust_env=False,
                )
    return _sync_direct_client


@lru_cache(maxsize=2048)
def 萝卜(origin: str):
    """Fetch & parse robots.txt via protego (RFC 9309 + '*' wildcard support, replaces reppy)."""
    host = urlparse(origin).netloc
    client = _get_sync_client(host)
    try:
        r = client.get(f'{origin}/robots.txt', timeout=5, headers={'user-agent': 爬虫的名字})
        if r.status_code == 200 and r.text:
            return Protego.parse(r.text)
    except Exception:
        pass
    return _ALLOW_ALL


def _decode_bytes(data: bytes, charset: Optional[str]) -> str:
    if charset and charset.lower() not in ('iso-8859-1', 'latin-1', 'latin1'):
        try:
            return data.decode(charset, 'ignore')
        except LookupError:
            pass
    try:
        return data.decode('utf8')
    except UnicodeDecodeError:
        try:
            return data.decode('gbk')
        except UnicodeDecodeError:
            return data.decode('utf8', 'ignore')


def _重定向表(history) -> Dict[str, str]:
    out = {}
    for resp in history:
        if resp.status_code in (301, 308):
            loc = resp.headers.get('location')
            if loc:
                out[str(resp.url)] = loc
    return out


_rate_lock = threading.Lock()
限流计时: Dict[str, float] = {}


def _wait_domain_slot(netloc: str) -> None:
    """Non-recursive, thread-safe per-domain cooldown."""
    while True:
        with _rate_lock:
            now = time.monotonic()
            last = 限流计时.get(netloc, 0.0)
            wait = 爬虫冷却时间 - (now - last)
            if wait <= 0:
                限流计时[netloc] = now
                if len(限流计时) > 10000 and random.random() < 0.01:
                    cutoff = now - 爬虫冷却时间 - 1
                    for k in [k for k, v in 限流计时.items() if v < cutoff]:
                        del 限流计时[k]
                return
        time.sleep(wait * (0.5 + 0.5 * random.random()))


def 真爬(url: str, 乖=True, timeout=5, 大小限制=None) -> Tuple[str, str, Dict[str, str], str]:
    q = urlparse(url)
    if 乖:
        _wait_domain_slot(q.netloc)
        rp = 萝卜(f'{q.scheme}://{q.netloc}')
        if not rp.can_fetch(url, 爬虫的名字):
            raise LoliError('被禁了，不行！')

    client = _get_sync_client(q.netloc)

    def _fetch(headers, t):
        with client.stream('GET', url, timeout=t, headers=headers) as resp:
            status = resp.status_code
            if status == 404:
                raise LoliError('没有！没有！')
            if 400 <= status < 500:
                return status, None, str(resp.url), {}, ''
            resp.raise_for_status()
            ctype = resp.headers.get('content-type', '')
            if 'text/html' not in ctype.lower():
                raise LoliError(f'类型{ctype}不行！')
            if 大小限制:
                chunks = []
                total = 0
                for chunk in resp.iter_bytes(4096):
                    chunks.append(chunk)
                    total += len(chunk)
                    if total >= 大小限制:
                        break
                data = b''.join(chunks)[:大小限制]
            else:
                data = resp.read()
            text = _decode_bytes(data, resp.charset_encoding)
            return status, text, str(resp.url), _重定向表(resp.history), resp.headers.get('server', '')

    status, text, final_url, redirects, server = _fetch({'user-agent': 爬虫的名字}, timeout)
    if 400 <= status < 500:
        status, text, final_url, redirects, server = _fetch({}, max(1, timeout / 2))
        if 400 <= status < 500:
            raise LoliError(f'HTTP {status}')
    return text, final_url, redirects, server


def 爬(url: str, **d) -> Optional[Tuple[str, str, Dict[str, str], str]]:
    try:
        return 真爬(url, **d)
    except LoliError as e:
        logging.info(f'{url} {e}')
        return None


class AsyncCrawler:
    """High-concurrency aiohttp crawler engineered for 1000+ concurrent workers without deadlocks or FD exhaustion."""

    def __init__(
        self,
        *,
        max_workers: int = 1000,
        limit_per_host: int = 128,
        timeout: float = 5.0,
        乖: bool = True,
        大小限制: Optional[int] = None,
        cooldown: Optional[float] = None,
    ):
        self.max_workers = max(1, max_workers)
        self.limit_per_host = max(1, min(limit_per_host, self.max_workers))
        self.timeout = timeout
        self.乖 = 乖
        self.大小限制 = 大小限制
        self.cooldown = 爬虫冷却时间 if cooldown is None else cooldown
        self._sem = asyncio.Semaphore(self.max_workers)
        self._robots_cache: Dict[str, object] = {}
        self._robots_locks: Dict[str, asyncio.Lock] = {}
        self._domain_next: Dict[str, float] = {}
        self._session: Optional[aiohttp.ClientSession] = None

    async def __aenter__(self) -> 'AsyncCrawler':
        connector = aiohttp.TCPConnector(
            limit=self.max_workers,
            limit_per_host=self.limit_per_host,
            ttl_dns_cache=300,
            force_close=False,
        )
        client_timeout = aiohttp.ClientTimeout(total=self.timeout, connect=min(3.0, self.timeout))
        self._session = aiohttp.ClientSession(
            connector=connector,
            timeout=client_timeout,
            trust_env=False,
            auto_decompress=True,
        )
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _get_robots(self, origin: str):
        rp = self._robots_cache.get(origin)
        if rp is not None:
            return rp
        lock = self._robots_locks.setdefault(origin, asyncio.Lock())
        async with lock:
            rp = self._robots_cache.get(origin)
            if rp is not None:
                return rp
            try:
                assert self._session is not None
                async with self._session.get(
                    f'{origin}/robots.txt',
                    headers={'user-agent': 爬虫的名字},
                    timeout=aiohttp.ClientTimeout(total=min(5.0, self.timeout)),
                ) as resp:
                    if resp.status == 200:
                        txt = await resp.text(errors='ignore')
                        rp = Protego.parse(txt)
                    else:
                        rp = _ALLOW_ALL
            except Exception:
                rp = _ALLOW_ALL
            self._robots_cache[origin] = rp
            if len(self._robots_cache) > 4096:
                self._robots_cache.pop(next(iter(self._robots_cache)))
            return rp

    async def _acquire_domain_slot(self, host: str) -> None:
        if not self.乖 or self.cooldown <= 0:
            return
        now = time.monotonic()
        next_ok = self._domain_next.get(host, 0.0)
        slot = max(now, next_ok)
        self._domain_next[host] = slot + self.cooldown
        delay = slot - now
        if delay > 0:
            await asyncio.sleep(delay)

    async def fetch_one(self, url: str) -> Optional[Tuple[str, str, Dict[str, str], str]]:
        assert self._session is not None
        q = urlparse(url)
        proxy = getattr(配置, '代理', None)
        use_proxy = proxy if (proxy and not _should_bypass_proxy(q.netloc)) else None

        async with self._sem:
            if self.乖:
                rp = await self._get_robots(f'{q.scheme}://{q.netloc}')
                if not rp.can_fetch(url, 爬虫的名字):
                    return None
                await self._acquire_domain_slot(q.netloc)

            try:
                async with self._session.get(
                    url,
                    headers={'user-agent': 爬虫的名字},
                    proxy=use_proxy,
                    allow_redirects=True,
                ) as resp:
                    if resp.status == 404:
                        return None
                    if 400 <= resp.status < 500:
                        return None
                    if resp.status >= 400:
                        return None
                    ctype = resp.headers.get('Content-Type', '')
                    if 'text/html' not in ctype.lower():
                        return None
                    if self.大小限制:
                        data = await resp.content.read(self.大小限制)
                    else:
                        data = await resp.read()
                    text = _decode_bytes(data, resp.charset)
                    redirects = {}
                    for h in resp.history:
                        if h.status in (301, 308):
                            loc = h.headers.get('Location')
                            if loc:
                                redirects[str(h.url)] = loc
                    return text, str(resp.url), redirects, resp.headers.get('Server', '')
            except Exception as e:
                logging.debug(f'async fetch failed {url}: {e!r}')
                return None

    async def fetch_many(self, urls: Iterable[str]) -> List[Optional[Tuple[str, str, Dict[str, str], str]]]:
        """Run up to max_workers concurrent worker coroutines over a bounded task queue."""
        url_list = list(urls)
        n = len(url_list)
        if n == 0:
            return []
        results: List[Optional[Tuple[str, str, Dict[str, str], str]]] = [None] * n
        queue: asyncio.Queue[Optional[Tuple[int, str]]] = asyncio.Queue()
        for idx, u in enumerate(url_list):
            queue.put_nowait((idx, u))
        num_workers = min(self.max_workers, n)
        for _ in range(num_workers):
            queue.put_nowait(None)

        async def worker():
            while True:
                item = await queue.get()
                if item is None:
                    return
                idx, u = item
                results[idx] = await self.fetch_one(u)

        await asyncio.gather(*(worker() for _ in range(num_workers)))
        return results
