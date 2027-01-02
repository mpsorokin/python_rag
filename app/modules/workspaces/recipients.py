"""Which companies may receive the data of a workspace, decision D18."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.workspaces.models import Workspace
from app.providers.llm.factory import load_models
from app.providers.recipients import Recipient, RecipientPolicy


def recipient_policy(sessions: async_sessionmaker[AsyncSession]) -> RecipientPolicy:
    async def load(workspace_id: UUID) -> frozenset[str]:
        """Read the list before every call, so that a withdrawn permission works at once."""
        async with sessions() as session:
            recipients = await session.scalar(
                select(Workspace.data_recipients).where(Workspace.id == workspace_id)
            )
        return frozenset(recipients or ())

    return load


def configured_recipients(settings: Settings) -> list[Recipient]:
    """Recorded when a workspace is created. Later changes of models do not extend the list.

    A fallback model only receives data after the owner has allowed its provider.
    """
    names = (
        settings.llm_answer_model,
        settings.llm_complex_model,
        settings.llm_utility_model,
        settings.llm_budget_model,
    )
    models = load_models()
    vendors = {settings.embedding_provider, *(models[name].vendor for name in names if name)}
    return [item for item in Recipient if item in vendors]
