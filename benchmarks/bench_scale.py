#!/usr/bin/env python3
"""Realistic scale benchmark (2,000 indexed pages, 5,000 metadata records, 80 search queries)
comparing unmodified baseline e9a7a55 vs optimized fork."""
import argparse
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-dir", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    out_path = Path(args.out).resolve()
    repo_dir = Path(args.repo_dir).resolve()
    sys.path.insert(0, str(repo_dir))
    os.chdir(repo_dir)

    try:
        import reppy  # noqa
    except ImportError:
        import types
        m1, m2 = types.ModuleType("reppy"), types.ModuleType("reppy.robots")
        class AllowNone: pass
        class Robots:
            @staticmethod
            def fetch(*a, **kw): return type("R", (), {"allowed": lambda *a: True})()
        m2.Robots, m2.AllowNone, m1.robots = Robots, AllowNone, m2
        sys.modules["reppy"], sys.modules["reppy.robots"] = m1, m2
    import 配置
    tmpdir = Path(tempfile.mkdtemp(prefix="sese_scale_"))
    try:
        配置.存储位置 = tmpdir / "data"
        配置.存储位置.mkdir(parents=True, exist_ok=True)
        配置.使用在线摘要 = False

        import prometheus_client
        prometheus_client.start_http_server = lambda *a, **kw: None

        from 存储 import 索引空间, 融合之门
        from 网站 import 网站
        from dataclasses import asdict
        from utils import netloc

        # 1. Realistic 融合之门 (URL metadata store) 5,000 write + 5,000 read
        gate = 融合之门(配置.存储位置 / "门")
        now = int(time.time())
        meta = {
            f"https://site{i % 200}.example.org/post/{i}": [
                f"技术文章标题 {i} 深度学习与搜索引擎优化",
                f"这是第 {i} 篇关于分布式系统与高并发架构的描述",
                f"正文内容 {i} " * 8,
                now - (i % 100) * 3600,
            ]
            for i in range(5000)
        }
        t0 = time.perf_counter()
        if hasattr(gate, "update_batch"):
            gate.update_batch(meta)
        else:
            for k, v in meta.items():
                gate[k] = v
        t_gate_w = time.perf_counter() - t0

        t0 = time.perf_counter()
        if hasattr(gate, "get_many"):
            hits = len(gate.get_many(meta.keys()))
        else:
            hits = sum(1 for k in meta if gate.get(k))
        t_gate_r = time.perf_counter() - t0

        # 2. Realistic 2,000-page inverted index + 80 search queries
        idx = 索引空间(配置.存储位置 / "键")
        site_gate = 融合之门(配置.存储位置 / "网站之门")
        rng = random.Random(7)
        vocab = ["人工智能", "深度学习", "搜索引擎", "高并发", "分布式", "python", "rust", "数据库", "算法", "linux"]
        inv = {k: [] for k in vocab}
        site_batch = {}
        urls = list(meta.keys())[:2000]
        for i, u in enumerate(urls):
            for k in rng.sample(vocab, 4):
                inv[k].append((round(rng.uniform(0.01, 0.2), 4), u))
            dom = netloc(u)
            if dom not in site_batch:
                site_batch[dom] = asdict(网站(访问次数=10, 最后访问时间=now, 语种={"zh": 0.9, "en": 0.1}, 质量=1.0, https可用=True))

        if hasattr(idx, "update_batch"):
            idx.update_batch(inv)
            site_gate.update_batch(site_batch)
        else:
            for k, v in inv.items():
                idx[k] = v
            for k, v in site_batch.items():
                site_gate[k] = v

        import 网站 as 网站mod
        网站mod.网站信息 = site_gate
        import 人服务器
        人服务器.反向索引 = idx
        人服务器.门 = gate
        人服务器.使用在线摘要 = False

        queries = [
            (["人工智能", "深度学习"], None),
            (["搜索引擎", "高并发"], None),
            (["分布式", "数据库"], None),
            (["python", "rust"], None),
            (["算法", "linux"], None),
            (["人工智能"], "site0.example.org"),
            (["高并发", "分布式"], None),
            (["深度学习", "算法"], None),
        ]
        # Warmup
        人服务器.初步查询(queries[0][0], slice(0, 10), None)

        devnull = open(os.devnull, "w")
        old_stdout = sys.stdout
        sys.stdout = devnull
        try:
            t0 = time.perf_counter()
            total_res = 0
            for i in range(80):
                ks, st = queries[i % len(queries)]
                qq, _, _, _ = 人服务器.初步查询(ks, slice(0, 10), st)
                total_res += len(qq)
            t_search = time.perf_counter() - t0
        finally:
            sys.stdout = old_stdout
            devnull.close()

        res = {
            "gate_5k_write_s": round(t_gate_w, 6),
            "gate_5k_read_s": round(t_gate_r, 6),
            "gate_5k_total_s": round(t_gate_w + t_gate_r, 6),
            "search_2k_80q_s": round(t_search, 6),
            "search_2k_qps": round(80 / max(t_search, 1e-9), 2),
            "total_res": total_res,
            "meta_hits": hits,
        }
        out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(json.dumps(res, indent=2))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main()
