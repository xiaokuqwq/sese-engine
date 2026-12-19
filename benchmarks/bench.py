#!/usr/bin/env python3
"""Reproducible benchmark suite for sese-engine (baseline vs optimized).

Runs the EXACT same deterministic synthetic corpus & workloads against:
- --mode baseline  (unmodified original commit e9a7a55)
- --mode optimized (this optimized fork)

Workloads:
1. storage:    300 keys x 300 URLs inverted index + 1000 URL metadata write & read
2. html_parse: 200 realistic Chinese+English HTML pages (DOM parse, text/href, html结构特征)
3. tokenize:   200 realistic Chinese+English pages (分析.龙 TF keyword extraction)
4. search:     80 multi-keyword & site: queries over indexed 200-page corpus (初步查询)
5. crawl_e2e:  120 real HTTP GET + HTML parse + tokenize against a local HTTP/1.1 server
"""
import argparse
import asyncio
import json
import os
import random
import re
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path


def _install_reppy_shim_if_missing():
    """Allow importing unmodified original 虫.py on Python 3.13 where C++ reppy cannot compile."""
    try:
        import reppy  # noqa: F401
    except ImportError:
        m_pkg = types.ModuleType("reppy")
        m_rob = types.ModuleType("reppy.robots")

        class AllowNone:
            def allowed(self, url, agent):
                return False

        class _AllowAll:
            def allowed(self, url, agent):
                return True

        class Robots:
            @staticmethod
            def fetch(url, **kwargs):
                return _AllowAll()

        m_rob.Robots = Robots
        m_rob.AllowNone = AllowNone
        m_pkg.robots = m_rob
        sys.modules["reppy"] = m_pkg
        sys.modules["reppy.robots"] = m_rob


def generate_corpus(num_pages: int = 200, seed: int = 42):
    rng = random.Random(seed)
    topics = [
        ("人工智能", "深度学习", "神经网络", "Python", "搜索引擎", "算法优化"),
        ("量子计算", "分布式系统", "数据库", "Rust", "高并发", "异步编程"),
        ("开源社区", "操作系统", "Linux", "网络爬虫", "倒排索引", "自然语言处理"),
        ("前端开发", "云计算", "微服务", "性能调优", "内存管理", "编译原理"),
        ("游戏开发", "图形学", "物理引擎", "Minecraft", "着色器", "实时渲染"),
    ]
    domains = [f"site{i}.example.org" for i in range(40)]
    pages = []
    for i in range(num_pages):
        topic = topics[i % len(topics)]
        dom = domains[i % len(domains)]
        url = f"https://{dom}/article/{i}/index.html"
        title = f"{topic[0]}与{topic[1]}实战指南 第{i}篇 - {topic[3]}"
        desc = f"深入解析{topic[0]}、{topic[2]}和{topic[4]}的核心架构与{topic[5]}技巧。"
        paras = []
        for p in range(6):
            w = rng.sample(topic, len(topic))
            paras.append(
                f"<p>在现代{w[0]}工程实践中，{w[1]}与{w[2]}结合使用可以显著提升{w[4]}吞吐量。"
                f"本文结合 {w[3]} 生态与{w[5]}案例，详细说明第{i}-{p}节的设计权衡与基准测试结果。</p>"
            )
        links = []
        for j in range(25):
            target = (i + j + 1) % num_pages
            tdom = domains[target % len(domains)]
            if j % 3 == 0:
                links.append(f'<a href="/article/{target}/index.html">相关文章 {target}</a>')
            else:
                links.append(f'<a href="https://{tdom}/article/{target}/index.html">外部链接 {target}</a>')
        html = (
            f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<title>{title}</title>"
            f"<meta name='description' content='{desc}'>"
            f"<style>body {{ font-family: sans-serif; }}</style>"
            f"<script>console.log('ignore me {i}');</script>"
            f"</head><body><header><nav>{''.join(links[:5])}</nav></header>"
            f"<main><article><h1>{title}</h1>{''.join(paras)}</article>"
            f"<aside>{''.join(links[5:])}</aside></main>"
            f"<footer>Copyright {dom}</footer></body></html>"
        )
        pages.append((url, title, desc, html))
    return pages


def bench_storage(tmpdir: Path, num_keys: int = 300, urls_per_key: int = 300):
    from 存储 import 索引空间, 融合之门

    rng = random.Random(101)
    sample_urls = [f"https://site{i % 40}.example.org/page/{i}" for i in range(urls_per_key)]
    index_data = {
        f"kw_{k}": [(round(rng.uniform(0.01, 0.2), 4), u) for u in sample_urls]
        for k in range(num_keys)
    }
    meta_data = {
        f"https://site{i % 40}.example.org/page/{i}": [
            f"标题 {i} 搜索引擎测试",
            f"描述 {i} 性能基准",
            f"正文内容 {i} " * 5,
            1700000000 + i,
        ]
        for i in range(1000)
    }

    idx = 索引空间(tmpdir / "bench_idx")
    t0 = time.perf_counter()
    if hasattr(idx, "update_batch"):
        idx.update_batch(index_data)
    else:
        for k, v in index_data.items():
            idx[k] = v
    t_idx_write = time.perf_counter() - t0

    t0 = time.perf_counter()
    total_postings = 0
    if hasattr(idx, "get_many"):
        res = idx.get_many(index_data.keys())
        total_postings = sum(len(v) for v in res.values())
    else:
        for k in index_data:
            total_postings += len(idx[k])
    t_idx_read = time.perf_counter() - t0

    gate = 融合之门(tmpdir / "bench_gate")
    t0 = time.perf_counter()
    if hasattr(gate, "update_batch"):
        gate.update_batch(meta_data)
    else:
        for k, v in meta_data.items():
            gate[k] = v
    t_gate_write = time.perf_counter() - t0

    t0 = time.perf_counter()
    if hasattr(gate, "get_many"):
        hits = len(gate.get_many(meta_data.keys()))
    else:
        hits = sum(1 for k in meta_data if gate.get(k))
    t_gate_read = time.perf_counter() - t0

    total = t_idx_write + t_idx_read + t_gate_write + t_gate_read
    return {
        "idx_write_s": round(t_idx_write, 6),
        "idx_read_s": round(t_idx_read, 6),
        "gate_write_s": round(t_gate_write, 6),
        "gate_read_s": round(t_gate_read, 6),
        "total_s": round(total, 6),
        "postings_verified": total_postings,
        "meta_hits": hits,
    }


def bench_html_parse(pages):
    import 文
    from utils import html结构特征

    t0 = time.perf_counter()
    total_links = 0
    total_text = 0
    if hasattr(文, "解析html"):
        for url, _, _, html in pages:
            title, desc, text, hrefs = 文.解析html(html, url)
            _ = html结构特征(html)
            total_links += len(hrefs)
            total_text += len(text)
    else:
        import posixpath
        from urllib.parse import urlparse
        import lxml.html

        for url, _, _, html in pages:
            q = urlparse(url)
            base = f"{q.scheme}://{q.netloc}"
            root = lxml.html.document_fromstring(html)
            text, href, title, description = [], [], "", ""

            def dfs(r):
                nonlocal title, description
                if r.tag in ("script", "style", "svg"):
                    return
                if r.tag == "meta" and r.attrib.get("name", "").lower() == "description":
                    description = r.attrib.get("content", "")
                if r.tag == "a":
                    s = r.attrib.get("href")
                    if s:
                        s = s.split("#")[0]
                        if s:
                            qs = urlparse(s)
                            if qs.scheme not in ("", "http", "https"):
                                return
                            if qs.scheme == "":
                                s = base + posixpath.normpath(posixpath.join(q.path, "..", qs.path))
                            try:
                                urlparse(s)
                            except Exception:
                                pass
                            else:
                                href.append(s)
                s = r.text
                if s:
                    if not isinstance(r.tag, str):
                        return
                    s = re.sub(r"\s+", " ", s).strip()
                    if s:
                        if r.tag == "title":
                            title = s
                        else:
                            text.append(s)
                for x in r:
                    dfs(x)
                if r.tail:
                    t = re.sub(r"\s+", " ", r.tail).strip()
                    if t:
                        text.append(t)

            dfs(root)
            _ = html结构特征(html)
            total_links += len(href)
            total_text += len(" ".join(text))
    elapsed = time.perf_counter() - t0
    return {
        "total_s": round(elapsed, 6),
        "pages": len(pages),
        "pages_per_sec": round(len(pages) / max(elapsed, 1e-9), 2),
        "total_links": total_links,
        "total_text_chars": total_text,
    }


def bench_tokenize(pages):
    import 分析

    _ = 分析.龙("预热测试", "搜索引擎", "中文分词性能预热")

    plain_pages = []
    for url, title, desc, html in pages:
        txt = re.sub(r"<[^>]+>", " ", html)
        plain_pages.append((title, desc, txt))

    t0 = time.perf_counter()
    total_kws = 0
    for title, desc, txt in plain_pages:
        kws = 分析.龙(title, desc, txt)
        total_kws += len(kws)
    elapsed = time.perf_counter() - t0
    return {
        "total_s": round(elapsed, 6),
        "pages": len(plain_pages),
        "pages_per_sec": round(len(plain_pages) / max(elapsed, 1e-9), 2),
        "total_kws": total_kws,
    }


def bench_search(tmpdir: Path, pages, num_queries: int = 80):
    import 配置
    配置.存储位置 = tmpdir / "search_data"
    配置.存储位置.mkdir(parents=True, exist_ok=True)
    配置.使用在线摘要 = False

    import 分析
    from 存储 import 索引空间, 融合之门
    from 网站 import 网站
    from dataclasses import asdict
    from utils import netloc

    idx = 索引空间(配置.存储位置 / "键")
    gate = 融合之门(配置.存储位置 / "门")
    site_gate = 融合之门(配置.存储位置 / "网站之门")

    inv = {}
    meta_batch = {}
    site_batch = {}
    now = int(time.time())
    for url, title, desc, html in pages:
        txt = re.sub(r"<[^>]+>", " ", html)
        kws = 分析.龙(title, desc, txt)
        for k, v in kws:
            inv.setdefault(k, []).append((v, url))
        meta_batch[url] = [title, desc[:256], txt[:256], now]
        dom = netloc(url)
        if dom not in site_batch:
            w = 网站(访问次数=10, 最后访问时间=now, 语种={"zh": 0.9, "en": 0.1}, 质量=1.0, https可用=True)
            site_batch[dom] = asdict(w)

    if hasattr(idx, "update_batch"):
        idx.update_batch(inv)
        gate.update_batch(meta_batch)
        site_gate.update_batch(site_batch)
    else:
        for k, v in inv.items():
            idx[k] = v
        for k, v in meta_batch.items():
            gate[k] = v
        for k, v in site_batch.items():
            site_gate[k] = v

    import prometheus_client
    prometheus_client.start_http_server = lambda *a, **kw: None
    import 网站 as 网站mod
    网站mod.网站信息 = site_gate
    import 人服务器
    人服务器.反向索引 = idx
    人服务器.门 = gate
    人服务器.使用在线摘要 = False

    queries = [
        (["人工智能", "深度学习"], None),
        (["量子计算", "高并发"], None),
        (["开源社区", "倒排索引"], None),
        (["性能调优", "内存管理"], None),
        (["游戏开发", "minecraft"], None),
        (["python", "搜索引擎"], None),
        (["神经网络"], "site0.example.org"),
        (["分布式系统", "数据库"], None),
    ]

    _ = 人服务器.初步查询(queries[0][0], slice(0, 10), queries[0][1])

    # Silence stdout during baseline 计时() prints so stdout pipe doesn't skew results
    devnull = open(os.devnull, "w")
    old_stdout = sys.stdout
    sys.stdout = devnull
    try:
        t0 = time.perf_counter()
        total_results = 0
        for i in range(num_queries):
            keys, site = queries[i % len(queries)]
            qq, _, total, _ = 人服务器.初步查询(keys, slice(0, 10), site)
            total_results += len(qq)
        elapsed = time.perf_counter() - t0
    finally:
        sys.stdout = old_stdout
        devnull.close()

    return {
        "total_s": round(elapsed, 6),
        "queries": num_queries,
        "qps": round(num_queries / max(elapsed, 1e-9), 2),
        "total_results": total_results,
    }


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def bench_crawl_e2e(pages, num_urls: int = 120, server_python: str = ""):
    """Real HTTP/1.1 keep-alive crawl + HTML parse + tokenize against local_server.py."""
    port = _find_free_port()
    srv_script = str(Path(__file__).resolve().parent / "local_server.py")
    py = server_python or str(Path(__file__).resolve().parent.parent / ".venv" / "bin" / "python")
    proc = subprocess.Popen(
        [py, srv_script, "--port", str(port), "--pages", str(len(pages))],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    ready = False
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(f"local_server exited early: {proc.stderr.read().decode()}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                ready = True
                break
        except OSError:
            time.sleep(0.05)
    if not ready:
        proc.terminate()
        raise RuntimeError("local_server did not bind in time")

    urls = [f"http://127.0.0.1:{port}/article/{i % len(pages)}/index.html" for i in range(num_urls)]
    import 文
    import 分析

    try:
        t0 = time.perf_counter()
        if hasattr(文, "批量摘要"):
            results = asyncio.run(文.批量摘要(urls, 乖=False, max_workers=64, limit_per_host=64))
            ok = 0
            total_kws = 0
            for r in results:
                if r and r[0]:
                    ok += 1
                    total_kws += len(分析.龙(r[0], r[1], r[2]))
        else:
            from concurrent.futures import ThreadPoolExecutor

            def work(u):
                r = 文.摘要(u, 乖=False, timeout=5)
                if r and r[0]:
                    return len(分析.龙(r[0], r[1], r[2]))
                return 0

            with ThreadPoolExecutor(max_workers=22) as ex:
                counts = list(ex.map(work, urls))
            ok = sum(1 for c in counts if c > 0)
            total_kws = sum(counts)
        elapsed = time.perf_counter() - t0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    return {
        "total_s": round(elapsed, 6),
        "urls": num_urls,
        "ok": ok,
        "urls_per_sec": round(ok / max(elapsed, 1e-9), 2),
        "total_kws": total_kws,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["baseline", "optimized"], required=True)
    parser.add_argument("--repo-dir", type=str, default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--out", type=str, default="")
    args = parser.parse_args()

    out_path = Path(args.out).resolve() if args.out else None
    repo_dir = Path(args.repo_dir).resolve()
    sys.path.insert(0, str(repo_dir))
    os.chdir(repo_dir)

    if args.mode == "baseline":
        _install_reppy_shim_if_missing()

    pages = generate_corpus(num_pages=200, seed=42)
    tmpdir = Path(tempfile.mkdtemp(prefix=f"sese_bench_{args.mode}_"))
    try:
        results = {
            "mode": args.mode,
            "storage": bench_storage(tmpdir),
            "html_parse": bench_html_parse(pages),
            "tokenize": bench_tokenize(pages),
            "search": bench_search(tmpdir, pages),
            "crawl_e2e": bench_crawl_e2e(pages),
        }
        rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
        results["max_rss_mb"] = round(rss_mb, 2)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    print(json.dumps(results, indent=2, ensure_ascii=False))
    if out_path:
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
