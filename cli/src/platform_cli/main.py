import typer

from platform_cli.features.audit.commands import app as audit_app
from platform_cli.features.deployments import commands as deployments
from platform_cli.features.evals.commands import app as evals_app
from platform_cli.features.keys.commands import app as keys_app
from platform_cli.features.models.commands import app as models_app
from platform_cli.features.rollouts import commands as rollouts
from platform_cli.features.teams.commands import app as teams_app
from platform_cli.features.traffic.commands import app as traffic_app
from platform_cli.features.users import commands as users

# show_locals=False: tracebacks must never print a password or a login token.
app = typer.Typer(
    help="offserve admin CLI.", no_args_is_help=True, pretty_exceptions_show_locals=False
)
# Listed in --help in the order people use them: register, deploy, watch, score, split
# traffic, roll out, then access.
app.add_typer(models_app, name="model")
deployments.register(app)
app.add_typer(evals_app, name="eval")
app.add_typer(traffic_app, name="traffic")
rollouts.register(app)
app.add_typer(teams_app, name="teams")
app.add_typer(keys_app, name="keys")
users.register(app)
app.add_typer(audit_app, name="audit")

if __name__ == "__main__":
    app()
