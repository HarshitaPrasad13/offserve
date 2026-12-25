"""What each changing /admin endpoint is called in the audit log, and what it acts on."""

from collections.abc import Callable
from typing import Any

Target = Callable[[dict[str, str], dict[str, Any], str], str]


def _path(name: str) -> Target:
    return lambda params, body, user: str(params.get(name, "-"))


def _body(name: str) -> Target:
    return lambda params, body, user: str(body.get(name) or "-")


def _ref_in_path(params, body, user) -> str:
    return f"{params.get('name', '-')}:{params.get('version', '-')}"


def _ref_in_body(params, body, user) -> str:
    name, version = body.get("name"), body.get("version")
    return f"{name}:{version}" if name and version else "-"


def _self(params, body, user) -> str:
    return user


# (method, path) -> (action, target). Logins and init fill in their own entry.
ACTIONS: dict[tuple[str, str], tuple[str, Target]] = {
    ("POST", "/admin/logout"): ("logout", _self),
    ("POST", "/admin/passwd"): ("passwd", _self),
    ("POST", "/admin/users"): ("users.create", _body("username")),
    ("POST", "/admin/users/{name}/disable"): ("users.disable", _path("name")),
    ("POST", "/admin/users/{name}/enable"): ("users.enable", _path("name")),
    ("POST", "/admin/users/{name}/reset-password"): ("users.reset-password", _path("name")),
    ("POST", "/admin/teams"): ("teams.create", _body("name")),
    ("PATCH", "/admin/teams/{name}"): ("teams.update", _path("name")),
    # The new key's id is filled in by the keys router.
    ("POST", "/admin/keys"): ("keys.create", _body("team")),
    ("POST", "/admin/keys/{key_id}/revoke"): ("keys.revoke", _path("key_id")),
    ("POST", "/admin/models"): ("models.add", _ref_in_body),
    ("DELETE", "/admin/models/{name}/versions/{version}"): ("models.delete", _ref_in_path),
    ("POST", "/admin/models/{name}/versions/{version}/verify"): ("models.verify", _ref_in_path),
    ("POST", "/admin/deployments"): ("deploy", _ref_in_body),
    ("POST", "/admin/deployments/{name}/{version}/undeploy"): ("undeploy", _ref_in_path),
    ("POST", "/admin/evals"): ("evals.start", _ref_in_body),
    ("PUT", "/admin/traffic/{name}"): ("traffic.set", _path("name")),
    ("DELETE", "/admin/traffic/{name}"): ("traffic.clear", _path("name")),
    ("POST", "/admin/rollouts"): ("rollouts.start", _ref_in_body),
    ("POST", "/admin/rollouts/{name}/rollback"): ("rollouts.rollback", _path("name")),
}


def describe(
    method: str, path: str, params: dict[str, str], body: dict[str, Any], user: str
) -> tuple[str, str]:
    """(action, target). A refused read is `read`, on the path that was asked for."""
    found = ACTIONS.get((method, path))
    if found is None:
        return ("read", path) if method == "GET" else (f"{method} {path}", "-")
    action, target = found
    return action, target(params, body, user)
