"""Optional private product records created with a dedicated bot account."""

import base64
import hashlib
import os
import re
from dataclasses import dataclass, field

import httpx

from .gateway import Fault

API = "https://api.github.com"
MARK = "Private ForgeFlow product archive"
NAMES = {"halden": "halden-trail", "larkspur": "larkspur-pantry"}


@dataclass(frozen=True)
class ProductBot:
    login: str
    token: str = field(repr=False)

    def __post_init__(self):
        if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", self.login)
                or self.login.casefold() == "ibso99" or not self.token.strip()):
            raise Fault("dedicated_bot_required")

    @classmethod
    def configured(cls):
        login = os.getenv("FORGEFLOW_BOT_LOGIN", "")
        token = os.getenv("FORGEFLOW_BOT_TOKEN", "")
        return cls(login, token) if login or token else None

    async def archive(self, mode, run, order, version, revision, source, *, transport=None):
        """Write one new product file per order. Never replace an existing file."""
        if mode not in NAMES or not re.fullmatch(r"[a-f0-9]{7,64}", revision):
            raise Fault("bad_product_revision")
        if not re.fullmatch(r"[a-zA-Z0-9-]{1,80}", run) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise Fault("invalid_product_identity")
        label = hashlib.sha256(order.encode()).hexdigest()[:24]
        name = "forgeflow-" + NAMES[mode]
        path = f"/repos/{self.login}/{name}"
        title = f"Build {version} for {run} [{label}]"
        file = f"releases/{run}/{label}.py"
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json"}
        async with httpx.AsyncClient(base_url=API, headers=headers, transport=transport,
                                     timeout=8, trust_env=False, follow_redirects=False) as client:
            async def call(method, url, *, missing=False, **kwargs):
                response = await client.request(method, url, **kwargs)
                if missing and response.status_code == 404:
                    return None
                if response.status_code not in (200, 201):
                    raise Fault(f"bot_http_{response.status_code}")
                return response.json()

            user = await call("GET", "/user")
            if user["login"].casefold() != self.login.casefold():
                raise Fault("wrong_bot_identity")
            repo = await call("GET", path, missing=True)
            if repo is None:
                repo = await call("POST", "/user/repos", json={
                    "name": name, "private": True, "has_issues": True, "description": MARK,
                })
            if (repo["owner"]["id"] != user["id"] or repo["private"] is not True
                    or repo["name"] != name or repo["description"] != MARK):
                raise Fault("unsafe_product_repo")
            # Do not create a duplicate issue on a retry, even if the original is closed.
            issue = None
            for page in range(1, 11):
                rows = await call("GET", path + "/issues",
                                  params={"state": "all", "per_page": 100, "page": page})
                issue = next((row for row in rows if row["title"] == title and
                              row["user"]["id"] == user["id"] and "pull_request" not in row), None)
                if issue or len(rows) < 100:
                    break
            else:
                raise Fault("bot_issue_list_incomplete")
            body = f"Run {run}\nVersion {version}\nLocal source {revision}"
            if issue is None:
                issue = await call("POST", path + "/issues", json={"title": title, "body": body})
            number = issue.get("number")
            if (issue.get("user", {}).get("id") != user["id"] or issue.get("title") != title
                    or issue.get("body") != body or "pull_request" in issue
                    or type(number) is not int or number < 1):
                raise Fault("product_issue_conflict")
            msg = f"Build {name} {version} for run {run} (#{number})\n\nSource {revision}"
            target = path + "/contents/" + file
            current = await call("GET", target, missing=True)
            if current is None:
                result = await call("PUT", target, json={
                    "message": msg, "content": base64.b64encode(source.encode()).decode(),
                })
                remote = result["commit"]["sha"]
            else:
                if base64.b64decode(current["content"]) != source.encode():
                    raise Fault("product_file_conflict")
                history = await call("GET", path + "/commits", params={"path": file, "per_page": 1})
                if not history or history[0]["commit"]["message"] != msg:
                    raise Fault("product_history_conflict")
                remote = history[0]["sha"]
            if not re.fullmatch(r"[0-9a-f]{40,64}", remote):
                raise Fault("invalid_remote_commit")
            return dict(repository=f"https://github.com/{self.login}/{name}", issue=number,
                        commit=remote, source_commit=revision, file=file)


def release_source(mode, db, run, build):
    if mode == "halden":
        policy = "v2" if build.change else "v1"
        return ('"""Halden Trail product. Requires the matching ForgeFlow revision."""\n'
                'from forgeflow.halden.policy import decide\n\n'
                f'def handle(ticket):\n    return decide(ticket, "{policy}")\n')
    from ..larkspur.field import render_field
    from ..larkspur.rules import Policy

    stage = db.get(run, "pantry_stage", build.order_id)
    return render_field(Policy.model_validate(stage["policy"]), stage["candidate"]["controls"])
