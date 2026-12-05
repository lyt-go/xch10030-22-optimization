"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。
新增跨模块聚合查询端点 /api/cross/，以及方案版本、接班单、领取与回执端点。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import (
    ActionPayload,
    ActionResult,
    ClaimPayload,
    EntryPayload,
    PageResult,
    ReceiptPayload,
    RevisionPayload,
)
from app.services import service_for
from app.services import cross_module as cross
from app.services import restore_versioning as versions

router = APIRouter(prefix="/api", tags=["业务资源"])

# 跨模块查询路由（固定路径，无需prefix，由main.py的include_router指定）
cross_router = APIRouter(tags=["跨模块聚合"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/restore-plan/{entry_id}/handover", response_model=dict)
def plan_handover(entry_id: int, version: int | None = Query(default=None)) -> dict[str, Any]:
    """修订接班单：新版待办 + 历史实施证据，按版本挂接。"""
    # 指定某条方案时展示该版本自己的接班单；要跟进最新版请用 restore-process/handover。
    handover = versions.build_handover(plan_id=entry_id, version=version)
    if handover is None:
        raise HTTPException(status_code=404, detail=f"方案文档 {entry_id} 不存在")
    return handover


@router.get("/restore-plan/{entry_id}/versions", response_model=dict)
def plan_versions(entry_id: int) -> dict[str, Any]:
    chain = versions.plan_versions(plan_id=entry_id)
    if not chain:
        raise HTTPException(status_code=404, detail=f"方案文档 {entry_id} 不存在")
    return {
        "plan_id": entry_id,
        "versions": [
            {
                "id": _int(row.get("id")),
                "版本": row["版本"],
                "状态": row.get("status"),
                "当前版本": bool(row.get("当前版本")),
                "修订自": row.get("修订自"),
                "修订编号": row.get("修订编号"),
                "修订说明": row.get("修订说明"),
                "操作步骤": row.get("操作步骤"),
            }
            for row in chain
        ],
    }


@router.post("/restore-plan/{entry_id}/revisions", response_model=ActionResult)
def publish_revision(entry_id: int, payload: RevisionPayload) -> ActionResult:
    values = payload.model_dump()
    values["base_plan_id"] = entry_id
    try:
        result = versions.publish_revision(**values)
    except ValueError as error:
        return ActionResult(ok=False, message=str(error))
    return ActionResult(
        ok=result["ok"], message=result["message"], entry=result.get("entry"),
        duplicate=result.get("duplicate", False),
    )


@router.get("/restore-process/handover", response_model=dict)
def process_handover(
    plan_id: int | None = Query(default=None),
    artifact: str | None = Query(default=None),
    version: int | None = Query(default=None),
) -> dict[str, Any]:
    """按方案或藏品读取接班单，供修复实施领取后续工序。"""
    handover = versions.build_handover(plan_id, artifact, version=version)
    if handover is None:
        raise HTTPException(status_code=404, detail="找不到对应的修复方案版本")
    return handover


@router.post("/restore-process/claim", response_model=ActionResult)
def claim_step(payload: ClaimPayload) -> ActionResult:
    """按修订接班单领取下一道工序；未满足前置条件的工序只能留在待办。"""
    result = versions.claim_step(**payload.model_dump())
    return ActionResult(
        ok=result["ok"], message=result["message"], entry=result.get("entry"),
        code=result.get("code"), duplicate=result.get("duplicate", False),
    )


@router.post("/restore-process/receipts", response_model=ActionResult)
def submit_receipt(payload: ReceiptPayload) -> ActionResult:
    """提交完成回执；同一回执重投只承认一次，旧版回执写明实际完成的工序。"""
    try:
        result = versions.submit_receipt(**payload.model_dump())
    except ValueError as error:
        return ActionResult(ok=False, message=str(error))
    return ActionResult(
        ok=result["ok"], message=result["message"], entry=result.get("entry"),
        duplicate=result.get("duplicate", False), counted=result.get("counted"),
    )


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    detail = getattr(service, "detail", None)
    return detail(entry_id) if callable(detail) else entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ── 跨模块聚合查询端点 ──────────────────────────────────────────────


@cross_router.get("/restore-chain")
def restore_chain(artifact_id: str | None = Query(default=None)) -> dict[str, Any]:
    """主修复链路：文物 → 病害评估 → 材料分析 → 修复方案 → 修复实施 → 修复验收"""
    return cross.artifact_restore_chain(artifact_id)


@cross_router.get("/restore-pipeline")
def restore_pipeline() -> dict[str, Any]:
    """修复管线全景统计"""
    return cross.restore_pipeline_status()


@cross_router.get("/preventive")
def preventive_chain(area: str | None = Query(default=None)) -> dict[str, Any]:
    """预防性保护链路：环境监控 → 虫霉防治 → 文物预警"""
    return cross.preventive_protection_chain(area)


@cross_router.get("/exhibition")
def exhibition_chain(exhibit_name: str | None = Query(default=None)) -> dict[str, Any]:
    """展览管理链路：展览筹划 → 外借 → 运输 → 保险"""
    return cross.exhibition_chain(exhibit_name)


@cross_router.get("/digitize-research")
def digitize_research_chain(artifact_id: str | None = Query(default=None)) -> dict[str, Any]:
    """数字化研究链路：数字化项目 → 文物 → 学术成果"""
    return cross.digitization_research_chain(artifact_id)


@cross_router.get("/management")
def management_aggregate(year: str | None = Query(default=None)) -> dict[str, Any]:
    """综合管理看板：培训 + 设备校准 + 标准 + 年报"""
    return cross.management_aggregate(year)


@cross_router.get("/health")
def system_health() -> dict[str, Any]:
    """全系统健康检查面板"""
    return cross.system_health_panel()


@cross_router.get("/snapshot")
def cross_snapshot() -> dict[str, Any]:
    """全局跨模块数据快照，供前端仪表板使用"""
    return cross.cross_snapshot()
