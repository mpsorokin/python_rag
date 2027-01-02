"""Provision a separate reader for the loopback Vite demo. No email is sent."""

import json
import secrets
import subprocess
from contextlib import closing

import httpx
from seed import HERE, LOCAL, URL, post, require, save, session


def main():
    c, root = session()
    path = LOCAL / "viewer.json"
    with closing(c):
        if not path.exists():
            login = {
                "email": f"reader-{secrets.token_hex(4)}@example.com",
                "password": secrets.token_urlsafe(27),
            }
            command = [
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
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "init",
                "python",
                "-m",
                "scripts.accounts",
                "invite",
                login["email"],
            ]
            # Fixed local CLI and generated demo address. Keep the token out of the terminal.
            result = subprocess.run(  # noqa: S603
                command, cwd=HERE.parent, capture_output=True, check=True
            )
            token = result.stdout.decode().strip().splitlines()[-1]
            with httpx.Client(base_url=URL, trust_env=False) as client:
                post(client, "/auth/register", json={**login, "invitation": token})
            save(path, login)
        login = json.loads(path.read_bytes())
        members = c.get(root + "/members").raise_for_status().json()["items"]
        if not any(member["email"] == login["email"] for member in members):
            post(c, root + "/members", json={"email": login["email"], "role": "viewer"})
        with httpx.Client(base_url=URL, trust_env=False) as client:
            pair = post(client, "/auth/login", json=login)
            client.headers["Authorization"] = "Bearer " + pair["access_token"]
            spaces = client.get("/workspaces").raise_for_status().json()["items"]
            require(
                len(spaces) == 1
                and root.endswith(spaces[0]["id"])
                and spaces[0]["role"] == "viewer",
                "Wrong reader permissions",
            )
            post(client, "/auth/logout", json={"refresh_token": pair["refresh_token"]})
            print("Orbita viewer ready. In frontend run npm run orbita.")


if __name__ == "__main__":
    main()
