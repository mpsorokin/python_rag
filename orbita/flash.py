"""Manage the opt-in answer API for the synthetic Orbita workspace."""

import argparse
import os
import subprocess
from contextlib import closing

from dotenv import dotenv_values
from seed import HERE, corpus, listing, require, session

COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    ".env.example",
    "-p",
    "knowledgehub-orbita",
    "-f",
    "docker-compose.yml",
    "-f",
    "docker-compose.demo.yml",
    "-f",
    "orbita/compose.yml",
    "--profile",
    "flash",
]


def run(enable):
    c, root = session()
    with closing(c):
        env = os.environ.copy()
        if enable:
            # Load only the requested key. Keep credentials out of argv and the web bundle.
            key = env.get("MINIMAX_API_KEY") or dotenv_values(HERE.parent / ".env").get(
                "MINIMAX_API_KEY"
            )
            require(key and key.strip(), "Set MINIMAX_API_KEY in .env or in the environment")
            docs = listing(c, root)
            require(
                {n: d["sha256"] for n, d in docs.items()}
                == {n: d["sha256"] for n, d in corpus(188).items()},
                "Expected only the published Orbita files",
            )
            env["ORBITA_MINIMAX_API_KEY"] = key
            subprocess.run(  # noqa: S603
                [*COMPOSE, "up", "-d", "--wait", "--no-deps", "flash"],
                env=env,
                cwd=HERE.parent,
                check=True,
            )
        recipients = ["minimax"] if enable else []
        updated = c.patch(root, json={"data_recipients": recipients}).raise_for_status().json()
        require(updated["data_recipients"] == recipients, "Unexpected workspace permissions")
        if not enable:
            subprocess.run(  # noqa: S603
                [*COMPOSE, "stop", "flash"],
                cwd=HERE.parent,
                check=True,
            )
        print("MiniMax-M3.1-Flash on 127.0.0.1:18084" if enable else "External answers disabled")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("on", "off"))
    run(parser.parse_args().action == "on")
