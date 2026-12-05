"""修复方案领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

在此基础上支持方案多版本、修订发布和修订接班单：
- 普通动作仍按模块配置流转状态。
- 发布修订走 publish_revision，旧版本保留，证据不迁移到新版本。
"""
from __future__ import annotations

from typing import Any

from app.services import restore_versioning as versions
from app.services.base import BaseModuleService
from app.store import store


class RestorePlanService(BaseModuleService):
    MODULE = "restore_plan"
    ENTITY = "方案文档"
    OPERATION_TERM = "编制方案"
    ACTION_HOLD = None
    LIST_FIELDS = ["关联藏品", "关联藏品编号", "版本", "当前版本", "修复目标", "修复工艺", "所用材料", "操作步骤",
                   "编制人", "编制日期", "修订说明", "修订编号", "备注说明"]
    REQUIRED_FIELDS = ["关联藏品", "修复目标", "修复工艺"]
    STATUS_ORDER = ["编制中", "已审批", "执行中", "已调整", "已完结"]
    ACTION_RULES = {"编制方案": "已审批", "提交审批": "执行中", "执行修复": "已调整", "方案调整": "已完结"}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]):
        entry, missing = super()._create_entry(values)
        if entry is not None:
            entry["方案标识"] = entry.get("方案标识") or entry.get("关联藏品")
            entry["版本"] = int(values.get("版本") or 1)
            entry["当前版本"] = True
            if values.get("步骤清单"):
                entry["步骤清单"] = values.get("步骤清单")
        return entry, missing

    def versions(self, plan_id: int) -> list[dict[str, Any]]:
        return versions.plan_versions(plan_id=plan_id)

    def handover(self, plan_id: int, version: int | None = None) -> dict[str, Any] | None:
        return versions.build_handover(plan_id, version=version)

    def publish_revision(self, **kwargs) -> dict[str, Any]:
        return versions.publish_revision(**kwargs)

    def _run_action(self, entry_id: int, action: str):
        if action in ("方案修订", "发布修订"):
            return None, "方案修订需要提交修订内容，请使用修订发布接口"
        return super()._run_action(entry_id, action)

    def detail(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        return {
            **entry,
            "版本链": versions.plan_versions(plan_id=entry_id),
            "工序": versions.plan_step_states(entry),
            "接班单": versions.build_handover(entry_id),
        }
