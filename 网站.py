from dataclasses import dataclass, field, asdict
from typing import MutableMapping, Dict, List, Any, Optional

from 存储 import 融合之门
from 配置 import 存储位置


网站信息 = 融合之门(存储位置 / '网站之门')
_SITE_FIELDS = frozenset(
    ('访问次数', '最后访问时间', '特征', '成功率', '结构', 'ip', '质量', 'https可用', '关键词', '链接', '语种', '重定向', '服务器类型')
)


@dataclass
class 网站:
    访问次数: int = 0
    最后访问时间: int = 0
    特征: Any = None
    成功率: Optional[float] = None
    结构: Optional[str] = None
    ip: Optional[List[str]] = None
    质量: Optional[float] = None
    https可用: Optional[bool] = None
    关键词: Optional[List[str]] = None
    链接: List[str] = field(default_factory=list)
    语种: Dict[str, float] = field(default_factory=dict)
    重定向: Dict[str, str] = field(default_factory=dict)
    服务器类型: List[str] = field(default_factory=list)


class _超网站信息(MutableMapping[str, 网站]):
    def __getitem__(self, k: str) -> 网站:
        d = 网站信息.get(k) or {}
        d = {fk: fv for fk, fv in d.items() if fk in _SITE_FIELDS and fv is not None}
        return 网站(**d)

    def __setitem__(self, k: str, v: 网站):
        网站信息[k] = asdict(v)

    def get_many(self, keys) -> Dict[str, 网站]:
        raw = 网站信息.get_many(keys)
        out = {}
        for k in keys:
            d = raw.get(k)
            if d:
                out[k] = 网站(**{fk: fv for fk, fv in d.items() if fk in _SITE_FIELDS and fv is not None})
            else:
                out[k] = 网站()
        return out

    def __iter__(self):
        return iter(网站信息)

    def __len__(self):
        return len(网站信息)

    def __delitem__(self, k: str):
        del 网站信息[k]


超网站信息 = _超网站信息()
