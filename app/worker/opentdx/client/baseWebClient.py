import json
from typing import Any, Dict, Iterator, List, Optional

import httpx

from opentdx.utils.log import log


# ICFQS TQL 默认节点
ICFQS_TQL_DEFAULT_HOST = "121.37.193.4:7615"  # 华为均衡广州2

# body 模式（data=json.dumps）专用 headers：ICFQS 要求 text/plain
_BODY_HEADERS = {"Content-Type": "text/plain;charset=UTF-8"}
# json 模式（json=...）默认使用 application/json
_JSON_HEADERS = {"Content-Type": "application/json"}

# 供模块级 _post 复用的共享连接池（兼容未迁移到 BaseClient 的旧 mixin）。
_HTTP_CLIENT = httpx.Client(
    limits=httpx.Limits(max_keepalive_connections=20, max_connections=100),
    timeout=httpx.Timeout(connect=3.0, read=15.0, write=10.0, pool=3.0),
)


def _format_tables(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    result = []
    for rs in raw.get("ResultSets", []):
        cols = rs.get("ColName", [])
        if not cols:
            cols = [c.get("Name") for c in rs.get("ColDes", [])]
        rows = []
        for row_data in rs.get("Content", []):
            row = {}
            for i, col in enumerate(cols):
                row[col] = row_data[i] if i < len(row_data) else None
            rows.append(row)
        result.append({"rows": rows})
    return result


def _parse_tql_response(raw: bytes) -> dict:
    """解析 TQL 非标准 JSON 响应（嵌套大括号，需手动匹配）。"""
    text = raw.decode("utf-8", errors="replace")
    depth = 0
    in_str = False
    escape = False
    for i, ch in enumerate(text):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"' and not escape:
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[: i + 1])
    raise ValueError(f"cannot parse TQL response: {raw[:200]}")


class BaseWebClient:
    """ICFQS 基础 Web 客户端（直接 HTTP 调用，不走共享连接池）。

    ZttzClient 和 HqClient 均继承此类，在 __init__ 中指定 host。
    """

    def __init__(self, host: str = "", proxies: Optional[Dict[str, str]] = None, fakedb_root: str = "/tmp") -> None:
        self._tql_host = host or ICFQS_TQL_DEFAULT_HOST
        self._fakedb_root = fakedb_root
        if proxies:
            proxy_url = (proxies.get("http") or proxies.get("https"))
            self._http_client = httpx.Client(
                proxy=proxy_url,
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=100),
                timeout=httpx.Timeout(connect=3.0, read=15.0, write=10.0, pool=3.0),
            )
        else:
            self._http_client = _HTTP_CLIENT

    def _tql_url(self, entry: str) -> str:
        """根据 Entry 名构建完整的 TQL 请求 URL。"""
        host = getattr(self, '_tql_host', ICFQS_TQL_DEFAULT_HOST)
        return f"http://{host}/TQLEX?Entry={entry}"

    def _post_tql(self, entry: str, params: list, timeout: int = 5, retries: int = 1) -> dict:
        """发送 TQL POST 请求并解析返回 JSON。

        Args:
            entry: Entry 名称，如 `"CWServ.ph_tdxdatacenter_zttz_zy"`。
            params: 请求参数列表。
            timeout: 超时秒数，默认 5。
            retries: 失败重试次数（默认 1 = 不重试）。

        Returns:
            dict: 经 `_parse_tql_response` 解析后的 JSON 字典。
        """
        last_error: Exception | None = None
        for attempt in range(retries):
            try:
                resp = self._http_client.post(
                    self._tql_url(entry),
                    json={"Params": params, "oauth_zzfw": "1"},
                    headers=_BODY_HEADERS,
                    timeout=timeout,
                )
                resp.raise_for_status()
                return _parse_tql_response(resp.content)
            except Exception as e:
                last_error = e
                if attempt < retries - 1:
                    log.warning(f"TQL 请求失败 (重试 {attempt+1}/{retries}): {entry} {e}")
        assert last_error is not None
        raise last_error

    def _post_json(self, entry: str, body: Any, timeout: int = 5, retries: int = 1) -> Any:
        """发送 JSON body POST 请求（标准 JSON 响应）。

        Args:
            entry: Entry 名称。
            body: JSON body（dict 或 list 均可）。
            timeout: 超时秒数。
            retries: 失败重试次数（默认 1 = 不重试）。

        Returns:
            Any: 解析后的 JSON 响应。
        """
        last_error: Exception | None = None
        for attempt in range(retries):
            try:
                resp = self._http_client.post(
                    self._tql_url(entry),
                    json=body,
                    headers=_BODY_HEADERS,
                    timeout=timeout,
                )
                resp.raise_for_status()
                return resp.json()
            except Exception as e:
                last_error = e
                if attempt < retries - 1:
                    log.warning(f"JSON 请求失败 (重试 {attempt+1}/{retries}): {entry} {e}")
        assert last_error is not None
        raise last_error

    def _iter_result_rows(self, raw: Dict[str, Any]) -> Iterator[list]:
        """遍历 TQLEX 返回体中的所有内容行。

        TQLEX 返回结构形如 `{"ResultSets": [{"Content": [[...], [...]]}]}`，
        本方法拍平为逐行迭代器，屏蔽嵌套细节。

        Args:
            raw: TQLEX 原始 JSON 响应字典。

        Yields:
            list: 单行内容，每列按远端接口定义的顺序排列。
        """
        for rs in raw.get("ResultSets", []):
            for row in rs.get("Content", []):
                yield row

    @staticmethod
    def _parse_json_response(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
        """解析 HQ 屏幕类 JSON 响应，统一处理 ListItem + ResultSets 格式。

        优先尝试 ListItem/ListHead 结构，回退到 tables/ResultSets。
        """
        items: List[Dict[str, Any]] = []
        list_item = raw.get("ListItem") or raw.get("listitem") or raw.get("listItem")
        list_head = raw.get("ListHead") or raw.get("listhead") or raw.get("listHead")
        if list_item and list_head:
            heads = list_head.get("ItemHead", [])
            for entry in list_item:
                vals = entry.get("Item", [])
                row: Dict[str, Any] = {}
                for i, head in enumerate(heads):
                    row[head] = vals[i] if i < len(vals) else None
                items.append(row)
            return items
        if raw.get("tables"):
            tables = _format_tables(raw)
            if tables:
                return tables[0].get("rows", [])
        if raw.get("ResultSets"):
            tables = _format_tables(raw)
            if len(tables) > 1:
                return tables[1].get("rows", [])
            if tables:
                return tables[0].get("rows", [])
        return items
