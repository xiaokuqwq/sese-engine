import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Union

import yaml

from utils import 分解
from 配置 import 存储位置, 反向链接基准值


def _归1化(d):
    q = [v for k, v in d.items() if '/' not in k]
    总能量 = sum(q)
    if 总能量 <= 0:
        return {}
    倍 = 反向链接基准值 / 总能量
    return {k: v * 倍 for k, v in d.items()}


def 繁荣表() -> dict:
    p = 存储位置 / '繁荣.json'
    if not p.is_file():
        return {}
    with open(p, encoding='utf8') as f:
        d = json.load(f)
    d = _归1化(d)
    for k, v in d.items():
        now = k
        while True:
            now = '.'.join(now.split('.')[1:])
            if now not in d:
                break
            if d[now] < v:
                d[now] = v
    return d


def 调整表() -> dict:
    p = Path(__file__).resolve().parent / 'data' / '调整.yaml'
    if not p.is_file():
        return {}
    with open(p, encoding='utf8') as f:
        return yaml.safe_load(f) or {}


def 屏蔽词() -> set:
    path = Path(__file__).resolve().parent / 'data' / '屏蔽词.json'
    if not path.is_file():
        return set()
    with open(path, encoding='utf8') as f:
        return set(json.load(f))


_繁荣表 = 繁荣表()


def 重载繁荣表() -> dict:
    global _繁荣表
    _繁荣表 = 繁荣表()
    荣.cache_clear()
    return _繁荣表


@lru_cache(maxsize=65536)
def 荣(url: str) -> Union[int, float]:
    if not _繁荣表:
        return 0
    s = 0
    for i in 分解(url):
        if t := _繁荣表.get(i):
            l = math.log2(2 + t * 2) - 1
        else:
            l = 0
        if s == 0:
            if l == 0:
                return 0
            s = l
        else:
            s = l + math.log((s - l) / 2 + 1)
    return 0.1 + s
