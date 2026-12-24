"""Append-only research hypothesis cards (pre-registration notes).

These cards are human-authored intent: what the hypothesis is, prior sign,
horizon and — critically — what would falsify it.  They are not evidence and
do not change any gate.  P2 batches remain the evidence ledger.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

_ID_RE = re.compile(r"^H-[A-Z0-9][A-Z0-9_-]{2,48}$")
_VALID_HORIZONS = {1, 5, 10, 20, 40}
_REVIEW_OUTCOMES = {"still_open", "supported", "falsified", "inconclusive"}


class HypothesisError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)


def _hash_obj(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class HypothesisService:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._memory: list[dict[str, Any]] = []

    def _read_events(self) -> list[dict[str, Any]]:
        if self.path is None:
            return list(self._memory)
        if not self.path.exists():
            return []
        events: list[dict[str, Any]] = []
        prev = "0" * 64
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise HypothesisError("HYPOTHESIS_CORRUPT", f"假设台账第 {number} 行不是合法 JSON") from exc
            body = {key: value for key, value in event.items() if key != "hash"}
            if event.get("seq") != number or event.get("prevHash") != prev or event.get("hash") != _hash_obj(body):
                raise HypothesisError("HYPOTHESIS_CORRUPT", f"假设台账第 {number} 行哈希链断裂")
            events.append(event)
            prev = str(event["hash"])
        return events

    def _append(self, event_type: str, hypothesis_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        events = self._read_events()
        prev = str(events[-1]["hash"]) if events else "0" * 64
        event = {
            "seq": len(events) + 1,
            "type": event_type,
            "hypothesisId": hypothesis_id,
            "ts": _now(),
            "prevHash": prev,
            "payload": payload,
        }
        event["hash"] = _hash_obj(event)
        if self.path is None:
            self._memory.append(json.loads(json.dumps(event, ensure_ascii=False)))
            return event
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return event

    def _records(self) -> dict[str, dict[str, Any]]:
        records: dict[str, dict[str, Any]] = {}
        for event in self._read_events():
            if event.get("type") == "registered":
                record = dict(event.get("payload") or {})
                record["hypothesisId"] = event["hypothesisId"]
                record["createdAt"] = event["ts"]
                records[event["hypothesisId"]] = record
            elif event.get("type") == "retired" and event["hypothesisId"] in records:
                records[event["hypothesisId"]]["status"] = "retired"
                records[event["hypothesisId"]]["retiredAt"] = event["ts"]
                records[event["hypothesisId"]]["retireReason"] = (event.get("payload") or {}).get("reason", "")
            elif event.get("type") == "reviewed" and event["hypothesisId"] in records:
                payload = event.get("payload") or {}
                record = records[event["hypothesisId"]]
                record["lastReview"] = {
                    "ts": event["ts"],
                    "outcome": payload.get("outcome"),
                    "note": payload.get("note"),
                    "evidenceBatchId": payload.get("evidenceBatchId"),
                    "asOf": payload.get("asOf"),
                }
                if payload.get("nextCheck"):
                    record["nextCheck"] = payload.get("nextCheck")
                outcome = payload.get("outcome")
                if outcome == "falsified":
                    record["status"] = "falsified"
                elif outcome == "supported":
                    record["status"] = "supported"
                elif outcome == "inconclusive":
                    record["status"] = "inconclusive"
                elif outcome == "still_open":
                    record["status"] = "idea"
        return records

    def register(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HypothesisError("BAD_HYPOTHESIS", "payload 必须是对象")
        existing = self._records()
        raw_id = str(payload.get("hypothesisId") or payload.get("id") or "").strip().upper()
        if not raw_id:
            raw_id = f"H-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
        if not _ID_RE.fullmatch(raw_id):
            raise HypothesisError("BAD_HYPOTHESIS_ID", "hypothesisId 必须形如 H-XXXX（大写字母/数字/下划线/连字符，3–50 字符）")
        if raw_id in existing:
            raise HypothesisError("HYPOTHESIS_EXISTS", f"假设 {raw_id} 已存在；假设不可变，请用新 id 新版本")
        title = str(payload.get("title") or "").strip()
        thesis = str(payload.get("thesis") or "").strip()
        if len(title) < 2 or len(title) > 160:
            raise HypothesisError("BAD_HYPOTHESIS", "title 长度需为 2–160")
        if len(thesis) < 5 or len(thesis) > 5000:
            raise HypothesisError("BAD_HYPOTHESIS", "thesis 长度需为 5–5000")
        raw_factors = payload.get("factorIds")
        if not isinstance(raw_factors, list) or not raw_factors or not all(isinstance(item, str) and item.strip() for item in raw_factors):
            raise HypothesisError("BAD_HYPOTHESIS", "factorIds 必须是非空的因子 ID 数组")
        factor_ids = list(dict.fromkeys(item.strip().upper() for item in raw_factors))
        if len(factor_ids) > 40:
            raise HypothesisError("BAD_HYPOTHESIS", "factorIds 最多 40 个")
        try:
            prior_sign = int(payload.get("priorSign", 1))
        except (TypeError, ValueError) as exc:
            raise HypothesisError("BAD_HYPOTHESIS", "priorSign 只能是 1 或 -1") from exc
        if prior_sign not in (1, -1):
            raise HypothesisError("BAD_HYPOTHESIS", "priorSign 只能是 1 或 -1")
        try:
            horizon = int(payload.get("horizon", 5))
        except (TypeError, ValueError) as exc:
            raise HypothesisError("BAD_HYPOTHESIS", "horizon 必须是 1/5/10/20/40") from exc
        if horizon not in _VALID_HORIZONS:
            raise HypothesisError("BAD_HYPOTHESIS", "horizon 必须是 1/5/10/20/40")
        raw_falsify = payload.get("falsify")
        if isinstance(raw_falsify, str):
            raw_falsify = [part.strip() for part in raw_falsify.replace("；", ";").split(";") if part.strip()]
        if not isinstance(raw_falsify, list) or not raw_falsify or not all(isinstance(item, str) and item.strip() for item in raw_falsify):
            raise HypothesisError("BAD_HYPOTHESIS", "falsify 必须列出至少一条可计算的证伪条件")
        falsify = [item.strip() for item in raw_falsify if item.strip()]
        next_check = str(payload.get("nextCheck") or "next_snapshot").strip()
        created_as_of = str(payload.get("createdAsOf") or "").strip()
        record = {
            "schemaVersion": "research-hypothesis/1",
            "hypothesisId": raw_id,
            "title": title,
            "thesis": thesis,
            "factorIds": factor_ids,
            "priorSign": prior_sign,
            "horizon": horizon,
            "falsify": falsify,
            "nextCheck": next_check,
            **({"createdAsOf": created_as_of} if created_as_of else {}),
            "status": "idea",
            "createdAt": _now(),
        }
        record.pop("hypothesisId", None)
        record["hypothesisId"] = raw_id
        self._append("registered", raw_id, record)
        return {**record, "created": True}

    @staticmethod
    def _is_due(record: dict[str, Any], as_of: str) -> bool:
        if record.get("status") in {"retired", "falsified", "supported"}:
            return False
        last_review = record.get("lastReview") or {}
        reviewed_as_of = str(last_review.get("asOf") or "").strip()
        if reviewed_as_of and str(as_of)[:10] <= reviewed_as_of[:10]:
            # The card was already reviewed on this data snapshot; wait for
            # the next snapshot before it becomes due again.
            return False
        check = str(record.get("nextCheck") or "next_snapshot").strip()
        if check == "next_snapshot":
            created = str(record.get("createdAsOf") or "").strip()
            return bool(created and as_of and str(as_of)[:10] > created[:10])
        return bool(as_of and check[:10] <= str(as_of)[:10])

    def list_hypotheses(self, as_of: str | None = None) -> dict[str, Any]:
        records = self._records()
        hypotheses: list[dict[str, Any]] = []
        for record in sorted(records.values(), key=lambda item: str(item.get("createdAt") or ""), reverse=True):
            item = dict(record)
            if as_of:
                item["due"] = self._is_due(record, str(as_of))
            hypotheses.append(item)
        return {
            "count": len(hypotheses),
            "dueCount": sum(1 for item in hypotheses if item.get("due")),
            "hypotheses": hypotheses,
            "methodNote": "假设卡只是人工预注册意图，不是证据，也不改变任何 gate；P2 批次仍是证据台账。",
        }

    def retire(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HypothesisError("BAD_HYPOTHESIS", "payload 必须是对象")
        hypothesis_id = str(payload.get("hypothesisId") or payload.get("id") or "").strip().upper()
        records = self._records()
        if hypothesis_id not in records:
            raise HypothesisError("HYPOTHESIS_NOT_FOUND", f"未找到假设：{hypothesis_id}")
        if records[hypothesis_id].get("status") == "retired":
            return {**records[hypothesis_id], "reused": True}
        reason = str(payload.get("reason") or "").strip() or "retired by user"
        self._append("retired", hypothesis_id, {"reason": reason})
        return {**self._records()[hypothesis_id], "reused": False}

    def review(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HypothesisError("BAD_REVIEW", "payload 必须是对象")
        hypothesis_id = str(payload.get("hypothesisId") or payload.get("id") or "").strip().upper()
        records = self._records()
        if hypothesis_id not in records:
            raise HypothesisError("HYPOTHESIS_NOT_FOUND", f"未找到假设：{hypothesis_id}")
        if records[hypothesis_id].get("status") == "retired":
            raise HypothesisError("HYPOTHESIS_RETIRED", "已 retired 的假设不能再复核")
        outcome = str(payload.get("outcome") or "").strip()
        if outcome not in _REVIEW_OUTCOMES:
            raise HypothesisError("BAD_REVIEW", "outcome 必须是 still_open/supported/falsified/inconclusive")
        note = str(payload.get("note") or "").strip()
        if len(note) < 2:
            raise HypothesisError("BAD_REVIEW", "复核必须写至少 2 字理由")
        evidence_batch_id = str(payload.get("evidenceBatchId") or "").strip() or None
        data_as_of = str(payload.get("asOf") or "").strip() or None
        next_check = str(payload.get("nextCheck") or "").strip() or None
        if next_check is not None and next_check != "next_snapshot" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", next_check):
            raise HypothesisError("BAD_REVIEW", "nextCheck 必须是 next_snapshot 或 YYYY-MM-DD")
        body = {
            "outcome": outcome, "note": note, "evidenceBatchId": evidence_batch_id,
            "asOf": data_as_of, **({"nextCheck": next_check} if next_check else {}),
        }
        self._append("reviewed", hypothesis_id, body)
        return {**self._records()[hypothesis_id], "reviewed": True}
