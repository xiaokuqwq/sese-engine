import posixpath
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

import tldextract
from selectolax.lexbor import LexborHTMLParser

from 虫 import AsyncCrawler, 爬

_TLD_EXTRACTOR = tldextract.TLDExtract(suffix_list_urls=())


@lru_cache(maxsize=65536)
def 缩(url: str) -> str:
    t = _TLD_EXTRACTOR(url)
    return f'{t.domain}.{t.suffix}'


def 解析html(raw: str, 真url: str) -> Tuple[str, str, str, List[str]]:
    """Fast C-level HTML extraction via selectolax (Lexbor) using direct tag lookups."""
    if not raw:
        return '', '', '', []
    q = urlparse(真url)
    base = f'{q.scheme}://{q.netloc}'
    q_path = q.path or '/'

    tree = LexborHTMLParser(raw)

    titles = tree.tags('title')
    title = ' '.join(titles[0].text(strip=True).split()) if titles else ''

    description = ''
    for meta in tree.tags('meta'):
        attrs = meta.attributes
        name = attrs.get('name')
        if name and name.lower() == 'description':
            description = attrs.get('content') or ''
            break

    href: List[str] = []
    append_href = href.append
    scheme_prefix = f'{q.scheme}:'
    for a in tree.tags('a'):
        s = a.attributes.get('href')
        if not s:
            continue
        if '#' in s:
            s = s.split('#', 1)[0]
            if not s:
                continue
        if s.startswith('https://') or s.startswith('http://'):
            append_href(s)
        elif s.startswith('//'):
            append_href(scheme_prefix + s)
        elif ':' not in s.split('/', 1)[0]:
            if s.startswith('/'):
                append_href(base + posixpath.normpath(s))
            else:
                append_href(base + posixpath.normpath(posixpath.join(q_path, '..', s)))

    tree.strip_tags(['script', 'style', 'svg', 'title'])
    body = tree.body or tree.root
    text = ' '.join(body.text(separator=' ').split()) if body is not None else ''
    return title, description, text, href


def 摘要(url: str, **d) -> Tuple[str, str, str, List[str], str, Dict[str, str], str, str]:
    if t := 爬(url, **d):
        raw, 真url, 重定向表, 服务器类型 = t
    else:
        return '', '', '', [], url, {}, '', ''
    if not raw:
        return '', '', '', [], 真url, 重定向表, raw, 服务器类型
    title, description, text, href = 解析html(raw, 真url)
    return title, description, text, href, 真url, 重定向表, raw, 服务器类型


async def 批量摘要(
    urls: Iterable[str],
    *,
    乖: bool = True,
    timeout: float = 5.0,
    大小限制: Optional[int] = None,
    max_workers: int = 1000,
    limit_per_host: int = 128,
    cooldown: Optional[float] = None,
) -> List[Tuple[str, str, str, List[str], str, Dict[str, str], str, str]]:
    """Concurrently fetch & parse a batch of URLs with up to max_workers async workers."""
    url_list = list(urls)
    async with AsyncCrawler(
        max_workers=max_workers,
        limit_per_host=limit_per_host,
        timeout=timeout,
        乖=乖,
        大小限制=大小限制,
        cooldown=cooldown,
    ) as crawler:
        fetched = await crawler.fetch_many(url_list)

    out = []
    for orig_url, item in zip(url_list, fetched):
        if not item:
            out.append(('', '', '', [], orig_url, {}, '', ''))
            continue
        raw, 真url, 重定向表, 服务器类型 = item
        if not raw:
            out.append(('', '', '', [], 真url, 重定向表, raw, 服务器类型))
            continue
        title, description, text, href = 解析html(raw, 真url)
        out.append((title, description, text, href, 真url, 重定向表, raw, 服务器类型))
    return out
