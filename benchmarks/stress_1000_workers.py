#!/usr/bin/env python3
"""Real 1,000-worker concurrency stress test for sese-engine.

Launches 1,000 concurrent async workers executing the REAL full engine pipeline
(HTTP GET + robots.txt check via protego + HTML DOM parse via selectolax +
Chinese/English tokenization & TF scoring via rjieba + LMDB indexing & search verification)
against a local high-concurrency HTTP/1.1 server.
"""
import asyncio
import json
import os
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _open_fd_count() -> int:
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return -1


async def run_1000_workers(port: int, total_tasks: int = 4000, workers: int = 1000, tmpdir: Path = None):
    import 分析
    from 文 import 解析html
    from 虫 import AsyncCrawler
    from 存储 import 索引空间, 融合之门

    urls = [f"http://127.0.0.1:{port}/article/{i % 200}/index.html" for i in range(total_tasks)]
    queue: asyncio.Queue = asyncio.Queue()
    for idx, u in enumerate(urls):
        queue.put_nowait((idx, u))
    for _ in range(workers):
        queue.put_nowait(None)

    meta_store = 融合之门(tmpdir / "门")
    idx_store = 索引空间(tmpdir / "键")

    ok_count = 0
    err_count = 0
    total_kws = 0
    total_links = 0
    inv_accum = {}
    meta_accum = {}
    peak_active = 0
    active = 0

    t0 = time.perf_counter()
    # Run 1,000 real concurrent worker coroutines with robots.txt enabled (乖=True, cooldown=0 for local stress)
    async with AsyncCrawler(
        max_workers=workers,
        limit_per_host=256,
        timeout=15.0,
        乖=True,
        cooldown=0.0,
    ) as crawler:
        async def worker():
            nonlocal ok_count, err_count, total_kws, total_links, active, peak_active
            while True:
                item = await queue.get()
                if item is None:
                    return
                idx_num, url = item
                active += 1
                if active > peak_active:
                    peak_active = active
                try:
                    fetched = await crawler.fetch_one(url)
                    if not fetched:
                        err_count += 1
                        continue
                    raw, final_url, _, _ = fetched
                    title, desc, text, hrefs = 解析html(raw, final_url)
                    kws = 分析.龙(title, desc, text)
                    ok_count += 1
                    total_kws += len(kws)
                    total_links += len(hrefs)
                    unique_url = f"{final_url}?t={idx_num}"
                    meta_accum[unique_url] = [title, desc[:256], text[:256], int(time.time())]
                    for k, v in kws[:50]:
                        lst = inv_accum.get(k)
                        if lst is None:
                            inv_accum[k] = [(v, unique_url)]
                        else:
                            lst.append((v, unique_url))
                except Exception:
                    err_count += 1
                finally:
                    active -= 1

        await asyncio.gather(*(worker() for _ in range(workers)))

    t_crawl_parse = time.perf_counter() - t0

    t_idx0 = time.perf_counter()
    meta_store.update_batch(meta_accum)
    idx_store.update_batch(inv_accum)
    t_index = time.perf_counter() - t_idx0
    total_s = time.perf_counter() - t0

    # Verify index integrity
    sample_key = next(iter(inv_accum))
    verified_postings = len(idx_store[sample_key])
    verified_meta = len(meta_store)
    meta_store.close()
    idx_store.close()

    return {
        "workers": workers,
        "total_tasks": total_tasks,
        "succeeded": ok_count,
        "errors": err_count,
        "peak_concurrent_workers": peak_active,
        "crawl_parse_tokenize_s": round(t_crawl_parse, 4),
        "lmdb_index_flush_s": round(t_index, 4),
        "total_s": round(total_s, 4),
        "throughput_pages_per_sec": round(ok_count / max(total_s, 1e-9), 2),
        "total_keywords_extracted": total_kws,
        "total_links_extracted": total_links,
        "indexed_unique_keys": len(inv_accum),
        "indexed_meta_docs": verified_meta,
        "sample_key_postings": verified_postings,
    }


def main():
    port = _find_free_port()
    srv_script = str(Path(__file__).resolve().parent / "local_server.py")
    proc = subprocess.Popen(
        [sys.executable, srv_script, "--port", str(port), "--pages", "200"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)

    fds_before = _open_fd_count()
    tmpdir = Path(tempfile.mkdtemp(prefix="sese_stress_1000_"))
    try:
        res = asyncio.run(run_1000_workers(port, total_tasks=4000, workers=1000, tmpdir=tmpdir))
        res["fds_before"] = fds_before
        res["fds_after"] = _open_fd_count()
        res["max_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        Path(ROOT / "benchmarks" / "stress_1000.json").write_text(
            json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        assert res["succeeded"] == 4000 and res["errors"] == 0, f"Stress test had errors: {res}"
        assert res["peak_concurrent_workers"] == 1000, f"Did not reach 1000 concurrent workers: {res}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main()
