import re
import time
import math
import heapq
import logging
import threading
import concurrent.futures
from fnmatch import fnmatch
from itertools import islice
from functools import lru_cache
from collections import Counter
from urllib.parse import unquote
from typing import List, Tuple, Optional, Iterator, Dict

import numpy as np
import flask
import httpx
import orjson
import rjieba
import prometheus_client
from rapidfuzz import process as _rf_process
from rapidfuzz.distance import Levenshtein as _RFLevenshtein
from waitress import serve

from 打点 import 计时打点
from utils import netloc, 坏, 计时
import 文
import 信息
import 配置
from 网站 import 超网站信息
from 存储 import 索引空间, 融合之门, LMDBMap
from 分析 import 分
from 配置 import (
    使用在线摘要,
    在线摘要限时,
    单键最多url,
    存储位置,
    权重每日衰减,
    语种权重,
    连续关键词权重,
    反向链接权重,
    减权关键词,
    减权关键词权重,
    人服务器端口,
)

logging.getLogger('werkzeug').setLevel(logging.ERROR)
threading.excepthook = lambda x: print(f'{x.thread} 遇到了exception: {repr(x.exc_value)}')

app = flask.Flask(__name__)
try:
    prometheus_client.start_http_server(14953)
except OSError:
    pass

反向索引 = 索引空间(存储位置 / '键')
门 = 融合之门(存储位置 / '门')
_摘要缓存 = LMDBMap(存储位置 / '缓存摘要', serialize=(orjson.dumps, orjson.loads), compress=True)

调整表 = 信息.调整表()
屏蔽词 = 信息.屏蔽词()


@app.route('/search')
def search():
    resp = _search()
    resp.headers['Access-Control-Allow-Origin'] = '*'
    return resp


_息 = lru_cache(maxsize=4096)(lambda b, _: 超网站信息[b])
息 = lambda b: _息(b, int(time.time()) // (3600 * 24))

@lru_cache(maxsize=4096)
def _域名加成(b: str, day_bucket: int):
    网站对象 = _息(b, day_bucket)
    语种 = 网站对象.语种
    词 = 网站对象.关键词 or ()
    中文度 = 语种.get('zh', 0)
    怪文度 = sum(语种.values()) - 中文度 - 语种.get('en', 0) - 语种.get('ja', 0)
    语种倍 = 1 + 中文度 * 语种权重 - 怪文度 * 语种权重
    时间 = 网站对象.最后访问时间 or 1648000000
    现在 = day_bucket * 86400
    过去天数 = max(0, min(180, (现在 - 时间) // 86400 - 1))
    时间倍 = 权重每日衰减 ** 过去天数
    坏词 = frozenset(减权关键词)
    词倍 = 1 - min(len(坏词.intersection(词)) * 减权关键词权重, 0.5) if 坏词 else 1.0
    return 语种倍, 时间倍, 词倍
_索引缓存 = lru_cache(maxsize=4096)(lambda idx_id, k, _bucket: 反向索引.get(k, []))
_门缓存 = lru_cache(maxsize=16384)(lambda gate_id, url, _bucket: 门.get(url))


def _match_site(loc: str, site: str) -> bool:
    loc_l = loc.lower()
    site_l = site.lower().strip()
    return fnmatch(loc_l, site_l) or fnmatch(loc_l, '*.' + site_l)


def _search():
    try:
        q = flask.request.args.get('q', '') or bytes.fromhex(flask.request.args.get('qh', '')).decode('utf8')
        kiss = []
        site = None
        for x in q.split():
            if t := re.findall('^site:(.*)$', x):
                site = t[0]
            else:
                kiss += 分(x, 多=False)
        kiss = [i for i in kiss if i not in 屏蔽词]
        assert len(kiss) < 20, '太多了，不行！'
        a, b = map(int, flask.request.args.get('slice', '0:10').split(':'))
        assert 0 <= a < b and b - a <= 20, '太长了，不行！'
        sli = slice(a, b)
        with 计时(kiss):
            结果, 总数 = 查询(kiss, sli, site)
            data = {
                '分词': kiss,
                '数量': {i: (len(反向索引[i]) if i in 反向索引 else 0) for i in kiss},
                '结果': 结果,
                '总数': 总数,
            }
        return app.response_class(
            response=orjson.dumps(data),
            status=200,
            mimetype='application/json',
        )
    except Exception as e:
        logging.exception(e)
        return app.response_class(
            response=orjson.dumps({'信息': str(e)}),
            status=500,
            mimetype='application/json',
        )


def 重排序(q):
    d = {}
    for v, url in q:
        d.setdefault(_url_static(url)[1], []).append((v, url))
    堆 = []
    for k, l in d.items():
        # q is already sorted descending; index 0 is highest score
        x = l[0]
        heapq.heappush(堆, (-x[0][0], 0, 1.0, x, k))
    while 堆:
        _, idx, mult, x, k = heapq.heappop(堆)
        yield x
        nxt = idx + 1
        l = d[k]
        if nxt < len(l):
            mult *= 0.125
            nx = l[nxt]
            heapq.heappush(堆, (-nx[0][0] * mult, nxt, mult, nx, k))


def _连续性(s: str, keys: List[str]) -> int:
    return sum((a + b in s) for a, b in zip(keys[:-1], keys[1:]))


def _重复性(l: List[str]) -> List[float]:
    n = len(l)
    if n == 0:
        return []
    if n == 1:
        return [0.0]
    mat = _rf_process.cdist(l, l, scorer=_RFLevenshtein.normalized_similarity)
    empty = np.array([not x for x in l], dtype=bool)
    if empty.any():
        mat[empty, :] = 0.0
        mat[:, empty] = 0.0
    # Lower triangle strictly below diagonal -> max similarity against any earlier title
    lower = np.tril(mat, k=-1)
    res = lower.max(axis=1).tolist()
    res[0] = 0.0
    return res


@lru_cache(maxsize=65536)
def _url_static(url: str):
    loc = netloc(url)
    荣值 = 1.0 + 信息.荣(url) * 反向链接权重
    调整 = 调整表.get(loc, 1.0)
    不喜欢 = 坏(url)
    base_mult = 荣值 * (1.0 - 不喜欢) * 调整 * 0.1
    return loc, loc.lower(), 荣值, 1.0 - 不喜欢, 调整, base_mult


@lru_cache(maxsize=4096)
def _索引预处理(idx_id: int, key: str, _bucket: int):
    l = 反向索引.get(key, [])
    n = len(l)
    if n < 单键最多url:
        default_v = 1 / 10000 * (max(100, n) / 单键最多url)
    else:
        default_v = max(1 / 10000, sorted((x[0] for x in l), reverse=True)[单键最多url - 1] / 2)
    log = math.log
    damped = {}
    raw = {}
    max_d = 0.0
    for v, url in l:
        raw[url] = v
        dv = (log((v - 0.06) * 40 + 1) / 40 + 0.06) if v > 0.06 else v
        damped[url] = dv
        if dv > max_d:
            max_d = dv
    damped_default = (log((default_v - 0.06) * 40 + 1) / 40 + 0.06) if default_v > 0.06 else default_v
    return raw, damped, damped_default, max_d


def 初步查询(keys: list, sli: slice, site: Optional[str] = None) -> Tuple[List[Tuple[tuple, str]], Dict[str, dict], int, Dict[str, int]]:
    记录: Dict[str, dict] = {}
    _idx_id = id(反向索引)
    _bucket = int(time.time()) // 300

    # Issue #43: allow standalone `site:domain` queries without keywords
    if not keys and site:
        候选_urls = [url for url, _ in 门.items() if _match_site(netloc(url), site)]
        if not 候选_urls:
            return [], 记录, 0, {}
        url_meta = [_url_static(u) for u in 候选_urls]
        域名计数 = Counter(m[0] for m in url_meta)
        总数 = len(候选_urls)
        相关s = [1.0] * 总数
    else:
        key_data = [_索引预处理(_idx_id, k, _bucket) for k in keys]
        n_keys = len(keys)
        site_l = site.lower().strip() if site else None
        site_sub = ('*.' + site_l) if site_l else None

        if n_keys == 1:
            raw0, damped0, _, _ = key_data[0]
            if not raw0:
                return [], 记录, 0, {}
            候选_urls = list(damped0.keys())
            相关s = list(damped0.values())
            总数 = len(候选_urls)
        else:
            # Exact WAND-style intersection-first pruning:
            # If the all-keys intersection already has enough hits so that its threshold exceeds
            # any partial-match upper bound, we skip non-intersecting URLs with 0 approximation error.
            damped_dicts = [kd[1] for kd in key_data]
            # Intersect smallest posting list first
            ordered = sorted(damped_dicts, key=len)
            inter = ordered[0].keys()
            for dd in ordered[1:]:
                inter = inter & dd.keys()

            can_prune_partial = False
            if not site_l and len(inter) > sli.stop + 10:
                inter_urls = list(inter)
                inter_scores = [1.0] * len(inter_urls)
                for dd in damped_dicts:
                    inter_scores = [r * dd[u] for r, u in zip(inter_scores, inter_urls)]
                thresh = heapq.nlargest(sli.stop + 11, inter_scores)[-1] / 10
                # Upper bound for any URL missing at least one key j
                max_partial = 0.0
                for j in range(n_keys):
                    ub = key_data[j][2]
                    for m_i in range(n_keys):
                        if m_i != j:
                            ub *= key_data[m_i][3]
                    if ub > max_partial:
                        max_partial = ub
                if max_partial <= thresh:
                    can_prune_partial = True
                    # Exact union cardinality for 2 keys without building union set
                    if n_keys == 2:
                        总数 = len(damped_dicts[0]) + len(damped_dicts[1]) - len(inter_urls)
                    else:
                        u_set = set()
                        for dd in damped_dicts:
                            u_set.update(dd.keys())
                        总数 = len(u_set)
                    kept = [(u, r) for u, r in zip(inter_urls, inter_scores) if r > thresh]
                    if not kept:
                        return [], 记录, 总数, {}
                    候选_urls, 相关s = zip(*kept)

            if not can_prune_partial:
                union_urls = set()
                for dd in damped_dicts:
                    union_urls.update(dd.keys())
                if not union_urls:
                    return [], 记录, 0, {}
                候选_urls = list(union_urls)
                相关s = [1.0] * len(候选_urls)
                for _, dd, d_def, _ in key_data:
                    dget = dd.get
                    相关s = [r * dget(u, d_def) for r, u in zip(相关s, 候选_urls)]
                总数 = len(候选_urls)

        url_meta = [_url_static(u) for u in 候选_urls]
        域名计数 = Counter(m[0] for m in url_meta)
        if site_l:
            kept = [
                (u, r, m) for u, r, m in zip(候选_urls, 相关s, url_meta)
                if fnmatch(m[1], site_l) or fnmatch(m[1], site_sub)
            ]
            if not kept:
                return [], 记录, 0, 域名计数
            候选_urls, 相关s, url_meta = zip(*kept)
            总数 = len(候选_urls)

        if len(相关s) > sli.stop + 10:
            相关性阈值 = heapq.nlargest(sli.stop + 11, 相关s)[-1] / 10
            if 相关性阈值 > 0.0:
                kept = [(u, r, m) for u, r, m in zip(候选_urls, 相关s, url_meta) if r > 相关性阈值]
                if not kept:
                    return [], 记录, 总数, 域名计数
                候选_urls, 相关s, url_meta = zip(*kept)

    优先集 = set(getattr(配置, '优先网址', ()) or ())
    优先倍 = getattr(配置, '优先网址权重', 3.0)

    if 优先集:
        q = []
        for url, 相关, m in zip(候选_urls, 相关s, url_meta):
            _, _, 荣值, url_ok, 调整, base_mult = m
            if url in 优先集:
                调整 *= 优先倍
                base_mult *= 优先倍
            q.append(((相关 * base_mult, 相关, 荣值, url_ok, 1, 1, 调整, 1, 1, 1, 1, 0.1), url))
    else:
        q = [
            ((相关 * m[5], 相关, m[2], m[3], 1, 1, m[4], 1, 1, 1, 1, 0.1), url)
            for url, 相关, m in zip(候选_urls, 相关s, url_meta)
        ]

    if len(q) > 256:
        q = heapq.nlargest(256, q)
    else:
        q.sort(reverse=True)

    top_n = len(q)
    _gate_id = id(门)
    _gate_bucket = int(time.time()) // 300
    现在 = int(time.time())
    day_bucket = 现在 // 86400
    url_decay_base = (2 + 权重每日衰减) / 3

    门_batch = {}
    for i in range(top_n):
        v, k = q[i]
        语种倍, 时间倍, 词倍 = _域名加成(_url_static(k)[0], day_bucket)
        t = _门缓存(_gate_id, k, _gate_bucket)
        门_batch[k] = t
        url时间 = t[3] if (t and len(t) > 3) else 1648000000
        url过去天数 = (现在 - url时间) // 86400
        url时间倍 = url_decay_base ** url过去天数 if url过去天数 > 30 else 1.0
        q[i] = (
            (v[0] * 10 * 语种倍 * 时间倍 * 词倍 * url时间倍, v[1], v[2], v[3], 语种倍, v[5], v[6], 时间倍, v[8], 词倍, url时间倍, 1),
            k,
        )

    q.sort(reverse=True)

    dup_n = min(64, len(q))
    if dup_n > 0:
        题 = [(门_batch.get(q[i][1]) or [''])[0] for i in range(dup_n)]
        复 = _重复性(题)
        has_multi_keys = len(keys) > 1
        for i in range(dup_n):
            v, k = q[i]
            h = 复[i]
            重复倍 = 1.0 if h < 0.5 else 1.0 - (h - 0.5)
            连续倍 = (连续关键词权重 ** _连续性(题[i], keys)) if has_multi_keys else 1.0
            if 重复倍 != 1.0 or 连续倍 != 1.0:
                q[i] = (
                    (v[0] * 重复倍 * 连续倍, v[1], v[2], v[3], v[4], 重复倍, v[6], v[7], 连续倍, v[9], v[10], v[11]),
                    k,
                )

    qq = [*islice(重排序(q), sli.start, sli.stop, sli.step)]
    if keys:
        for _, url in qq:
            记录[url] = {k: raw.get(url, 0) for k, (raw, _, _, _) in zip(keys, key_data)}
    return qq, 记录, 总数, 域名计数


@计时打点
def 查询(keys: list, sli=slice(0, 10), site: Optional[str] = None):
    with 计时(f'初步查询{keys}'):
        q, 记录, 总数, 域名计数 = 初步查询(keys, sli, site)
    res = []
    if 使用在线摘要 and q:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(q), 16)) as pool:
            summaries = list(pool.map(缓存摘要, [i[1] for i in q]))
    else:
        summaries = [None] * len(q)

    门_batch = 门.get_many([i[1] for i in q]) if hasattr(门, 'get_many') else {}
    for (v, url), y in zip(q, summaries):
        if y and y[0]:
            title, description, text = y
            if '//zh.wikipedia.org' in url:
                text = (
                    text.replace('维基百科，自由的百科全书', '')
                    .replace('跳到导航', '')
                    .replace('跳到搜索', '')
                    .replace('本條目存在以下問題 ，請協助 改善本條目 或在 討論頁 針對議題發表看法。', '')
                    .replace('此條目 可参照 英語維基百科 相應條目来扩充 。', '')
                    .replace('此條目 需要补充更多 来源', '')
                    .replace('请协助補充多方面 可靠来源 以 改善这篇条目', '')
                    .replace('此條目 没有列出任何 参考或来源', '')
                    .replace('維基百科所有的內容都應該 可供查證 。', '')
                )
                text = re.sub(' *（重定向自[^）]*?） *', ' ', text)
            msg = {
                '标题': title,
                '描述': 预览(keys, description),
                '文本': 预览(keys, text),
            }
        else:
            g = 门_batch.get(url) or 门.get(url)
            if g:
                title, description, text = (list(g) + ['', '', ''])[:3]
                msg = {
                    '标题': title,
                    '描述': 预览(keys, description),
                    '文本': 预览(keys, text),
                }
            else:
                msg = None
        if msg:
            if not msg['描述'] and not msg['文本']:
                msg['描述'] = description[:80]
                msg['文本'] = text[:80]
            if msg['文本']:
                if msg['描述'] in msg['标题']:
                    msg['描述'] = ''
                elif len(msg['描述']) < 3 and len(msg['文本']) >= 3:
                    msg['描述'] = ''
        原因 = {
            '内容与关键词相关': v[1], '反向链接加成': v[2], 'URL格式': v[3], '域名的语种': v[4],
            '标题与其他结果重复': v[5], '对域名的预调整': v[6], '我们对这个域名的认知过期了': v[7],
            '连续的关键词': v[8], '域名的内容': v[9], '我们对这个URL的认知过期了': v[10], '省略低关联度项的计算': v[11],
        }
        res.append({
            '分数': v[0],
            '完全分数': v,
            '原因': {rk: rv for rk, rv in 原因.items() if not 0.999 < rv < 1.001},
            '网址': unquote(url),
            '信息': msg,
            '相关性': {k: 记录.get(url, {}).get(k, 0) for k in keys},
            '相同域名个数': 域名计数.get(netloc(url)),
        })
    return res, 总数