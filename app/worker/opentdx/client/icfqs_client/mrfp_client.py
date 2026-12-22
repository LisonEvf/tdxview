"""ICFQS 每日复盘（MRFP）客户端。

从  app/client/icfqs/mrfp_client.py 移植。
"""

from typing import Any, Dict, List

from opentdx.utils.file_cache import CacheFileType, file_cached
from opentdx.utils.log import log

from ..baseWebClient import BaseWebClient, _format_tables

from opentdx.client.icfqs_client._utils import _to_float, _to_int

import datetime as dt

# ============================================================
# 字段中文映射（拼音缩写 → 含义）
# ============================================================
COLUMN_MAP: dict[str, str] = {
    "zqdm": "证券代码", "zqjc": "证券简称", "zqsc": "证券市场",
    "now": "最新价", "zdf": "涨跌幅", "scfb": "首次封板", "zzfb": "最后封板",
    "jt": "阶梯", "jb": "级别", "ztlx": "涨停类型", "jtjb": "连板天数",
    "ztyy": "涨停原因", "ztzt": "涨停主题", "lhbpd": "龙虎榜", "ztfhyy": "涨停复合原因",
    "date1": "日期", "date": "日期", "sdate": "日期", "rq": "日期",
    "lbs": "连板数", "fyzlbs": "非一字连板数", "zbl": "炸板率",
    "cgl": "打板成功率", "zglb": "最高连板", "ztjs": "涨停家数", "dtjs": "跌停家数",
}


def _mrfp_time_label(index: int) -> str:
    """将分时序号(1~240)转为 HH:MM 格式。"""
    safe_index = max(1, min(index or 1, 240))
    minute_index = safe_index - 1
    if minute_index < 120:
        minutes = 570 + minute_index
    else:
        minutes = 780 + (minute_index - 120)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def unless_date_empty_or_future(*args: Any, **kwargs: Any) -> bool:
    """缓存条件：date 为空或大于今天则不缓存"""
    date = kwargs.get("date")
    if not date:
        return True
    if date.replace("-", "") > dt.date.today().strftime("%Y%m%d"):
        return True
    if date.replace("-", "") == dt.date.today().strftime("%Y%m%d"):
        now = dt.datetime.now()
        deadline = now.replace(hour=16, minute=55, second=0, microsecond=0)
        if now < deadline:
            return True
    return False


class MrfpClient(BaseWebClient):
    """每日盘面分析（MrfpClient）数据接口封装

    提供今日盘面（热度、涨跌分布）、涨停分析、热点概览等数据。
    公共方法（get_*）对外暴露业务接口，私有方法（_api_*）封装原子 HTTP 调用。

    上游接口：tk_mrfp
    jrpm 原始字段说明：
      time_series: T002=分时序号(1~240)  T003=上涨  T004=平盘  T005=下跌
                    T006=涨停 T007=跌停 T008=炸板
                    T010~T015=各市值档涨幅(百分比*100)
                    T016=昨涨停股平均涨幅(百分比*100)
      stats: T001=日期  T030=涨停家数  T041=平盘  T052=跌停
             T055=炸板  T053=阳线  T054=阴线
    """

    def __init__(self):
        super().__init__(host="hot.icfqs.com:7615")

    # ------------------------------------------------------------------
    # 原子远程接口
    # ------------------------------------------------------------------

    def _api_mrfp_raw(self, type_str: str, date: str, limit: int) -> dict:
        """获取每日盘面分析原始数据"""
        return self._post_tql("CWServ.cfg_tk_mrfp", [date, type_str, "", 0, limit], timeout=30)

    def _api_mrfp_latest_rq(self) -> dict:
        """获取最新可用日期（type=rq）"""
        return self._post_tql("CWServ.cfg_tk_mrfp", ["0", "rq", "", 0, 30], timeout=30)

    # ------------------------------------------------------------------
    # 对外业务方法
    # ------------------------------------------------------------------

    def get_latest_rq(self) -> str:
        """获取每日盘面分析最新可用日期 (YYYYMMDD)"""
        try:
            raw = self._api_mrfp_latest_rq()
            tables = _format_tables(raw)
            if tables and tables[0]["rows"]:
                row = tables[0]["rows"][0]
                for v in row.values():
                    if v:
                        return str(v)[:10].replace("-", "")
        except Exception as e:
            log.error(f"获取最新日期失败: {e}")
        return ""

    @file_cached(ttl_seconds=3600, file_type=CacheFileType.PICKLE, unless=unless_date_empty_or_future)
    def get_base(self, date: str = "") -> Dict[str, Any]:
        """获取每日盘面分析基础数据：赚钱效应 / 人气股 / 涨幅概念 / 热点专题"""
        raw = self._api_mrfp_raw("base", date, 30)
        tables = _format_tables(raw)
        return {
            "zqxy": tables[1]["rows"] if len(tables) > 1 else [],    # 赚钱效应
            "scrqg": tables[2]["rows"] if len(tables) > 2 else [],   # 市场人气股
            "zfqs": tables[3]["rows"] if len(tables) > 3 else [],    # 涨幅趋势/概念
            "zxzt": tables[4]["rows"] if len(tables) > 4 else [],    # 最新专题/热点
        }

    @file_cached(ttl_seconds=3600, file_type=CacheFileType.PICKLE, unless=unless_date_empty_or_future)
    def get_jrpm(self, date: str = "") -> Dict[str, Any]:
        """获取今日盘面（热度、涨跌分布、涨停统计、连板等）"""
        raw = self._api_mrfp_raw("jrpm", date, 30)
        tables = _format_tables(raw)
        result = {"time_series": [], "stats": None, "charts": {}}
        if tables:
            result["time_series"] = tables[0]["rows"] if len(tables) > 0 else []
            result["stats"] = tables[1]["rows"][0] if len(tables) > 1 and tables[1]["rows"] else None
            result["charts"] = {
                "lb_data": tables[2]["rows"] if len(tables) > 2 else [],     # 连板数据
                "dbcrcgl": tables[3]["rows"] if len(tables) > 3 else [],     # 打板成功率
                "qxqg": tables[4]["rows"] if len(tables) > 4 else [],        # 情绪曲
                "zdfp": tables[5]["rows"] if len(tables) > 5 else [],        # 涨跌分布
                "zdfp_count": tables[6]["rows"] if len(tables) > 6 else [],  # 涨跌分布统计
            }
        return result

    def get_jrpm_semantic(self, date: str = "") -> Dict[str, Any]:
        """获取语义化的今日盘面数据（字段名已映射）"""
        raw = self.get_jrpm(date=date)
        time_series = [
            self._semantic_mrfp_time_series_row(row, index)
            for index, row in enumerate(raw.get("time_series", []))
        ]
        stats = self._semantic_mrfp_stats(raw.get("stats"), time_series)
        return {"time_series": time_series, "stats": stats, "charts": raw.get("charts", {})}

    @file_cached(ttl_seconds=3600, file_type=CacheFileType.PICKLE, unless=unless_date_empty_or_future)
    def get_ztfx(self, date: str = "") -> Dict[str, Any]:
        """获取涨停分析（按主题分组）"""
        raw = self._api_mrfp_raw("ztfx", date, 300)
        tables = _format_tables(raw)
        col_names = [rs.get("ColName", []) for rs in raw.get("ResultSets", [])]
        stock_rows = tables[1]["rows"] if len(tables) > 1 else []
        stock_cols = col_names[1] if len(col_names) > 1 else []

        groups: Dict[str, list] = {}
        others: list = []
        for row in stock_rows:
            zt = (row.get("ztzt") or "").split(",")[0]
            ztyy = row.get("ztyy") or ""
            row["fmtZtyy"] = ",".join(ztyy.split(",")[:2])
            if not zt:
                others.append(row)
                continue
            groups.setdefault(zt, []).append(row)

        sorted_themes = sorted(groups.items(), key=lambda x: len(x[1]), reverse=True)
        grouped_list = []
        for theme, items in sorted_themes:
            if len(items) < 3:
                others.extend(items)
                continue
            items.sort(key=lambda r: r.get("scfb", ""))
            grouped_list.append({"theme": theme, "is_header": True, "stocks": items})

        others.sort(key=lambda r: r.get("scfb", ""))
        if grouped_list:
            grouped_list.append({"theme": "其他", "is_header": True, "stocks": others})

        return {"total": len(stock_rows), "groups": grouped_list, "list": stock_rows, "columns": stock_cols}

    @file_cached(ttl_seconds=3600, file_type=CacheFileType.PICKLE, unless=unless_date_empty_or_future)
    def get_rdgl(self, date: str = "") -> Dict[str, Any]:
        """获取热点概览板块标注数据"""
        raw = self._api_mrfp_raw("rdgl", date, 1)
        tables = _format_tables(raw)
        rows = tables[0]["rows"] if tables else []
        rdgl_dict = {}
        for row in rows:
            t = (row.get("T003") or "")[:5]
            rdgl_dict[t] = row
        return {"rdgl_dict": rdgl_dict, "list": rows}

    # ------------------------------------------------------------------
    # 语义化转换（jrpm 字段中文映射）
    # ------------------------------------------------------------------

    def _semantic_mrfp_time_series_row(self, row: Dict[str, Any], index: int) -> Dict[str, Any]:
        time_index = _to_int(row.get("T002"), index + 1)
        return {
            "time_index": time_index,
            "time": _mrfp_time_label(time_index),
            "rise_count": _to_int(row.get("T003")),
            "flat_count": _to_int(row.get("T004")),
            "fall_count": _to_int(row.get("T005")),
            "limit_up_count": _to_int(row.get("T006")),
            "limit_down_count": _to_int(row.get("T007")),
            "blast_count": _to_int(row.get("T008")),
            "market_cap_rise": {
                "above_100b": _to_float(row.get("T010")) / 100,
                "50b_100b": _to_float(row.get("T011")) / 100,
                "20b_50b": _to_float(row.get("T012")) / 100,
                "10b_20b": _to_float(row.get("T013")) / 100,
                "5b_10b": _to_float(row.get("T014")) / 100,
                "below_5b": _to_float(row.get("T015")) / 100,
            },
            "yesterday_limit_up_avg_rise": _to_float(row.get("T016")) / 100,
        }

    def _semantic_mrfp_stats(self, stats: Dict[str, Any] | None,
                              time_series: List[Dict[str, Any]]) -> Dict[str, Any]:
        stats = stats or {}
        latest = time_series[-1] if time_series else {}
        base = _to_int(stats.get("T002"))
        limit_up = _to_int(stats.get("T030"), _to_int(latest.get("limit_up_count")))
        blast = _to_int(stats.get("T055"), _to_int(latest.get("blast_count")))
        limit_down = _to_int(stats.get("T052"), _to_int(latest.get("limit_down_count")))
        up_sum = sum(_to_float(stats.get(f"T{i:03d}")) for i in range(31, 41))
        down_sum = sum(_to_float(stats.get(f"T{i:03d}")) for i in range(42, 52))
        heat_limit_up = max(0, _to_float(stats.get("T030")) - _to_float(stats.get("T057")))
        heat_blast = _to_float(stats.get("T055"))
        heat_up = sum(_to_float(stats.get(f"T{i:03d}")) for i in range(4, 14))
        heat_down = sum(_to_float(stats.get(f"T{i:03d}")) for i in range(15, 25))
        heat_flat = _to_float(stats.get("T014"))
        market_heat = (
            50 * up_sum / (up_sum + down_sum) if (up_sum + down_sum) else 0
        ) + (
            20 * heat_limit_up / (heat_limit_up + heat_blast) if (heat_limit_up + heat_blast) else 0
        ) + (
            30 * heat_up / (heat_up + heat_down + heat_flat) if (heat_up + heat_down + heat_flat) else 0
        )

        def _sum_range(start, end):
            return sum(_to_int(stats.get(f"T{i:03d}")) for i in range(start, end + 1))

        return {
            "date": stats.get("T001"),
            "market_heat": round(market_heat),
            "yesterday_limit_up_base": base,
            "limit_up_count": limit_up,
            "limit_down_count": limit_down,
            "blast_count": blast,
            "limit_up_increase_rate": ((limit_up - base) / base * 100) if base else 0,
            "seal_success_rate": (limit_up / (limit_up + blast) * 100) if (limit_up + blast) else 0,
            "yesterday_limit_up_distribution": {
                "gte_7": _sum_range(4, 6), "between_3_7": _sum_range(7, 10),
                "between_0_3": _sum_range(11, 13),
                "between_minus_3_0": _sum_range(15, 17),
                "lte_minus_3": _sum_range(18, 24),
            },
            "rise_fall_distribution": {
                "limit_up": _to_int(stats.get("T030")),
                **{f"up_{i}": _to_int(stats.get(f"T{30 + i:03d}")) for i in range(1, 11)},
                "flat": _to_int(stats.get("T041")),
                **{f"down_{i}": _to_int(stats.get(f"T{41 + i:03d}")) for i in range(1, 11)},
                "limit_down": _to_int(stats.get("T052")),
            },
        }

