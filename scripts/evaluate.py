"""Run a saved evaluation or resume an interrupted one. Live suites incur provider charges."""

import argparse
import asyncio
import json
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory
from app.modules.evaluations.config import Experiment, snapshot
from app.modules.evaluations.models import EvaluationRun
from app.modules.evaluations.router import Report, report
from app.modules.evaluations.runner import enqueue, execute, recover_runs
from app.modules.workspaces.models import Workspace


async def run(
    settings: Settings, args: argparse.Namespace, experiment: Experiment | None
) -> Report:
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            if args.resume or args.export:
                item = await session.get_one(EvaluationRun, args.resume or args.export)
                if args.resume:
                    await recover_runs(session, item.id)
                    await session.commit()
            elif experiment:
                workspace = args.workspace
                if args.temporary:
                    owner = Workspace(
                        name="temporary-evaluation", settings={}, embedding_model="fake"
                    )
                    session.add(owner)
                    await session.flush()
                    workspace = owner.id
                elif not await session.get(Workspace, workspace):
                    raise SystemExit("Unknown workspace")
                item = await enqueue(session, workspace, experiment, settings)
            else:
                raise ValueError("Missing experiment")
            run_id = item.id
        print(f"Run {run_id}", flush=True)
        if not args.export:
            await execute(sessions, run_id, settings, resume=bool(args.resume))
        async with sessions() as session:
            return await report(session, await session.get_one(EvaluationRun, run_id))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--suite",
        choices=["smoke", "dev", "sweep", "keyword", "keyword-smoke", "keyword-dev", "test"],
    )
    source.add_argument("--config", type=Path, help="Experiment JSON or a previous result export")
    source.add_argument("--resume", type=UUID)
    source.add_argument("--export", type=UUID, help="Read only")
    parser.add_argument("--budget-usd", type=Decimal)
    parser.add_argument("--output", type=Path, default=Path("evaluation.json"))
    parser.add_argument("--workspace", type=UUID)
    parser.add_argument(
        "--temporary", action="store_true", help="Disposable local database for keyword suites"
    )
    args = parser.parse_args()
    if args.budget_usd is not None and not args.suite:
        parser.error("--budget-usd requires --suite. Replays use the saved budget.")
    if args.config and args.config.resolve() == args.output.resolve():
        parser.error("Choose a different --output to preserve the saved configuration")
    configure_logging("WARNING")
    settings = get_settings()
    exp = None
    if args.config:
        data = json.loads(args.config.read_text(encoding="utf-8"))
        config = data.get("configuration", data)
        exp = Experiment.model_validate(config.get("experiment", config))
        if "code_sha256" in config and config != snapshot(exp, settings):
            parser.error("Configuration changed. Restore the recorded code, settings and corpus.")
    if args.suite:
        if not args.budget_usd:
            parser.error("Specify --budget-usd with --suite")
        exp = Experiment(suite=args.suite, budget_usd=args.budget_usd)
    if args.temporary:
        if not exp or not exp.suite.startswith("keyword"):
            parser.error("--temporary is for keyword experiments only")
        from alembic import command
        from alembic.config import Config

        from tests.database import temporary_database

        with temporary_database() as db:
            alembic = Config("alembic.ini")
            alembic.attributes["database_url"] = db.database_url
            command.upgrade(alembic, "head")
            isolated = settings.model_copy(update={"postgres_db": db.postgres_db})
            result = asyncio.run(run(isolated, args, exp))
    else:
        if exp and not args.workspace:
            parser.error("Specify --workspace")
        try:
            result = asyncio.run(run(settings, args, exp))
        except AppError as exc:
            parser.error(exc.message)
    args.output.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"{result.status}, {len(result.results)} results, USD {result.spent_usd}, {args.output}")
    if result.status != "completed" and not args.export:
        raise SystemExit(result.error or result.status)


if __name__ == "__main__":
    main()
