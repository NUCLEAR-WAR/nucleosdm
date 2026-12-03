# Migration validation - 2026-12-04

Baseline: `e82480753ab7d7c664c02882a7502f4d56a6bdaa` from the original fork's
`devel` branch. Validation ran locally on Windows with Python 3.12.

| Check | Result |
| --- | --- |
| Cx, provisioning, authentication, AVP, discovery, configuration and source-access regressions | 256 passed, 10 skipped; 6 subtests passed |
| Legacy SQLite importer, including WAL, checksums, dry-run and path escaping | 7 passed |
| Static contracts, exception audit, legal headers and Debian dependency-block consistency | 15 passed |
| Ruff lint and configured formatting checks | passed |
| Python syntax compilation | passed |
| Source distribution and wheel builds | passed |
| Wheel installation, namespace/version and eight command registrations | passed |
| Original LICENSE and historical README | preserved |
| Original source-file copyright and SPDX notice lines | 289 retained |
| SQL model definitions and schema fixtures against the baseline | unchanged |
| Encoded Diameter capture fixtures against the baseline | unchanged |
| YAML syntax, shared Compose image/build and systemd name references | checked |

Total: **278 passing tests**, 10 skipped tests, plus 6 passing subtests.
The skipped tests require external lab sources or optional environments.
This is the selected portable regression set, not the complete Linux suite.

The importer regression exposed an inherited SQLite URI construction issue on
Windows and with URI-significant filenames. It now uses `Path.as_uri()` before
opening a source read-only. A filename containing spaces and `#` is covered.
The importer tests use a quiet logger so SQL checks do not require a Redis
daemon. Source immutability, transaction and WAL checks remain in the suite.

## Still required before release

- Full Linux CI and supported Python matrix.
- Docker build and service startup; Debian/Ubuntu package builds and installation.
- SCTP transport and live Redis queue tests.
- Actual MariaDB/MySQL and PostgreSQL creation and upgrade tests.
- Live Diameter/IMS peer interoperability and deployment-specific acceptance.
- Backup/restore rehearsal against a copy of the operator's real deployment.

Docker and WSL were unavailable on this machine. Platform-specific SCTP, GSUP
and SNMP dependencies were not installed for the portable test run; source
requirements and CI retain the deployment dependencies. No stable release or
production readiness is asserted by these local results.
