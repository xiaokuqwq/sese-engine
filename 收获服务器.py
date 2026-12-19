import os
import random
import logging
import threading
from functools import lru_cache
from typing import Optional, Tuple

import flask
import orjson
import prometheus_client
from waitress import serve

from 打点 import tqdm, tqdm面板, 直方图打点, 打点
from 信息 import 荣
from 类 import 阵
from 存储 import 索引空间
from utils import netloc, json_loads, 小清洗

from 配置 import 单键最多url, 单键最多相同域名url, 存储位置, 大清洗行数, 新增键需url数, 收获服务器端口

logging.getLogger('werkzeug').setLevel(logging.ERROR)

app = flask.Flask(__name__)

面板 = tqdm面板(['内存键数', '收到请求数', '丢弃行数', '内存行数', '小清洗次数', '大清洗索引数'])
面板['内存行数'].total = 大清洗行数
索引行数打点 = 直方图打点('索引行数', [round(2 ** ((i + 1) * 0.5)) for i in range(32)])
词抽样 = 打点('词抽样', labelnames=['word', 'f'])
索引增加行数打点 = 直方图打点('索引增加行数打点', [-1, 0, 1, 3, 7, 12, 19, 31, 48, 73, 112, 169, 256, 386, 580, 872, 1310])
try:
    prometheus_client.start_http_server(14951)
except OSError:
    pass

df = 索引空间(存储位置 / '键')
临时df = {}
偏执 = 0
大清 = threading.Lock()


def 消重(q: 阵) -> 阵:
    qq = []
    有 = set()
    for v, url in q:
        if url in 有:
            continue
        有.add(url)
        qq.append((v, url))
    return qq


def 降解(q: 阵) -> 阵:
    qq = []
    有 = set()
    for v, url in sorted(q, key=lambda x: -len(x[1])):
        k = url
        if k.startswith('https://'):
            k = k[8:]
        elif k.startswith('http://'):
            k = k[7:]
        if k.endswith('/'):
            k = k[:-1]
        if k in 有:
            continue
        有.add(k)
        qq.append((v, url))
    return qq


@lru_cache(maxsize=100_0000)
def 低(k: str) -> float:
    l = df.get(k, [])
    if len(l) < 单键最多url:
        return -1
    return min(0.05, sorted((v for v, _ in l), reverse=True)[单键最多url - 1])


def _ingest_one(文件名: str, kvs) -> None:
    文件名 = 文件名.replace('\n', '')
    netloc(文件名)
    面板['收到请求数'].update(1)
    for k, v in kvs:
        dfk = 临时df.get(k)
        if dfk is None:
            dfk = []
            临时df[k] = dfk
        if len(dfk) > 15 and v < 低(k):
            面板['丢弃行数'].update(1)
            continue
        dfk.append((v, 文件名))


@app.route('/l', methods=['POST'])
def l():
    global 偏执
    payload = json_loads(flask.request.data)
    with 大清:
        # Support both single [url, kvs] and batched [[url, kvs], ...] payloads
        if payload and isinstance(payload[0], list):
            for 文件名, kvs in payload:
                _ingest_one(文件名, kvs)
            偏执 += len(payload)
        elif len(payload) == 2:
            _ingest_one(payload[0], payload[1])
            偏执 += 1
        面板['内存键数'].n = len(临时df)
        if 偏执 >= 1000:
            偏执 = 0
            内存行数 = sum(len(v) for v in 临时df.values())
            面板['内存行数'].update(内存行数 - 面板['内存行数'].n)
            if 内存行数 > 大清洗行数:
                大清洗()
                if os.environ.get('SESE_EXIT_AFTER_FLUSH') == '1':
                    os._exit(0)
    return 'ok'


def 洗(item) -> Tuple[str, Optional[阵], int, int, str]:
    k, v = item
    原v = df.get(k, [])
    if not 原v and len(v) < 新增键需url数:
        return k, None, 0, 0, '丢弃'
    z = 消重((*v, *原v))
    if random.random() < 0.02:
        z = 降解(z)
    if len(z) > 单键最多url * 1.1 or random.random() < 0.02:
        面板['小清洗次数'].update(1)
        zt = 小清洗(sorted(z, key=lambda x: x[0] * (1 + 荣(x[1])), reverse=True), 单键最多相同域名url)
        z = zt[:单键最多url]
    if len(z) > 30 and random.random() < 0.2:
        z = sorted(z, reverse=True, key=lambda x: x[1])
    diff = len(z) - len(原v)
    if not 原v:
        状态 = '新增'
    elif diff > 0:
        状态 = '变长'
    elif diff == 0:
        状态 = '不变'
    else:
        状态 = '变短'
    return k, z, len(z), diff, 状态


def 大清洗():
    global 临时df
    try:
        _临时df = 临时df
        临时df = {}
        状态统计 = {}
        状态值统计 = {}
        items = list(_临时df.items())
        random.shuffle(items)
        batch = {}
        for item in tqdm(items, ncols=70, desc='大清洗', total=len(items)):
            k, z, l_len, i, 状态 = 洗(item)
            if z is not None:
                batch[k] = z
            状态统计[状态] = 状态统计.get(状态, 0) + 1
            状态值统计[状态] = 状态值统计.get(状态, 0) + i
            面板['大清洗索引数'].update(i)
            if 状态 != '丢弃':
                索引行数打点.observe(l_len)
                索引增加行数打点.observe(i)
            if len(batch) >= 2000:
                df.update_batch(batch)
                batch.clear()
        if batch:
            df.update_batch(batch)
        低.cache_clear()
        print(f'\n大清洗好了。\n增加了{sum(状态值统计.values())}行。\n键状态: {状态统计}\n键状态值: {状态值统计}')
    except Exception as e:
        print('完蛋了！')
        logging.exception(e)


def _抽样检查(word: str):
    s = df.get(word, [])
    词抽样.labels(word=word, f='长度').set(len(s))
    词抽样.labels(word=word, f='繁荣长度').set(sum(1 for i in s if 荣(i[1])))
    if not s:
        return
    zt = 小清洗(sorted(s, key=lambda x: x[0] * (1 + 荣(x[1])), reverse=True), 单键最多相同域名url)
    if zt:
        小 = zt[:单键最多url][-1]
        词抽样.labels(word=word, f='总能量').set(sum(i[0] * (1 + 荣(i[1])) for i in zt))
        词抽样.labels(word=word, f='最小').set(小[0])
        词抽样.labels(word=word, f='最小能量').set(小[0] * (1 + 荣(小[1])))


if __name__ == '__main__':
    for word in ['我', '的', '世界', 'minecraft', 'python', 'github', 'atri', '砂砾', '冰雹', '岩浆', '光谱']:
        _抽样检查(word)
    serve(app, host='0.0.0.0', port=收获服务器端口, threads=16)
