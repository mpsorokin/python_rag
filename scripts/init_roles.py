"""Create the database roles of the processes and reset their rights. Run it after migrations.

Passwords come from the environment, so a rotation is a new value and another run.
"""

import asyncio

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import InitSettings, get_init_settings
from app.db.session import create_engine

API, REQUEST, WORKER = "knowledgehub_api", "knowledgehub_request", "knowledgehub_worker"
_ATTRIBUTES = {
    API: "LOGIN NOINHERIT NOBYPASSRLS",
    REQUEST: "NOLOGIN NOINHERIT NOBYPASSRLS",
    # Jobs of every workspace have no user. The missing grants limit this role instead.
    WORKER: "LOGIN NOINHERIT BYPASSRLS",
}
_GRANTS = {
    # Accounts only. Workspace data needs SET ROLE to the request role and a user.
    API: {
        "users": "SELECT, INSERT, UPDATE (password_hash, email_verified_at)",
        "refresh_tokens": "SELECT, INSERT, UPDATE (revoked_at)",
        "invitations": "SELECT, INSERT, DELETE, UPDATE (accepted_at)",
    },
    REQUEST: {
        **dict.fromkeys(
            (
                "workspaces",
                "workspace_members",
                "documents",
                "document_versions",
                "document_chunks",
                "ingestion_jobs",
                "conversations",
                "messages",
                "message_sources",
                "feedback",
                "llm_usage",
                "budget_reservations",
                "workspace_spend",
                "evaluation_runs",
                "evaluation_results",
            ),
            "SELECT, INSERT, UPDATE, DELETE",
        ),
        "users": "SELECT (id, email, created_at, email_verified_at, blocked_at)",
        "invitations": "SELECT, INSERT, DELETE, UPDATE (accepted_at)",
        "audit_events": "SELECT, INSERT",
    },
    # Indexing, recovery, cleanup and evaluation. No accounts, chats or audit log.
    WORKER: {
        "workspaces": "SELECT, INSERT, UPDATE, DELETE",
        "documents": "SELECT, INSERT, UPDATE",
        "document_versions": "SELECT, INSERT",
        "document_chunks": "SELECT, INSERT, UPDATE, DELETE",
        "ingestion_jobs": "SELECT, INSERT, UPDATE",
        "llm_usage": "SELECT, INSERT",
        "workspace_spend": "SELECT, INSERT, UPDATE",
        "budget_reservations": "SELECT, INSERT, DELETE",
        "evaluation_runs": "SELECT, UPDATE",
        "evaluation_results": "SELECT, INSERT",
    },
}
_FUNCTIONS = {
    API: ("ingestion_backlog()",),
    REQUEST: (
        "request_workspaces()",
        "chat_replies(uuid, timestamptz, timestamptz)",
        "chat_votes(uuid, timestamptz, timestamptz)",
    ),
    WORKER: (),
}


async def provision() -> None:
    settings = get_init_settings()
    engine = create_engine(settings)
    try:
        async with engine.begin() as conn:
            await grant_roles(conn)
            await set_passwords(conn, settings)
    finally:
        await engine.dispose()


async def grant_roles(conn: AsyncConnection) -> None:
    """Revoke first, so that a right removed from this file also disappears from the database."""
    for role, attributes in _ATTRIBUTES.items():
        bypass = str(role == WORKER).lower()
        login = str(role != REQUEST).lower()
        # The names come from the constants above. DDL cannot use bind parameters.
        statement = f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                    CREATE ROLE {role} {attributes};
                END IF;
                IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}'
                           AND (rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb
                                OR rolreplication OR rolbypassrls <> {bypass}
                                OR rolcanlogin <> {login}))
                THEN
                    RAISE EXCEPTION 'Unsafe {role} role';
                END IF;
            END $$
        """  # noqa: S608
        await conn.exec_driver_sql(statement)
        for kind in ("TABLES", "SEQUENCES", "FUNCTIONS"):
            await conn.execute(text(f"REVOKE ALL ON ALL {kind} IN SCHEMA public FROM {role}"))
        await conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        for table, rights in _GRANTS[role].items():
            await conn.execute(text(f"GRANT {rights} ON {table} TO {role}"))
        for function in _FUNCTIONS[role]:
            await conn.execute(text(f"GRANT EXECUTE ON FUNCTION {function} TO {role}"))
    # Roles belong to the cluster. Do not rewrite a membership that already exists.
    await conn.exec_driver_sql(f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT FROM pg_auth_members WHERE roleid = '{REQUEST}'::regrole
                AND member = '{API}'::regrole AND set_option AND NOT inherit_option
            ) THEN
                GRANT {REQUEST} TO {API} WITH INHERIT FALSE, SET TRUE;
            END IF;
        END $$
    """)


async def set_passwords(conn: AsyncConnection, settings: InitSettings) -> None:
    """A role without a password exists but cannot log in."""
    for role, password in (
        (API, settings.api_db_password),
        (WORKER, settings.worker_db_password),
    ):
        if value := password.get_secret_value():
            statement = await conn.scalar(
                text("SELECT format('ALTER ROLE %I PASSWORD %L', :role, :password)").bindparams(
                    role=role, password=value
                )
            )
            try:
                await conn.exec_driver_sql(str(statement))
            except DBAPIError:
                # The error would quote the statement.
                raise RuntimeError(f"Could not set the password of {role}") from None


if __name__ == "__main__":
    asyncio.run(provision())
