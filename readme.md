# 【sese-engine】新时代的搜索引擎！

> 本仓库为 [RimoChan/sese-engine](https://github.com/RimoChan/sese-engine) 的现代化改造 Fork：已适配 Python 3.10–3.13，替换了过时或已停更的依赖，修复了原仓库一批常见 Issue，将核心存储迁移到 LMDB + zstandard，并新增 1000 并发异步爬虫管线。

大家平时都会用百度和谷歌来搜索资料吧。不过大家有没有怀疑过，也许它们不那么可信？

百度很坏，之前也有和竞价排名相关的丑闻。谷歌好一点，它说它不作恶，但我也不完全相信它，毕竟每个人的善恶观本身就不同。我想，它们或多或少都藏起了一些什么。

那怎么办呢？

我发明了强大并且安全的sese-engine。它是一个轻量级的搜索引擎，可以快速部署在个人电脑上。

sese-engine通过爬取互联网上的数据，在本地建立各个网页的索引。这样一来，你就有了自己的搜索引擎，可以在本地直接搜索互联网上的信息。你也可以修改你的爬取和搜索配置，让搜索的结果能满足个性化的需求。

数据即未来，我们的未来要掌握在自己手中。

<img align='right' src='https://sese.yyj.moe/sese-rimo-and-xiao-yun.png' width='320px'>

## 本 Fork 改动一览

### 1. 依赖更新（支持 Python 3.10–3.13）

旧版依赖在较新的 Python 环境下编译报错或已停止维护，现已全部替换：

| 旧依赖 | 新依赖 | 说明 |
|---|---|---|
| `reppy` | `protego` | 纯 Python 实现，支持 `*` / `$` 通配符，不再需要 C++ 编译 |
| `requests` + `urllib3==1.22` | `aiohttp` + `httpx` | 异步高并发抓取 + 现代 HTTP 客户端 |
| `lxml` | `selectolax` | 更快的 HTML 解析与正文提取 |
| `rimo-storage` | `lmdb` | 内存映射键值存储，支持批量事务写入 |
| `brotli` | `zstandard` | 更快的压缩与解压（不再保留旧版 `savedata` 与 brotli 兼容） |
| `jieba` | `rjieba` | Rust 实现的中文分词 |
| `Levenshtein` | `rapidfuzz` | 更快的字符串相似度计算 |
| `fasttext` | `fast-langdetect` | 兼容 Python 3.13 的语种检测 |
| `guppy3` / `rimo-utils` / `persist-queue` | 已移除 | 清理无用或失效依赖 |

### 2. 新增配置与 Issue 修复

- **Robots 与爬虫**：改用 `protego` 解析 `robots.txt`（#3、#31、#35、#41），新增基于 `aiohttp` 的 1000 并发异步爬虫，默认并发数可在 `配置.py` 中通过 `爬取并发数` 调整。
- **搜索增强**：支持不带关键词的单独 `site:域名` 查询（#43）；支持在 `配置.py` 中配置 `优先网址` 与 `优先网址权重`（#47）。
- **域名与代理控制**：新增 `允许域名` 通配符白名单（#21、#51）；新增 `代理` 与 `代理白名单` 配置，内部服务回传自动绕过代理（#26、#45）。
- **稳定性修复**：修复空库启动崩溃与零除错，HTTP 服务改用 `waitress.serve` 并去掉失败空转（#44、#54）；补齐异常日志与空队列提示（#48）；修复 `启动.sh` 的 `tmux` 检测（#32）；清理失效依赖（#8）。

### 3. 性能基准与压测（同机同语料，对比上游 `e9a7a55`）

| 测试项 | 上游 `e9a7a55` | 本分支 | 倍数 |
|---|---|---|---|
| 检索 `初步查询`（200 页 / 80 次） | `0.5742s` | `0.0099s` | **57.97x** |
| 检索 `初步查询`（2000 页 / 80 次） | `3.9801s` | `0.0674s` | **59.09x** |
| 元数据 `融合之门` 写入（5000 次） | `0.5032s` | `0.0121s` | **41.52x** |
| 元数据 `融合之门` 读取（5000 次） | `0.1912s` | `0.0066s` | **29.14x** |
| 分词与词频 `分析.龙`（200 页） | `0.3143s` | `0.0298s` | **10.56x** |
| 核心存储读写 | `0.1779s` | `0.0305s` | **5.84x** |
| HTTP 抓取 + 解析 + 分词（120 URL） | `0.3577s` | `0.0791s` | **4.52x** |
| HTML 解析 | `0.0580s` | `0.0178s` | **3.25x** |

1000 workers 压测（本地 HTTP/1.1 服务，4000 个完整任务：抓取 + robots 校验 + HTML 解析 + 分词 + LMDB 批量落盘）：`4000/4000` 成功，0 错误、0 卡死，总耗时 `2.01s`（约 `1990 页/秒`），文件描述符无泄漏，峰值内存 `134.13 MB`。

## 部署

只需要 Python 3.10+（已在 Python 3.13.5 上通过全部测试）。数据库什么的都不用单独装，配环境很方便。

具体步骤如下：

1. 安装 Python 3.10 或更高版本（推荐 Python 3.12 / 3.13）

2. 安装依赖

    ```sh
    pip install -r requirements.txt
    ```

3. 运行启动脚本

    搜索引擎在 Windows 和 Linux 上都可以运行，提供两个启动脚本 `启动.cmd` 和 `启动.sh`。

    > 注意：本分支使用 LMDB + zstandard 存储，不兼容旧版 `rimo-storage` / `brotli` 生成的 `savedata/` 目录，升级前请先清空或备份旧数据目录。

这样你的搜索引擎服务应该就可以用了，你可以 `curl http://127.0.0.1/search?q=test` 试一下。

### 测试与压测

```sh
pytest -v
python benchmarks/stress_1000_workers.py
```

前端仓库：[YunYouJun/sese-engine-ui](https://github.com/YunYouJun/sese-engine-ui)

Docker 部署参考：[xiongnemo/sese-engine-docker](https://github.com/xiongnemo/sese-engine-docker) / 树莓派：[mengguyi/sese-engine-docker](https://github.com/mengguyi/sese-engine-docker)

## 可视化

默认情况下，终端上会显示一些简要指标，如果你想知道更详细的服务状态的话，可以通过赠送<sub>(?)</sub>的Grafana仪表盘查看。

Grafana需要单独接入，方法可以参考这里: [接入Grafana](./grafana/)

它大概长这样:

![./grafana/example.webp](./grafana/example.webp)


## 代价

sese-engine的消耗不大，一个便宜的服务器或者树莓派就够用了。

默认配置下，sese-engine的爬虫大约需要1\~2个CPU和1\~2G的内存，搜索服务几乎没有消耗。如果你不想占用太多服务器资源，也可以根据 `配置.py` 里的注释调整各种类资源的使用量。

推荐的服务器配置如下: 

- 2核CPU

- 4G内存

- 128G硬盘

- 5Mbps带宽


## 设计文档

设计文档在这里: [设计文档](./doc/readme.md)


## 原项目赞助

如果你觉得sese-engine对你的工作或学习有帮助，欢迎来当原作者的女朋友。

要可爱的，最好是白发贫乳傲娇双马尾。
