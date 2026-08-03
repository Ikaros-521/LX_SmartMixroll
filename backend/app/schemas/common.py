"""公共 Pydantic schema 片段。"""
from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    """分页响应。"""
    items: list[T]
    total: int
    page: int
    page_size: int


class Ok(BaseModel):
    ok: bool = True
    message: str | None = None


class Err(BaseModel):
    ok: bool = False
    detail: str
