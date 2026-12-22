"""ICFQS 客户端共享工具函数。"""

from typing import Any


def _fmt_date(val) -> str:
    """将远端日期值统一为 YYYY-MM-DD 格式。"""
    if val is None:
        return ""
    rq = str(val)
    if not rq:
        return ""
    if "-" in rq:
        return rq[:10]
    if len(rq) >= 8:
        return f"{rq[:4]}-{rq[4:6]}-{rq[6:8]}"
    return rq


def _to_float(value: Any, default: float = 0) -> float:
    """安全转换为 float，失败返回 default。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    """安全转换为 int，失败返回 default。"""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default
