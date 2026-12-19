import os
import re
import time
import logging
import traceback
import threading
from contextlib import contextmanager
from functools import lru_cache
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable, Tuple

import orjson
import rjieba
from prometheus_client import Counter
from selectolax.lexbor import LexborHTMLParser
from tqdm import tqdm

from 类 import 阵


_DEBUG_TIMING = os.environ.get('SESE_DEBUG_TIMING', '') == '1'


@contextmanager
def 计时(label=''):
    """Drop-in replacement for rimo_utils.计时 (silent unless SESE_DEBUG_TIMING=1)."""
    if not _DEBUG_TIMING:
        yield
        return
    st = time.perf_counter()
    yield
    print(f'「{label}」用时: {time.perf_counter() - st}')


# urllib.parse.urlparse太慢了！
def netloc(url: str) -> str:
    try:
        l = url.split('/', 3)
        a = l[2]
        if (l[0] == 'https:' or l[0] == 'http:') and l[1] == '' and '?' not in a and ' ' not in a and '\t' not in a and '\n' not in a and '\r' not in a:
            return a
    except Exception:
        pass
    return urlparse(url).netloc


def json_loads(s):
    return orjson.loads(s)


# concurrent.futures.ThreadPoolExecutor.map 会占用大量不必要的内存
class 好ThreadPoolExecutor(ThreadPoolExecutor):
    _nothing = object()

    def map(self, fn, *iterables):
        lock = threading.Lock()
        z = [*zip(*iterables)][::-1]
        res = [好ThreadPoolExecutor._nothing] * len(z)

        def gf():
            with lock:
                if z:
                    zz = z.pop()
                    f = self.submit(fn2, *zz)
                    res[len(z)] = f

        def fn2(*li, **d):
            r = fn(*li, **d)
            gf()
            return r

        for _ in range(min(len(z), self._max_workers)):
            gf()

        def result_iterator():
            nonlocal z
            try:
                while res:
                    yield res.pop().result()
            finally:
                with lock:
                    z = []
                    for fs in res:
                        if fs is not 好ThreadPoolExecutor._nothing:
                            fs.cancel()

        return result_iterator()


def 小小清洗(q: 阵, l: int) -> Iterable[Tuple[float, str]]:
    def 好(url: str):
        if url.startswith('https://'):
            url = url[8:]
        return len(url.rstrip('/').split('/')) == 1

    y = {}
    for v, url in q:
        s = netloc(url).lower()
        cnt = y.get(s, 0)
        if cnt >= l and not 好(url):
            continue
        y[s] = cnt + 1
        yield v, url


def 小清洗(q: 阵, l: int) -> 阵:
    return [*小小清洗(q, l)]


def 切(s: str, 多=False):
    s = s[:10000]
    if not s:
        return []
    if s.isascii():
        # Fast path for pure ASCII
        return re.findall(r'[A-Za-z0-9]+', s)
    return rjieba.cut_for_search(s) if 多 else rjieba.cut(s)


_tl = {}
_tl_lock = threading.Lock()
_count = None
_prometheus_counter = Counter('errors', 'errors', labelnames=['type'])


def tqdm_exception_logger(e, log_path=None):
    global _count
    c = type(e)
    s = c.__name__
    if c.__module__ != 'builtins':
        s = c.__module__ + '.' + s
    _prometheus_counter.labels(type=s).inc(1)
    try:
        f = e.__traceback__.tb_frame.f_globals["__file__"]
        l = e.__traceback__.tb_lineno
        s = f'[{f}:{l}]{s}'
    except Exception:
        pass
    with _tl_lock:
        if _count is None:
            _count = tqdm(desc='错误总数', ncols=60)
        _count.update(1)
        if s not in _tl:
            _tl[s] = tqdm(desc=f'{s}', ncols=60)
        _tl[s].update(1)
    if log_path:
        os.makedirs(log_path, exist_ok=True)
        pid = os.getpid()
        filename = f'{log_path}/{pid}.log'
        try:
            with open(filename, 'a', encoding='utf8') as f:
                f.write('=' * 20 + '\n' + ''.join(traceback.format_exception(type(e), e, e.__traceback__)))
            if os.path.getsize(filename) > 50 * 1024 * 1024:
                os.remove(filename)
        except Exception as err:
            print(f'log failed {err}!')


@lru_cache(maxsize=65536)
def 坏(url: str) -> float:
    s = max(0, (len(url) - 30) / 200)
    if '.htm' in url or '.php' in url:
        s += (1 - s) * 0.3
    if url.rstrip('/').count('/') > 2:
        s += (1 - s) * 0.1
    if len(url) < 5 or url[4] == ':':     # startswith http:
        s += (1 - s) * 0.3
    return min(s, 0.9)


_lang_lock = threading.Lock()
_lang_loaded = False


def 检测语言(s: str) -> str:
    global _lang_loaded
    import fast_langdetect
    text = s.replace('\n', ' ').strip()
    if not text:
        return 'en'
    if not _lang_loaded:
        with _lang_lock:
            _lang_loaded = True
    try:
        res = fast_langdetect.detect(text[:2000], model='lite')
        if isinstance(res, list) and res:
            return res[0].get('lang', 'en')
        if isinstance(res, dict):
            return res.get('lang', 'en')
    except Exception:
        pass
    return 'en'


def 分解(url: str):
    url = url.lower()
    if url.startswith('https://'):
        url = url[8:]
    elif url.startswith('http://'):
        url = url[7:]
    else:
        return
    url = url.replace('?', '/').replace('#', '/')
    if url.endswith('/'):
        url = url[:-1]
    if not url or url[0] in ' /%':
        return
    sp = url.split('/')
    s = sp[0]
    yield s
    for i in sp[1:]:
        s = f'{s}/{i}'
        yield s


_压缩 = {'div': 0, 'meta': 1, 'script': 2, 'link': 3, 'h2': 4, 'h3': 5, 'td': 6, 'input': 7, 'source': 8, 'dd': 9, 'label': 10, 'nav': 11, 'picture': 12, 'section': 13, 'button': 14, 'dt': 15, 'form': 16, 'dl': 17, 'head': 18, 'body': 19, 'html': 20, 'title': 21, 'tr': 22, 'code': 23, 'style': 24, 'strong': 25, 'h4': 26, 'i': 27, 'table': 28, 'em': 29, 'h1': 30, 'noscript': 31, 'header': 32, 'video': 33, 'footer': 34, 'b': 35, 'iframe': 36, 'tbody': 37, 'template': 38, 'hr': 39, 'pre': 40, 'small': 41, 'figure': 42, 'center': 43, 'main': 44, 'th': 45, 'h5': 46, 'h6': 47, 'fieldset': 48, 'article': 49, 'var': 50, 'option': 51, 'select': 52, 'font': 53, 'ol': 54, 'legend': 55, 'track': 56, 'aside': 57, 's': 58, 'blockquote': 59, 'area': 60, 'base': 61, 'map': 62, 'textarea': 63, 'big': 64}
_跳过标签 = frozenset(('a', 'p', 'li', 'ul', 'span', 'img', 'br', 'svg', '-text', '-comment', '-doctype'))


def html结构特征(raw: str) -> str:
    if not raw:
        return ''
    tree = LexborHTMLParser(raw)
    root = tree.root
    if root is None:
        return ''
    j_root = []

    def dfs(node, now):
        child = node.child
        while child is not None:
            tag = child.tag
            if tag and tag not in _跳过标签 and tag[0] != '-':
                c = []
                z = _压缩.get(tag, tag)
                dfs(child, c)
                now.append((z, c) if c else z)
            child = child.next

    z_root = _压缩.get(root.tag, root.tag)
    c_root = []
    dfs(root, c_root)
    j_root.append((z_root, c_root) if c_root else z_root)
    return orjson.dumps(j_root).decode('utf8')[:512]
