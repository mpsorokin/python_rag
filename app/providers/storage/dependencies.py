from typing import Annotated

from fastapi import Depends, Request

from app.providers.storage.base import FileStorage


async def get_storage(request: Request) -> FileStorage:
    storage: FileStorage = request.app.state.storage
    return storage


Storage = Annotated[FileStorage, Depends(get_storage)]
