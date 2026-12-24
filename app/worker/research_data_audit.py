"""Read-only G0b data-readiness audit derived from warehouse inventory."""
from __future__ import annotations

from typing import Any


def _row(rows: dict[str, dict[str, str]], table: str) -> dict[str, str]:
    return rows.get(table, {})


def _rows_number(row: dict[str, str]) -> int:
    try:
        return int(float(row.get("rows_current") or 0))
    except (TypeError, ValueError):
        return 0


def build_g0b_audit(health: dict[str, Any], table_rows: list[dict[str, str]]) -> dict[str, Any]:
    rows = {str(row.get("table", "")): row for row in table_rows}
    industry = _row(rows, "ref.industry")
    has_industry = _rows_number(industry) > 0
    has_status_history = any("st_history" in name.lower() or "status_history" in name.lower() for name in rows)
    has_delisted = any("delist" in name.lower() for name in rows)
    has_suspension = any("suspend" in name.lower() or "suspension" in name.lower() for name in rows)
    items = [
        {
            "key": "delisted_history",
            "status": "present" if has_delisted else "missing",
            "detail": "仓库里没有专门的退市历史表；daily 面板只覆盖有行情的标的。" if not has_delisted else "发现退市历史表，仍需核验覆盖。",
            "source": "warehouse_tables inventory",
        },
        {
            "key": "pit_st",
            "status": "present" if has_status_history else "missing",
            "detail": "没有 PIT ST/风险警示状态历史；当前名称不能反推历史 ST。" if not has_status_history else "发现状态历史表，仍需核验 PIT 对齐。",
            "source": "warehouse_tables inventory",
        },
        {
            "key": "historical_industry",
            "status": "present" if has_industry else "missing",
            "detail": f"ref.industry rows={_rows_number(industry)}；当前为静态映射，不是历史 PIT 行业。" if industry else "没有行业映射表。",
            "source": "ref.industry inventory",
        },
        {
            "key": "tradability_constraints",
            "status": "partial" if not has_suspension else "present",
            "detail": "P2 回测尚未叠加涨跌停、停牌/复牌、退市等可交易约束；仓库没有独立停牌/涨跌停执行约束表。" if not has_suspension else "发现停牌相关表，仍需接入回测执行层。",
            "source": "warehouse_tables inventory",
        },
    ]
    missing = [item["key"] for item in items if item["status"] != "present"]
    return {
        "asOf": health.get("asOf"),
        "dailyBars": health.get("dailyBars"),
        "dailySymbols": health.get("dailySymbols"),
        "tradingDays": health.get("tradingDays"),
        "dataVersion": "rd_hfq_pit_amount_v1",
        "g0bReady": not missing,
        "missing": missing,
        "items": items,
        "note": "只读数据准备度审计；G0b 未补齐前，即使 P2 通过 screen/reveal，最高也只能到 research_candidate，不能宣称 research_ready 或可交易。",
    }
