# Cx provisioning notes

Cx identities and authentication policies are explicitly provisioned. UAR,
MAR and SAR do not create associations from incoming requests. Authentication
pending and successful registration are separate states. Operator MCC, MNC,
OriginHost and OriginRealm come from configuration.

Use tools with the same configuration as the running HSS:

```sh
export NUCLEOSDM_CONFIG=/absolute/path/to/config.yaml
python tools/provision_cx_profile.py --help
python tools/diagnose_cx.py --help
python tools/audit_cx_ownership.py --help
```

Provision profiles against existing subscriber/AuC/IMS records. Select AKA
and/or SIP Digest explicitly per private identity and preserve unrelated
private identities and registration sets when editing. SIP Digest credentials
belong to the private identity; do not use a SIM key as a softphone password.
Review current tool options before replacing a profile.

Use diagnostics for identity association, database connectivity and iFC checks.
Validate interoperability against actual peers. Separate admin UI and CSCF
changes belong to the corresponding lab repository.

```sh
python -m pytest tests/test_cx_registration.py tests/test_cx_api_provisioning.py \
  tests/test_cx_digest_secret_per_identity.py tests/test_cx_outbound_transactions.py
```

The optional backend-test variable `PYHSS_CX_TEST_URL` retains its inherited
name and requires an empty disposable `pyhss_test_cx*` database. It is not a
runtime setting. These tests may reset that database.

[Historical patch notes](history/pyhss-cx-registration.md) describe earlier
deliveries and may be superseded. Current source and tests take precedence;
archive filenames and external patches are not dependencies of this checkout.
