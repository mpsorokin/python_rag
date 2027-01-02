"""Start a separate stack with stubbed providers, run the load scenarios and remove it.

Only containers and volumes of the Compose project knowledgehub-load are touched.
"""

import argparse
import asyncio
import csv
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

import httpx
import numpy as np

HOST = "http://127.0.0.1:18000"
STUB = "http://127.0.0.1:19000"
COMPOSE = [
    *("docker", "compose", "-p", "knowledgehub-load", "--project-directory", "."),
    *("--env-file", ".env.example", "--env-file", "benchmarks/load/stack.env"),
    *("-f", "docker-compose.yml", "-f", "benchmarks/load/compose.yml"),
]
LOCUST = "locust==2.49.0"
TARGET = Path(tempfile.gettempdir()) / "knowledgehub-load.json"


def compose(*arguments: str, **environment: str) -> None:
    # Variables of the shell would take precedence over the env files.
    text = Path("docker-compose.yml").read_text(encoding="utf-8")
    names = re.findall(r"\b[A-Z][A-Z0-9_]+\b", text)
    clean = {name: value for name, value in os.environ.items() if name not in names}
    subprocess.run([*COMPOSE, *arguments], check=True, env=clean | environment)  # noqa: S603


def restart_api(**environment: str) -> None:
    # A new process also starts with a closed circuit breaker.
    compose("up", "-d", "--wait", "--no-deps", "--force-recreate", "api", **environment)


def percentiles(seconds: list[float]) -> str:
    p50, p95 = np.percentile(seconds, [50, 95])
    return f"p50 {p50:.2f} s, p95 {p95:.2f} s, max {max(seconds):.2f} s, n={len(seconds)}"


def client() -> httpx.AsyncClient:
    target = json.loads(TARGET.read_text())
    return httpx.AsyncClient(
        base_url=f"{HOST}/api/v1",
        headers={"Authorization": f"Bearer {target['tokens'][0]}"},
        timeout=120,
    )


def workspace() -> str:
    return f"/workspaces/{json.loads(TARGET.read_text())['workspace']}"


def document(name: str, paragraphs: int = 40) -> tuple[str, bytes]:
    text = "\n\n".join(
        f"## Section {n}\n\nDevice {name}-{n} has a limit of {n * 7} units. "
        + "The operator records every change in the maintenance journal. " * 6
        for n in range(paragraphs)
    )
    return f"{name}.md", text.encode()


async def upload(api: httpx.AsyncClient, names: list[str]) -> None:
    slots = asyncio.Semaphore(8)

    async def one(name: str) -> None:
        async with slots:
            response = await api.post(f"{workspace()}/documents", files={"file": document(name)})
            response.raise_for_status()

    await asyncio.gather(*(one(name) for name in names))


async def wait_until_indexed(api: httpx.AsyncClient) -> int:
    """Return the longest queue seen."""
    longest = 0
    while True:
        jobs = sum((await metrics("ingestion_jobs")).values())
        longest = max(longest, round(jobs))
        if not jobs:
            break
        await asyncio.sleep(0.5)
    for page in range(1, 100):
        params = {"page": page, "page_size": 100}
        response = await api.get(f"{workspace()}/documents", params=params)
        items = response.raise_for_status().json()["items"]
        if not all(item["searchable"] for item in items):
            raise RuntimeError("Some documents were not indexed")
        if not items:
            break
    return longest


async def metrics(name: str) -> dict[str, float]:
    async with httpx.AsyncClient() as http:
        response = await http.get(
            f"{HOST}/metrics", headers={"Authorization": "Bearer load-test"}, timeout=30
        )
    response.raise_for_status()
    lines = (line.rsplit(" ", 1) for line in response.text.splitlines())
    return {key: float(value) for key, value in lines if re.match(rf"{name}[{{ ]", key + " ")}


async def sign_in(api: httpx.AsyncClient, account: dict[str, str]) -> str:
    response = await api.post("/auth/login", json=account)
    token: str = response.raise_for_status().json()["access_token"]
    return token


async def refresh_tokens() -> None:
    """Access tokens live for 15 minutes, less than all scenarios take."""
    target = json.loads(TARGET.read_text())
    async with httpx.AsyncClient(base_url=f"{HOST}/api/v1", timeout=60) as api:
        target["tokens"] = [await sign_in(api, account) for account in target["accounts"]]
    TARGET.write_text(json.dumps(target))


async def prepare() -> None:
    accounts = []
    async with httpx.AsyncClient(base_url=f"{HOST}/api/v1", timeout=60) as api:
        for number in range(20):
            account = {
                "email": f"load{number}-{uuid4().hex[:8]}@example.com",
                "password": "load" * 4,
            }
            (await api.post("/auth/register", json=account)).raise_for_status()
            accounts.append(account)
        # Only verified addresses can join. The stack has no mail server.
        psql = ["psql", "-U", "knowledgehub", "-c"]
        await asyncio.to_thread(
            compose, "exec", "-T", "postgres", *psql, "UPDATE users SET email_verified_at = now()"
        )
        owner = {"Authorization": f"Bearer {await sign_in(api, accounts[0])}"}
        created = await api.post("/workspaces", json={"name": "Load"}, headers=owner)
        path = created.raise_for_status().json()["id"]
        for account in accounts[1:]:
            member = {"email": account["email"], "role": "member"}
            added = await api.post(f"/workspaces/{path}/members", json=member, headers=owner)
            added.raise_for_status()
    TARGET.write_text(json.dumps({"host": HOST, "workspace": path, "accounts": accounts}))
    await refresh_tokens()
    async with client() as api:
        await upload(api, [f"seed{number}" for number in range(30)])
        await wait_until_indexed(api)
    print("Stack is ready with 20 members and 30 documents")


def locust(label: str, users: int, seconds: int, kind: str = "AskUser") -> None:
    with tempfile.TemporaryDirectory() as folder:
        prefix = Path(folder) / "result"
        command = (
            f"uv run --no-project --with {LOCUST} locust -f benchmarks/load/locustfile.py "
            f"--headless -u {users} -r {users} -t {seconds}s --stop-timeout 30 --only-summary"
        ).split()
        subprocess.run(  # noqa: S603
            [*command, "--csv", str(prefix), *kind.split()],
            env=os.environ | {"LOAD_TARGET": TARGET.read_text()},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        rows = list(csv.DictReader(Path(f"{prefix}_stats.csv").read_text().splitlines()))
        failures = list(csv.DictReader(Path(f"{prefix}_failures.csv").read_text().splitlines()))
    for row in rows:
        if row["Name"] in ("first token", "full answer", "crud"):
            print(
                f"{label} | {users} users | {row['Name']} | n={row['Request Count']} "
                f"failed={row['Failure Count']} | p50 {row['50%']} ms | p95 {row['95%']} ms | "
                f"{float(row['Requests/s']):.1f}/s"
            )
    for row in failures:
        print(f"{label} | {users} users | {row['Occurrences']} times: {row['Error']}")


async def stages() -> None:
    """Mean and share of every stage since the API started."""
    sums = await metrics("rag_stage_duration_seconds_sum")
    counts = await metrics("rag_stage_duration_seconds_count")
    total = sum(sums.values())
    for key, seconds in sorted(sums.items(), key=lambda item: -item[1]):
        count = counts[key.replace("_sum", "_count")]
        print(f"{key.split('_sum')[1]} mean {seconds / count * 1000:.1f} ms, {seconds / total:.1%}")


async def ask() -> None:
    for users, seconds in ((1, 60), (5, 40), (10, 30), (20, 30)):
        await asyncio.to_thread(locust, "ask", users, seconds)
    await asyncio.gather(
        asyncio.to_thread(locust, "crud under load", 20, 25, "CrudUser"),
        asyncio.to_thread(locust, "ask beside crud", 10, 25),
    )
    await stages()
    async with client() as api:
        for enabled in (False, True):
            settings = {"settings": {"reranking_enabled": enabled}}
            (await api.patch(workspace(), json=settings)).raise_for_status()
            if not enabled:
                await asyncio.to_thread(locust, "without reranking", 5, 40)


async def bulk() -> None:
    """Index 200 documents while five users keep asking."""
    async with client() as api:
        await asyncio.to_thread(locust, "before upload", 5, 25)
        start = perf_counter()
        asking = asyncio.create_task(asyncio.to_thread(locust, "during upload", 5, 40))
        batch = uuid4().hex[:6]
        await upload(api, [f"{batch}-{number}" for number in range(200)])
        print(f"Uploaded 200 documents in {perf_counter() - start:.1f} s")
        longest = await wait_until_indexed(api)
        print(f"Indexed after {perf_counter() - start:.1f} s, longest queue {longest} jobs")
        await asking


async def cache() -> None:
    questions = [f"What is the limit of device seed{n}-7?" for n in range(30)]
    async with client() as api:

        async def run(label: str) -> None:
            before = await metrics("cache_requests_total")
            slots = asyncio.Semaphore(5)

            async def one(question: str) -> float:
                async with slots:
                    start = perf_counter()
                    response = await api.post(f"{workspace()}/ask", json={"question": question})
                    response.raise_for_status()
                    return perf_counter() - start

            print(f"{label}: {percentiles(await asyncio.gather(*map(one, questions)))}")
            after = await metrics("cache_requests_total")
            for key, value in sorted(after.items()):
                if change := value - before.get(key, 0):
                    print(f"  {key.removeprefix('cache_requests_total')} +{change:.0f}")

        await run("cold")
        await run("warm")
        # Publishing a document invalidates answers and passages, but not query vectors.
        await upload(api, [uuid4().hex[:8]])
        await wait_until_indexed(api)
        await run("after an upload")


async def outage() -> None:
    async def probe(label: str, requests: int, parallel: int) -> None:
        slots = asyncio.Semaphore(parallel)
        outcomes: dict[str, list[float]] = {}

        async def one() -> None:
            async with slots:
                start = perf_counter()
                body = {"question": f"What is the limit of {uuid4().hex[:8]}?"}
                response = await api.post(f"{workspace()}/ask", json=body)
                code = "ok" if response.is_success else response.json()["error"]["code"]
                key = f"{response.status_code} {code}"
                if response.is_success and response.json()["degraded"]:
                    key += " without " + ",".join(response.json()["degraded"])
                outcomes.setdefault(key, []).append(perf_counter() - start)

        await asyncio.gather(*(one() for _ in range(requests)))
        for outcome, seconds in outcomes.items():
            print(f"{label} | {outcome} | {percentiles(seconds)}")

    async with client() as api, httpx.AsyncClient() as http:
        for name, models in (("no fallback", ""), ("fallback gpt-6-luna", "gpt-6-luna")):
            for mode in ("down", "hang"):
                restart_api(LLM_FALLBACK_MODELS=models)
                await http.post(f"{STUB}/control", json={"minimax": mode})
                await probe(f"{name} | {mode} | first requests", 5, 5)
                await probe(f"{name} | {mode} | circuit open", 10, 5)
            await http.post(f"{STUB}/control", json={"minimax": "ok"})
            await asyncio.sleep(31)
            await probe(f"{name} | recovered", 5, 5)
    restart_api()


async def account_limit() -> None:
    """The documented 200 requests per minute of a MiniMax account."""
    restart_api(MINIMAX_RPM="200")
    await asyncio.to_thread(locust, "MINIMAX_RPM=200", 20, 60)
    print(await metrics("llm_throttle_wait_seconds_(sum|count)"))
    restart_api()


SCENARIOS: dict[str, Callable[[], Any]] = {
    "prepare": prepare,
    "ask": ask,
    "bulk": bulk,
    "cache": cache,
    "outage": outage,
    "account-limit": account_limit,
}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("steps", nargs="+", choices=["up", *SCENARIOS, "down"])
    for step in parser.parse_args().steps:
        if step == "up":
            compose("up", "-d", "--build", "--wait", "api", "stub")
        elif step == "down":
            # The image has a tag of its own, so the one for development stays.
            compose("down", "--volumes")
            subprocess.run(["docker", "image", "rm", "knowledgehub-ai:load"], check=False)  # noqa: S607
            TARGET.unlink(missing_ok=True)
        else:
            print(f"\n== {step}", flush=True)
            if step != "prepare":
                asyncio.run(refresh_tokens())
            asyncio.run(SCENARIOS[step]())
