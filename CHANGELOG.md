# NucleoSDM changelog

## [Unreleased] - standalone development candidate 1.0.0rc1

- Import devel e824807 from NUCLEAR-WAR/pyhss with its complete ancestry.
- Establish NucleoSDM packaging, commands, services, paths and documentation.
- Preserve original copyright notices and AGPL-3.0-or-later licensing.
- Build one shared local image; publish new images to the NucleoSDM GHCR target.
- Retain schema version 3, SQL layouts, Redis keys and protocol fixtures.
- Add explicit configuration/Redis/log environment variable transition aliases.
- Add migration instructions and a public corresponding-source link in the API.
- Escape SQLite source URIs correctly for Windows paths and special filenames.
- Cx: Public Service Identities hosted at an AS, distinct and wildcarded
  (TS 23.003 13.5): LIR returns the AS name for direct routing (TS 29.228
  6.1.4.1 step 2) and Wildcarded-Public-Identity; new table ims_cx_psi and
  provisioning route /provisioning/psi/.
- Cx: about half the database queries per registration. A UAR or LIR needs one
  query, and a phone that registers again with unchanged data causes no write.
- HSS: the answer leaves before metrics and log lines go to Redis.
- Cx: S-CSCF restoration (TS 23.380 clause 4, TS 29.229 IMSRestorationInd). The
  HSS stores the SCSCF-Restoration-Info of a registration for each private
  identity and returns it to an S-CSCF that has lost its data: with the answer to
  NO_ASSIGNMENT, and to UNREGISTERED_USER with DIAMETER_ERROR_IN_ASSIGNMENT_TYPE.
  Only with an S-CSCF that lists the feature; the database schema is unchanged.

No stable release is declared by this entry. The original fork is retained.

---

## Historical PyHSS changelog

The entries below predate the standalone NucleoSDM project.

# Changelog

All notable changes to PyHSS are documented in this file, beginning from [Service Overhaul #168](https://github.com/nickvsnetworking/pyhss/pull/168).

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security

- API: `hss.lock_provisioning` is on by default and the example key `changeThisKeyInProduction` (or an empty key) is never accepted; with the lock on and no usable key every protected request is refused and an error is logged at start. CORS headers are sent only for origins in `api.cors_origins` (default none) instead of `*`.
- API: database errors and unexpected exceptions are no longer returned to the caller (they carried SQL, table and column names and values); the caller gets an `error_id` that is logged with the details. Geored and CLR failures no longer echo exception text.
- Database: `UpdateObj` no longer builds its filter with `eval()`.
- Redis: `redis.username`, `redis.password` or `redis.password_file` (or `PYHSS_REDIS_USERNAME` / `PYHSS_REDIS_PASSWORD`) authenticate every Redis connection.
- Cx: SIP Digest authentication data per private identity (`cx.digest_passwords` on input, stored as `digest_ha1`). A SIP Digest identity on a subscription that also has an AKA identity must have its own; without it the MAR is answered with `DIAMETER_UNABLE_TO_COMPLY`. Before, such an identity authenticated with the SIM's K as its password. Subscriptions without an AKA identity keep using the AuC secret when no own data is set.
- Cx: a Multimedia-Auth-Request that names a SIP Digest lookup name and asks for `Digest-AKAv1-MD5` is answered with `DIAMETER_ERROR_AUTH_SCHEME_NOT_SUPPORTED`. Before, it received AKA vectors of the SIM behind the name and advanced its SQN.
- API: with `hss.lock_provisioning` on, every method needs the `Provisioning-Key`, reads included. Before, all GET routes were open, among them `/auc/aka/...` and `/auc/eap_aka/...` (authentication vectors), `/auc/aka/resync/...` (changes the SQN) and `/oam/deregister/...`. `api.open_reads: true` reopens plain reads only. The key is compared in constant time, and an empty key never matches.
- AuC: a resynchronisation is carried out only after the AUTS has been verified (TS 29.272 5.2.3.1.3, TS 33.102 6.3.5). Before, the stored SQN was set from any AUTS, over S6a and over the API.
- `hss.enabled_diameter_applications` limits the Diameter applications that are answered; others get `DIAMETER_APPLICATION_UNSUPPORTED`. Unset keeps the previous behaviour.
- K, OPc, XRES and KASME are no longer written to the debug log, and logged database records have their key fields redacted.

### Changed

- Database schema version 3: tables are compared with the model by column names *and* value types. Version 2 compared only names and kept the unused October `qos_profile`, whose columns have the PCF's names but booleans where the PCF stores text; MySQL then refused the PCF's rows. Version 3 recreates such a table while it is empty, together with the tables that reference it; with rows it stops with exit code 21 and changes nothing. `tools/migrate_5g_sqlite.py` requires version 3 and checks the layout of the target tables of the sources it is given before reading them. The comparison uses kinds of value (integer and boolean; float and decimal, as MySQL reflects `DOUBLE` as decimal; text; bytes; time).
- Database schema version 2: the tables of the 5G UDR and the PCF (formerly the separate SQLite files `5g.db` and `pcf.db` of `pyhss_udr` and `pyhss_pcf`) are part of the HSS database, with their names and columns unchanged, so that every element reads one source. Epoch-second columns are `DOUBLE`, JSON columns `MEDIUMTEXT` on MySQL/MariaDB. They replace twelve unused models added in October (`fiveg_*`, and PCF tables with other columns under the same names). The upgrade replaces such tables when they are empty; if one holds rows it stops with exit code 21, leaving the table and the database at version 1.

### Added

- Cx: Charging-Information in the SAA with the user profile (TS 29.228 6.6), from the Cx definition (`charging`) or `hss.cx.charging`.
- Cx: a changed SIP Digest password of a registered private identity is pushed to its S-CSCF in a PPR with SIP-Auth-Data-Item (TS 29.228 6.5.2.4); `hss.cx.push_digest_updates: false` turns it off. SIP Digest data and charging addresses may now change while the subscription is registered; identities and associations still may not.
- Cx: after a PPA with DIAMETER_ERROR_USER_UNKNOWN the PPR is sent again with another registered private identity of the set (TS 29.228 6.2.2.1).
- Cx: an RTA with DIAMETER_LIMITED_SUCCESS counts as done; identities it lists in Identity-with-Emergency-Registration (also with DIAMETER_UNABLE_TO_COMPLY) keep their registration state and S-CSCF (TS 29.228 6.2.1.1).
- Cx: Supported-Features (TS 29.229 7.2.1). The HSS supports AliasInd (Feature-List-ID 1, bit 1) and lists it in every Cx answer, without the M-bit. An S-CSCF that lists AliasInd in its SAR gets an `AliasIdentityGroupID` for every Public User Identity in the user data (TS 29.228 7.7; one group per service profile of the implicit registration set); the HSS remembers it per set and uses it, with Supported-Features with the M-bit, in PPR to that S-CSCF. Without AliasInd, `AliasIdentityGroupID` elements of the iFC template (`default_ifc.xml` has some) are no longer sent. Other features required with the M-bit still get `DIAMETER_ERROR_FEATURE_UNSUPPORTED`, now with the supported list.
- Cx: `hss.cx.sqn_index` (0..31). IMS AKA vectors use the TS 33.102 Annex C array scheme with this IND, starting three SEQ above the stored SQN, and the stored SQN ends one SEQ above them with its own IND bits kept. The 5G UDM reads the same SQN without a lock and stores it advanced only after generating its vector; this keeps IMS vectors from ever using the SQN the UDM is using. Unset keeps consecutive SQNs.

### Fixed

- Error handling (finding B7): no catch-all handler hides a fault any more. Of 202 bare `except:` / `except Exception` handlers that swallowed errors silently, those around AVP matching now catch only `AssertionError`, those around parsing and lookups catch only `IndexError`, `KeyError`, `ValueError`, `TypeError` and `AttributeError`, and the rest log a warning with the traceback (through `logTool` or `logging`) before carrying on as before. Redis failures in `messaging` / `messagingAsync` go through `redis_failure()`, which logs at most one entry per operation every 10 s with a failure count, so an outage cannot flood the log. `tools/exception_audit.py` lists any handler that neither re-raises, logs nor carries `# expected: <why>`; `tests/test_exception_audit.py` keeps the count at zero.

- Diameter decoder (`lib/avp_decoder.py`): Grouped AVPs are recognised by code (RFC 6733, RFC 4006, Cx, Sh, S6a, Gx, Rx), unknown codes only when the whole payload is an exactly padded AVP list; nested groups keep their structure in `children` (`sub_avps` stays the flat list of descendants); there is no limit of 100 AVPs; a malformed AVP no longer spins in an exception loop.
- Cx: an unknown identity no longer renders the iFC template of every subscription on every request: only subscriptions without an explicit profile are read, in one query, and a miss is remembered for `hss.cx.legacy_miss_cache_seconds` (30) until an IMS subscription changes.
- Cx: a user data template without `PrivateID` gets it as the first element of `IMSSubscription` (TS 29.228 Annex A); before, it was appended after the service profiles.

- AuC: SQNs are reserved atomically (`Reserve_SQN`), with the AuC row locked from read to write, for S6a AIR, SIP auth, EAP-AKA, AKA and 2G/3G vectors. Before, two requests at the same time, or one of them and a Cx MAR or the 5G UDR, could generate vectors with the same SQN, and the UE rejected the second as not fresh (TS 33.102 6.3.2). AKA and 2G/3G batches now have one SQN and RAND per vector; before, they repeated one vector. A verified resynchronisation never lowers the stored SQN.

- Cx: a request with an AVP that is not in the command's ABNF (TS 29.229 V19.1.0 6.1) and has the M-bit set is answered with `DIAMETER_AVP_UNSUPPORTED` and that AVP in Failed-AVP (RFC 6733 7.1.5); before, it was ignored. Such AVPs without the M-bit are still ignored. The log names the AVP code.
- Cx: Supported-Features is negotiated as in TS 29.229 7.2.1. This HSS supports no Cx feature: a Supported-Features AVP with the M-bit that requires SiFC, AliasInd, IMSRestorationInd or P-CSCF-Restoration-mechanism is answered with `DIAMETER_ERROR_FEATURE_UNSUPPORTED`; one without the M-bit is ignored; answers carry no Supported-Features. Before, the AVP was ignored and the request processed as if the features were in use.

- Cx: stored lookup names (`digest_identity_aliases`) and lookup names derived from the public identity follow one rule (`CxRepository.lookup_target`, README "Lookup names"). The target is a private identity associated with the public identity that allows SIP Digest; a derived name needs exactly one such identity. Before, a stored name was accepted in UAR for any subscription but refused in MAR unless `service_type` was `fixed_voice`, and a derived name worked only for `fixed_voice` and not for public identities with URI parameters such as `;user=phone`. Now a SIP client can register with its phone number on a mobile subscription that has its own SIP Digest identity beside the SIM. A private identity of the subscription is never read as a lookup name.
- Cx provisioning: a stored lookup name survives a generated profile save as long as its target remains; before, every save dropped it. A lookup name that is another subscription's private identity is refused at provisioning. `tools/provision_cx_profile.py` no longer suggests passing a lookup name as `--private-identity`.

- Cx: USER_DEREGISTRATION and USER_DEREGISTRATION_STORE_SERVER_NAME accept several Public-Identity AVPs, or none together with the User-Name, like the other de-registration types (TS 29.228 Table 6.1.2.1). Before, exactly one was required.
- Cx: S-CSCF names are compared as SIP URIs (TS 29.228 clause 6, RFC 3261 19.1.4) in MAR and SAR, so a difference in the case of scheme or host no longer yields `DIAMETER_ERROR_IDENTITY_ALREADY_REGISTERED` or `DIAMETER_UNABLE_TO_COMPLY`.
- Cx: a Server-Assignment-Request with SCSCF-Restoration-Info, Wildcarded-Public-Identity or SAR-Flags is no longer rejected with `DIAMETER_ERROR_FEATURE_UNSUPPORTED`. These AVPs have no M-bit and are ignored (TS 29.229 Table 6.3.0.1 NOTE 1a); restoration data is neither stored nor returned.
- Diameter decoder: the Vendor-Id of an AVP is read whenever the 'V' flag is set, also together with the 'P' flag (RFC 6733 4.1); before, only the flag bytes `c0` and `80` were recognised. String and octet AVPs such as User-Name, Public-Identity, Server-Name and User-Data are never decoded as Grouped, whatever their content looks like.
- Cx: a Server-Assignment-Request that names a SIP Digest lookup name instead of the private identity is answered with `DIAMETER_ERROR_IDENTITIES_DONT_MATCH` also when the lookup name is derived from the public identity and not stored as an alias. `tools/diagnose_cx.py` reports such a name as `digest_lookup_alias` with its authentication identity.
- Cx: a private identity that is not provisioned is answered with `DIAMETER_ERROR_USER_UNKNOWN` again, also when the public identity of the request exists; `DIAMETER_ERROR_IDENTITIES_DONT_MATCH` is kept for identities that exist and belong to different users (3GPP TS 29.228 6.1.1.1).
- Cx: a subscriber whose only registration record is the legacy one (S-CSCF name and timestamp, no Cx state yet) was reported as registered with every private identity of the registration set. Exactly one is named now, so PPR and RTR are no longer offered for identities that never registered.
- Cx: a Push-Profile-Answer with `DIAMETER_ERROR_USER_UNKNOWN` removes the private identity from the registered identities of its registration set (`hss.cx.reconcile_ppr_user_unknown`, default `true`), and the API reports `not_registered_at_scscf`.
- Fix `RuntimeError: dictionary changed size during iteration` in the diameter service when peers connect or disconnect while `activePeers` is being iterated ([#310](https://github.com/nickvsnetworking/pyhss/issues/310)).
- Fix Diameter requests that were lost when a message was split across TCP reads: the diameter service now queues only complete messages, framed by the Message Length in the Diameter header ([#341](https://github.com/nickvsnetworking/pyhss/pull/341)).
- Fix inbound Diameter requests being processed newest first: the HSS service now takes them from the queue in the order they arrived, so under load the oldest request no longer waits for the whole backlog ([#342](https://github.com/nickvsnetworking/pyhss/pull/342)).

## [2.0.0] - 2026-08-17

### Added

- 2G / 3G support via Osmocom GSUP.
- Support for running PyHSS services in Docker containers and provide official Docker images.
- Database types postgresql and sqlite.
- Config loading from `/etc/pyhss/config.yaml`, `/usr/share/pyhss/config.yaml`,
  the `PYHSS_CONFIG` env var, or (old behavior) `config.yaml` at the top of the
  source tree, depending on which is available.
- Running services outside of the source tree.
- Building PyHSS with `python3 -m build` and as debian package.
- RAT restriction checking for subscribers.
- Automatic database upgrades (from 1.0.1 or higher).
- Allow users to configure `hss.roaming.inbound.reject_unknown_imsis_with` to either `IMSI_UNKNOWN` (default) or `ROAMING_NOT_ALLOWED`.

### Changed

- Set the default database backend to SQLite.
- Remove mysqlclient from requirements.txt. If you want to use PyHSS with
  MySQL, install mysqlclient or another MySQL/MariaDB library that SQLAlchemy
  supports manually (see [DBAPI
  Support](https://docs.sqlalchemy.org/en/latest/dialects/mysql.html#dialect-mysql)).
- Change the default bind IP from 0.0.0.0 to 127.0.0.1.
- Raise minimum Python version from 3.9 to 3.11.
- When logging to journalctl through systemd services, PyHSS doesn't add a
  redundant timestamp anymore.

### Removed

- Unused options from config.yaml.
- Debug prints in API service.

### Fixed

- Fix unit tests and run them with pytest in CI.
- Let services/apiService return HTTP status code 500 on errors instead of 200.

## [1.0.2] - 2024-07-03

### Added

- Configurable DWRs sendable to connected peers.
- Configurable outbound roaming rules on a per-network and per-subscriber basis.
- /pcrf/clr_subscriber for ease of use.
- Support for OCS webhook notifications on CCR-I and CCR-T.

### Fixed

- Removed '+' from MSISDNs when storing in the database.
- CCR-based logical bug when emergency attach procedure is performed.
- Repeated ECRs leaking open SQL sessions.
- Forced string evaluation for tacDatabasePath.

## [1.0.1] - 2024-01-23

### Removed

 - Assert on missing "IMS Services" for AAA/Audio Request

### Changed

- Reduced verbosity of failing subscriber lookups to debug
- Added CORS headers: [Zarya/171](https://github.com/nickvsnetworking/pyhss/pull/171)
- Gx RAR now dynamically creates TFT up to 512k based on UE request.
- SQN Resync now propogates via Geored when enabled 
- Renamed sh_profile to xcap_profile in ims_subscriber
- Rebuilt keys using unique namespace for redis-sentinel / stateless compatibility.
- The database schema was changed as follows. If you have a PyHSS database
  created with version 1.0.0 that you would like to use with 1.0.1 or newer,
  apply these changes manually. Newer versions of PyHSS have automatic database
  migrations.
<details>

```diff
--- a/release_1.0.0.sql
+++ b/release_1.0.1.sql
@@ -13,6 +13,12 @@ CREATE TABLE apn (
 	arp_preemption_capability BOOLEAN,
 	arp_preemption_vulnerability BOOLEAN,
 	charging_rule_list VARCHAR(18),
+	nbiot BOOLEAN,
+	nidd_scef_id VARCHAR(512),
+	nidd_scef_realm VARCHAR(512),
+	nidd_mechanism INTEGER,
+	nidd_rds INTEGER,
+	nidd_preferred_data_mode INTEGER,
 	last_modified VARCHAR(100),
 	PRIMARY KEY (apn_id)
 );
@@ -80,22 +86,40 @@ CREATE TABLE eir_history (
 	PRIMARY KEY (imsi_imei_history_id),
 	UNIQUE (imsi_imei)
 );
 CREATE TABLE ims_subscriber (
 	ims_subscriber_id INTEGER NOT NULL,
 	msisdn VARCHAR(18),
 	msisdn_list VARCHAR(1200),
 	imsi VARCHAR(18),
-	ifc_path VARCHAR(18),
+	ifc_path VARCHAR(512),
 	pcscf VARCHAR(512),
 	pcscf_realm VARCHAR(512),
 	pcscf_active_session VARCHAR(512),
 	pcscf_timestamp DATETIME,
 	pcscf_peer VARCHAR(512),
+	xcap_profile TEXT(12000),
 	sh_profile TEXT(12000),
 	scscf VARCHAR(512),
 	scscf_timestamp DATETIME,
 	scscf_realm VARCHAR(512),
 	scscf_peer VARCHAR(512),
+	sh_template_path VARCHAR(512),
 	last_modified VARCHAR(100),
 	PRIMARY KEY (ims_subscriber_id),
 	UNIQUE (msisdn)
@@ -115,6 +139,9 @@ CREATE TABLE operation_log (
 	auc_id INTEGER,
 	subscriber_id INTEGER,
 	ims_subscriber_id INTEGER,
+	roaming_rule_id INTEGER,
+	roaming_network_id INTEGER,
+	emergency_subscriber_id INTEGER,
 	charging_rule_id INTEGER,
 	tft_id INTEGER,
 	eir_id INTEGER,
@@ -127,12 +154,33 @@ CREATE TABLE operation_log (
 	FOREIGN KEY(auc_id) REFERENCES auc (auc_id),
 	FOREIGN KEY(subscriber_id) REFERENCES subscriber (subscriber_id),
 	FOREIGN KEY(ims_subscriber_id) REFERENCES ims_subscriber (ims_subscriber_id),
+	FOREIGN KEY(roaming_rule_id) REFERENCES roaming_rule (roaming_rule_id),
+	FOREIGN KEY(roaming_network_id) REFERENCES roaming_network (roaming_network_id),
+	FOREIGN KEY(emergency_subscriber_id) REFERENCES emergency_subscriber (emergency_subscriber_id),
 	FOREIGN KEY(charging_rule_id) REFERENCES charging_rule (charging_rule_id),
 	FOREIGN KEY(tft_id) REFERENCES tft (tft_id),
 	FOREIGN KEY(eir_id) REFERENCES eir (eir_id),
 	FOREIGN KEY(imsi_imei_history_id) REFERENCES eir_history (imsi_imei_history_id),
 	FOREIGN KEY(subscriber_attributes_id) REFERENCES subscriber_attributes (subscriber_attributes_id)
 );
 CREATE TABLE serving_apn (
 	serving_apn_id INTEGER NOT NULL,
 	subscriber_id INTEGER,
@@ -160,6 +208,8 @@ CREATE TABLE subscriber (
 	ue_ambr_dl INTEGER,
 	ue_ambr_ul INTEGER,
 	nam INTEGER,
+	roaming_enabled BOOLEAN,
+	roaming_rule_list VARCHAR(512),
 	subscribed_rau_tau_timer INTEGER,
 	serving_mme VARCHAR(512),
 	serving_mme_timestamp DATETIME,
```
</details>

### Fixed

- Geored failing when multiple peers defined and socket closes.
- Error in Update_Serving_MME when supplied with a NoneType timestamp.

### Added

- Support for CLR-based PCSCF restoration via `/pcrf/pcscf_restoration` and `/pcrf/pcscf_restoration_subscriber` in API.
- Optional immediateReattach parameter in Request_16777251_317, via CLR-Flags
- Sh-IMS-Data and IMSPrivateUserIdentity to default_sh_user_data.xml
- Optional config parameter `api.enable_insecure_auc` to allow retrieval of AuC keys through API
- sh_template_path in ims_subscriber
- generateUpgade.sh for generating alembic upgrade scripts
- Control of outbound roaming S6a AIR and ULA responses through roaming_rule and roaming_network objects.
- Roaming management on a per-subscriber basis, through subscriber.roaming_enabled and subscriber.roaming_rule_list.
- Support for Gx and Rx auth of unknown subscribers attaching via SOS.
- Preliminary support for SCTP.
- Additional prometheus metrics.

## [1.0.0] - 2023-09-27

### Added

 - Systemd service files for PyHSS services
 - /oam/diameter_peers endpoint
 - /oam/deregister/{imsi} endpoint
 - /geored/peers endpoint
 - /geored/webhooks endpoint
 - Dependency on Redis 7 for inter-service messaging
 - Significant performance improvements under load
 - Basic Rx support for RAA, AAA, ASA and STA
 - Rx MO call flow support (AAR -> RAR -> RAA -> AAA)
 - Dedicated bearer setup and teardown on Rx call
 - Asymmetric geored support
 - Configurable redis connection (Unix socket or TCP)
 - Basic database upgrade support in tools/databaseUpgrade
 - PCSCF state storage in ims_subscriber
 - (Experimental) Working horizontal scalability

### Changed

- Split logical functions of PyHSS into 6 service processes
- Logtool no longer handles metric processing
- Updated config.yaml
- Gx CCR-T now flushes PGW / IMS data, depending on Called-Station-Id
- Benchmarked capability of at least ~500 diameter requests per second with a response time of under 2 seconds on a local network.

### Fixed

 - Memory leaking in diameter.py
 - Gx CCA now supports apn inside a plmn based uri
 - AVP_Preemption_Capability and AVP_Preemption_Vulnerability now presents correctly in all diameter messages
 - Crash when webhook or geored endpoints enabled and no peers defined
 - CPU overutilization on all services

### Removed

- Multithreading in all services, except for metricService

[1.0.0]: https://github.com/nickvsnetworking/pyhss/releases/tag/1.0.0
[1.0.1]: https://github.com/nickvsnetworking/pyhss/releases/tag/1.0.1
[1.0.2]: https://github.com/nickvsnetworking/pyhss/releases/tag/1.0.2
[2.0.0]: https://github.com/nickvsnetworking/pyhss/releases/tag/2.0.0
