"""ICFQS 龙虎榜（LHB）客户端。

从  app/client/icfqs/lhb_client.py 移植。
"""

from typing import Any, Dict, List

from opentdx.utils.log import log
from opentdx.utils.file_cache import CacheFileType, file_cached
from opentdx.client.icfqs_client._utils import _fmt_date

from ..baseWebClient import BaseWebClient, _format_tables

ICFQS_LHB_HOST = "hot.icfqs.com:7615"


class LhbClient(BaseWebClient):
    """龙虎榜（LhbClient）数据接口封装

    提供个股龙虎榜详情、营业部龙虎榜、游资详情等数据。
    """

    def __init__(self):
        super().__init__(host=ICFQS_LHB_HOST)

    # ------------------------------------------------------------------
    # 原子远程接口
    # ------------------------------------------------------------------

    def _api_lhb_detail(self, symbol: str, stime: str, etime: str) -> dict:
        return self._post_tql("CWServ.cfg_fx_yzlhb", ["yybxq", stime, etime, symbol, "", 0, 2000], timeout=30)

    def _api_yyb_detail(self, yybmc: str, stime: str, etime: str) -> dict:
        return self._post_tql("CWServ.cfg_fx_yzlhb", ["tjyyb", stime, etime, "", yybmc, 0, 2000], timeout=30)

    def _api_yz_detail(self, code: str, stime: str, etime: str) -> dict:
        return self._post_tql("CWServ.cfg_fx_yzlhb", ["yzxq", stime, etime, code, "", 0, 2000], timeout=30)

    # ------------------------------------------------------------------
    # 对外业务方法
    # ------------------------------------------------------------------

    def get_lhb_detail(self,
        symbol: str,
        stime: str = "",
        etime: str = "",
    ) -> Dict[str, Any]:
        """获取个股龙虎榜详情

        Args:
            symbol: 股票代码, 如 "000066"
            stime:  起始时间 YYYY-MM-DD, 为空默认近一年
            etime:  结束时间 YYYY-MM-DD

        Returns:
            Dict: 按日期分组的龙虎榜结构化数据
        """
        try:
            log.info(f"调用 ICFQS 龙虎榜 API: symbol={symbol}, stime={stime}, etime={etime}")
            raw = self._api_lhb_detail(symbol, stime, etime)
            if raw.get("ErrorCode", 0) != 0:
                log.warning(f"ICFQS 龙虎榜 API 返回错误: {raw.get('ErrorInfo')}")
                return {"dates": [], "data": {}}
            tables = _format_tables(raw)
            grouped = self._group_lhb_data(tables)
            dates = sorted(grouped.keys(), reverse=True)
            return {"dates": dates, "data": grouped}
        except Exception as e:
            log.error(f"ICFQS 龙虎榜 API 调用失败: {str(e)}")
            raise

    @file_cached(ttl_seconds=86400, file_type=CacheFileType.PICKLE)
    def get_yyb_detail(self,
        yybmc: str,
        stime: str = "",
        etime: str = "",
    ) -> Dict[str, Any]:
        """获取营业部龙虎榜详情

        Args:
            yybmc: 营业部名称
            stime: 起始时间 YYYY-MM-DD
            etime: 结束时间 YYYY-MM-DD

        Returns:
            Dict: 营业部龙虎榜数据，{list, dates}
        """
        try:
            log.info(f"调用 ICFQS 营业部龙虎榜 API: yybmc={yybmc}")
            raw = self._api_yyb_detail(yybmc, stime, etime)
            if raw.get("ErrorCode", 0) != 0:
                log.warning(f"ICFQS 营业部龙虎榜 API 返回错误: {raw.get('ErrorInfo')}")
                return {"dates": [], "list": []}
            tables = _format_tables(raw)
            rows = tables[0]["rows"] if len(tables) > 0 else []
            items = []
            seen_dates: set = set()
            for row in rows:
                rq = _fmt_date(row.get("rq"))
                if not rq:
                    continue
                seen_dates.add(rq)
                items.append({
                    "rq": rq, "gpmc": row.get("gpmc"), "gpdm": row.get("gpdm"),
                    "sc": row.get("sc"), "mrje": row.get("mrje"),
                    "mcje": row.get("mcje"), "sblx": row.get("sblx"),
                })
            dates = sorted(seen_dates, reverse=True)
            return {"dates": dates, "list": items}
        except Exception as e:
            log.error(f"ICFQS 营业部龙虎榜 API 调用失败: {str(e)}")
            raise

    @file_cached(ttl_seconds=86400, file_type=CacheFileType.PICKLE)
    def get_yz_detail(self, code: str, stime: str = "", etime: str = "") -> Dict[str, Any]:
        """获取游资详情（yzxq）

        Returns:
            dict: {description, brokerages, dates, list}
        """
        try:
            log.info(f"调用 ICFQS 游资详情 API: code={code}")
            raw = self._api_yz_detail(code, stime, etime)
            if raw.get("ErrorCode", 0) != 0:
                log.warning(f"ICFQS 游资详情 API 返回错误: {raw.get('ErrorInfo')}")
                return {"description": None, "brokerages": [], "list": [], "dates": []}

            tables = _format_tables(raw)
            desc = None
            if len(tables) > 1 and tables[1]["rows"]:
                desc = tables[1]["rows"][0]
                desc["rq"] = _fmt_date(desc.get("rq"))

            brokerages = []
            if len(tables) > 2:
                for row in tables[2]["rows"]:
                    brokerages.append({"yyb": str(row.get("yyb", "")), "yzmc": row.get("yzmc")})

            items = []
            seen_dates: set = set()
            if len(tables) > 0:
                for row in tables[0]["rows"]:
                    rq = _fmt_date(row.get("rq"))
                    if not rq:
                        continue
                    seen_dates.add(rq)
                    items.append({
                        "rq": rq, "yyb": str(row.get("yyb", "")),
                        "yzmc": row.get("yzmc"), "gpdm": row.get("gpdm"),
                        "gpmc": row.get("gpmc"), "sc": row.get("sc"),
                        "mrje": row.get("mrje"), "mcje": row.get("mcje"),
                        "sblx": row.get("sblx"),
                    })

            return {
                "description": desc, "brokerages": brokerages,
                "dates": sorted(seen_dates, reverse=True), "list": items,
            }
        except Exception as e:
            log.error(f"ICFQS 游资详情 API 调用失败: {str(e)}")
            raise

    # ------------------------------------------------------------------
    # 数据分组（按日期聚合买卖榜单）
    # ------------------------------------------------------------------

    def _group_lhb_data(self, tables: List[Dict[str, Any]]) -> Dict[str, Any]:
        """按日期+席位类型+买卖方向聚合龙虎榜数据"""
        rows1 = tables[0]["rows"] if len(tables) > 0 else []
        rows2 = tables[1]["rows"] if len(tables) > 1 else []

        groups: Dict[str, Any] = {}
        for row in rows1:
            time = _fmt_date(row.get("rq"))
            if not time:
                continue
            sblx = row.get("sblx", "dr")
            dealtype = row.get("dealtype", "B")
            if time not in groups:
                groups[time] = {"dr": {"buy": [], "sale": []}, "3r": {"buy": [], "sale": []}}

            item = {
                "deallevel": row.get("deallevel"),
                "yyb": str(row.get("yyb", "")),
                "_yyb": row.get("yyb"), "yzmc": row.get("yzmc"),
                "gpdm": row.get("gpdm"), "gpmc": row.get("gpmc"),
                "mrje": row.get("mrje"), "mcje": row.get("mcje"),
            }
            target = groups[time][sblx]
            if dealtype == "B":
                target["buy"].append(item)
            else:
                target["sale"].append(item)

        result = {}
        for row in rows2:
            time = _fmt_date(row.get("rq"))
            if not time:
                continue
            if time in groups:
                result[time] = {
                    "yyb": groups[time],
                    "gginfo": {
                        "gpdm": row.get("gpdm"), "gpmc": row.get("gpmc"),
                        "sc": row.get("sc"), "close_price": row.get("close_price"),
                        "pre_close_price": row.get("pre_close_price"),
                        "sbcje": row.get("sbcje"), "sbmc": row.get("sbmc"),
                        "zdf": row.get("zdf"),
                    },
                }
        return result

    # Short-name aliases
    get_detail = get_lhb_detail
