"""Verified addresses, invitations, blocking, data recipients, private chats and the audit log."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0012"
down_revision = "0011"

_USER = "NULLIF(current_setting('kh.user_id', true), '')::uuid"
_TENANT = "workspace_id IN (SELECT public.request_workspaces())"
_JOINING = "workspace_id = NULLIF(current_setting('kh.new_workspace', true), '')::uuid"
# The author, in addition to the membership. The child tables inherit both through messages.
_CHATS = {
    "conversations": f"{_TENANT} AND user_id = {_USER}",
    "messages": f"{_TENANT} AND EXISTS "
    "(SELECT 1 FROM conversations c WHERE c.id = messages.conversation_id)",
    "message_sources": "EXISTS (SELECT 1 FROM messages m WHERE m.id = message_id)",
    "feedback": "EXISTS (SELECT 1 FROM messages m WHERE m.id = message_id)",
}
_PREVIOUS = {
    "conversations": _TENANT,
    "messages": _TENANT,
    "message_sources": "message_id IN (SELECT id FROM messages)",
    "feedback": "message_id IN (SELECT id FROM messages)",
}


def _replace_policies(conditions: dict[str, str]) -> None:
    for table, condition in conditions.items():
        op.execute(f"ALTER POLICY tenant ON {table} USING ({condition}) WITH CHECK ({condition})")


def _function(signature: str, returns: str, body: str) -> None:
    op.execute(
        f"CREATE FUNCTION public.{signature} RETURNS TABLE ({returns}) LANGUAGE sql STABLE "
        f"SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $${body}$$"
    )
    op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("blocked_at", sa.DateTime(timezone=True)))

    op.add_column(
        "workspaces",
        sa.Column("data_recipients", ARRAY(sa.String(32)), nullable=False, server_default="{}"),
    )
    # Keep what existing workspaces already use. The owner has to allow any other provider.
    op.execute("""
        UPDATE workspaces SET data_recipients = CASE
            WHEN embedding_model LIKE 'text-embedding-%' THEN ARRAY['minimax', 'openai']
            WHEN embedding_model LIKE 'voyage-%' THEN ARRAY['minimax', 'voyage']
            ELSE ARRAY['minimax'] END
    """)

    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(254), nullable=False, index=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id", ondelete="CASCADE")),
        sa.Column("role", sa.String(6)),
        sa.Column(
            "invited_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), index=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("role IN ('viewer', 'member', 'admin', 'owner')", name="role"),
        sa.CheckConstraint("(workspace_id IS NULL) = (role IS NULL)", name="grant"),
    )
    op.create_index("ix_invitations_workspace", "invitations", ["workspace_id", "created_at"])
    op.execute("ALTER TABLE invitations ENABLE ROW LEVEL SECURITY")
    # Registration has no user yet, so the login role of the API sees invitations directly.
    own = f"email = (SELECT u.email FROM users u WHERE u.id = {_USER})"
    op.execute(
        "CREATE POLICY tenant ON invitations "
        f"USING (current_user = 'knowledgehub_api' OR {_TENANT} OR {own}) "
        # Reading an invitation to one's own address must not allow writing one.
        f"WITH CHECK (current_user = 'knowledgehub_api' OR {_TENANT} OR {_JOINING})"
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("workspace_id", sa.Uuid()),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("object_id", sa.Uuid()),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("request_id", sa.String(64), index=True),
        sa.Column("details", JSONB(), nullable=False),
        sa.CheckConstraint("result IN ('success', 'denied')", name="result"),
    )
    op.create_index(
        "ix_audit_events_workspace_created", "audit_events", ["workspace_id", "created_at"]
    )
    op.execute("ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY append ON audit_events FOR INSERT "
        f"WITH CHECK (actor_id = {_USER} AND ({_TENANT} OR {_JOINING}))"
    )
    op.execute(
        "CREATE POLICY owner_reads ON audit_events FOR SELECT USING ("
        f"{_TENANT} AND EXISTS (SELECT 1 FROM workspace_members m "
        "WHERE m.workspace_id = audit_events.workspace_id "
        f"AND m.user_id = {_USER} AND m.role = 'owner'))"
    )

    _replace_policies(_CHATS)
    # Counts for administrators, without opening the rows of private chats.
    allowed = f"""EXISTS (
        SELECT 1 FROM public.workspace_members a WHERE a.workspace_id = space
        AND a.user_id = {_USER} AND a.role IN ('admin', 'owner'))"""
    period = "m.workspace_id = space AND m.created_at >= since AND m.created_at < until"
    arguments = "(space uuid, since timestamptz, until timestamptz)"
    _function(
        "chat_replies" + arguments,
        "day date, status text, replies bigint",
        f"""SELECT (m.created_at AT TIME ZONE 'UTC')::date, m.status::text, count(*)
        FROM public.messages m WHERE m.role = 'assistant' AND {period} AND {allowed}
        GROUP BY 1, 2 ORDER BY 1, 2""",
    )
    _function(
        "chat_votes" + arguments,
        "positive bigint, negative bigint",
        f"""SELECT count(*) FILTER (WHERE f.rating = 1), count(*) FILTER (WHERE f.rating = -1)
        FROM public.feedback f JOIN public.messages m ON m.id = f.message_id
        WHERE {period} AND {allowed}""",
    )
    # Queue metrics have no user. The API role may not read jobs itself.
    _function(
        "ingestion_backlog()",
        "status text, jobs bigint, oldest timestamptz",
        """SELECT status::text, count(*), min(created_at) FROM public.ingestion_jobs
        WHERE status NOT IN ('ready', 'failed') GROUP BY 1""",
    )


def downgrade() -> None:
    arguments = "(uuid, timestamptz, timestamptz)"
    op.execute("DROP FUNCTION public.ingestion_backlog()")
    op.execute(f"DROP FUNCTION public.chat_votes{arguments}")
    op.execute(f"DROP FUNCTION public.chat_replies{arguments}")
    _replace_policies(_PREVIOUS)
    op.drop_table("audit_events")
    op.drop_table("invitations")
    op.drop_column("workspaces", "data_recipients")
    op.drop_column("users", "blocked_at")
    op.drop_column("users", "email_verified_at")
