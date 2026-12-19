import asyncio
import json
import lzma
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def test_decompose_and_netloc():
    from utils import 分解, netloc

    assert (
        list(分解('https://docs.python.org/zh-cn/3/library/random.html'))
        == list(分解('http://docs.python.org/zh-cn/3/library/random.html'))
        == [
            'docs.python.org',
            'docs.python.org/zh-cn',
            'docs.python.org/zh-cn/3',
            'docs.python.org/zh-cn/3/library',
            'docs.python.org/zh-cn/3/library/random.html',
        ]
    )
    assert list(分解('https://docs.python.org/zh-cn/3/library/stdtypes.html#str.split'))[-1] == (
        'docs.python.org/zh-cn/3/library/stdtypes.html/str.split'
    )

    with lzma.open(ROOT / 'unittest' / 'urls.json.xz', 'rt') as f:
        urls = json.loads(f.read())
    for u in urls[:5000]:
        assert netloc(u) == urlparse(u).netloc


def test_storage_dump_load_and_lmdb(tmp_path):
    from 存储 import dump2, load, 索引空间, 融合之门

    rng = random.Random(42)
    sample = [(rng.random(), f'https://example.org/{i}') for i in range(500)]
    restored = load(dump2(sample))
    assert len(restored) == len(sample)
    for (v1, u1), (v2, u2) in zip(sample, restored):
        assert abs(v1 - v2) < 0.01
        assert u1 == u2

    idx = 索引空间(tmp_path / 'idx')
    idx.update_batch({'python': sample, 'empty': []})
    assert len(idx['python']) == 500
    assert idx['empty'] == []
    assert 'python' in idx
    idx.close()

    gate = 融合之门(tmp_path / 'gate')
    gate.update_batch({'https://a.example.org/': ['title', 'desc', 'text', 1700000000]})
    assert gate['https://a.example.org/'][0] == 'title'
    assert gate.get_many(['https://a.example.org/', 'https://missing.example.org/']) == {
        'https://a.example.org/': ['title', 'desc', 'text', 1700000000]
    }
    gate.close()


def test_html_parse_and_tokenize():
    from 文 import 解析html
    from 分析 import 龙, 分
    from utils import html结构特征

    html = """<!DOCTYPE html><html><head><title>搜索引擎优化指南</title>
    <meta name="description" content="使用 Python 与 Rust 构建高并发倒排索引">
    <style>body{color:red}</style><script>alert(1)</script></head>
    <body><h1>搜索引擎</h1><p>深度学习与人工智能实战。</p>
    <a href="/about.html">关于</a><a href="https://example.org/docs#sec1">文档</a>
    <a href="javascript:void(0)">忽略</a></body></html>"""

    title, desc, text, hrefs = 解析html(html, 'https://test.example.org/dir/page.html')
    assert title == '搜索引擎优化指南'
    assert 'Python' in desc
    assert 'alert(1)' not in text and 'color:red' not in text
    assert 'https://test.example.org/about.html' in hrefs
    assert 'https://example.org/docs' in hrefs
    assert all(not h.startswith('javascript:') for h in hrefs)

    struct = html结构特征(html)
    assert struct.startswith('[')

    kws = dict(龙(title, desc, text))
    assert 'python' in kws
    assert '搜索' in kws or '搜索引擎' in kws
    assert len(分('Hello, 世界! 123')) >= 3


def test_issue_35_protego_robots_wildcard():
    """Issue #35 / #41: protego replaces unmaintained reppy and supports '*' & '$' wildcards."""
    from protego import Protego

    robots_txt = """
User-agent: *
Disallow: /private/*
Disallow: /*.pdf$
Allow: /public/
"""
    rp = Protego.parse(robots_txt)
    assert rp.can_fetch('https://example.org/public/index.html', 'loli_spider') is True
    assert rp.can_fetch('https://example.org/private/secret.html', 'loli_spider') is False
    assert rp.can_fetch('https://example.org/docs/manual.pdf', 'loli_spider') is False
    assert rp.can_fetch('https://example.org/docs/manual.pdf.html', 'loli_spider') is True


def test_issue_26_proxy_whitelist():
    """Issue #26 / #45: localhost/127.0.0.1 bypasses configured proxy."""
    from 虫 import _should_bypass_proxy

    assert _should_bypass_proxy('127.0.0.1:5000') is True
    assert _should_bypass_proxy('localhost:80') is True
    assert _should_bypass_proxy('example.org') is False


def test_issue_21_51_domain_allowlist(monkeypatch):
    """Issue #21 / #51: 配置.允许域名 filters crawled URLs."""
    import 配置
    import 上网

    monkeypatch.setattr(配置, '允许域名', ('*.myblog.org', 'docs.python.org'))
    assert 上网.允许爬取('https://sub.myblog.org/post/1') is True
    assert 上网.允许爬取('https://myblog.org/post/1') is True
    assert 上网.允许爬取('https://docs.python.org/3/') is True
    assert 上网.允许爬取('https://evil.example.com/') is False


def test_issue_43_standalone_site_search_and_issue_47_priority_urls(tmp_path, monkeypatch):
    """Issue #43: standalone site:domain query without keywords; Issue #47: priority URL boost."""
    import 配置
    import 网站 as 网站mod
    import 人服务器
    from 存储 import 索引空间, 融合之门
    from 网站 import 网站

    idx = 索引空间(tmp_path / '键')
    gate = 融合之门(tmp_path / '门')
    site_gate = 融合之门(tmp_path / '网站之门')

    now = int(time.time())
    u1 = 'https://blog.example.org/post/1'
    u2 = 'https://blog.example.org/post/2'
    u3 = 'https://other.example.net/page/1'
    gate.update_batch({
        u1: ['博客文章一', '描述一', '正文内容一', now],
        u2: ['博客文章二', '描述二', '正文内容二', now],
        u3: ['其他站点', '描述三', '正文内容三', now],
    })
    idx.update_batch({
        '博客': [(0.1, u1), (0.1, u2), (0.1, u3)],
    })
    site_gate.update_batch({
        'blog.example.org': asdict(网站(访问次数=5, 最后访问时间=now, 语种={'zh': 1.0}, 质量=1.0, https可用=True)),
        'other.example.net': asdict(网站(访问次数=5, 最后访问时间=now, 语种={'zh': 1.0}, 质量=1.0, https可用=True)),
    })

    monkeypatch.setattr(网站mod, '网站信息', site_gate)
    monkeypatch.setattr(人服务器, '反向索引', idx)
    monkeypatch.setattr(人服务器, '门', gate)
    monkeypatch.setattr(人服务器, '使用在线摘要', False)

    # Issue #43: site:blog.example.org with NO keywords
    qq, _, total, _ = 人服务器.初步查询([], slice(0, 10), site='blog.example.org')
    urls = [u for _, u in qq]
    assert total == 2
    assert set(urls) == {u1, u2}

    # Issue #47: 优先网址 boosts u2 above u1
    monkeypatch.setattr(配置, '优先网址', (u2,))
    monkeypatch.setattr(配置, '优先网址权重', 5.0)
    qq_boost, _, _, _ = 人服务器.初步查询(['博客'], slice(0, 10), site='blog.example.org')
    assert qq_boost[0][1] == u2

    idx.close()
    gate.close()
    site_gate.close()


def test_issue_44_empty_sample_check(tmp_path, monkeypatch):
    """Issue #44: _抽样检查 on empty DB must not raise IndexError."""
    import 收获服务器
    from 存储 import 索引空间

    empty_idx = 索引空间(tmp_path / 'empty_键')
    monkeypatch.setattr(收获服务器, 'df', empty_idx)
    收获服务器._抽样检查('不存在的词')
    empty_idx.close()


def test_issue_32_start_script_syntax():
    """Issue #32: 启动.sh uses valid bash syntax and portable command -v tmux."""
    res = subprocess.run(['bash', '-n', str(ROOT / '启动.sh')], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    content = (ROOT / '启动.sh').read_text(encoding='utf-8')
    assert 'command -v tmux' in content
    assert '#!/usr/bin/env bash' in content


def test_language_detection_python313():
    from utils import 检测语言

    assert 检测语言('这是一段用于测试中文语言识别的示例文本，搜索引擎需要判断网页语种。') == 'zh'
    assert 检测语言('This is a sample English paragraph for testing language detection accuracy.') == 'en'


def test_1000_workers_real_workload(tmp_path):
    """Real 1,000-worker concurrency test: HTTP + robots.txt + HTML parse + tokenize + LMDB."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]

    srv_script = str(ROOT / 'benchmarks' / 'local_server.py')
    proc = subprocess.Popen(
        [sys.executable, srv_script, '--port', str(port), '--pages', '100'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        for _ in range(100):
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)

        sys.path.insert(0, str(ROOT / 'benchmarks'))
        from stress_1000_workers import run_1000_workers

        res = asyncio.run(run_1000_workers(port, total_tasks=2000, workers=1000, tmpdir=tmp_path))
        assert res['succeeded'] == 2000
        assert res['errors'] == 0
        assert res['peak_concurrent_workers'] == 1000
        assert res['indexed_meta_docs'] == 2000
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
