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


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class WithdrawPayload(BaseModel):
    """监理撤回签认：记录撤回人和撤回原因。"""
    撤回人: str | None = None
    撤回原因: str | None = None
    备注: str | None = None


class RestorePayload(BaseModel):
    """排期主管凭回执恢复施工窗口。"""
    回执编号: str
    操作人: str | None = None


class FollowUpPayload(BaseModel):
    """对已开工部分登记后续处理结论。"""
    回执编号: str
    处理结论: str
    处理人: str | None = None


class CrewStartPayload(BaseModel):
    """班组在途开工请求。"""
    班组编号: str
    计划工序: str
    施工时段: str | None = None
    备注: str | None = None
