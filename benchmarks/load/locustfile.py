"""Questions over SSE and ordinary requests. run.py provides the accounts."""

import json
import os
import random
from time import perf_counter
from uuid import uuid4

from locust import HttpUser, constant, tag, task

TARGET = json.loads(os.environ["LOAD_TARGET"])


class LoadUser(HttpUser):
    abstract = True
    host = TARGET["host"]

    def on_start(self) -> None:
        self.client.headers["Authorization"] = f"Bearer {random.choice(TARGET['tokens'])}"  # noqa: S311
        self.path = f"/api/v1/workspaces/{TARGET['workspace']}"


class AskUser(LoadUser):
    wait_time = constant(0)

    @tag("ask")
    @task
    def ask(self) -> None:
        # A new question every time, so that nothing comes from a cache.
        question = f"What is the limit for device {uuid4().hex[:8]} in section 3?"
        start = perf_counter()
        first = None
        with self.client.post(
            f"{self.path}/ask/stream",
            json={"question": question},
            stream=True,
            catch_response=True,
            name="first response byte",
        ) as response:
            event = ""
            for line in response.iter_lines(decode_unicode=True):
                if line.startswith("event: "):
                    event = line[7:]
                    if event == "token" and first is None:
                        first = perf_counter() - start
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
            elif event != "completed":
                response.failure(f"Stream ended with {event}")
            failed = response.status_code != 200 or event != "completed"
        fire = self.environment.events.request.fire
        common = {"request_type": "SSE", "response_length": 0, "context": {}}
        if first is not None:
            fire(name="first token", response_time=first * 1000, exception=None, **common)
        if not failed:
            total = (perf_counter() - start) * 1000
            fire(name="full answer", response_time=total, exception=None, **common)


class CrudUser(LoadUser):
    wait_time = constant(0.5)

    @tag("crud")
    @task(3)
    def list_documents(self) -> None:
        self.client.get(f"{self.path}/documents", name="crud")

    @tag("crud")
    @task(2)
    def workspace(self) -> None:
        self.client.get(self.path, name="crud")

    @tag("crud")
    @task(1)
    def conversation(self) -> None:
        created = self.client.post(f"{self.path}/conversations", json={"title": "x"}, name="crud")
        if created.ok:
            self.client.delete(f"/api/v1/conversations/{created.json()['id']}", name="crud")
