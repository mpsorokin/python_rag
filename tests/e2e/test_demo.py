import pytest
from httpx import AsyncClient

from scripts.seed_demo import run_demo


@pytest.mark.integration
async def test_offline_demo(client: AsyncClient) -> None:
    await run_demo(client)
