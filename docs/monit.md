# Service supervision

NucleoSDM runs separate HSS, Diameter, API and optional service roles. Use the
units in [systemd](../systemd) or the provided Docker Compose deployment.
See [migration instructions](MIGRATION.md) for service and configuration paths.

The upstream [Monit example](history/monit.md) refers to an old single-process
layout with `hss.py`. It is preserved as historical documentation and is not
a runnable NucleoSDM installation guide.
