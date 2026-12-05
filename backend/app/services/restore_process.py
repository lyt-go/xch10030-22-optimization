"""修复实施领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

在此基础上支持按方案版本领取工序、提交完成回执：
- 领取与回执都挂在具体方案版本上，旧版回执不会写进新版同名序号。
- 回执幂等，同一回执编号只承认一次。
"""
from __future__ import annotations

from typing import Any

from app.services import restore_versioning as versions
from app.services.base import BaseModuleService
from app.store import store


class RestoreProcessService(BaseModuleService):
    MODULE = "restore_process"
    ENTITY = "实施记录"
    OPERATION_TERM = "开始实施"
    ACTION_HOLD = None
    LIST_FIELDS = ["关联方案", "操作步骤", "使用材料", "操作效果", "前后影像", "操作人", "操作日期",
                   "方案版本", "工序", "回执编号", "回执状态", "实际完成工序", "备注说明"]
    REQUIRED_FIELDS = ["关联方案", "操作步骤", "使用材料"]
    STATUS_ORDER = ["待实施", "实施中", "已完成", "需返工"]
    ACTION_RULES = {"开始实施": "实施中", "完成步骤": "已完成", "记录效果": "需返工", "返工重做": "待实施"}
    NEGATIVE_ACTIONS = []

    def claim(self, **kwargs) -> dict[str, Any]:
        return versions.claim_step(**kwargs)

    def submit_receipt(self, **kwargs) -> dict[str, Any]:
        return versions.submit_receipt(**kwargs)

    def handover(self, plan_id: int | None = None, artifact: str | None = None,
                 version: int | None = None) -> dict[str, Any] | None:
        return versions.build_handover(plan_id, artifact, version=version)

    def detail(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        plan = versions.source_plan(entry)
        return {
            **entry,
            "所属方案": None if plan is None else {
                "id": plan.get("id"),
                "版本": versions.plan_version(plan),
                "方案标识": versions.plan_identity(plan),
                "状态": plan.get("status"),
            },
        }
