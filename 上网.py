import asyncio
import math
import queue
import time
import random
import socket
import hashlib
import logging
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatch
from typing import List, Tuple, Iterable, Callable, Dict, Hashable, Optional

import httpx
import orjson
import prometheus_client

from 打点 import tqdm, tqdm面板, 计时打点, 直方图打点
import 分析
import 信息
import 配置
from 文 import 缩, 摘要, 批量摘要
from 存储 import 融合之门
from 网站 import 超网站信息, 网站
from 配置 import (
    爬取线程数,
    爬取并发数,
    爬取集中度,
    单网页最多关键词,
    入口,
    存储位置,
    最大epoch,
    预期繁荣网站比例,
    收获服务器端口,
)
from utils import tqdm_exception_logger, 坏, 检测语言, netloc, html结构特征


面板 = tqdm面板(['访问url数', '访问成功url数', '获取域名基本信息次数', '获取词数', '获取词数(英文)', '发送队列长度', '发送次数', '发送失败次数', '爬取线程数', '当前epoch进度'])
繁荣打点 = 直方图打点('访问url繁荣', [0, 0.1, 0.3, 0.7, 1.5, 3.1, 6.3, 12, 25, 50, 100, 200, 400, 800, 1600, float("inf")])
url域名分布打点 = 直方图打点('url域名分布', [1, 2, 3, 5, 7, 11, 17, 25, 38, 57, 86, 129, 194, 291, 437, 656, float("inf")])
try:
    prometheus_client.start_http_server(14950)
except OSError:
    pass

门 = 融合之门(存储位置 / '门')
繁荣表 = 信息.繁荣表()
面板['发送队列长度'].total = 队列最大长度 = 300000
队: queue.Queue = queue.Queue(maxsize=队列最大长度)

# Direct localhost client (trust_env=False bypasses broken external proxy, #26/#45)
_local_client = httpx.Client(trust_env=False, timeout=15.0)
_harvest_url = f'http://127.0.0.1:{收获服务器端口}/l'


def 允许爬取(url: str) -> bool:
    """Filter URLs by 配置.允许域名 if configured (#21/#51)."""
    patterns = getattr(配置, '允许域名', ())
    if not patterns:
        return True
    loc = netloc(url).lower().split(':', 1)[0]
    for p in patterns:
        pl = p.lower()
        apex = pl[2:] if pl.startswith('*.') else pl
        if loc == apex or fnmatch(loc, pl) or fnmatch(loc, '*.' + apex):
            return True
    return False


def 真送(data):
    面板['发送次数'].update(1)
    try:
        r = _local_client.post(_harvest_url, content=orjson.dumps(data))
        r.raise_for_status()
    except Exception as e:
        面板['发送失败次数'].update(1)
        logging.debug(f'发送到收获服务器失败: {e!r}')


def 真送循环():
    while True:
        batch = []
        try:
            batch.append(队.get(timeout=0.5))
            while len(batch) < 64:
                try:
                    batch.append(队.get_nowait())
                except queue.Empty:
                    break
        except queue.Empty:
            continue
        except Exception as e:
            tqdm_exception_logger(e)
            continue
        真送(batch if len(batch) > 1 else batch[0])


def 送(data):
    try:
        队.put_nowait(data)
    except queue.Full:
        面板['发送失败次数'].update(1)
    if random.random() < 0.1:
        面板['发送队列长度'].n = 队.qsize()
        面板['发送队列长度'].refresh()


def _处理已抓页面(url: str, r: Tuple[str, str, str, List[str], str, Dict[str, str], str, str]) -> List[str]:
    title, description, text, href, 真url, 重定向表, raw, 服务器类型 = r
    if len(url) < 250:
        if 重定向表:
            for k, v in 重定向表.items():
                b = netloc(k)
                息 = 超网站信息[b]
                息.重定向[k] = v
                if len(息.重定向) > 50:
                    息.重定向 = dict(sorted(息.重定向.items(), key=lambda x: random.random() - (x[0] == f'https://{b}/'))[:40])
                超网站信息[b] = 息
        门[真url] = [title, description[:256], text[:256], int(time.time())]
        l = 分析.龙(title, description, text)
        if l:
            l = sorted(l, key=lambda x: x[1], reverse=True)[:单网页最多关键词]
            面板['获取词数'].update(len(l))
            面板['获取词数(英文)'].update(sum(1 for x in l if x[0].isascii()))
            送([真url, l])
    return [h for h in href if 允许爬取(h)]


@计时打点
def 摘(url: str) -> Tuple[str, str, str, List[str], str, Dict[str, str], str, str]:
    r = 摘要(url, timeout=10)
    _处理已抓页面(url, r)
    return r


def 再装填(b: str, x: 网站):
    try:
        if x.质量 is None or x.特征 is None or x.关键词 is None or x.https可用 is None or x.结构 is None:
            x.质量, x.特征, x.关键词, https可用, x.结构, 服务器类型 = 域名基本信息(b)
            if not x.https可用:
                x.https可用 = https可用
            if 服务器类型 and not x.服务器类型:
                x.服务器类型 = [服务器类型]
    except Exception as e:
        tqdm_exception_logger(e)
    try:
        if x.ip is None:
            x.ip = [i[4][0] for i in socket.getaddrinfo(b, 443, 0, 0, socket.SOL_TCP)][:3]
    except Exception as e:
        tqdm_exception_logger(e)


def 域名基本信息(域名: str) -> Tuple[float, tuple, List[str], bool, str, str]:
    面板['获取域名基本信息次数'].update(1)
    try:
        title, description, text, href, 真url, 重定向表, raw, 服务器类型 = 摘(f'https://{域名}/')
        https可用 = True
    except Exception:
        title, description, text, href, 真url, 重定向表, raw, 服务器类型 = 摘(f'http://{域名}/')
        https可用 = False
    s = 1.0
    if not title:
        s *= 0.2
    if not description:
        s *= 0.7
    if not https可用:
        s *= 0.8
    if 'm' in 域名.split('.'):
        s *= 0.6
    z = ' '.join([title, description, text])
    e = z.encode('utf8')
    特征 = (len(z), hashlib.md5(e).hexdigest(), sum(e))
    结构 = html结构特征(raw)
    关键词 = [x[0] for x in sorted(分析.龙('', '', text), key=lambda x: -x[1])[:40]]
    return s, 特征, 关键词, https可用, 结构, 服务器类型


def 超吸(url: str) -> List[str]:
    面板['访问url数'].update(1)
    面板['当前epoch进度'].update(1)
    if not 允许爬取(url):
        return []
    try:
        try:
            繁荣打点.observe(繁荣表.get(netloc(url), 0))
        except Exception as e:
            tqdm_exception_logger(e)
        try:
            title, description, text, href, 真url, 重定向表, raw, 服务器类型 = 摘(url)
        except Exception as e:
            logging.warning(f'抓取失败 {url}: {type(e).__name__}: {e}')
            b = netloc(url)
            息 = 超网站信息[b]
            if 息.ip is None:
                try:
                    息.ip = [i[4][0] for i in socket.getaddrinfo(b, 443, 0, 0, socket.SOL_TCP)][:3]
                except Exception:
                    pass
            if 息.成功率 is None:
                息.成功率 = 0
            息.成功率 *= 0.99
            超网站信息[b] = 息
            raise e
        else:
            面板['访问成功url数'].update(1)
            b = netloc(真url)
            超b = 缩(真url)

            息 = 超网站信息[b]
            息.访问次数 += 1
            息.最后访问时间 = int(time.time())
            if 息.成功率 is None:
                息.成功率 = 1
            if 真url.startswith('https://'):
                息.https可用 = True
            息.成功率 = 息.成功率 * 0.99 + 0.01
            再装填(b, 息)
            try:
                if 服务器类型 and 服务器类型 not in 息.服务器类型:
                    息.服务器类型.append(服务器类型)
                    息.服务器类型 = 息.服务器类型[-5:]
                if 息.访问次数 < 10 or random.random() < 0.1:
                    语种 = 检测语言(' '.join((title, description, text)))
                    更新强度 = min(0.2, 1 / (息.访问次数 ** 0.5))
                    td = {k: v * (1 - 更新强度) for k, v in 息.语种.items()}
                    td[语种] = td.get(语种, 0) + 更新强度
                    息.语种 = td
                    外href = [h for h in href if 缩(h) != 超b]
                    息.链接 += random.sample(外href, min(10, len(外href)))
                    if len(息.链接) > 250:
                        息.链接 = random.sample(息.链接, 200)
            except Exception as e:
                tqdm_exception_logger(e)
            超网站信息[b] = 息

            if 超b != b:
                超息 = 超网站信息[超b]
                超息.访问次数 += 0.2
                再装填(超b, 超息)
                超网站信息[超b] = 超息
            href = [h for h in href if 允许爬取(h)]
            if len(href) > 100:
                外href = [h for h in href if 缩(h) != 超b]
                href = random.sample(href, 100)
                if 外href:
                    href += random.sample(外href, min(len(外href), 3))
            return href
    except Exception as e:
        # Issue #48: log exception details so empty queue causes are diagnosable
        tqdm_exception_logger(e, log_path=str(存储位置 / 'logs'))
        return []


def 纯化(hash_f: Callable[[str], Hashable], a: Iterable[str], k: float) -> List[str]:
    d = {}
    a = [*a]
    random.shuffle(a)
    for url in a:
        d.setdefault(hash_f(url), []).append(url)
    上限 = 10
    if len(d) > 1:
        上限 = max(10, int(sum(sorted([int(len(v) ** k) for v in d.values()])[:-1]) * 0.6))
    res = []
    for v in d.values():
        sn = 1 + min(上限, int(len(v) ** k))
        res += v[:sn]
    random.shuffle(res)
    return res


def 重整(url_list: List[Tuple[str, float]]) -> List[str]:
    def 计算兴趣(域名: str, 已访问次数: int) -> float:
        限制 = 繁荣表.get(域名, 0) * 500 + 50
        b = 0.1 ** (1 / 限制)
        return b ** 已访问次数

    def 喜欢(item: Tuple[str, float]) -> float:
        url, 基本权重 = item
        b = netloc(url)
        息 = 缓存信息[b]
        if 息.语种:
            中文度 = 息.语种.get('zh', 0) / sum(息.语种.values())
        else:
            中文度 = 0.5
        已访问次数, 质量 = 息.访问次数, 息.质量 or 1
        超b = 缩(url)
        兴趣 = 计算兴趣(b, 已访问次数)
        if 超b == b:
            兴趣2 = 1
        else:
            超息 = 缓存信息[超b]
            已访问次数2 = 超息.访问次数
            兴趣2 = 计算兴趣(超b, 已访问次数2)
        繁荣 = min(62, 繁荣表.get(b, 0))
        if 繁荣 > 0:
            繁荣 += 0.5
        荣 = math.log2(2 + 繁荣) + 1
        return (0.1 + 中文度) * min(0.05 + 兴趣, 0.05 + 兴趣2) * 质量 * (1 - 坏(url)) * 基本权重 * 荣

    if len(url_list) > 10_0000:
        url_list = random.sample(url_list, 10_0000)
    urls = [url for url, _ in url_list]
    domains = {netloc(url) for url in urls} | {缩(url) for url in urls}
    缓存信息 = 超网站信息.get_many(domains)
    a = random.choices(url_list, weights=[喜欢(item) for item in url_list], k=min(45000, len(url_list) // 3 + 250))
    a = {url for url, _ in a}
    res = 纯化(lambda url: 缩(url), a, 爬取集中度)
    res_https = [i for i in res if i.startswith('https://')]
    res_http = [i for i in res if not i.startswith('https://')]
    if len(res_http) > len(res_https) // 4 and res_https:
        res_http = random.sample(res_http, len(res_https) // 4)
    res = res_http + res_https
    res_荣 = [i for i in res if 信息.荣(i)]
    res_不荣 = [i for i in res if not 信息.荣(i)]
    n = int(len(res_荣) * (1 - 预期繁荣网站比例) / 预期繁荣网站比例)
    if len(res_不荣) > n:
        res_不荣 = random.sample(res_不荣, max(len(res_不荣) - len(res) // 10, n))
    res = res_荣 + res_不荣
    random.shuffle(res)
    return res


打点 = []


def _计算线程数():
    return (1.2 - (队.qsize() / 队列最大长度)) / 1.2 * 爬取线程数


async def bfs_async(
    start: str,
    epoch: int = 最大epoch,
    *,
    max_workers: int = 爬取并发数,
    乖: bool = True,
    timeout: float = 10.0,
    cooldown: Optional[float] = None,
    limit_per_host: int = 128,
) -> Dict[str, int]:
    """High-concurrency async BFS crawler capable of running 1000+ concurrent workers cleanly."""
    吸过 = set()
    seeds = [start, *getattr(配置, '优先网址', ())]
    q = [u for u in dict.fromkeys(seeds) if 允许爬取(u)]
    stats = {'visited': 0, 'succeeded': 0, 'keywords': 0, 'epochs': 0}

    for ep in range(epoch):
        if not q:
            logging.warning('队列空了，坏！请检查入口URL可达性、代理配置或 savedata/logs 下的错误日志。')
            break
        吸过.update(q)
        results = await 批量摘要(
            q,
            乖=乖,
            timeout=timeout,
            max_workers=max_workers,
            limit_per_host=limit_per_host,
            cooldown=cooldown,
        )
        新q = []
        meta_batch = {}
        now = int(time.time())
        for url, r in zip(q, results):
            stats['visited'] += 1
            title, description, text, href, 真url, 重定向表, raw, 服务器类型 = r
            if not raw:
                continue
            stats['succeeded'] += 1
            if len(url) < 250:
                meta_batch[真url] = [title, description[:256], text[:256], now]
                kws = 分析.龙(title, description, text)
                if kws:
                    kws = sorted(kws, key=lambda x: x[1], reverse=True)[:单网页最多关键词]
                    stats['keywords'] += len(kws)
                    送([真url, kws])
            valid_href = [h for h in href if h not in 吸过 and 允许爬取(h)]
            n = len(valid_href)
            if n:
                w = 1.0 / n
                for h in valid_href:
                    新q.append((h, w))
        if meta_batch:
            门.update_batch(meta_batch)
        stats['epochs'] = ep + 1
        if not 新q:
            break
        q = 重整(新q)
    return stats


def bfs(start: str, epoch=最大epoch):
    吸过 = set()
    seeds = [start, *getattr(配置, '优先网址', ())]
    q = [u for u in dict.fromkeys(seeds) if 允许爬取(u)]
    线程数 = _计算线程数()
    for ep in tqdm(range(epoch), ncols=60, desc='epoch'):
        吸过 |= {*q}
        新q = []
        线程数 = sorted([线程数 * 0.9 + _计算线程数() * 0.1, _计算线程数() + 2, _计算线程数() - 2])[1]
        面板['爬取线程数'].n = 线程数
        面板['爬取线程数'].total = 爬取线程数
        面板['爬取线程数'].refresh()
        面板['当前epoch进度'].update(-面板['当前epoch进度'].n)
        面板['当前epoch进度'].total = len(q)