import os
import struct
import threading
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, MutableMapping

import lmdb
import orjson
import zstandard as zstd

from 类 import 阵

try:
    import brotli as _brotli
except ImportError:
    _brotli = None

_ZSTD_MAGIC = b'\x28\xb5\x2f\xfd'
_RAW_PREFIX = b'\x00'
# Only compress payloads > 32 KiB; smaller records stay raw for microsecond zero-copy LMDB reads
_ZSTD_COMPRESS_THRESHOLD = 32768

_tls = threading.local()


def _compressor() -> zstd.ZstdCompressor:
    c = getattr(_tls, 'cctx', None)
    if c is None:
        c = zstd.ZstdCompressor(level=1)
        _tls.cctx = c
    return c


def _decompressor() -> zstd.ZstdDecompressor:
    d = getattr(_tls, 'dctx', None)
    if d is None:
        d = zstd.ZstdDecompressor()
        _tls.dctx = d
    return d


def _compress(data: bytes) -> bytes:
    if len(data) < _ZSTD_COMPRESS_THRESHOLD:
        return _RAW_PREFIX + data
    return _compressor().compress(data)


def _decompress(data) -> bytes | memoryview:
    if not data:
        return b''
    if data[0] == 0:
        return data[1:]
    if bytes(data[:4]) == _ZSTD_MAGIC:
        return _decompressor().decompress(data)
    if _brotli is not None:
        return _brotli.decompress(bytes(data))
    return data


def dump2(o: 阵) -> bytes:
    n = len(o)
    if n == 0:
        return b'yn0001\x00\x00\x00\x00[]'
    scores, urls = zip(*o)
    urls_json = orjson.dumps(urls)
    return b'yn0001' + struct.pack(f'<i{n}e', n, *scores) + urls_json


def _load1(b) -> 阵:
    b = bytes(b)
    n = struct.unpack('i', b[:4])[0]
    字符串长度 = struct.unpack(f'{n}h', b[4:4 + n * 2])
    吸0 = struct.unpack(f'{n}e', b[4 + n * 2:4 + n * 4])
    文hint = ''.join(f'{x}s' for x in 字符串长度)
    吸1 = [x.decode('utf8') for x in struct.unpack(文hint, b[4 + n * 4:])]
    return [*zip(吸0, 吸1)]


def _load2(b) -> 阵:
    n = struct.unpack_from('<i', b, 6)[0]
    if n == 0:
        return []
    end = 10 + n * 2
    吸0 = struct.unpack_from(f'<{n}e', b, 10)
    吸1 = orjson.loads(b[end:])
    return [*zip(吸0, 吸1)]


def load(b) -> 阵:
    if not b:
        return []
    if bytes(b[:6]) == b'yn0001':
        return _load2(b)
    return _load1(b)


empty = dump2([])


class LMDBMap(MutableMapping):
    """High-performance LMDB-backed MutableMapping replacing rimo_storage.超dict.

    Lock-free MVCC reads across up to 2048 concurrent readers/workers,
    zero-copy memoryview deserialization, batched transactional writes, and auto map resizing.
    """

    _ENV_CACHE: dict[Path, tuple[lmdb.Environment, threading.Lock]] = {}
    _ENV_CACHE_LOCK = threading.Lock()

    def __init__(
        self,
        path: os.PathLike | str,
        *,
        serialize: tuple[Callable[[Any], bytes], Callable[[Any], Any]] = (orjson.dumps, orjson.loads),
        compress: bool = True,
        map_size: int = 1 << 30,
    ):
        self.path = Path(path).resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self._dumps, self._loads = serialize
        self._use_compress = compress
        with self._ENV_CACHE_LOCK:
            cached = self._ENV_CACHE.get(self.path)
            if cached is None:
                env = lmdb.open(
                    str(self.path),
                    map_size=map_size,
                    max_readers=2048,
                    sync=False,
                    metasync=False,
                    writemap=True,
                    map_async=True,
                    lock=True,
                    readahead=False,
                )
                lock = threading.Lock()
                self._ENV_CACHE[self.path] = (env, lock)
            else:
                env, lock = cached
        self._env = env
        self._write_lock = lock

    def _encode_key(self, k: str) -> bytes:
        kb = k.encode('utf8')
        if len(kb) > 500:
            import hashlib
            return b'__h__' + hashlib.blake2b(kb, digest_size=32).digest()
        return kb

    def _encode_val(self, v: Any) -> bytes:
        raw = self._dumps(v)
        return _compress(raw) if self._use_compress else raw

    def _decode_val(self, raw) -> Any:
        if self._use_compress:
            raw = _decompress(raw)
        return self._loads(raw)

    def _grow_map(self) -> None:
        info = self._env.info()
        self._env.set_mapsize(info['map_size'] * 2)

    def __getitem__(self, k: str) -> Any:
        kb = self._encode_key(k)
        with self._env.begin(write=False, buffers=True) as txn:
            val = txn.get(kb)
            if val is None:
                raise KeyError(k)
            return self._decode_val(val)

    def get(self, k: str, default: Any = None) -> Any:
        kb = self._encode_key(k)
        with self._env.begin(write=False, buffers=True) as txn:
            val = txn.get(kb)
            if val is None:
                return default
            return self._decode_val(val)

    def get_many(self, keys: Iterable[str]) -> dict[str, Any]:
        """Read many keys inside a single zero-copy read-only LMDB transaction."""
        out: dict[str, Any] = {}
        enc = self._encode_key
        dec = self._decode_val
        with self._env.begin(write=False, buffers=True) as txn:
            tget = txn.get
            for k in keys:
                val = tget(enc(k))
                if val is not None:
                    out[k] = dec(val)
        return out

    def __contains__(self, k: object) -> bool:
        if not isinstance(k, str):
            return False
        with self._env.begin(write=False, buffers=True) as txn:
            return txn.get(self._encode_key(k)) is not None

    def __setitem__(self, k: str, v: Any) -> None:
        kb = self._encode_key(k)
        vb = self._encode_val(v)
        with self._write_lock:
            while True:
                try:
                    with self._env.begin(write=True) as txn:
                        txn.put(kb, vb)
                    return
                except lmdb.MapFullError:
                    self._grow_map()

    def update_batch(self, items: Mapping[str, Any] | Iterable[tuple[str, Any]]) -> None:
        """Write many key-value pairs in a single LMDB write transaction."""
        pairs = list(items.items()) if isinstance(items, Mapping) else list(items)
        if not pairs:
            return
        enc_k = self._encode_key
        enc_v = self._encode_val
        encoded = [(enc_k(k), enc_v(v)) for k, v in pairs]
        with self._write_lock:
            while True:
                try:
                    with self._env.begin(write=True) as txn:
                        tput = txn.put
                        for kb, vb in encoded:
                            tput(kb, vb)
                    return
                except lmdb.MapFullError:
                    self._grow_map()

    def __delitem__(self, k: str) -> None:
        kb = self._encode_key(k)
        with self._write_lock:
            with self._env.begin(write=True) as txn:
                if not txn.delete(kb):
                    raise KeyError(k)

    def __len__(self) -> int:
        with self._env.begin(write=False) as txn:
            return txn.stat()['entries']

    def __iter__(self):
        with self._env.begin(write=False) as txn:
            with txn.cursor() as cur:
                for kb, _ in cur:
                    if not kb.startswith(b'__h__'):
                        yield kb.decode('utf8', 'ignore')

    def items(self):
        dec = self._decode_val
        with self._env.begin(write=False, buffers=True) as txn:
            with txn.cursor() as cur:
                for kb, vb in cur:
                    kbytes = bytes(kb)
                    if not kbytes.startswith(b'__h__'):
                        yield kbytes.decode('utf8', 'ignore'), dec(vb)

    def close(self) -> None:
        with self._ENV_CACHE_LOCK:
            self._ENV_CACHE.pop(self.path, None)
        self._env.close()


def 索引空间(path) -> LMDBMap:
    return LMDBMap(path, serialize=(dump2, load), compress=True)


class 融合之门(LMDBMap):
    """Direct LMDB key-value store for URL/site metadata (replaces hash-bucketed 超dict)."""

    def __init__(self, path):
        super().__init__(path, serialize=(orjson.dumps, orjson.loads), compress=True)
