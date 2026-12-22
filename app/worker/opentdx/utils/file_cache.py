"""基于文件的缓存装饰器，支持 dict 和 pd.DataFrame 返回值，带 TTL 过期。

从 ak_fastapi app/utils/decorator/file.py 移植，新增：
- ttl_seconds: 缓存文件过期时间
- 自动检测返回值类型（dict → pickle，DataFrame → csv/feather/pickle）
"""

import functools
import hashlib
import inspect
import json
import os
import pickle as _pickle
import time
from enum import StrEnum
from typing import Any, Callable, Optional, Protocol, cast

import pandas as pd

from opentdx.utils.log import log


class CacheFileType(StrEnum):
    CSV = "csv"
    FEATHER = "feather"
    PICKLE = "pickle"


class CachedFunc(Protocol):
    """带有 refresh 方法的缓存函数协议"""

    def __call__(self, *args: Any, **kwargs: Any) -> Any: ...

    refresh: Callable[..., Any]


def file_cached(
    title: str = "",
    cache_dir: Optional[str] = None,
    file_type: CacheFileType = CacheFileType.CSV,
    file_path_func: Optional[Callable[..., str]] = None,
    ignore_empty_result: bool = False,
    ttl_seconds: int = 0,
    unless: Optional[Callable[..., bool]] = None,
    class_subdir: bool = True,
    debug: bool = True,
) -> Callable[[Callable], CachedFunc]:
    """
    文件缓存装饰器。

    :param title: 日志标题前缀
    :param cache_dir: 缓存目录（默认 ././cache，可通过 OPENTDX_FILECACHE_DIR 环境变量覆盖）
    :param file_type: 默认文件类型（返回值是 dict 时自动切 pickle）
    :param file_path_func: 自定义缓存路径生成函数
    :param ignore_empty_result: 是否跳过空结果缓存
    :param ttl_seconds: 缓存过期时间（秒），0=永不过期
    :param unless: 可选条件函数，接收 *args **kwargs，返回 True 则跳过缓存（直接执行函数）
    :param class_subdir: 如果是类方法则创建类名子目录（默认 True，保持平铺可设 False）
    :param debug: 是否输出调试日志
    """
    _ignore_empty = ignore_empty_result
    _cache_dir = cache_dir or os.environ.get("OPENTDX_FILECACHE_DIR", "./.cache")
    _cache_file_type = file_type
    _ttl = ttl_seconds
    _unless = unless
    _class_subdir = class_subdir

    def decorator(func: Callable) -> CachedFunc:
        log_title = f"[{title}]" if title else ""

        def _cached_call(
            args: tuple[Any, ...],
            kwargs: dict[str, Any],
            force_refresh: bool = False,
        ) -> Any:
            # unless 条件满足 → 跳过缓存，直接执行函数
            if _unless is not None and _unless(*args, **kwargs):
                log.debug(f"{log_title}【跳过缓存】unless 条件触发")
                return func(*args, **kwargs)

            cache_file_path = _get_cache_path(
                func, args, kwargs, _cache_dir, _cache_file_type, file_path_func, _class_subdir
            )
            log.info(f"{log_title}【获取】文件缓存：{cache_file_path}")
            if not force_refresh:
                result = _get_from_file(cache_file_path, _ttl)
                if result is not _NOT_FOUND:
                    return result

            result = func(*args, **kwargs)

            # 自动检测类型：dict 走 pickle，需更新缓存扩展名
            actual_file_type = _cache_file_type
            if isinstance(result, dict):
                actual_file_type = CacheFileType.PICKLE
                cache_file_path = _get_cache_path(
                    func, args, kwargs, _cache_dir, actual_file_type, file_path_func, _class_subdir
                )
            _save_to_file(result, cache_file_path, actual_file_type, _ignore_empty)

            if debug:
                tag = "【强制刷新】" if force_refresh else "【缓存】"
                log.debug(f"{log_title}{tag}写入文件：{cache_file_path}")
            return result

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            return _cached_call(args, kwargs, force_refresh=False)

        def refresh(*args: Any, **kwargs: Any) -> Any:
            return _cached_call(args, kwargs, force_refresh=True)

        wrapper.refresh = refresh  # type: ignore[attr-defined]
        return cast(CachedFunc, wrapper)

    return decorator


# 哨兵，区分 "文件不存在" 和 "缓存值是 None"
_NOT_FOUND = object()


def _get_cache_path(
    func: Callable,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    cache_dir: str,
    file_type: CacheFileType,
    file_path_func: Optional[Callable] = None,
    class_subdir: bool = True,
) -> str:
    if file_path_func is not None and callable(file_path_func):
        return file_path_func(*args, **kwargs)
    return _generate_cache_file_path(func, args, kwargs, cache_dir, file_type, class_subdir)


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {
            str(k): _json_safe(v)
            for k, v in sorted(value.items(), key=lambda x: str(x[0]))
        }
    return repr(value)


def _generate_cache_file_path(
    func: Callable,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    cache_dir: str,
    file_type: CacheFileType,
    class_subdir: bool = True,
) -> str:
    file_name = os.path.basename(inspect.getfile(func))
    func_name = func.__name__

    params_payload = {
        "args": _json_safe(args),
        "kwargs": _json_safe(kwargs),
    }
    params_raw = json.dumps(
        params_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    param_hash = hashlib.sha256(params_raw.encode("utf-8")).hexdigest()[:16]

    filename = f"{file_name}_{func_name}_{param_hash}.{file_type.value}"

    # 类方法 → 创建类名子目录，避免 .cache 下文件过多
    if class_subdir and args:
        cls = type(args[0])
        module = getattr(cls, '__module__', '')
        if module and module != 'builtins':
            return os.path.join(cache_dir, cls.__name__, filename)

    return os.path.join(cache_dir, filename)


def _save_to_file(
    result: Any,
    cache_file_path: str,
    file_type: CacheFileType,
    ignore_empty_result: bool,
) -> None:
    if ignore_empty_result:
        if result is None:
            return
        if isinstance(result, pd.DataFrame) and result.empty:
            return

    parent_dir = os.path.dirname(cache_file_path) or "."
    os.makedirs(parent_dir, exist_ok=True)

    tmp_path = f"{cache_file_path}.tmp.{os.getpid()}"

    if isinstance(result, dict):
        with open(tmp_path, "wb") as f:
            _pickle.dump(result, f)
    elif isinstance(result, pd.DataFrame):
        if file_type is CacheFileType.CSV:
            result.to_csv(tmp_path, index=False)
        elif file_type is CacheFileType.FEATHER:
            result.to_feather(tmp_path)
        elif file_type is CacheFileType.PICKLE:
            result.to_pickle(tmp_path)
        else:
            raise ValueError(f"不支持的文件类型：{file_type}")
    else:
        # 非 dict/DataFrame 也走 pickle
        with open(tmp_path, "wb") as f:
            _pickle.dump(result, f)

    os.replace(tmp_path, cache_file_path)


def _get_from_file(cache_file_path: str, ttl_seconds: int) -> Any:
    if not os.path.exists(cache_file_path):
        return _NOT_FOUND

    # TTL 检查
    if ttl_seconds > 0:
        mtime = os.path.getmtime(cache_file_path)
        if time.time() - mtime > ttl_seconds:
            return _NOT_FOUND

    try:
        file_type = CacheFileType(cache_file_path.rsplit(".", 1)[-1])
    except ValueError as e:
        raise ValueError(f"不支持的文件类型：{cache_file_path}") from e

    if file_type is CacheFileType.PICKLE:
        with open(cache_file_path, "rb") as f:
            return _pickle.load(f)
    if file_type is CacheFileType.CSV:
        return cast(pd.DataFrame, pd.read_csv(cache_file_path))
    if file_type is CacheFileType.FEATHER:
        return cast(pd.DataFrame, pd.read_feather(cache_file_path))

    raise ValueError(f"不支持的文件类型：{file_type}")
