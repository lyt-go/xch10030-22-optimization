"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    code: str | None = None
    duplicate: bool = False
    counted: bool | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class RevisionPayload(BaseModel):
    """修订发布请求；cancel/add/modify 三者可组合。"""

    base_plan_id: int | None = None
    artifact: str | None = None
    reason: str = ""
    steps: list[Any] | None = None
    cancel_steps: list[Any] = Field(default_factory=list)
    add_steps: list[dict[str, Any]] = Field(default_factory=list)
    modify_steps: list[dict[str, Any]] = Field(default_factory=list)
    process: str | None = None
    materials: str | None = None
    target: str | None = None
    operator: str | None = None
    status: str = "执行中"
    revision_no: str | None = None


class ReceiptPayload(BaseModel):
    """实施回执；版本字段表示回执实际完成的方案版本。"""

    receipt_no: str | None = None
    plan_id: int | None = None
    artifact: str | None = None
    version: int | None = None
    step_no: int | None = None
    step: str | None = None
    operator: str | None = None
    process: str | None = None
    materials: str | None = None
    effect: str | None = None
    images: str | None = None
    occurred_at: str | None = None
    submitted_version: int | None = None
    remark: str | None = None


class ClaimPayload(BaseModel):
    plan_id: int | None = None
    artifact: str | None = None
    version: int | None = None
    step_no: int | None = None
    step: str | None = None
    operator: str | None = None
    claim_no: str | None = None
