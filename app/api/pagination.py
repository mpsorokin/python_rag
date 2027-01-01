from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession


class Pagination(BaseModel):
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)


PageParams = Annotated[Pagination, Query()]


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


async def paginate[T: BaseModel, *Ts](
    session: AsyncSession, query: Select[*Ts], params: Pagination, model: type[T]
) -> Page[T]:
    """Count and slice the same scoped query. Callers supply a deterministic order."""
    total = await session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    offset = (params.page - 1) * params.page_size
    rows = await session.execute(query.offset(offset).limit(params.page_size))
    return Page[T](
        items=[model.model_validate(row) for row in rows.mappings()],
        total=total or 0,
        page=params.page,
        page_size=params.page_size,
    )
