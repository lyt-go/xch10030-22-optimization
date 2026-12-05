"""修复方案的版本、实施回执与修订接班单。

业务规则：
- 方案可以有多个版本。修订发布新版本时，旧版本保留，实施证据仍挂在旧版本上。
- 每道工序以“工序名称 + 工艺 + 材料”认定，不能只凭旧版步骤序号相同就记为新版已完成。
- 同一笔回执（回执编号）只承认一次；重投返回原记录，不重复记工。
- 旧版回执在跨修订到达时，仍记在它实际完成的旧版本工序上，并写明它完成了什么。
- 新版工序只有在有本版承认回执，或旧版同名称、同工艺、同材料且有承认回执可承接时，才算完成。
- 接班单同时列出新版待办和历史实施证据，并标明各自所属版本。

这个模块被 restore_plan / restore_process 服务和跨模块路由共用。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Any, Iterable

from app.store import store

PLAN_MODULE = "restore_plan"
PROCESS_MODULE = "restore_process"

ACCEPTED_RECEIPT_STATES = {"已承认", "已确认", "已通过", "已核验"}
OPEN_RECEIPT_STATES = {"待提交", "待承认", "提交中", ""}
COMPLETED_STATES = {"已完成"}
SUPERSEDED_PLAN_STATUS = "已调整"
CLAIM_STATES = {"待实施", "实施中"}


# ── 基础读取 ───────────────────────────────────────────────────────


def _rows(module: str) -> list[dict[str, Any]]:
    return list(store.rows(module))


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _norm(value: Any) -> str:
    """名称比对时去掉空白、序号前缀和常见标点。"""
    text = _text(value).casefold()
    text = re.sub(r"^\s*(第?\d+[.、)）:：]\s*)", "", text)
    return re.sub(r"[\s，,。；;、（）()\[\]【】:：]+", "", text)


def _as_int(value: Any, default: int | None = None) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _next_id(rows: Iterable[dict[str, Any]]) -> int:
    return max((_as_int(row.get("id"), 0) or 0 for row in rows), default=0) + 1


def _today() -> str:
    return date.today().isoformat()


def _artifact_of_plan(row: dict[str, Any]) -> str:
    return _text(row.get("关联藏品"))


def _plan_identity(row: dict[str, Any]) -> str:
    return _text(row.get("方案标识")) or _artifact_of_plan(row)


def _plan_version(row: dict[str, Any]) -> int:
    return _as_int(row.get("版本"), 1) or 1


def _process_version(row: dict[str, Any]) -> int:
    explicit = _as_int(row.get("方案版本"))
    if explicit is not None:
        return explicit
    match = re.search(
        r"第\s*(\d+)\s*版", _text(row.get("关联方案")) + _text(row.get("备注说明"))
    )
    return int(match.group(1)) if match else 1


def _process_plan_id(row: dict[str, Any]) -> int | None:
    explicit = _as_int(row.get("方案ID"))
    if explicit is not None:
        return explicit
    ref = _text(row.get("关联方案"))
    hits = [
        _as_int(plan.get("id"))
        for plan in _rows(PLAN_MODULE)
        if _artifact_of_plan(plan) and _artifact_of_plan(plan) in ref
    ]
    if len(hits) == 1:
        return hits[0]
    return None


def _same_plan_chain(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if _plan_identity(a) and _plan_identity(a) == _plan_identity(b):
        return True
    return bool(_artifact_of_plan(a)) and _artifact_of_plan(a) == _artifact_of_plan(b)


def _same_material(a: Any, b: Any) -> bool:
    left, right = _norm(a), _norm(b)
    return not left or not right or left == right


def _same_process(a: Any, b: Any) -> bool:
    left, right = _norm(a), _norm(b)
    return not left or not right or left == right


# ── 方案版本与工序 ─────────────────────────────────────────────────


def plan_versions(
    plan_id: int | None = None, artifact: str | None = None
) -> list[dict[str, Any]]:
    """同一藏品的方案版本链；没有显式版本字段的旧数据按录入顺序视为第 1 版。"""
    plans = _rows(PLAN_MODULE)
    if plan_id is not None:
        anchor = next((p for p in plans if _as_int(p.get("id")) == plan_id), None)
        if anchor is None:
            return []
        chain = [p for p in plans if _same_plan_chain(p, anchor)]
        identity = _text(anchor.get("方案标识"))
        if identity:
            chain = [
                p for p in chain
                if _text(p.get("方案标识")) in ("", identity)
            ]
        known_ids = {_as_int(p.get("id")) for p in chain}
        known_ids.discard(None)
        # 修订自/被修订为 串起同一方案线，补上可能换了藏品写法的版本。
        while True:
            frontier = [
                p for p in plans
                if _as_int(p.get("修订自")) is not None
                and _as_int(p.get("修订自")) in known_ids
                and _as_int(p.get("id")) not in known_ids
            ]
            if not frontier:
                break
            for p in frontier:
                chain.append(p)
                known_ids.add(_as_int(p.get("id")))
    elif artifact:
        ref = _norm(artifact)
        matches = [
            p for p in plans
            if ref and ref in _norm(_artifact_of_plan(p))
        ]
        identities = {_plan_identity(p) for p in matches}
        chain = [p for p in plans if _plan_identity(p) in identities] or matches
        # 方案标识改名时，仍用修订链把同一条版本线补齐。
        known_ids = {_as_int(p.get("id")) for p in chain}
        known_ids.discard(None)
        while True:
            frontier = [
                p for p in plans
                if _as_int(p.get("修订自")) is not None
                and _as_int(p.get("修订自")) in known_ids
                and _as_int(p.get("id")) not in known_ids
            ]
            if not frontier:
                break
            for p in frontier:
                chain.append(p)
                known_ids.add(_as_int(p.get("id")))
    else:
        return []

    versioned: list[dict[str, Any]] = []
    counters: dict[str, int] = {}
    explicit_max: dict[str, int] = {}
    for row in sorted(chain, key=lambda p: _as_int(p.get("id"), 0) or 0):
        key = _plan_identity(row)
        version = _as_int(row.get("版本"))
        if version is None:
            counters[key] = max(counters.get(key, 0), explicit_max.get(key, 0)) + 1
            version = counters[key]
        else:
            explicit_max[key] = max(explicit_max.get(key, 0), version)
            counters[key] = max(counters.get(key, 0), version)
        versioned.append({**row, "版本": version})
    return sorted(versioned, key=lambda p: (_plan_version(p), _as_int(p.get("id"), 0) or 0))


def latest_plan(
    plan_id: int | None = None, artifact: str | None = None
) -> dict[str, Any] | None:
    versions = plan_versions(plan_id=plan_id, artifact=artifact)
    return versions[-1] if versions else None


def find_plan_version(
    version: int, plan_id: int | None = None, artifact: str | None = None
) -> dict[str, Any] | None:
    for row in plan_versions(plan_id=plan_id, artifact=artifact):
        if _plan_version(row) == version:
            return row
    return None


def _split_steps_text(text: str) -> list[str]:
    parts = re.split(r"[；;\n]+", _text(text))
    if len(parts) == 1:
        parts = re.split(r"(?=\d+[.、])", _text(text))
    cleaned = []
    for part in parts:
        name = re.sub(r"^\s*(第?\d+[.、)）:：]\s*)", "", _text(part))
        if name:
            cleaned.append(name)
    return cleaned


def _prereq_numbers(value: Any, current_no: int) -> list[int]:
    if isinstance(value, list):
        return [int(n) for n in (_as_int(x) for x in value) if n is not None]
    if value not in (None, ""):
        no = _as_int(value)
        if no is not None:
            return [no]
    return [current_no - 1] if current_no > 1 else []


def steps_for(plan_row: dict[str, Any]) -> list[dict[str, Any]]:
    """返回规范化工序：序号、工序、工艺、材料、前置条件、前置工序。"""
    raw = plan_row.get("步骤清单")
    steps: list[dict[str, Any]] = []
    if isinstance(raw, list) and raw:
        for index, item in enumerate(raw, start=1):
            if isinstance(item, dict):
                no = _as_int(item.get("序号"), index) or index
                name = _text(item.get("工序") or item.get("名称") or item.get("步骤"))
                prereq = item.get("前置工序")
                steps.append({
                    "序号": no,
                    "工序": name,
                    "工艺": _text(item.get("工艺")) or _text(plan_row.get("修复工艺")),
                    "材料": _text(item.get("材料") or item.get("使用材料")) or _text(plan_row.get("所用材料")),
                    "前置条件": _text(item.get("前置条件") or item.get("条件")),
                    "前置工序": _prereq_numbers(prereq, no) if prereq is not None else (
                        [no - 1] if no > 1 else []
                    ),
                    "附加条件": item.get("附加条件") or {},
                    "证据类型": _text(item.get("证据类型")) or "实施回执",
                })
            else:
                steps.append({
                    "序号": index,
                    "工序": _text(item),
                    "工艺": _text(plan_row.get("修复工艺")),
                    "材料": _text(plan_row.get("所用材料")),
                    "前置条件": "",
                    "前置工序": [index - 1] if index > 1 else [],
                    "附加条件": {},
                    "证据类型": "实施回执",
                })
    if not steps:
        for index, name in enumerate(_split_steps_text(_text(plan_row.get("操作步骤"))), start=1):
            steps.append({
                "序号": index,
                "工序": name,
                "工艺": _text(plan_row.get("修复工艺")),
                "材料": _text(plan_row.get("所用材料")),
                "前置条件": "",
                "前置工序": [index - 1] if index > 1 else [],
                "附加条件": {},
                "证据类型": "实施回执",
            })
    return steps


def steps_text(steps: list[dict[str, Any]]) -> str:
    return " ".join(f"{step['序号']}.{step['工序']}" for step in steps)


def _step_by_no_or_name(
    steps: list[dict[str, Any]], step_no: int | None, step_name: str | None
) -> dict[str, Any] | None:
    if step_no is not None:
        for step in steps:
            if step["序号"] == step_no:
                # 序号命中后仍要核对工序名称，防止把旧版同名序号当成新版工序。
                if step_name and _norm(step_name) != _norm(step["工序"]):
                    return None
                return step
        if step_name is None:
            return None
    if step_name:
        wanted = _norm(step_name)
        for step in steps:
            if _norm(step["工序"]) == wanted:
                return step
    return None


def _source_plan(row: dict[str, Any]) -> dict[str, Any] | None:
    """定位一笔实施记录实际所属的方案版本。"""
    plans = _rows(PLAN_MODULE)
    linked_id = _as_int(row.get("方案ID"))
    if linked_id is not None:
        return next((p for p in plans if _as_int(p.get("id")) == linked_id), None)
    ref = _text(row.get("关联方案"))
    candidates = [
        p for p in plans
        if _artifact_of_plan(p) and _artifact_of_plan(p) in ref
    ]
    if not candidates:
        return None
    target_version = _process_version(row)
    for plan in candidates:
        if _plan_version(plan) == target_version:
            return plan
    if len(candidates) == 1:
        return candidates[0]
    return max(candidates, key=_plan_version)


# 供其他服务读取的公开别名，避免跨模块直接依赖私有命名。
source_plan = _source_plan
plan_version = _plan_version
plan_identity = _plan_identity


def _process_rows_for_plan(plan_row: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in _rows(PROCESS_MODULE):
        source = _source_plan(row)
        if source is not None:
            if _same_plan_chain(source, plan_row):
                rows.append(row)
            continue
        ref = _text(row.get("关联方案"))
        artifact = _artifact_of_plan(plan_row)
        if artifact and artifact in ref:
            rows.append(row)
    return rows


def _receipt_state(row: dict[str, Any]) -> str:
    state = _text(row.get("回执状态"))
    if state:
        return state
    return _text(row.get("status"))


def _receipt_accepted(row: dict[str, Any]) -> bool:
    state = _receipt_state(row)
    return state in ACCEPTED_RECEIPT_STATES or state in COMPLETED_STATES


def _row_step_name(row: dict[str, Any], plan_row: dict[str, Any]) -> str:
    explicit = _text(row.get("工序"))
    if explicit:
        return explicit
    text = re.sub(r"^\s*(第?\d+[.、)）:：]\s*)", "", _text(row.get("操作步骤")))
    normalized = _norm(text)
    for step in steps_for(plan_row):
        if normalized and _norm(step["工序"]) in normalized:
            return step["工序"]
    return text


def _row_material(row: dict[str, Any], plan_row: dict[str, Any]) -> str:
    return _text(row.get("使用材料")) or _text(plan_row.get("所用材料"))


def _row_process(row: dict[str, Any], plan_row: dict[str, Any]) -> str:
    return _text(row.get("工艺")) or _text(plan_row.get("修复工艺"))


def _version_chain_for(anchor: dict[str, Any]) -> list[dict[str, Any]]:
    chain = plan_versions(plan_id=_as_int(anchor.get("id")))
    if not chain:
        chain = plan_versions(artifact=_artifact_of_plan(anchor))
    return chain


def _latest_plan_for(anchor: dict[str, Any]) -> dict[str, Any]:
    chain = _version_chain_for(anchor)
    return chain[-1] if chain else anchor


def _evidence(plan_row: dict[str, Any], step: dict[str, Any]) -> list[dict[str, Any]]:
    """收集某道工序的实施证据。

    只认同一（或可承接的旧）版本中同名称、同工艺、同材料的回执；
    序号相同但名称不同一律不算。旧版证据必须已有承认回执。
    """
    plan_version = _plan_version(plan_row)
    chain = _version_chain_for(plan_row)
    latest_version = _plan_version(chain[-1]) if chain else plan_version
    evidence: list[dict[str, Any]] = []
    for row in _process_rows_for_plan(plan_row):
        source = _source_plan(row) or plan_row
        row_version = _plan_version(source)
        name = _row_step_name(row, source)
        if _norm(name) != _norm(step["工序"]):
            continue
        cross = row_version != plan_version
        if cross:
            if not _receipt_accepted(row):
                continue
            # 版本发布时仍在途、后来才到达的旧回执，必须在新版上用回执重投写明承接，
            # 不能在发布新版的瞬间就默默算作新版完成。
            if row.get("发布时在途") and not row.get("已重投"):
                continue
            if not _same_process(_row_process(row, source), step["工艺"]):
                continue
            if not _same_material(_row_material(row, source), step["材料"]):
                continue
        accepted = _receipt_accepted(row)
        counts = accepted and row.get("计入完成", True) is not False
        evidence.append({
            "id": row.get("id"),
            "版本": row_version,
            "工序序号": _as_int(row.get("工序序号"), step["序号"]),
            "工序": name,
            "工艺": _row_process(row, source),
            "材料": _row_material(row, source),
            "操作人": _text(row.get("操作人")),
            "操作日期": _text(row.get("操作日期")),
            "回执编号": _text(row.get("回执编号")),
            "回执状态": _receipt_state(row),
            "实际完成工序": _text(row.get("实际完成工序")) or name,
            "状态": _text(row.get("status")),
            "跨版本": cross,
            "计入完成": counts,
            "发布时在途": bool(row.get("发布时在途")),
            "备注说明": _text(row.get("备注说明")),
        })
    return evidence


def _completion_for_chain(
    plan_row: dict[str, Any], steps: list[dict[str, Any]]
) -> dict[int, dict[str, Any]]:
    """按版本链逐版承接：只有相邻上一版已完成且工艺材料一致的工序，才能承接到下一版。"""
    chain = _version_chain_for(plan_row)
    if not chain:
        chain = [plan_row]
    completions: dict[int, set[str]] = {
        _as_int(row.get("id")): set() for row in chain
    }
    carried: dict[int, dict[str, str]] = {}
    direct_states: dict[int, dict[str, Any]] = {}

    for index, version_row in enumerate(chain):
        version_id = _as_int(version_row.get("id"))
        version_steps = steps_for(version_row)
        own_rows = [
            row for row in _process_rows_for_plan(version_row)
            if _source_plan(row) is not None
            and _as_int(_source_plan(row).get("id")) == version_id
        ]
        previous = chain[index - 1] if index > 0 else None
        previous_id = _as_int(previous.get("id")) if previous else None
        for step in version_steps:
            name_key = _norm(step["工序"])
            direct = any(
                _receipt_accepted(row)
                and _norm(_row_step_name(row, version_row)) == name_key
                and row.get("计入完成", True) is not False
                for row in own_rows
            )
            carry_from = None
            if not direct and previous is not None:
                prev_steps = steps_for(previous)
                prev_step = next(
                    (s for s in prev_steps if _norm(s["工序"]) == name_key), None
                )
                if (prev_step is not None
                        and _norm(prev_step["工序"]) in completions.get(previous_id, set())
                        and _same_process(prev_step["工艺"], step["工艺"])
                        and _same_material(prev_step["材料"], step["材料"])):
                    carry_from = _plan_version(previous)
            if direct:
                completions[version_id].add(name_key)
            elif carry_from is not None:
                completions[version_id].add(name_key)
                carried[index] = {"工序": step["工序"], "承接自版本": carry_from}
            direct_states.setdefault(version_id, {})[step["序号"]] = direct
    return direct_states, completions, carried


def _step_state(
    plan_row: dict[str, Any],
    step: dict[str, Any],
    states_by_no: dict[int, dict[str, Any]],
    *,
    completed: bool,
    carry_from: int | None,
    claimed: bool,
) -> dict[str, Any]:
    evidence = _evidence(plan_row, step)
    prereq_nos = [
        int(n) for n in (_as_int(x) for x in step.get("前置工序", [])) if n is not None
    ]
    missing = [
        no for no in prereq_nos
        if no not in states_by_no or not states_by_no[no]["已完成"]
    ]
    # 附加条件：工序上显式标记为未满足的条件仍然会阻塞领取，即使序号和旧版相同。
    extra = step.get("附加条件") or {}
    extra_ready = bool(extra.get("已满足", True)) and not extra.get("需等待")
    conditions_met = not missing and extra_ready
    if completed:
        state = "已完成"
    elif claimed:
        state = "实施中"
    elif conditions_met:
        state = "待领取"
    else:
        state = "待办"
    return {
        "版本": _plan_version(plan_row),
        "方案ID": _as_int(plan_row.get("id")),
        "序号": step["序号"],
        "工序": step["工序"],
        "工艺": step["工艺"],
        "材料": step["材料"],
        "前置条件": step["前置条件"],
        "前置工序": prereq_nos,
        "状态": state,
        "已完成": completed,
        "已领取": claimed,
        "条件满足": conditions_met,
        "阻塞工序": missing,
        "证据": evidence,
        "承接自版本": carry_from if completed else None,
        "需要领取": not completed,
        "当前可领取": conditions_met and not completed and not claimed,
    }


def plan_step_states(plan_row: dict[str, Any]) -> list[dict[str, Any]]:
    steps = steps_for(plan_row)
    direct_states, completions, _carried = _completion_for_chain(plan_row, steps)
    plan_id = _as_int(plan_row.get("id"))
    plan_version = _plan_version(plan_row)

    def completed_for(step: dict[str, Any]) -> bool:
        return _norm(step["工序"]) in completions.get(plan_id, set())

    def carry_source(step: dict[str, Any]) -> int | None:
        chain = _version_chain_for(plan_row)
        index = next(
            (i for i, row in enumerate(chain) if _as_int(row.get("id")) == plan_id), None
        )
        if index is None:
            return None
        previous_id = _as_int(chain[index - 1].get("id")) if index > 0 else None
        if previous_id is None:
            return None
        prev = next(
            (s for s in steps_for(chain[index - 1]) if _norm(s["工序"]) == _norm(step["工序"])),
            None,
        )
        if (prev is not None
                and _norm(prev["工序"]) in completions.get(previous_id, set())
                and _same_process(prev["工艺"], step["工艺"])
                and _same_material(prev["材料"], step["材料"])):
            return _plan_version(chain[index - 1])
        return None

    states_by_no: dict[int, dict[str, Any]] = {}
    for _ in range(len(steps) + 1):
        for step in steps:
            states_by_no[step["序号"]] = _step_state(
                plan_row,
                step,
                states_by_no,
                completed=completed_for(step),
                carry_from=carry_source(step),
                claimed=direct_states.get(plan_id, {}).get(step["序号"], False)
                and not completed_for(step),
            )
    return [states_by_no[step["序号"]] for step in steps]


def _version_summary(row: dict[str, Any]) -> dict[str, Any]:
    states = plan_step_states(row)
    return {
        "id": _as_int(row.get("id")),
        "方案标识": _plan_identity(row),
        "版本": _plan_version(row),
        "状态": _text(row.get("status")),
        "当前版本": bool(row.get("当前版本")),
        "修订自": _as_int(row.get("修订自")),
        "修订说明": _text(row.get("修订说明")),
        "修订编号": _text(row.get("修订编号")),
        "编制人": _text(row.get("编制人")),
        "编制日期": _text(row.get("编制日期")),
        "修复目标": _text(row.get("修复目标")),
        "修复工艺": _text(row.get("修复工艺")),
        "操作步骤": _text(row.get("操作步骤")),
        "步骤": states,
        "已完成数": sum(1 for state in states if state["已完成"]),
        "待办数": sum(1 for state in states if not state["已完成"]),
    }


def build_handover(
    plan_id: int | None = None,
    artifact: str | None = None,
    *,
    version: int | None = None,
) -> dict[str, Any] | None:
    """修订接班单：当前版本待办 + 历史实施证据，均带版本号。"""
    if version is not None:
        target = find_plan_version(version, plan_id=plan_id, artifact=artifact)
    elif plan_id is not None:
        # 指定方案时给出该方案自身的接班单；要看最新版可用 /restore-process/handover。
        target = next(
            (p for p in plan_versions(plan_id=plan_id) if _as_int(p.get("id")) == plan_id),
            None,
        ) or latest_plan(plan_id=plan_id)
    else:
        target = latest_plan(artifact=artifact)
    if target is None:
        return None
    versions = plan_versions(plan_id=_as_int(target.get("id")))
    if not versions:
        versions = plan_versions(artifact=_artifact_of_plan(target))
    target_version = _plan_version(target)
    states = plan_step_states(target)

    history: list[dict[str, Any]] = []
    for row in _process_rows_for_plan(target):
        source = _source_plan(row)
        if source is None:
            continue
        row_version = _plan_version(source)
        if row_version == target_version:
            continue
        step_no = _as_int(row.get("工序序号"))
        step_name = _row_step_name(row, source)
        source_steps = steps_for(source)
        source_step = _step_by_no_or_name(source_steps, step_no, step_name)
        latest_call = _step_by_no_or_name(steps_for(target), None, step_name)
        history.append({
            "id": row.get("id"),
            "版本": row_version,
            "方案ID": _as_int(source.get("id")),
            "工序序号": step_no if step_no is not None else (
                source_step["序号"] if source_step else None
            ),
            "工序": step_name,
            "工艺": _row_process(row, source),
            "材料": _row_material(row, source),
            "操作人": _text(row.get("操作人")),
            "操作日期": _text(row.get("操作日期")),
            "回执编号": _text(row.get("回执编号")),
            "回执状态": _receipt_state(row),
            "实际完成工序": _text(row.get("实际完成工序")) or step_name,
            "状态": _text(row.get("status")),
            "跨版本": row_version != target_version,
            "承接版本": _as_int(row.get("承接版本"), target_version),
            "可承接": bool(latest_call) and _same_process(
                _row_process(row, source), latest_call["工艺"]
            ) and _same_material(_row_material(row, source), latest_call["材料"]),
            "计入完成": row.get("计入完成", True) is not False,
            "版本说明": _text(row.get("版本说明")),
        })

    pending = [state for state in states if not state["已完成"]]
    next_step = next((state for state in pending if state["当前可领取"]), None)
    micro = next((state for state in states if "显微" in state["工序"]), None)
    chain_rows = _process_rows_for_plan(target)
    held: list[dict[str, Any]] = []
    if target_version > 1:
        for row in chain_rows:
            source = _source_plan(row)
            if source is None:
                continue
            source_version = _plan_version(source)
            if source_version >= target_version:
                continue
            if _receipt_state(row) in OPEN_RECEIPT_STATES and not _receipt_accepted(row):
                held.append({
                    "版本": source_version,
                    "方案ID": _as_int(source.get("id")),
                    "回执编号": _text(row.get("回执编号")),
                    "工序": _row_step_name(row, source),
                    "回执状态": _receipt_state(row),
                })
    hold = {
        "待提交回执": held,
        "待提交回执数": len(held),
    } if target_version > 1 else None
    return {
        "artifact": _artifact_of_plan(target),
        "artifact_code": _text(target.get("关联藏品编号")),
        "plan": {
            "id": _as_int(target.get("id")),
            "方案标识": _plan_identity(target),
            "版本": target_version,
            "修订自": _as_int(target.get("修订自")),
            "修订说明": _text(target.get("修订说明")),
            "状态": _text(target.get("status")),
        },
        "versions": [_version_summary(row) for row in versions],
        "steps": states,
        "待办": [
            {
                "版本": state["版本"],
                "序号": state["序号"],
                "工序": state["工序"],
                "状态": state["状态"],
                "前置条件": state["前置条件"],
                "阻塞工序": state["阻塞工序"],
                "当前可领取": state["当前可领取"],
            }
            for state in pending
        ],
        "下一道待领工序": next_step,
        "历史实施证据": history,
        "旧版本留痕": hold,
        "显微检查": None if micro is None else {
            "版本": micro["版本"],
            "序号": micro["序号"],
            "工序": micro["工序"],
            "状态": micro["状态"],
            "已完成": micro["已完成"],
            "已领取": micro["已领取"],
            "需要领取": micro["需要领取"],
            "当前可领取": micro["当前可领取"],
            "阻塞工序": micro["阻塞工序"],
            "证据": micro["证据"],
        },
        "说明": (
            "新版待办与历史实施证据均按各自版本挂接；旧版回执只记在旧版工序，"
            "新版工序需本版回执或同工艺同材料的承认回执承接，不按序号相同直接记完成。"
        ),
    }


# ── 修订发布 ───────────────────────────────────────────────────────


def _derive_revision_steps(
    base_steps: list[dict[str, Any]],
    cancel: list[Any],
    add: list[dict[str, Any]],
    modify: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cancel_keys = {_norm(item) for item in cancel if _text(item)}
    old_no_to_name = {step["序号"]: step["工序"] for step in base_steps}

    def cancelled(step: dict[str, Any]) -> bool:
        return _norm(step["工序"]) in cancel_keys or _norm(step["序号"]) in cancel_keys

    result: list[dict[str, Any]] = []
    for step in base_steps:
        if cancelled(step):
            continue
        replacement = next(
            (item for item in modify if _norm(item.get("工序")) == _norm(step["工序"])
             or (_as_int(item.get("序号")) is not None
                 and _as_int(item.get("序号")) == step["序号"])),
            None,
        )
        result.append({**step, **replacement} if replacement else dict(step))
    for item in add:
        # 已经在版本里出现过的工序不重复追加（例如修订说明里再次提到显微检查）。
        if _norm(item.get("工序")) in {_norm(step["工序"]) for step in result}:
            continue
        result.append(dict(item))

    # 重新编号，并把旧序号/工序名称的前置引用改成新序号。
    name_to_no: dict[str, int] = {}
    for index, step in enumerate(result, start=1):
        step["序号"] = index
        name_to_no[_norm(step["工序"])] = index
    for step in result:
        prereq = step.get("前置工序")
        if prereq is None:
            continue
        resolved: list[int] = []
        for ref in prereq if isinstance(prereq, list) else [prereq]:
            value = _as_int(ref)
            name = old_no_to_name.get(value) if value is not None else _text(ref)
            new_no = name_to_no.get(_norm(name))
            if new_no is not None and new_no != step["序号"]:
                resolved.append(new_no)
        step["前置工序"] = resolved
    return result


def _normalize_revision_steps(
    steps: list[dict[str, Any]], plan_fields: dict[str, Any]
) -> list[dict[str, Any]]:
    normalized = steps_for({
        "步骤清单": steps,
        "修复工艺": plan_fields.get("修复工艺"),
        "所用材料": plan_fields.get("所用材料"),
    })
    for index, step in enumerate(normalized, start=1):
        step["序号"] = index
    return normalized


def _revision_fingerprint(
    latest: dict[str, Any],
    normalized: list[dict[str, Any]],
    reason: str | None,
    process: str | None,
    materials: str | None,
    target: str | None,
    status: str,
) -> str:
    """修订后的完整内容指纹，用于识别重投，不因时间戳或修订起点变化。"""
    payload = {
        "plan": _plan_identity(latest),
        "reason": _text(reason),
        "steps": [
            {
                "工序": _norm(step["工序"]),
                "工艺": _norm(step["工艺"]),
                "材料": _norm(step["材料"]),
                "前置条件": _norm(step["前置条件"]),
                "前置工序": step.get("前置工序"),
            }
            for step in normalized
        ],
        "process": _norm(process) or _norm(latest.get("修复工艺")),
        "materials": _norm(materials) or _norm(latest.get("所用材料")),
        "target": _text(target) or _text(latest.get("修复目标")),
        "status": _text(status),
    }
    return hashlib.sha1(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def publish_revision(
    *,
    base_plan_id: int | None = None,
    artifact: str | None = None,
    reason: str = "",
    steps: list[Any] | None = None,
    cancel_steps: list[Any] | None = None,
    add_steps: list[dict[str, Any]] | None = None,
    modify_steps: list[dict[str, Any]] | None = None,
    process: str | None = None,
    materials: str | None = None,
    target: str | None = None,
    operator: str | None = None,
    status: str = "执行中",
    revision_no: str | None = None,
) -> dict[str, Any]:
    """发布一个方案修订版本；旧版本保留且保留其历史证据。"""
    with store.edit_many(PLAN_MODULE, PROCESS_MODULE) as records:
        plans: list[dict[str, Any]] = records[PLAN_MODULE]
        anchor = None
        if base_plan_id is not None:
            anchor = next((p for p in plans if _as_int(p.get("id")) == base_plan_id), None)
        if anchor is None and artifact:
            candidates = [
                p for p in plans if _norm(artifact) in _norm(_artifact_of_plan(p))
            ]
            anchor = candidates[-1] if candidates else None
        if anchor is None:
            raise ValueError("找不到要修订的修复方案")

        versions = plan_versions(plan_id=_as_int(anchor.get("id")))
        latest = versions[-1] if versions else anchor
        next_version = max(
            (_plan_version(p) for p in versions), default=_plan_version(anchor)
        ) + 1
        identity = _plan_identity(latest) or _artifact_of_plan(latest)
        final_revision_no = revision_no or f"{identity}-V{next_version}"

        if revision_no:
            for row in plans:
                if _text(row.get("修订编号")) == revision_no:
                    return {
                        "ok": True, "duplicate": True, "entry": row,
                        "message": f"修订「{revision_no}」已发布，未重复创建版本",
                    }

        base_steps = steps_for(latest)
        if steps:
            raw_steps: list[dict[str, Any]] = []
            for index, item in enumerate(steps, start=1):
                if isinstance(item, dict):
                    raw_steps.append({
                        "序号": _as_int(item.get("序号"), index) or index,
                        "工序": _text(item.get("工序") or item.get("名称")),
                        "工艺": _text(item.get("工艺")),
                        "材料": _text(item.get("材料") or item.get("使用材料")),
                        "前置条件": _text(item.get("前置条件") or item.get("条件")),
                        "前置工序": item.get("前置工序"),
                        "附加条件": item.get("附加条件") or {},
                    })
                else:
                    raw_steps.append({
                        "序号": index, "工序": _text(item),
                        "工艺": _text(latest.get("修复工艺")),
                        "材料": _text(latest.get("所用材料")),
                        "前置条件": "", "前置工序": None,
                    })
        else:
            raw_steps = _derive_revision_steps(
                base_steps, cancel_steps or [], add_steps or [], modify_steps or []
            )
        if not raw_steps:
            raise ValueError("修订后至少需要保留一道工序")

        new_process = process or _text(latest.get("修复工艺"))
        new_materials = materials or _text(latest.get("所用材料"))
        normalized = _normalize_revision_steps(
            raw_steps, {"修复工艺": new_process, "所用材料": new_materials}
        )
        # 相同内容重投返回已经生成的版本，不重复建版本。
        fingerprint = _revision_fingerprint(
            latest, normalized, reason, new_process, new_materials, target, status
        )
        known = {_as_int(p.get("id")) for p in plans if _plan_identity(p) == identity}
        for row in plans:
            if (_as_int(row.get("id")) in known
                    and _text(row.get("修订指纹")) == fingerprint):
                return {
                    "ok": True, "duplicate": True, "entry": row,
                    "message": f"第 {_plan_version(row)} 版已发布，本次重投未重复创建版本",
                }

        artifact_name = _artifact_of_plan(latest)
        new_id = _next_id(plans)
        row: dict[str, Any] = {
            "id": new_id,
            "pending": True,
            "abnormal": False,
            "关联藏品": artifact_name,
            "关联藏品编号": _text(latest.get("关联藏品编号")),
            "修复目标": target or _text(latest.get("修复目标")),
            "修复工艺": new_process,
            "所用材料": new_materials,
            "操作步骤": steps_text(normalized),
            "编制人": operator or _text(latest.get("编制人")),
            "编制日期": _today(),
            "备注说明": reason or "方案修订",
            "方案标识": identity,
            "版本": next_version,
            "当前版本": True,
            "修订自": _as_int(latest.get("id")),
            "修订说明": reason,
            "修订编号": final_revision_no,
            "修订指纹": fingerprint,
            "发布时间": _today(),
            "步骤清单": normalized,
        }
        row["status"] = status
        row["pending"] = any(
            not state["已完成"] for state in plan_step_states(row)
        )

        for old in plans:
            if _same_plan_chain(old, latest) and _plan_version(old) < next_version:
                old["当前版本"] = False
                if _text(old.get("status")) in ("执行中", "已审批", "编制中"):
                    old["status"] = SUPERSEDED_PLAN_STATUS
                old["被修订为"] = new_id
                old["修订时间"] = _today()

        # 发布新版时仍在提交中的旧版回执：暂不计入新版，等原请求重投后再核验承接。
        old_ids = {
            _as_int(p.get("id")) for p in plans
            if _same_plan_chain(p, latest) and _plan_version(p) < next_version
        }
        for proc in records[PROCESS_MODULE]:
            source = _source_plan(proc)
            if source is None or _as_int(source.get("id")) not in old_ids:
                continue
            if not _receipt_accepted(proc):
                proc["发布时在途"] = True
                proc["发布版本"] = next_version

        plans.append(row)
        pending_count = sum(1 for s in plan_step_states(row) if not s["已完成"])
        return {
            "ok": True, "duplicate": False, "entry": row,
            "message": (
                f"已发布{artifact_name}修复方案第 {next_version} 版，"
                f"取消工序：{'、'.join(_text(x) for x in (cancel_steps or [])) or '无'}；"
                f"新版本仍有 {pending_count} 道待办工序"
            ),
        }


# ── 回执提交（含跨版本、幂等） ─────────────────────────────────────


def _find_receipt(processes: list[dict[str, Any]], receipt_no: str) -> dict[str, Any] | None:
    if not receipt_no:
        return None
    return next((r for r in processes if _text(r.get("回执编号")) == receipt_no), None)


def _same_version_step(row: dict[str, Any], plan_row: dict[str, Any], step: dict[str, Any]) -> bool:
    return (
        _process_version(row) == _plan_version(plan_row)
        and (
            _as_int(row.get("工序序号")) == step["序号"]
            or _norm(_row_step_name(row, plan_row)) == _norm(step["工序"])
        )
    )


def submit_receipt(
    *,
    receipt_no: str | None = None,
    plan_id: int | None = None,
    artifact: str | None = None,
    version: int | None = None,
    step_no: int | None = None,
    step: str | None = None,
    operator: str | None = None,
    process: str | None = None,
    materials: str | None = None,
    effect: str | None = None,
    images: str | None = None,
    occurred_at: str | None = None,
    submitted_version: int | None = None,
    remark: str | None = None,
) -> dict[str, Any]:
    """提交一道工序的完成回执。

    - 回执按提交时方案版本落账；旧版回执不会写进新版同名序号。
    - 同一回执编号只承认一次。
    - 若同版已有承认回执覆盖该工序，后续回执只作追加证据，不重复记工。
    """
    with store.edit_many(PLAN_MODULE, PROCESS_MODULE) as records:
        plans: list[dict[str, Any]] = records[PLAN_MODULE]
        processes: list[dict[str, Any]] = records[PROCESS_MODULE]

        anchor = None
        if plan_id is not None:
            anchor = next((p for p in plans if _as_int(p.get("id")) == plan_id), None)
        if anchor is None and artifact:
            candidates = [
                p for p in plans if _norm(artifact) in _norm(_artifact_of_plan(p))
            ]
            anchor = candidates[-1] if candidates else None
        if anchor is None:
            raise ValueError("找不到回执对应的修复方案")

        # 显式 version 优先；其次按 plan_id 所属版本；再次按提交时的版本；最后取最新。
        if version is not None:
            target_version = version
        elif plan_id is not None and anchor.get("版本") is not None:
            target_version = _plan_version(anchor)
        elif submitted_version is not None:
            target_version = submitted_version
        else:
            target_version = _plan_version(latest_plan(
                plan_id=_as_int(anchor.get("id"))
            ) or anchor)

        target = find_plan_version(
            target_version, plan_id=_as_int(anchor.get("id")), artifact=artifact
        )
        if target is None:
            target = find_plan_version(target_version, artifact=_artifact_of_plan(anchor))
        if target is None:
            raise ValueError(f"方案不存在第 {target_version} 版")
        latest = latest_plan(plan_id=_as_int(target.get("id")), artifact=artifact)
        latest_version = _plan_version(latest) if latest else target_version

        target_steps = steps_for(target)
        target_step = _step_by_no_or_name(target_steps, step_no, step)
        if target_step is None:
            raise ValueError("所报工序不属于该方案版本，回执未落账")

        # 未满足前置条件的工序不能凭一笔回执直接记完成，仍留在待办。
        states_by_no = {
            state["序号"]: state for state in plan_step_states(target)
        }
        target_state = states_by_no.get(target_step["序号"])
        if target_state is not None and target_state["条件满足"] is False:
            blockers = [
                f"第{no}道" for no in target_state["阻塞工序"]
            ] or [target_state["前置条件"]]
            return {
                "ok": False, "code": "STEP_BLOCKED", "counted": False,
                "duplicate": False, "entry": None,
                "message": (
                    f"「{target_step['工序']}」前置条件未满足："
                    f"{'、'.join(blockers)}；回执不能直接记为已完成，工序仍留在待办"
                ),
            }

        if not _norm(operator or ""):
            raise ValueError("回执缺少经办人，无法查证原工艺与材料")

        # 回执必须按原工艺和原材料查证：工艺或材料与方案不一致，只能留待核查，不能记工。
        declared_process = _text(process) if process else _text(target_step["工艺"])
        declared_material = _text(materials) if materials else _text(target_step["材料"])
        if not _same_process(declared_process, target_step["工艺"]):
            raise ValueError(
                f"回执工艺「{declared_process}」与方案第 {target_version} 版"
                f"「{target_step['工艺']}」不一致，不能按原工艺查证"
            )
        if not _same_material(declared_material, target_step["材料"]):
            raise ValueError(
                f"回执材料「{declared_material}」与方案第 {target_version} 版"
                f"「{target_step['材料']}」不一致，不能按原材料查证"
            )

        identity = _plan_identity(target)
        final_no = _text(receipt_no) or (
            f"RCPT-{identity}-V{target_version}-S{target_step['序号']}-{_norm(operator)}"
        )
        existing = _find_receipt(processes, final_no)
        work_row: dict[str, Any] | None = None
        if existing is not None:
            if not _same_version_step(existing, target, target_step):
                raise ValueError("该回执编号已用于其他方案版本工序，不能重复使用")
            if _receipt_accepted(existing):
                # 同一笔旧版回执后来重投：只承认一次，不生成第二笔，不重复记工。
                existing["已重投"] = True
                existing.pop("发布时在途", None)
                existing.pop("发布版本", None)
                actual_no = _as_int(existing.get("工序序号"), target_step["序号"])
                actual_work = (
                    _text(existing.get("工序"))
                    or _text(existing.get("实际完成工序"))
                    or target_step["工序"]
                )
                return {
                    "ok": True, "duplicate": True, "counted": False,
                    "entry": existing,
                    "message": (
                        f"回执「{final_no}」此前已承认，本次重投不再记工；"
                        f"该回执实际完成的是第 {_process_version(existing)} 版"
                        f"第{actual_no}道「{actual_work}」"
                    ),
                }
            work_row = existing

        row_material = _text(materials) if materials else _text(target_step["材料"])
        row_process = _text(process) if process else _text(target_step["工艺"])
        material_matches = _same_material(row_material, target_step["材料"])
        process_matches = _same_process(row_process, target_step["工艺"])
        accepted_target = any(
            _receipt_accepted(r)
            and _same_version_step(r, target, target_step)
            and r.get("计入完成", True) is not False
            for r in processes
        )

        cross_version = target_version < latest_version
        # 旧版回执能否承接到新版：从旧版逐版往上，每一版都要有同名称、同工艺、同材料且已完成的工序。
        carry_possible = False
        if cross_version:
            chain = plan_versions(plan_id=_as_int(target.get("id")))
            target_index = next(
                (i for i, p in enumerate(chain) if _as_int(p.get("id")) == _as_int(target.get("id"))),
                None,
            )
            if target_index is not None:
                carry_possible = True
                for version_row in chain[target_index + 1:]:
                    upper = _step_by_no_or_name(
                        steps_for(version_row), None, target_step["工序"]
                    )
                    if (upper is None
                            or not _same_process(row_process, upper["工艺"])
                            or not _same_material(row_material, upper["材料"])):
                        carry_possible = False
                        break
                    if (not process_matches or not material_matches):
                        carry_possible = False

        if cross_version:
            counted = bool(carry_possible)
            if counted:
                version_note = (
                    f"旧版回执：实际完成第 {target_version} 版第 {target_step['序号']} 道"
                    f"「{target_step['工序']}」；新版第 {latest_version} 版同名工序工艺与材料一致，"
                    "按本回执作为承接证据核验，不另记新版工序。"
                )
            else:
                version_note = (
                    f"旧版回执：实际完成第 {target_version} 版第 {target_step['序号']} 道"
                    f"「{target_step['工序']}」；新版第 {latest_version} 版无可承接的同工艺同材料工序，"
                    "新版对应待办保持待办。"
                )
        else:
            counted = not accepted_target
            version_note = (
                f"第 {target_version} 版第 {target_step['序号']} 道「{target_step['工序']}」完成回执，"
                f"按{row_process}、{row_material}与经办人{operator}查证。"
            )

        if work_row is None:
            work_row = {
                "id": _next_id(processes),
                "pending": False,
                "abnormal": False,
                "前后影像": "",
                "操作日期": occurred_at or _today(),
                "备注说明": "",
                "是否重复": False,
                "计入完成": False,
            }
            processes.append(work_row)

        work_row.update({
            "status": "已完成",
            "pending": False,
            "abnormal": False,
            "关联方案": f"{_artifact_of_plan(target)}修复方案（第{target_version}版）",
            "操作步骤": f"{target_step['序号']}.{target_step['工序']}",
            "使用材料": row_material,
            "操作效果": effect or _text(work_row.get("操作效果")) or "工序完成",
            "前后影像": images or _text(work_row.get("前后影像")),
            "操作人": operator,
            "操作日期": occurred_at or _text(work_row.get("操作日期")) or _today(),
            "备注说明": remark or version_note,
            "方案ID": _as_int(target.get("id")),
            "方案版本": target_version,
            "工序序号": target_step["序号"],
            "工序": target_step["工序"],
            "工艺": row_process,
            "回执编号": final_no,
            "回执状态": "已承认",
            "计入完成": counted,
            "是否重复": False,
            "实际完成工序": f"第{target_version}版第{target_step['序号']}道「{target_step['工序']}」",
            "承接版本": latest_version if cross_version else target_version,
            "跨版本": cross_version,
            "可承接": carry_possible,
            "提交时方案版本": submitted_version or target_version,
            "到达时方案版本": latest_version,
            "版本说明": version_note,
            "承认时间": _today(),
            "已重投": bool(work_row.get("已重投")),
        })
        if submitted_version is not None and submitted_version != target_version:
            work_row["已重投"] = True
        if cross_version:
            work_row["已重投"] = True
        work_row.pop("发布时在途", None)
        work_row.pop("发布版本", None)

        message = f"回执「{final_no}」已承认：{version_note}"
        if accepted_target and not cross_version:
            message = (
                f"回执「{final_no}」追加为实施证据；该工序此前已有承认回执，"
                "本次不重复记工。"
            )
        if cross_version and carry_possible:
            message += "新版对应工序按承接证据核验，待办中不再出现该工序。"
        return {
            "ok": True,
            "duplicate": False,
            "counted": counted,
            "entry": work_row,
            "message": message,
        }


# ── 领取后续工序 ───────────────────────────────────────────────────


def claim_step(
    *,
    plan_id: int | None = None,
    artifact: str | None = None,
    version: int | None = None,
    step_no: int | None = None,
    step: str | None = None,
    operator: str | None = None,
    claim_no: str | None = None,
) -> dict[str, Any]:
    """修复实施按修订接班单领取后续工序，领取记录挂在新版本上。"""
    with store.edit_many(PLAN_MODULE, PROCESS_MODULE) as records:
        plans: list[dict[str, Any]] = records[PLAN_MODULE]
        processes: list[dict[str, Any]] = records[PROCESS_MODULE]

        target = (
            latest_plan(plan_id=plan_id, artifact=artifact)
            if version is None
            else find_plan_version(version, plan_id=plan_id, artifact=artifact)
        )
        if target is None:
            raise ValueError("找不到可领取工序的修复方案版本")
        target_version = _plan_version(target)
        states = plan_step_states(target)

        candidate: dict[str, Any] | None = None
        if step_no is None and step is None:
            candidate = next((s for s in states if s["当前可领取"]), None)
        elif step_no is not None:
            candidate = next((s for s in states if s["序号"] == step_no), None)
            if candidate is not None and step and _norm(candidate["工序"]) != _norm(step):
                candidate = None
        elif step:
            wanted = _norm(step)
            candidate = next((s for s in states if _norm(s["工序"]) == wanted), None)

        if candidate is None:
            pending = [s for s in states if not s["已完成"]]
            blocked = [s for s in pending if not s["条件满足"]]
            if blocked:
                first = blocked[0]
                return {
                    "ok": False, "code": "STEP_BLOCKED", "entry": None,
                    "message": (
                        f"第 {target_version} 版没有可领取的后续工序；"
                        f"「{first['工序']}」尚未满足前置条件："
                        f"{'、'.join(f'第{no}道' for no in first['阻塞工序']) or first['前置条件']}"
                    ),
                }
            return {
                "ok": True, "duplicate": False, "entry": None, "code": "NO_PENDING",
                "message": f"第 {target_version} 版所有工序均已完成，无需领取",
            }
        if candidate["已完成"]:
            return {
                "ok": True, "duplicate": True, "entry": None, "code": "STEP_DONE",
                "message": f"「{candidate['工序']}」已完成，无需领取",
            }
        if not candidate["条件满足"]:
            return {
                "ok": False, "code": "STEP_BLOCKED", "entry": None,
                "message": (
                    f"「{candidate['工序']}」未满足前置条件："
                    f"{'、'.join(f'第{no}道' for no in candidate['阻塞工序']) or candidate['前置条件']}"
                ),
            }

        if candidate["已领取"]:
            existing = next(
                (
                    r for r in processes
                    if _process_plan_id(r) == _as_int(target.get("id"))
                    and _process_version(r) == target_version
                    and (
                        _as_int(r.get("工序序号")) == candidate["序号"]
                        or _norm(_row_step_name(r, target)) == _norm(candidate["工序"])
                    )
                    and _text(r.get("回执状态")) in OPEN_RECEIPT_STATES
                    and _text(r.get("status")) in CLAIM_STATES
                ),
                None,
            )
            return {
                "ok": True, "duplicate": True, "entry": existing, "code": "ALREADY_CLAIMED",
                "message": f"「{candidate['工序']}」已按修订接班单领取，未重复领取",
            }

        plan_artifact = _artifact_of_plan(target)
        row = {
            "id": _next_id(processes),
            "status": "实施中",
            "pending": True,
            "abnormal": False,
            "关联方案": f"{plan_artifact}修复方案（第{target_version}版）",
            "操作步骤": f"{candidate['序号']}.{candidate['工序']}",
            "使用材料": _text(candidate["材料"]) or "按方案",
            "操作效果": "",
            "前后影像": "",
            "操作人": operator or "",
            "操作日期": _today(),
            "备注说明": f"按修订接班单领取第 {target_version} 版工序",
            "方案ID": _as_int(target.get("id")),
            "方案版本": target_version,
            "工序序号": candidate["序号"],
            "工序": candidate["工序"],
            "工艺": candidate["工艺"],
            "回执编号": claim_no or (
                f"CLAIM-{_plan_identity(target)}-V{target_version}-S{candidate['序号']}"
            ),
            "回执状态": "待提交",
            "计入完成": False,
            "实际完成工序": "",
            "承接版本": target_version,
            "跨版本": False,
            "已领取": True,
        }
        processes.append(row)
        return {
            "ok": True, "duplicate": False, "entry": row,
            "message": f"已领取第 {target_version} 版第{candidate['序号']}道「{candidate['工序']}」",
        }
