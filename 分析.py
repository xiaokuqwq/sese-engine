import json
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

import rjieba

_NON_ALNUM_ZH = re.compile(r'[^a-zA-Z0-9\u4e00-\u9fa5]+')


def 收缩(s: str) -> str:
    return _NON_ALNUM_ZH.sub('', s).lower()


_punct_path = Path(__file__).resolve().parent / 'data' / '标点符号.json'
with open(_punct_path, encoding='utf8') as _f:
    停词表 = frozenset(i.lower() for i in json.load(_f))


def 分(s: str, 多=True) -> List[str]:
    if not s:
        return []
    # Clean & lowercase ONCE at C speed before Rust jieba segmentation (eliminates per-token regex/lower)
    clean = _NON_ALNUM_ZH.sub(' ', s[:10000]).lower()
    if clean.isascii():
        toks = clean.split()
    else:
        toks = rjieba.cut_for_search(clean) if 多 else rjieba.cut(clean)
    stop = 停词表
    return [w for w in toks if w != ' ' and len(w) <= 32 and w not in stop]


def qs(s: str, w: float = 1) -> Dict[str, float]:
    if not s:
        return {}
    clean = _NON_ALNUM_ZH.sub(' ', s[:10000]).lower()
    toks = clean.split() if clean.isascii() else rjieba.cut_for_search(clean)
    counts = Counter(toks)
    counts.pop(' ', None)
    stop = 停词表
    # Filter stopwords & overly long tokens only once per UNIQUE token
    n = 0
    filtered = {}
    for k, v in counts.items():
        if len(k) <= 32 and k not in stop:
            filtered[k] = v
            n += v
    if n == 0:
        return {}
    inv_n = w / max(8, n)
    cap = 0.2 * w
    return {k: (cap if (val := v * inv_n) > cap else val) for k, v in filtered.items()}


def 龙(title: str, description: str, text: str) -> List[Tuple[str, float]]:
    acc: Dict[str, float] = {}
    for s, w in ((title, 1.0), (description, 0.5), (text, 1.0)):
        if not s:
            continue
        for k, v in qs(s, w).items():
            acc[k] = acc.get(k, 0.0) + v
    return list(acc.items())
