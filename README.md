# NucleoSDM

Subscriber data management and Diameter services for mobile and IMS networks.

NucleoSDM is independently maintained by **NUCLEAR-WAR and contributors**.
It originated from [PyHSS](https://github.com/pyhss/pyhss), originally developed
by Nick and the PyHSS contributors. It has since undergone substantial changes
to IMS/Cx behavior, provisioning and subscriber data management and is **not a
drop-in replacement for upstream PyHSS**. Original authorship and applicable
copyright and license notices are preserved; see [NOTICE](NOTICE),
[AUTHORS.md](AUTHORS.md) and [LICENSE](LICENSE).

The original [NUCLEAR-WAR/pyhss fork](https://github.com/NUCLEAR-WAR/pyhss)
remains available with its branches and history. NucleoSDM starts from its
`devel` commit `e82480753ab7d7c664c02882a7502f4d56a6bdaa`.

## Scope and status

- Diameter HSS, AuC, IMS/Cx subscriber provisioning and registration handling.
- Provisioned private/public identity associations, multiple private identities
  and implicit registration sets, with explicit AKA and SIP Digest policies.
- REST administration API and subscriber/Cx provisioning tools.
- Inherited EIR, PCRF, GSUP and geographic redundancy components.
- SQLite, MariaDB/MySQL and PostgreSQL persistence, including integrated
  UDR/PCF data models and a tool for importing legacy separate SQLite data.
- Redis-backed messaging and Prometheus monitoring.

The separate 5GC UDR/PCF HTTP services, lab admin UI and CSCF configuration
are not included in this repository. Table names do not imply their presence.
Live interoperability and interface coverage must be validated for your network;
this project does not claim complete 3GPP conformance or certification.

Initial standalone development version: **1.0.0rc1**. A version in source does
not imply a published or validated release. See [CHANGELOG.md](CHANGELOG.md).

## Fresh Docker installation

Use a Linux Docker host with Docker Compose. Review `docker/.env`, especially
the network identity, database settings and provisioning key, before starting.
Replace the example provisioning key. Keep MCC/MNC as digit strings.

```sh
git clone https://github.com/NUCLEAR-WAR/nucleosdm.git
cd nucleosdm
docker compose -f docker/docker-compose.yaml build
docker compose -f docker/docker-compose.yaml up -d --no-build
```

All application roles share the locally built `nucleosdm:local` image.
Compose does not pull the upstream PyHSS image. API, Diameter and GSUP ports
bind to loopback by default; configure reachability for your peers.
API documentation: `http://127.0.0.1:8080/docs/`.

Existing deployments must follow [MIGRATION.md](docs/MIGRATION.md) first,
including explicitly selecting their database and Redis volumes. A new volume
name is not a data migration.

## Source installation

Use Python 3.11 or newer on Linux. SCTP requires its platform library and
headers (`libsctp-dev` on Debian). Provision Redis and your SQL backend
separately. Install the system development dependencies needed by the packages.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install .
export NUCLEOSDM_CONFIG=/absolute/path/to/config.yaml
nucleosdm_hss
```

Start the other roles (`nucleosdm_diameter`, `nucleosdm_api`, and optional
services) under a service manager. The HSS role prepares the database first.
Source-tree execution remains available via `python services/hssService.py`.
`NUCLEOSDM_CONFIG` takes precedence over the legacy `PYHSS_CONFIG` variable.
New system config paths use `/etc/nucleosdm` and `/usr/share/nucleosdm`.

## Documentation and tests

- [Migration from the fork](docs/MIGRATION.md)
- [Cx provisioning notes](docs/CX.md)
- [Database notes](docs/databases.md)
- [API provisioning](docs/provisioning.md)
- [Monitoring](docs/monitoring.md)
- [Origins and baseline](docs/PROVENANCE.md)
- [Release checklist](docs/release.md)
- [Local validation results and remaining checks](docs/VALIDATION.md)

```sh
python -m pip install -r requirements-test.txt
python -m pytest
```

Run the full suite in a disposable Linux environment with Redis, MariaDB and
PostgreSQL available. Never point tests at a running deployment. External lab
tests require separately maintained sources and otherwise may skip.

## License and corresponding source

NucleoSDM is licensed under **AGPL-3.0-or-later**; see [LICENSE](LICENSE).
The API exposes `/source` and links to source from its documentation. For
modified deployments, set `NUCLEOSDM_SOURCE_URL` to the corresponding source of
the exact deployed version and ensure remote users can access it at no charge.
The image publisher embeds its source commit URL automatically.
