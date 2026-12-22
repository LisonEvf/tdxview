from dataclasses import dataclass
from typing import Any, Dict, List

from opentdx.utils.log import log
from ..baseWebClient import BaseWebClient
from opentdx.enums.IcfqsEnum import TopicCopilotDataType, HqAction, TopicRotationDays, TopicRotationRange, TopicSetcodeEnum


@dataclass
class QuoteItem:
    """个股行情快照"""
    code: str = ""               # 股票代码
    name: str = ""               # 股票名称
    price: float | None = None   # 当前价格
    change: float | None = None  # 涨跌额
    change_pct: float | None = None  # 涨跌幅


OHLCV_FIELDS = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME", "AMOUNT"]
"""OHLCV + 成交额字段列表，用于 WantCol 动态请求。

注意：PBCombHQ 接口实际仅支持 OPEN / CLOSE / AMOUNT，
HIGH、LOW、VOLUME 会被服务端忽略（列名不在响应中）。"""


@dataclass
class StockItem:
    """个股行情项（支持动态 want_col 字段，包括 OHLCV 子集）。

    参考 TopicStockItem 风格，但适配 HQServ.PBCombHQ 的动态字段返回。
    通过 `from_dict` 构造，响应中不存在的字段留 None。

    实测 PBCombHQ want_col 支持以下字段：
    - OPEN / CLOSE / AMOUNT / NOW / EXT_ZF / EXT_ZDE — 有效
    - HIGH / LOW / VOLUME — 服务端忽略，不返回

    Example:
        >>> items = client.hq.get_quotes_batch([("0","000001")], want_col=["OPEN","CLOSE","NOW"])
        >>> stocks = [StockItem.from_dict(d) for d in items]
    """
    code: str = ""                       # 股票代码（Code）
    name: str = ""                       # 股票名称（Name）
    setcode: str = ""                    # 市场代码（Setcode）
    open: float | None = None            # 开盘价（OPEN）
    high: float | None = None            # 最高价（HIGH）
    low: float | None = None             # 最低价（LOW）
    close: float | None = None           # 收盘价（CLOSE）
    volume: float | None = None          # 成交量（VOLUME）
    amount: float | None = None          # 成交额（AMOUNT）
    price: float | None = None           # 现价（NOW）
    change_pct: float | None = None      # 涨跌幅%（EXT_ZF / ZF）
    change: float | None = None          # 涨跌额（EXT_ZDE / ZDE）

    @classmethod
    def from_dict(cls, d: dict) -> "StockItem":
        """从 API 响应字典构造 StockItem。"""
        def _f(k: str) -> float | None:
            v = d.get(k)
            if v is None:
                return None
            try:
                return float(v)
            except (ValueError, TypeError):
                return None

        return cls(
            code=str(d.get("Code", d.get("code", ""))),
            name=str(d.get("Name", d.get("name", ""))),
            setcode=str(d.get("Setcode", d.get("setcode", ""))),
            open=_f("OPEN"),
            high=_f("HIGH"),
            low=_f("LOW"),
            close=_f("CLOSE"),
            volume=_f("VOLUME"),
            amount=_f("AMOUNT"),
            price=_f("NOW"),
            change_pct=_f("EXT_ZF") or _f("ZF") or _f("change_pct"),
            change=_f("EXT_ZDE") or _f("ZDE") or _f("change"),
        )


@dataclass
class TopicBoardStockItem:
    """主题成分股行情"""
    code: str = ""             # 股票代码
    name: str = ""             # 股票名称
    setcode: str = ""          # 市场代码
    price: str | None = None   # 现价
    change_pct: str | None = None  # 涨幅%


@dataclass
class TopicBoardQuoteItem:
    """板块行情"""
    setcode: str = ""                # 板块类型编码
    code: str = ""                   # 板块代码
    name: str = ""                   # 板块名称
    unknown: str = ""                # 未知字段
    avg_change_pct: str | None = None   # 平均涨幅%
    weighted_change_pct: str | None = None  # 加权涨幅%
    gpnum: int | None = None         # 成分股数量
    up_count: int | None = None      # 上涨家数
    down_count: int | None = None    # 下跌家数
    flat_count: int | None = None    # 平盘家数
    limit_up_count: int | None = None   # 涨停家数
    limit_down_count: int | None = None # 跌停家数
    leader_count: int | None = None  # 领涨家数
    stocks: List[TopicBoardStockItem] = None  # 成分股列表


@dataclass
class TopicQuotesMeta:
    """主题行情请求元信息"""
    req_id: str = ""          # 请求 ID
    date: str = ""            # 日期
    time: str = ""            # 时间
    total_num: int | None = None  # 总记录数


@dataclass
class TopicQuotesResult:
    """主题行情结果"""
    meta: TopicQuotesMeta = None
    boards: List[TopicBoardQuoteItem] = None
    items: List[TopicBoardQuoteItem] = None


@dataclass
class SectorRotationItem:
    """板块轮动项"""
    config_type: str = ""   # 配置类型
    code: str = ""           # 板块代码
    name: str = ""           # 板块名称
    setcode: str = ""        # 板块类型编码
    change_pct: str = ""     # 涨幅%
    date: str = ""           # 数据日期
    rank: str = ""           # 排名


class HqClient(BaseWebClient):
    """ICFQS 行情快照客户端。

    提供个股行情快照、主题行情及成分股快照等数据的获取能力。
    """

    def _row_to_board_stock_item(self, st: dict) -> TopicBoardStockItem:
        return TopicBoardStockItem(
            code=str(st.get("code", "")),
            name=str(st.get("name", "")),
            setcode=str(st.get("setcode", "")),
            price=str(st.get("now")) if st.get("now") is not None else None,
            change_pct=str(st.get("zdf", "")).replace("%", "") if st.get("zdf") else None,
        )

    def _row_to_quote_item(self, row: list) -> QuoteItem:
        return QuoteItem(
            code=row[2] if len(row) > 2 else "",
            name=row[3] if len(row) > 3 else "",
            price=float(row[4]) if len(row) > 4 and row[4] else None,
            change=float(row[5]) if len(row) > 5 and row[5] else None,
            change_pct=float(row[6]) if len(row) > 6 and row[6] else None,
        )

    def get_topic_quotes(self, code_list: list[tuple[str, str]]) -> TopicQuotesResult:
        """获取主题行情及成分股快照（HQServ.hq_nlp, ReqId=200800）。

        Args:
            code_list: (setcode, code) 元组列表，如 [("1","000001"), ("2","000002")]。

        Returns:
            TopicQuotesResult:
            - `meta`: 请求元信息（req_id/date/time/total_num）
            - `boards`: 主题行情列表，含均涨幅 `avg_change_pct` 与加权涨幅 `weighted_change_pct`
            - `items`: 与 `boards` 相同（兼容旧字段名 `list`）
        """
        if not code_list:
            return TopicQuotesResult(
                meta=TopicQuotesMeta(req_id="", date="", time="", total_num=0),
                boards=[], items=[],
            )

        codes = [c for _, c in code_list]
        setcodes = [s for s, _ in code_list]

        body = [{
            "ReqId": HqAction.ZT_HQ.req_id,
            "modname": HqAction.ZT_HQ.modname,

            "Code": codes,
            "PageSize": str(len(codes)),
            "Page": "0",
            "Desc": "0",
            "Setcode": setcodes,
            "Sort": "0",
        }]
        raw = self._post_json(HqAction.ZT_HQ.entry, body)

        meta = TopicQuotesMeta()
        boards: List[TopicBoardQuoteItem] = []

        result_sets = raw.get("ResultSets") or []
        if result_sets:
            rs0 = result_sets[0]
            if rs0.get("Content"):
                row0 = rs0["Content"][0]
                meta = TopicQuotesMeta(
                    req_id=str(row0[0]) if len(row0) > 0 else "",
                    date=str(row0[1]) if len(row0) > 1 else "",
                    time=str(row0[2]) if len(row0) > 2 else "",
                    total_num=int(row0[3]) if len(row0) > 3 and str(row0[3]).isdigit() else None,
                )

        board_map: Dict[str, TopicBoardQuoteItem] = {}
        if len(result_sets) > 1:
            for row in result_sets[1].get("Content") or []:
                board_code = str(row[1]) if len(row) > 1 else ""
                board_name = str(row[2]) if len(row) > 2 else ""
                board_item = TopicBoardQuoteItem(
                    setcode=str(row[0]) if len(row) > 0 else "",
                    code=board_code,
                    name=board_name,
                    unknown=str(row[3]) if len(row) > 3 else "",
                    avg_change_pct=str(row[4]).replace("%", "") if len(row) > 4 and row[4] else None,
                    weighted_change_pct=str(row[5]).replace("%", "") if len(row) > 5 and row[5] else None,
                    gpnum=int(row[6]) if len(row) > 6 and str(row[6]).isdigit() else None,
                    up_count=int(row[7]) if len(row) > 7 and str(row[7]).isdigit() else None,
                    down_count=int(row[8]) if len(row) > 8 and str(row[8]).isdigit() else None,
                    flat_count=int(row[9]) if len(row) > 9 and str(row[9]).isdigit() else None,
                    limit_up_count=int(row[10]) if len(row) > 10 and str(row[10]).isdigit() else None,
                    limit_down_count=int(row[11]) if len(row) > 11 and str(row[11]).isdigit() else None,
                    leader_count=int(row[12]) if len(row) > 12 and str(row[12]).isdigit() else None,
                    stocks=[],
                )
                stock_list = row[13] if len(row) > 13 and isinstance(row[13], list) else []
                if stock_list:
                    board_item.stocks = [self._row_to_board_stock_item(st) for st in stock_list]
                board_map[board_code] = board_item

        boards = [board_map[c] for _, c in code_list if c in board_map]

        return TopicQuotesResult(meta=meta, boards=boards, items=boards)

    def get_topics_rotation(self, data_num: TopicRotationRange = TopicRotationRange.TOP10_FLOP10,
                           data_type: TopicCopilotDataType = TopicCopilotDataType.CHANGE_PCT,
                           data_date: TopicRotationDays = TopicRotationDays.D10,
                           theme_type: TopicSetcodeEnum | str = "0") -> List[SectorRotationItem]:
        """获取板块轮动排行（热门/冷门）。

        Args:
            data_num:  "1"=涨幅TOP10  "5"=跌幅TOP20
            data_type: 排序类型
            data_date: 数据日期，默认 "2"（最新）
            theme_type: 主题类型，默认 "0"=全部

        Returns:
            List[SectorRotationItem]: 板块轮动排行列表
        """
        if isinstance(theme_type, TopicSetcodeEnum):
            theme_type = theme_type.value
        body = [{
            "ReqId": HqAction.ZT_ROTATION.req_id,
            "modname": HqAction.ZT_ROTATION.modname,
            "dataDate": str(data_date.value),
            "dataType": str(data_type.value),
            "dataNum": str(data_num.value),
            "themeType": theme_type,
        }]
        data = self._post_json(HqAction.ZT_ROTATION.entry, body)
        rs = (data.get("ResultSets") or []) + [{}, {}, {}]
        rows = rs[2].get("Content") or []
        return [
            SectorRotationItem(
                config_type=str(r[0]) if len(r) > 0 else "",
                code=str(r[1]) if len(r) > 1 else "",
                name=str(r[2]) if len(r) > 2 else "",
                setcode=str(r[3]) if len(r) > 3 else "",
                change_pct=str(r[4]) if len(r) > 4 else "",
                date=str(r[5]) if len(r) > 5 else "",
                rank=str(r[6]) if len(r) > 6 else "",
            )
            for r in rows
        ]

    def get_quotes_batch(self, code_list: list[tuple[str, str]],
                          want_col: list[str] | None = None) -> List[StockItem]:
        """批量查询个股行情（HQServ.PBCombHQ）。

        Args:
            code_list: (setcode, code) 元组列表。
            want_col:  请求字段，默认 ["CLOSE", "NOW"]。

        Returns:
            List[StockItem]: 每项包含以下字段（取决于 want_col 和接口支持）：
                - code / name / setcode（基本标识）
                - price（NOW 现价）
                - open / high / low / close（OHLC，实测仅 OPEN/CLOSE 有效）
                - volume / amount（量额，实测仅 AMOUNT 有效）
                - change（EXT_ZDE 涨跌额）
                - change_pct（EXT_ZF 涨跌幅）

            不支持的字段（HIGH / LOW / VOLUME）始终为 None。
        """
        if not code_list:
            return []
        codes = [c for _, c in code_list]
        setcodes = [s for s, _ in code_list]
        body = {
            "Setcode": setcodes,
            "Head": {"Target": 0},
            "WantCol": want_col or ["CLOSE", "NOW"],
            "Code": codes,
        }
        raw = self._post_json("HQServ.PBCombHQ", body)
        rows = self._parse_json_response(raw)
        return [StockItem.from_dict(r) for r in rows]
