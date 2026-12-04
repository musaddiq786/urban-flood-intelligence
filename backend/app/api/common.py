"""Shared API plumbing: response envelope, pagination, sorting, disclaimer."""
import math
from dataclasses import dataclass
from typing import Any

from fastapi import Query
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError

DISCLAIMER = ("Decision support only. Scores come from a configurable baseline formula and are "
              "not a validated flood forecast or an official warning.")
MAX_PAGE_SIZE = 200


def envelope(data: Any, meta: dict | None = None) -> dict:
    """{"data": ..., "meta": ..., "disclaimer": ...} for every successful JSON response."""
    out: dict[str, Any] = {"data": data, "disclaimer": DISCLAIMER}
    if meta is not None:
        out["meta"] = meta
    return out


@dataclass
class PageParams:
    page: int
    page_size: int
    sort: str | None

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE),
                sort: str | None = Query(None, description="Comma list, '-' prefix = descending")
                ) -> PageParams:
    return PageParams(page, page_size, sort)


def apply_sort(stmt: Select, sort: str | None, allowed: dict[str, Any],
               default: list[Any]) -> Select:
    """Order by whitelisted columns only. Default keys go last for a stable order."""
    order = []
    for token in (sort or "").split(","):
        token = token.strip()
        if not token:
            continue
        name = token.lstrip("-")
        if name not in allowed:
            raise AppError(422, "INVALID_SORT", f"Cannot sort by '{name}'",
                           {"allowed": sorted(allowed)})
        col = allowed[name]
        order.append(col.desc().nulls_last() if token.startswith("-") else col.asc().nulls_last())
    return stmt.order_by(*order, *default)


def page_meta(params: PageParams, total: int) -> dict:
    return {"page": params.page, "page_size": params.page_size, "total": total,
            "total_pages": max(1, math.ceil(total / params.page_size)),
            "sort": params.sort}


async def paginate(session: AsyncSession, stmt: Select, params: PageParams,
                   allowed_sort: dict[str, Any], default_sort: list[Any]
                   ) -> tuple[list, dict]:
    """Run `stmt` (filters already applied) and return (rows, meta)."""
    total = (await session.execute(
        select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one()
    stmt = apply_sort(stmt, params.sort, allowed_sort, default_sort)
    rows = (await session.execute(stmt.limit(params.page_size).offset(params.offset))).all()
    return list(rows), page_meta(params, total)
