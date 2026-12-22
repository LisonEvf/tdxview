"""ICFQS 主题投资（ZTTZ）客户端混入。

职责：
- 封装 ZTTZ 相关 TQLEX 接口请求。
- 维护本地 parquet 全量缓存（增量刷新 + 原子写入）。
- 对外提供主题列表、详情、趋势、成分股、行情等统一数据结构。

实现说明：
- 远端返回结构以 ResultSets/Content 为主，内部通过 `_iter_result_rows` 统一遍历。
- 本地缓存路径：`/tdx/icfqs/zttz/fulldata.parquet`。
- 刷新策略：按 TTL 触发；刷新时允许“已有 code 的内容更新”。
"""

import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List

import pandas as pd

from opentdx.utils.log import log
from opentdx.enums.IcfqsEnum import ZttzAction, TopicSetcodeEnum
from ..baseWebClient import BaseWebClient


def _setcode_label(value: str) -> str:
    """根据 setcode 值获取中文名，查不到返回空字符串。"""
    try:
        return TopicSetcodeEnum(value).label
    except (ValueError, KeyError):
        return ""
_FAKEDB_BASE_SUFFIX = "/icfqs/zttz"
_FAKEDB_REFRESH_TTL_SECONDS = 300
_FAKEDB_PAGE_SIZE = 20
_FAKEDB_LOCK = threading.Lock()




@dataclass
class TopicListItem:
    """主题列表项"""

    setcode: str = ""          # 板块类型编码（2=概念 4=风格 5=地域 6=行业）
    setcode_name: str = ""     # 板块类型中文名
    code: str = ""             # 主题代码
    name: str = ""             # 主题名称
    category: str = ""         # 行业分类（有色/化工/石油…）
    board_code: str = ""       # 关联板块代码
    board_name: str = ""       # 关联板块名称
    update_time: str = ""      # 更新时间


@dataclass
class NewTopicItem:
    """新增题材项"""
    code: str = ""           # 主题代码
    setcode: str = ""        # 板块类型编码
    name: str = ""           # 主题名称
    date: str = ""           # 新增日期 YYYYMMDD
    desc: str = ""           # 描述
    stocks: str = ""         # 关联成分股描述


@dataclass
class HotTopicItem:
    """热门主题项"""
    rank: str = ""           # 排名序号
    setcode: str = ""        # 板块类型编码
    code: str = ""           # 主题代码
    name: str = ""           # 主题名称
    date: str = ""           # 上榜日期 YYYYMMDD
    tag: str = ""            # 状态标记（如"预"/"热"）
    desc: str = ""           # 描述说明
    url: str = ""            # 相关链接


@dataclass
class LeaderBoardItem:
    """领涨板块项"""
    setcode: str = ""        # 板块类型编码
    code: str = ""           # 板块代码
    name: str = ""           # 板块名称


@dataclass
class TopicDetailItem:
    """主题详情项"""
    setcode: str = ""        # 板块类型编码
    code: str = ""           # 主题代码
    topic_id: str = ""       # 主题内部 ID
    name: str = ""           # 主题名称
    desc: str = ""           # 描述说明
    keywords: list = None    # 关键词列表（JSON 解析后），可能为 None
    extra: str = ""          # 扩展信息


@dataclass
class TopicTrendItem:
    """主题趋势项"""
    date: str = ""           # 日期 YYYYMMDD
    price: str = ""          # 指数值
    change_pct: str = ""     # 涨跌幅（字符串）
    amount: str = ""         # 成交额
    up_count: str = ""       # 上涨家数
    down_count: str = ""     # 下跌家数


@dataclass
class TopicStockItem:
    """主题成分股项"""
    code: str = ""           # 股票代码
    name: str = ""           # 股票名称
    market: str = ""         # 市场标识（1=沪 0=深）
    relevance: str = ""      # 相关度排序
    desc: str = ""           # 关联描述
    price: float | None = None       # 现价（路由层注入）
    change_pct: float | None = None  # 涨幅%（路由层注入）


class ZttzClient(BaseWebClient):
    """主题投资（ZTTZ）接口集合。

    该 mixin 被 ICFQS 客户端组合使用，提供三大类接口：

    **📋 主题列表与搜索**
    - `get_topic_list_raw` / `search_topics` — 远端实时查询
    - `get_cache_topic_list` / `count_topic_list` / `get_topic_categories` — 本地全量缓存查询
    - `query_fulldata` — 获取本地全量 DataFrame

    **🔥 热/新/领涨**
    - `get_new_topics` — 新增题材（远端）
    - `get_hot_topics` — 热门主题（远端）
    - `get_top_topics` — 领涨板块（远端）

    **📊 单主题深度数据**
    - `get_topic_detail` — 主题详情（远端）
    - `get_topic_kline` — 趋势序列（远端）
    - `get_topic_stocks` — 成分股列表（远端）
    - `get_setcode` — 根据 code 反查类型编码（本地缓存）

    数据约定：
    - 远端实时接口（除 `get_events` 外）统一返回 `List[dataclass]`。
    - `get_events` 返回原始 TQL 响应，由调用方自行解析。
    - 本地缓存以 parquet 文件存储，TTL 300 秒，增量刷新 + 原子写入。
    """

    def __init__(self, host: str = "", fakedb_root: str = "/tmp") -> None:
        super().__init__(host=host, fakedb_root=fakedb_root)

    def _query_topic_list_raw(self, category: str = "", setcode: str = "", page: int = 1) -> Dict[str, Any]:
        """查询底层主题列表接口（内部原始结构，固定 ZT_LIST）。

        Args:
            category: 分类筛选（如 `"X11"` 石油、`"D01"` 地域），为空不筛。
            setcode:   板块类型筛选（如 `"4"` 风格板块），为空不筛。
            page: 页码（从 1 开始）。

        Returns:
            Dict[str, Any]: TQLEX 原始响应。
        """
        param2 = f"{category}|{setcode}"
        return self._post_tql(ZttzAction.ZT_LIST.entry, [ZttzAction.ZT_LIST.req_id, param2, page])

    def get_topic_list_raw(self, category: str = "", setcode: str = "", page: int = 1) -> List[TopicListItem]:
        """查询主题列表单页（对外统一字段结构，远端实时）。

        Args:
            category: 分类筛选（如 `"X11"` 石油、`"D01"` 地域），为空不筛。
            setcode:   板块类型筛选（如 `"4"` 风格板块），为空不筛。
            page: 页码（从 1 开始）。

        Returns:
            List[TopicListItem]: 当前页主题列表，每项包含：
                - setcode (str): 板块类型编码（2=概念 4=风格 5=地域 6=行业）
                - setcode_name (str): 板块类型中文名
                - code (str): 主题代码
                - name (str): 主题名称
                - category (str): 行业分类（如"有色""化工""石油"）
                - board_code (str): 关联板块代码
                - board_name (str): 关联板块名称
                - update_time (str): 更新时间。
        """
        raw = self._query_topic_list_raw(category=category, setcode=setcode, page=page)
        return [self._row_to_topic_list_item(row) for row in self._iter_result_rows(raw)]

    def search_topics(self, keyword: str) -> List[TopicListItem]:
        """按主题名称搜索。

        Args:
            keyword: 搜索关键词，匹配主题名称。

        Returns:
            List[TopicListItem]: 主题列表项，包含 setcode/code/name。
        """
        raw = self._post_tql(ZttzAction.ZT_SEARCH.entry, [ZttzAction.ZT_SEARCH.req_id, keyword, "0"])
        return [
            TopicListItem(
                setcode=str(r[0]) if len(r) > 0 else "",
                code=str(r[1]) if len(r) > 1 else "",
                name=str(r[2]) if len(r) > 2 else "",
            )
            for r in self._iter_result_rows(raw)
        ]

    def _fakedb_path(self) -> str:
        """返回本地全量缓存 parquet 路径，并确保目录存在。

        Returns:
            str: parquet 文件的绝对路径，形如 `/tdx/icfqs/zttz/fulldata.parquet`。
        """
        d = self._fakedb_root + _FAKEDB_BASE_SUFFIX
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "zttz.fulldata.parquet")

    def _extract_board_info(self, board_json: Any) -> tuple[str, str]:
        """从 board 扩展字段中提取板块名称和板块代码。

        远端返回的 board 信息可能为 JSON 字符串或已解析的列表，
        本方法统一处理两种格式，提取第一个元素的 name 和 code。

        Args:
            board_json: 板块扩展字段，可为 JSON 字符串、列表 或 None。

        Returns:
            tuple[str, str]: (board_name, board_code)，提取失败均为空字符串。
        """
        board_name, board_code = "", ""
        if not board_json:
            return board_name, board_code
        try:
            blist = json.loads(board_json) if isinstance(board_json, str) else board_json
            if blist and len(blist) > 0:
                board_name = str(blist[0].get("name", "") or "")
                board_code = str(blist[0].get("code", "") or "")
        except Exception:
            log.warning("ZTTZ 解析 board 信息失败", exc_info=True)
        return board_name, board_code

    def _parse_topic_row(self, row: list) -> dict:
        """解析主题原始行数据为字典（供 _fetch_fulldata 内部缓存使用）。

        Args:
            row: TQL 返回的原始行列表。

        Returns:
            dict: 包含 setcode, code, name, category, board_code, board_name, update_time。
        """
        board_json = row[4] if len(row) > 4 and row[4] is not None else None
        board_name, board_code = self._extract_board_info(board_json)
        return {
            "setcode": str(row[0]) if len(row) > 0 and row[0] is not None else "6",
            "code": str(row[1]) if len(row) > 1 and row[1] is not None else "",
            "name": str(row[2]) if len(row) > 2 and row[2] is not None else "",
            "category": str(row[3]) if len(row) > 3 and row[3] is not None else "",
            "board_code": board_code,
            "board_name": board_name,
            "update_time": str(row[5]) if len(row) > 5 and row[5] is not None else "",
        }

    def _row_to_topic_list_item(self, row: list) -> TopicListItem:
        """将原始行转换为主题列表项（对外展示用）。

        Args:
            row: TQL 返回的原始行列表。

        Returns:
            TopicListItem: 包含 setcode, setcode_name, code, name, category, board_code, board_name, update_time。
        """
        board_json = row[4] if len(row) > 4 and row[4] else None
        board_name, board_code = self._extract_board_info(board_json)
        return TopicListItem(
            setcode=str(row[0]) if len(row) > 0 else "",
            setcode_name=_setcode_label(str(row[0])) if len(row) > 0 else "",
            code=str(row[1]) if len(row) > 1 else "",
            name=str(row[2]) if len(row) > 2 else "",
            category=str(row[3]) if len(row) > 3 else "",
            board_code=board_code,
            board_name=board_name,
            update_time=str(row[5]) if len(row) > 5 else "",
        )

    def _row_to_new_topic_item(self, row: list) -> NewTopicItem:
        """将原始行转换为新增主题项。"""
        return NewTopicItem(
            code=str(row[0]) if len(row) > 0 else "",
            setcode=str(row[1]) if len(row) > 1 else "",
            name=str(row[2]) if len(row) > 2 else "",
            date=str(row[3]) if len(row) > 3 else "",
            desc=str(row[4]) if len(row) > 4 else "",
            stocks=str(row[5]) if len(row) > 5 else "",
        )

    def _row_to_hot_topic_item(self, row: list) -> HotTopicItem:
        """将原始行转换为热门主题项。

        注意：第 6 列是状态标记（如"预"），不是成分股数量。
        """
        return HotTopicItem(
            rank=str(row[0]) if len(row) > 0 else "",
            setcode=str(row[1]) if len(row) > 1 else "",
            code=str(row[2]) if len(row) > 2 else "",
            name=str(row[3]) if len(row) > 3 else "",
            date=str(row[4]) if len(row) > 4 else "",
            tag=str(row[5]) if len(row) > 5 else "",
            desc=str(row[6]) if len(row) > 6 else "",
            url=str(row[7]) if len(row) > 7 else "",
        )

    def _row_to_topic_detail_item(self, row: list) -> TopicDetailItem:
        """将原始行转换为主题详情项。

        Args:
            row: TQL 返回的原始行列表。

        Returns:
            TopicDetailItem: 包含 setcode, code, topic_id, name, desc, keywords, extra。
        """
        return TopicDetailItem(
            setcode=str(row[0]) if len(row) > 0 and row[0] is not None else "",
            code=str(row[1]) if len(row) > 1 and row[1] is not None else "",
            topic_id=row[2] if len(row) > 2 else "",
            name=row[4] if len(row) > 4 else "",
            desc=row[5] if len(row) > 5 else "",
            keywords=json.loads(row[6]) if len(row) > 6 and isinstance(row[6], str) and row[6].startswith("[") else (row[6] if len(row) > 6 else []),
            extra=row[3] if len(row) > 3 else "",
        )

    def _row_to_topic_trend_item(self, row: list) -> TopicTrendItem:
        """将原始行转换为趋势数据项。"""
        return TopicTrendItem(
            date=str(row[0]) if len(row) > 0 else "",
            price=str(row[1]) if len(row) > 1 else "",
            change_pct=str(row[2]) if len(row) > 2 else "",
            amount=str(row[3]) if len(row) > 3 else "",
            up_count=str(row[4]) if len(row) > 4 else "",
            down_count=str(row[5]) if len(row) > 5 else "",
        )

    def _row_to_topic_stock_item(self, row: list) -> TopicStockItem:
        """将原始行转换为成分股项。"""
        return TopicStockItem(
            code=str(row[3]) if len(row) > 3 else "",
            name=str(row[4]) if len(row) > 4 else "",
            market=str(row[5]) if len(row) > 5 else "1",
            relevance=str(row[6]) if len(row) > 6 else "",
            desc=str(row[7]) if len(row) > 7 else "",
        )

    def _fetch_fulldata(self):
        """抓取并刷新本地全量主题缓存。

        策略：
        - 读取本地旧缓存用于增量比较；
        - 新增 code 直接加入；已有 code 若字段变化则覆盖；
        - 使用 tmp + `os.replace` 原子写入，避免读到半文件。
        """
        path = self._fakedb_path()
        cache: Dict[str, dict] = {}
        cached_ids: set = set()

        if os.path.exists(path):
            df_old = pd.read_parquet(path).astype(object)
            for _, r in df_old.iterrows():
                rid = r.get("code")
                if rid is not None:
                    cache[rid] = r.to_dict()
                    cached_ids.add(rid)

        old_count = len(cache)
        new_added = False
        updated_any = False
        page = 1
        queried_pages = 0

        while True:
            raw = self._query_topic_list_raw(category="", setcode="", page=page)
            rows_data = list(self._iter_result_rows(raw))
            queried_pages += 1
            if not rows_data:
                break

            page_ids = {str(r[1]) for r in rows_data if len(r) > 1 and r[1] is not None}
            page_changed = False

            for row in rows_data:
                rid = str(row[1]) if len(row) > 1 and row[1] is not None else ""
                if not rid:
                    continue
                parsed = self._parse_topic_row(row)
                old_item = cache.get(rid)
                if old_item is None:
                    cache[rid] = parsed
                    cached_ids.add(rid)
                    new_added = True
                    page_changed = True
                    updated_any = True
                else:
                    # 仅比较结构字段，忽略 update_time（频繁变化）和旧缓存遗留字段
                    cmp_keys = [k for k in parsed if k != "update_time"]
                    old_cmp = {k: old_item.get(k) for k in cmp_keys}
                    new_cmp = {k: parsed[k] for k in cmp_keys}
                    if old_cmp != new_cmp:
                        cache[rid] = parsed
                        page_changed = True
                        updated_any = True

            if cached_ids and page_ids and page_ids <= cached_ids and not page_changed:
                break

            if len(rows_data) < _FAKEDB_PAGE_SIZE:
                break
            page += 1

        if new_added or updated_any:
            df_new = pd.DataFrame(list(cache.values()))
            tmp_path = f"{path}.tmp.{os.getpid()}"
            try:
                df_new.to_parquet(tmp_path, index=False)
                os.replace(tmp_path, path)
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            log.info(f"ZTTZ 全量抓取完成: {old_count} → {len(df_new)} 条, 查询页数: {queried_pages}")
        elif not old_count:
            log.warning(f"ZTTZ 全量抓取完成: 0 条, 查询页数: {queried_pages}")
        else:
            os.utime(path)
            log.info(f"ZTTZ 全量抓取完成: 无新增, 复用 {old_count} 条, 查询页数: {queried_pages}")

    def query_fulldata(self) -> pd.DataFrame:
        """查询本地全量主题 DataFrame，必要时触发刷新。

        若缓存文件不存在或已超过 TTL（300 秒），自动触发 `_fetch_fulldata`
        拉取全量数据。返回前会对字符串列做 None/nan 清理，

        Returns:
            pd.DataFrame: 列包含 setcode, code, name, category, board_code, board_name, update_time。
                空值被替换为 None。
        """
        path = self._fakedb_path()
        with _FAKEDB_LOCK:
            if not os.path.exists(path):
                self._fetch_fulldata()
            elif time.time() - os.path.getmtime(path) > _FAKEDB_REFRESH_TTL_SECONDS:
                self._fetch_fulldata()
        df = pd.read_parquet(path).astype(object)
        for col in ("setcode", "code", "name", "category", "board_code", "board_name", "update_time"):
            if col in df.columns:
                df[col] = df[col].replace("None", "").replace("nan", "")

        return df.where(df.notna(), None)

    def get_cache_topic_list(self, page: int = 1, keyword: str = "", setcode: str = "", category: str = "") -> List[TopicListItem]:
        """获取主题列表（仅从本地全量缓存查询，不发起远端请求）。

        Args:
            page: 页码（从 1 开始），每页 20 条。
            keyword: 主题名称或 code 模糊搜索（大小写不敏感）。
            setcode: 筛选主题类型编码（2=概念 4=风格 5=地域 6=行业）。
            category: 筛选分类名称。

        Returns:
            List[TopicListItem]: 当前页主题列表，每项包含：
                - setcode (str): 板块类型编码（2=概念 4=风格 5=地域 6=行业）
                - setcode_name (str): 板块类型中文名
                - code (str): 主题代码
                - name (str): 主题名称
                - category (str): 行业分类（如"有色""化工""石油"）
                - board_code (str): 关联板块代码
                - board_name (str): 关联板块名称
                - update_time (str): 更新时间。
        """
        df = self.query_fulldata()
        if keyword:
            kw = keyword.lower()
            mask = df["name"].str.lower().str.contains(kw, na=False) | df["code"].str.contains(kw, na=False)
            df = df[mask]
        if setcode:
            df = df[df["setcode"] == setcode]
        if category:
            df = df[df["category"] == category]

        page_data = df.iloc[(page - 1) * _FAKEDB_PAGE_SIZE: page * _FAKEDB_PAGE_SIZE]
        rows = []
        for _, r in page_data.iterrows():
            rows.append(TopicListItem(
                setcode=str(r.get("setcode", "")),
                setcode_name=_setcode_label(str(r.get("setcode", ""))),
                code=str(r.get("code", "")),
                name=str(r.get("name", "")),
                category=str(r.get("category", "")),
                board_code=str(r.get("board_code", "")),
                board_name=str(r.get("board_name", "")),
                update_time=str(r.get("update_time", "")),
            ))
        return rows

    def count_topic_list(self) -> int:
        """获取主题列表总数（从本地全量缓存）。

        Returns:
            int: 符合筛选条件的总记录数。
        """
        df = self.query_fulldata()
        return len(df)

    def get_topic_categories(self) -> List[str]:
        """获取所有可用分类列表（从本地全量缓存）。

        Returns:
            List[str]: 分类名称列表，如 ["有色", "化工", "石油", ...]。
        """
        df = self.query_fulldata()
        return sorted(df["category"].dropna().unique().tolist())

    def get_new_topics(self) -> List[NewTopicItem]:
        """获取新增主题列表（远端实时查询）。

        Returns:
            List[NewTopicItem]: 新增主题列表，每项包含：
                - code (str): 主题代码
                - setcode (str): 板块类型编码
                - name (str): 主题名称
                - date (str): 新增日期，格式 YYYYMMDD
                - desc (str): 描述说明
                - stocks (str): 关联成分股描述。
        """
        raw = self._post_tql(ZttzAction.ZT_NEW.entry, [ZttzAction.ZT_NEW.req_id, "", 1])
        return [self._row_to_new_topic_item(row) for row in self._iter_result_rows(raw)]

    def get_hot_topics(self) -> List[HotTopicItem]:
        """获取热门主题列表（远端实时查询）。

        Returns:
            List[HotTopicItem]: 热门主题列表，每项包含：
                - rank (str): 排名序号
                - setcode (str): 板块类型编码
                - code (str): 主题代码
                - name (str): 主题名称
                - date (str): 上榜日期，格式 YYYYMMDD
                - tag (str): 状态标记（如"预"/"热"）
                - desc (str): 描述说明
                - url (str): 相关链接。
        """
        raw = self._post_tql(ZttzAction.ZT_HOT.entry, [ZttzAction.ZT_HOT.req_id, "", 1])
        return [self._row_to_hot_topic_item(row) for row in self._iter_result_rows(raw)]

    def get_events(self) -> Dict[str, Any]:
        """获取主题事件数据（远端实时查询，原始结构透传）。

        当前端需要原始事件 JSON 结构时使用此接口。

        Returns:
            Dict[str, Any]: 底层 TQL 原始 JSON 响应，需调用方自行解析。
        """
        return self._post_tql(ZttzAction.ZT_EVENTS.entry, [ZttzAction.ZT_EVENTS.req_id, "", 10])

    def get_top_topics(self, topn: int = 10) -> List[LeaderBoardItem]:
        """获取领涨板块列表（远端实时查询）。

        Args:
            topn: 返回前 N 个领涨板块（默认 10）。

        Returns:
            List[LeaderBoardItem]: 领涨板块列表，每项包含：
                - setcode (str): 板块类型编码（2=概念 4=风格 5=地域 6=行业）
                - code (str): 板块代码
                - name (str): 板块名称。
        """
        raw = self._post_tql(ZttzAction.ZT_HOT_TOPIC.entry, [ZttzAction.ZT_HOT_TOPIC.req_id, "", topn])
        return [
            LeaderBoardItem(
                setcode=str(row[0]) if len(row) > 0 else "",
                code=str(row[1]) if len(row) > 1 else "",
                name=str(row[2]) if len(row) > 2 else "",
            )
            for row in self._iter_result_rows(raw)
        ]

    def get_setcode(self, code: str) -> str:
        """从本地全量缓存查询主题的类型编码，失败时回退 `"2"`（概念板块）。

        Args:
            code: 主题代码。

        Returns:
            str: 主题类型编码，如 `"1"`（普通主题）、`"2"`（概念板块）、`"4"`（风格板块）、
                `"5"`（地域板块）、`"6"`（行业板块）。未找到时返回 `"2"`。
        """
        try:
            df = self.query_fulldata()
            row = df[df["code"] == code]
            if not row.empty:
                return str(row.iloc[0]["setcode"])
        except Exception:
            log.warning("ZTTZ 查询 setcode 失败: code=%s", code, exc_info=True)
        return "2"

    def get_topic_detail(self, code: str, setcode: str ) -> List[TopicDetailItem]:
        """获取单主题详情（远端实时查询）。

        Args:
            code: 主题代码。
            setcode: 主题类型编码。

        Returns:
            List[TopicDetailItem]: 主题详情列表，每项包含：
                - setcode (str): 板块类型编码
                - code (str): 主题代码
                - topic_id (str): 主题内部 ID
                - name (str): 主题名称
                - desc (str): 描述说明
                - keywords (list): 关键词列表，可能为 None
                - extra (str): 扩展信息。
        """
        raw = self._post_tql(ZttzAction.ZT_DETAIL.entry, [ZttzAction.ZT_DETAIL.req_id, code, setcode])
        return [self._row_to_topic_detail_item(row) for row in self._iter_result_rows(raw)]

    def get_topic_kline(self, code: str, setcode: str) -> List[TopicTrendItem]:
        """获取单主题趋势序列（远端实时查询）。

        Args:
            code: 主题代码。
            setcode: 主题类型编码。

        Returns:
            List[TopicTrendItem]: 趋势每日数据，每项包含：
                - date (str): 日期，格式 YYYYMMDD
                - price (str): 指数值
                - change_pct (str): 涨跌幅（百分比字符串）
                - amount (str): 成交额
                - up_count (str): 上涨家数
                - down_count (str): 下跌家数。
        """
        raw = self._post_tql(ZttzAction.ZT_TREND.entry, [ZttzAction.ZT_TREND.req_id, code, 3, "", setcode])
        return [self._row_to_topic_trend_item(row) for row in self._iter_result_rows(raw)]

    def get_topic_stocks(self, code: str, setcode: str , page: int = 1, size: int = 20) -> List[TopicStockItem]:
        """获取主题成分股列表（远端实时查询，按远端分页参数请求）。

        Args:
            code: 主题代码。
            setcode: 主题类型编码。
            page: 页码（从 1 开始）。
            size: 每页数量（默认 20）。

        Returns:
            List[TopicStockItem]: 成分股列表，每项包含：
                - code (str): 股票代码
                - name (str): 股票名称
                - market (str): 市场标识（1=沪 0=深）
                - relevance (str): 相关度排序
                - desc (str): 关联描述
                - price (float | None): 现价（路由层注入，可能为 None）
                - change_pct (float | None): 涨幅%（路由层注入，可能为 None）。
        """
        raw = self._post_tql(ZttzAction.ZT_STOCKS.entry, [ZttzAction.ZT_STOCKS.req_id, code, setcode, 1, size, 0, page])
        return [self._row_to_topic_stock_item(row) for row in self._iter_result_rows(raw)]

