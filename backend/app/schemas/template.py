"""Template 相关 schema。"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class TemplateOut(ORMModel):
    id: Optional[str] = None
    name: str
    description: Optional[str] = None
    ratios: list[str] = Field(default_factory=list)
    layout: Optional[dict[str, Any]] = None
    transitions: Optional[dict[str, Any]] = None
    is_default: bool = False


class TemplateCreate(BaseModel):
    name: str
    description: Optional[str] = None
    ratios: list[str] = Field(default_factory=lambda: ["16:9", "9:16"])
    layout: dict[str, Any]
    ass_template: str
    transitions: Optional[dict[str, Any]] = None
    is_default: bool = False


class TemplateUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    ratios: Optional[list[str]] = None
    layout: Optional[dict[str, Any]] = None
    ass_template: Optional[str] = None
    transitions: Optional[dict[str, Any]] = None
    is_default: Optional[bool] = None
