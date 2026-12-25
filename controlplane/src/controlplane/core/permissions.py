"""Who may do what: the one table that decides it for every /admin endpoint."""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    DEPLOYER = "deployer"
    USER = "user"


# Every endpoint in the table lives under this prefix (added in main.py).
ADMIN_PREFIX = "/admin"

ADMINS = frozenset({Role.ADMIN})
DEPLOYERS = frozenset({Role.ADMIN, Role.DEPLOYER})
EVERYONE = frozenset(Role)

# (method, path as the router declares it) -> roles that may use it. An endpoint missing from
# this table is refused for everybody. /admin/init and /admin/login are not here: nobody is
# logged in yet when they are used, and they check the ADMIN_TOKEN and the password themselves.
PERMISSIONS: dict[tuple[str, str], frozenset[Role]] = {
    ("POST", "/admin/logout"): EVERYONE,
    ("POST", "/admin/passwd"): EVERYONE,
    ("GET", "/admin/users"): ADMINS,
    ("POST", "/admin/users"): ADMINS,
    ("POST", "/admin/users/{name}/disable"): ADMINS,
    ("POST", "/admin/users/{name}/enable"): ADMINS,
    ("POST", "/admin/users/{name}/reset-password"): ADMINS,
    ("GET", "/admin/teams"): DEPLOYERS,
    ("POST", "/admin/teams"): ADMINS,
    ("PATCH", "/admin/teams/{name}"): ADMINS,
    # Deployers: only their own team's keys (checked in the keys router).
    ("GET", "/admin/keys"): DEPLOYERS,
    ("POST", "/admin/keys"): DEPLOYERS,
    ("POST", "/admin/keys/{key_id}/revoke"): DEPLOYERS,
    ("GET", "/admin/models"): EVERYONE,
    ("POST", "/admin/models"): DEPLOYERS,
    ("GET", "/admin/models/{name}/versions/{version}"): EVERYONE,
    ("DELETE", "/admin/models/{name}/versions/{version}"): DEPLOYERS,
    ("POST", "/admin/models/{name}/versions/{version}/verify"): DEPLOYERS,
    ("GET", "/admin/deployments"): EVERYONE,
    ("POST", "/admin/deployments"): DEPLOYERS,
    ("GET", "/admin/deployments/{name}/{version}"): EVERYONE,
    ("POST", "/admin/deployments/{name}/{version}/undeploy"): DEPLOYERS,
    # Not for `user`: a model server's log may hold sensitive text.
    ("GET", "/admin/deployments/{name}/{version}/logs"): DEPLOYERS,
    ("POST", "/admin/evals"): DEPLOYERS,
    ("GET", "/admin/evals/runs/{run_id}"): EVERYONE,
    ("GET", "/admin/evals/{name}/{version}/latest"): EVERYONE,
    ("PUT", "/admin/traffic/{name}"): DEPLOYERS,
    ("GET", "/admin/traffic/{name}"): EVERYONE,
    ("DELETE", "/admin/traffic/{name}"): DEPLOYERS,
    ("POST", "/admin/rollouts"): DEPLOYERS,
    ("GET", "/admin/rollouts"): EVERYONE,
    ("POST", "/admin/rollouts/{name}/rollback"): DEPLOYERS,
    # Phase 5 step 2: reading the audit log.
    ("GET", "/admin/audit"): ADMINS,
    ("GET", "/admin/audit/verify"): ADMINS,
}


def allowed(role: str, method: str, path: str) -> bool:
    return role in PERMISSIONS.get((method, path), frozenset())
