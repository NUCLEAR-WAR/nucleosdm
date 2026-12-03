BEGIN TRANSACTION;
CREATE TABLE apn (
	apn VARCHAR(50) NOT NULL,
	apn_ambr_dl INTEGER NOT NULL,
	apn_ambr_ul INTEGER NOT NULL,
	apn_id INTEGER NOT NULL,
	arp_preemption_capability BOOLEAN,
	arp_preemption_vulnerability BOOLEAN,
	arp_priority INTEGER,
	charging_characteristics VARCHAR(4),
	charging_rule_list VARCHAR(18),
	ip_version INTEGER,
	last_modified VARCHAR(100),
	nbiot BOOLEAN,
	nidd_mechanism INTEGER,
	nidd_preferred_data_mode INTEGER,
	nidd_rds INTEGER,
	nidd_scef_id VARCHAR(512),
	nidd_scef_realm VARCHAR(512),
	pgw_address VARCHAR(50),
	qci INTEGER,
	sgw_address VARCHAR(50),
	PRIMARY KEY (apn_id)
);
CREATE TABLE app_session (
	app_session_id VARCHAR(128) NOT NULL,
	created_at BIGINT NOT NULL,
	decision_json TEXT NOT NULL,
	dnn VARCHAR(100) NOT NULL,
	id INTEGER NOT NULL,
	owner_nf VARCHAR(255),
	policy_id VARCHAR(128) NOT NULL,
	qos_reference VARCHAR(128) NOT NULL,
	request_json TEXT NOT NULL,
	ue_ipv4 VARCHAR(64) NOT NULL,
	updated_at BIGINT NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (app_session_id)
);
CREATE TABLE auc (
	adm1 VARCHAR(20),
	algo VARCHAR(20),
	amf VARCHAR(4) NOT NULL,
	auc_id INTEGER NOT NULL,
	batch_name VARCHAR(20),
	des VARCHAR(128),
	esim BOOLEAN,
	iccid VARCHAR(20),
	imsi VARCHAR(18),
	ki VARCHAR(32) NOT NULL,
	kid VARCHAR(20),
	last_modified VARCHAR(100),
	lpa VARCHAR(128),
	misc1 VARCHAR(128),
	misc2 VARCHAR(128),
	misc3 VARCHAR(128),
	misc4 VARCHAR(128),
	opc VARCHAR(32) NOT NULL,
	pin1 VARCHAR(20),
	pin2 VARCHAR(20),
	psk VARCHAR(128),
	puk1 VARCHAR(20),
	puk2 VARCHAR(20),
	sim_vendor VARCHAR(20),
	sqn BIGINT,
	PRIMARY KEY (auc_id),
	UNIQUE (iccid),
	UNIQUE (imsi)
);
CREATE TABLE callback_outbox (
	attempts INTEGER DEFAULT '0' NOT NULL,
	callback VARCHAR(1024),
	due DOUBLE NOT NULL,
	id INTEGER NOT NULL,
	last_error TEXT,
	lease_token VARCHAR(64),
	lease_until DOUBLE,
	max_attempts INTEGER DEFAULT '8' NOT NULL,
	nf_type VARCHAR(32) NOT NULL,
	payload TEXT NOT NULL,
	resource_id VARCHAR(255),
	resource_kind VARCHAR(64),
	service VARCHAR(128) NOT NULL,
	status VARCHAR(16) DEFAULT 'pending' NOT NULL,
	target VARCHAR(1024) NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE charging_rule (
	arp_preemption_capability BOOLEAN,
	arp_preemption_vulnerability BOOLEAN,
	arp_priority INTEGER,
	charging_rule_id INTEGER NOT NULL,
	gbr_dl INTEGER NOT NULL,
	gbr_ul INTEGER NOT NULL,
	last_modified VARCHAR(100),
	mbr_dl INTEGER NOT NULL,
	mbr_ul INTEGER NOT NULL,
	precedence INTEGER,
	qci INTEGER,
	rating_group INTEGER,
	rule_name VARCHAR(20),
	tft_group_id INTEGER,
	PRIMARY KEY (charging_rule_id)
);
CREATE TABLE database_schema_version (
	comment VARCHAR(512),
	date DATETIME DEFAULT CURRENT_TIMESTAMP,
	upgrade_id INTEGER NOT NULL,
	PRIMARY KEY (upgrade_id)
);
CREATE TABLE dnn_pcc_rule (
	CONSTRAINT uq_dnn_pcc_rule UNIQUE (dnn, sst, sd, pcc_rule_id),
	dnn VARCHAR(100) NOT NULL,
	id INTEGER NOT NULL,
	pcc_rule_id INTEGER NOT NULL,
	sd VARCHAR(6),
	sst INTEGER NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(pcc_rule_id) REFERENCES pcc_rule (id)
);
CREATE TABLE eir (
	eir_id INTEGER NOT NULL,
	imei VARCHAR(60),
	imsi VARCHAR(60),
	last_modified VARCHAR(100),
	match_response_code INTEGER,
	regex_mode INTEGER,
	PRIMARY KEY (eir_id)
);
CREATE TABLE eir_history (
	imsi_imei VARCHAR(60),
	imsi_imei_history_id INTEGER NOT NULL,
	imsi_imei_timestamp DATETIME,
	last_modified VARCHAR(100),
	match_response_code INTEGER,
	PRIMARY KEY (imsi_imei_history_id),
	UNIQUE (imsi_imei)
);
CREATE TABLE emergency_subscriber (
	access_network_charging_address VARCHAR(512),
	access_network_gateway_address VARCHAR(512),
	emergency_subscriber_id INTEGER NOT NULL,
	gx_origin_host VARCHAR(512),
	gx_origin_realm VARCHAR(512),
	imsi VARCHAR(18),
	ip VARCHAR(512),
	last_modified VARCHAR(100),
	rat_type VARCHAR(512),
	serving_pcscf VARCHAR(512),
	serving_pcscf_timestamp VARCHAR(512),
	serving_pgw VARCHAR(512),
	serving_pgw_timestamp VARCHAR(512),
	PRIMARY KEY (emergency_subscriber_id)
);
CREATE TABLE ims_subscriber (
	ifc_path VARCHAR(512),
	ims_subscriber_id INTEGER NOT NULL,
	imsi VARCHAR(18),
	last_modified VARCHAR(100),
	msisdn VARCHAR(18),
	msisdn_list VARCHAR(1200),
	pcscf VARCHAR(512),
	pcscf_active_session VARCHAR(512),
	pcscf_peer VARCHAR(512),
	pcscf_realm VARCHAR(512),
	pcscf_timestamp DATETIME,
	scscf VARCHAR(512),
	scscf_peer VARCHAR(512),
	scscf_realm VARCHAR(512),
	scscf_timestamp DATETIME,
	sh_profile TEXT,
	sh_template_path VARCHAR(512),
	xcap_profile TEXT,
	PRIMARY KEY (ims_subscriber_id),
	UNIQUE (msisdn)
);
CREATE TABLE operation_log (
	apn_id INTEGER,
	auc_id INTEGER,
	changes TEXT,
	charging_rule_id INTEGER,
	eir_id INTEGER,
	emergency_subscriber_id INTEGER,
	id INTEGER NOT NULL,
	ims_subscriber_id INTEGER,
	imsi_imei_history_id INTEGER,
	item_id INTEGER NOT NULL,
	last_modified VARCHAR(100),
	operation VARCHAR(10),
	operation_id VARCHAR(36) NOT NULL,
	roaming_network_id INTEGER,
	roaming_rule_id INTEGER,
	serving_apn_id INTEGER,
	subscriber_attributes_id INTEGER,
	subscriber_id INTEGER,
	subscriber_routing_id INTEGER,
	table_name VARCHAR(255),
	tft_id INTEGER,
	timestamp DATETIME,
	PRIMARY KEY (id),
	FOREIGN KEY(apn_id) REFERENCES apn (apn_id),
	FOREIGN KEY(subscriber_routing_id) REFERENCES subscriber_routing (subscriber_routing_id),
	FOREIGN KEY(serving_apn_id) REFERENCES serving_apn (serving_apn_id),
	FOREIGN KEY(auc_id) REFERENCES auc (auc_id),
	FOREIGN KEY(subscriber_id) REFERENCES subscriber (subscriber_id),
	FOREIGN KEY(ims_subscriber_id) REFERENCES ims_subscriber (ims_subscriber_id),
	FOREIGN KEY(roaming_rule_id) REFERENCES roaming_rule (roaming_rule_id),
	FOREIGN KEY(roaming_network_id) REFERENCES roaming_network (roaming_network_id),
	FOREIGN KEY(emergency_subscriber_id) REFERENCES emergency_subscriber (emergency_subscriber_id),
	FOREIGN KEY(charging_rule_id) REFERENCES charging_rule (charging_rule_id),
	FOREIGN KEY(tft_id) REFERENCES tft (tft_id),
	FOREIGN KEY(eir_id) REFERENCES eir (eir_id),
	FOREIGN KEY(imsi_imei_history_id) REFERENCES eir_history (imsi_imei_history_id),
	FOREIGN KEY(subscriber_attributes_id) REFERENCES subscriber_attributes (subscriber_attributes_id)
);
CREATE TABLE pcc_rule (
	enabled INTEGER DEFAULT '1' NOT NULL,
	gbr_dl VARCHAR(32),
	gbr_ul VARCHAR(32),
	id INTEGER NOT NULL,
	maxbr_dl VARCHAR(32),
	maxbr_ul VARCHAR(32),
	name VARCHAR(128) NOT NULL,
	precedence INTEGER DEFAULT '100' NOT NULL,
	qos_profile_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (name),
	FOREIGN KEY(qos_profile_id) REFERENCES qos_profile (id)
);
CREATE TABLE pcf_meta (
	"key" VARCHAR(128) NOT NULL,
	value TEXT NOT NULL,
	PRIMARY KEY ("key")
);
CREATE TABLE policy_association (
	decision_json TEXT NOT NULL,
	kind VARCHAR(32) NOT NULL,
	owner_nf VARCHAR(255),
	request_json TEXT NOT NULL,
	resource_id VARCHAR(255) NOT NULL,
	revision INTEGER DEFAULT '1' NOT NULL,
	supi VARCHAR(64) NOT NULL,
	updated_at DOUBLE NOT NULL,
	PRIMARY KEY (kind, resource_id)
);
CREATE TABLE policy_audit (
	created_at DOUBLE NOT NULL,
	id INTEGER NOT NULL,
	operation VARCHAR(64) NOT NULL,
	resource_id VARCHAR(255),
	resource_kind VARCHAR(32),
	PRIMARY KEY (id)
);
CREATE TABLE qos_profile (
	enabled INTEGER DEFAULT '1' NOT NULL,
	five_qi INTEGER NOT NULL,
	five_qi_priority_level INTEGER,
	id INTEGER NOT NULL,
	preempt_cap VARCHAR(32) NOT NULL,
	preempt_vuln VARCHAR(32) NOT NULL,
	priority_level INTEGER NOT NULL,
	reference VARCHAR(128) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (reference)
);
CREATE TABLE request_dedup (
	body BLOB NOT NULL,
	expires DOUBLE NOT NULL,
	fingerprint VARCHAR(128) NOT NULL,
	headers TEXT NOT NULL,
	identity VARCHAR(255) NOT NULL,
	resource_path VARCHAR(1024) NOT NULL,
	status INTEGER NOT NULL,
	PRIMARY KEY (identity)
);
CREATE TABLE roaming_network (
	last_modified VARCHAR(100),
	mcc VARCHAR(100),
	mnc VARCHAR(100),
	name VARCHAR(512),
	preference INTEGER,
	roaming_network_id INTEGER NOT NULL,
	PRIMARY KEY (roaming_network_id)
);
CREATE TABLE roaming_rule (
	allow BOOLEAN,
	enabled BOOLEAN,
	last_modified VARCHAR(100),
	roaming_network_id INTEGER,
	roaming_rule_id INTEGER NOT NULL,
	PRIMARY KEY (roaming_rule_id),
	FOREIGN KEY(roaming_network_id) REFERENCES roaming_network (roaming_network_id) ON DELETE CASCADE
);
CREATE TABLE serving_apn (
	apn INTEGER,
	ip_version INTEGER,
	last_modified VARCHAR(100),
	pcrf_session_id VARCHAR(100),
	serving_apn_id INTEGER NOT NULL,
	serving_pgw VARCHAR(512),
	serving_pgw_peer VARCHAR(512),
	serving_pgw_realm VARCHAR(512),
	serving_pgw_timestamp DATETIME,
	subscriber_id INTEGER,
	subscriber_routing VARCHAR(100),
	PRIMARY KEY (serving_apn_id),
	FOREIGN KEY(subscriber_id) REFERENCES subscriber (subscriber_id) ON DELETE CASCADE,
	FOREIGN KEY(apn) REFERENCES apn (apn_id) ON DELETE CASCADE
);
CREATE TABLE sm_policy_association (
	CONSTRAINT uq_sm_policy_supi_pdu UNIQUE (supi, pdu_session_id),
	access_type VARCHAR(32),
	created_at BIGINT NOT NULL,
	decision_json TEXT NOT NULL,
	dnn VARCHAR(100) NOT NULL,
	id INTEGER NOT NULL,
	notification_uri VARCHAR(1024) NOT NULL,
	owner_nf VARCHAR(255),
	pdu_session_id INTEGER NOT NULL,
	policy_id VARCHAR(128) NOT NULL,
	rat_type VARCHAR(32),
	request_json TEXT NOT NULL,
	sd VARCHAR(6),
	serving_nf_id VARCHAR(255),
	sst INTEGER NOT NULL,
	supi VARCHAR(64) NOT NULL,
	ue_ipv4 VARCHAR(64),
	updated_at BIGINT NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (policy_id)
);
CREATE TABLE spending_subscription (
	location VARCHAR(1024) NOT NULL,
	notif_id VARCHAR(255) NOT NULL,
	status_json TEXT NOT NULL,
	supi VARCHAR(64) NOT NULL,
	PRIMARY KEY (supi)
);
CREATE TABLE subscriber (
	apn_list VARCHAR(64) NOT NULL,
	auc_id INTEGER NOT NULL,
	default_apn INTEGER NOT NULL,
	enabled BOOLEAN,
	imsi VARCHAR(18),
	last_location_update_timestamp DATETIME,
	last_modified VARCHAR(100),
	last_seen_cell_id VARCHAR(64),
	last_seen_eci VARCHAR(64),
	last_seen_enodeb_id VARCHAR(64),
	last_seen_mcc VARCHAR(3),
	last_seen_mnc VARCHAR(3),
	last_seen_tac VARCHAR(64),
	msisdn VARCHAR(18),
	nam INTEGER,
	roaming_enabled BOOLEAN,
	roaming_rule_list VARCHAR(512),
	serving_mme VARCHAR(512),
	serving_mme_peer VARCHAR(512),
	serving_mme_realm VARCHAR(512),
	serving_mme_timestamp DATETIME,
	serving_msc VARCHAR(512),
	serving_msc_timestamp DATETIME,
	serving_sgsn VARCHAR(512),
	serving_sgsn_timestamp DATETIME,
	serving_vlr VARCHAR(512),
	serving_vlr_timestamp DATETIME,
	subscribed_rau_tau_timer INTEGER,
	subscriber_id INTEGER NOT NULL,
	ue_ambr_dl INTEGER,
	ue_ambr_ul INTEGER,
	PRIMARY KEY (subscriber_id),
	UNIQUE (imsi),
	FOREIGN KEY(auc_id) REFERENCES auc (auc_id),
	FOREIGN KEY(default_apn) REFERENCES apn (apn_id)
);
CREATE TABLE subscriber_attributes (
	"key" VARCHAR(60),
	last_modified VARCHAR(100),
	subscriber_attributes_id INTEGER NOT NULL,
	subscriber_id INTEGER NOT NULL,
	value VARCHAR(12000),
	PRIMARY KEY (subscriber_attributes_id),
	FOREIGN KEY(subscriber_id) REFERENCES subscriber (subscriber_id) ON DELETE CASCADE
);
CREATE TABLE subscriber_routing (
	apn_id INTEGER,
	ip_address VARCHAR(254),
	ip_version INTEGER,
	last_modified VARCHAR(100),
	subscriber_id INTEGER,
	subscriber_routing_id INTEGER NOT NULL,
	PRIMARY KEY (subscriber_routing_id),
	UNIQUE (subscriber_id, apn_id),
	FOREIGN KEY(subscriber_id) REFERENCES subscriber (subscriber_id) ON DELETE CASCADE,
	FOREIGN KEY(apn_id) REFERENCES apn (apn_id) ON DELETE CASCADE
);
CREATE TABLE tft (
	direction INTEGER NOT NULL,
	last_modified VARCHAR(100),
	tft_group_id INTEGER NOT NULL,
	tft_id INTEGER NOT NULL,
	tft_string VARCHAR(100) NOT NULL,
	PRIMARY KEY (tft_id)
);
CREATE TABLE udr_5g_amf_registration (
	access_type VARCHAR(32),
	amf_instance_id VARCHAR(255) NOT NULL,
	dereg_callback_uri VARCHAR(1024),
	guami_amf_id VARCHAR(16),
	guami_mcc VARCHAR(3),
	guami_mnc VARCHAR(3),
	imsi VARCHAR(64) NOT NULL,
	last_gnb_id VARCHAR(64),
	last_mcc VARCHAR(3),
	last_mnc VARCHAR(3),
	last_nr_cell_id VARCHAR(64),
	last_tac VARCHAR(16),
	pei VARCHAR(128),
	rat_type VARCHAR(32),
	raw_json TEXT NOT NULL,
	registered_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	PRIMARY KEY (imsi)
);
CREATE TABLE udr_5g_slice (
	CONSTRAINT ck_udr_5g_slice_default CHECK (is_default IN (0,1)),
	CONSTRAINT ck_udr_5g_slice_sst CHECK (sst BETWEEN 0 AND 255),
	imsi VARCHAR(64) NOT NULL,
	is_default INTEGER DEFAULT '0' NOT NULL,
	sd VARCHAR(6) DEFAULT '' NOT NULL,
	sst INTEGER NOT NULL,
	PRIMARY KEY (imsi, sst, sd)
);
CREATE TABLE udr_5g_slice_apn (
	CONSTRAINT ck_udr_5g_slice_apn_default CHECK (is_default IN (0,1)),
	apn_id INTEGER NOT NULL,
	arp_priority INTEGER,
	five_qi INTEGER,
	imsi VARCHAR(64) NOT NULL,
	is_default INTEGER DEFAULT '0' NOT NULL,
	pdu_session_type VARCHAR(16),
	preemption_capability VARCHAR(32),
	preemption_vulnerability VARCHAR(32),
	priority_level INTEGER,
	sd VARCHAR(6) DEFAULT '' NOT NULL,
	session_ambr_dl BIGINT,
	session_ambr_ul BIGINT,
	ssc_mode INTEGER,
	sst INTEGER NOT NULL,
	PRIMARY KEY (imsi, sst, sd, apn_id),
	FOREIGN KEY(imsi, sst, sd) REFERENCES udr_5g_slice (imsi, sst, sd) ON DELETE CASCADE
);
CREATE TABLE udr_5g_smf_registration (
	access_type VARCHAR(32),
	dnn VARCHAR(100),
	imsi VARCHAR(64) NOT NULL,
	pdu_session_id INTEGER NOT NULL,
	plmn_mcc VARCHAR(3),
	plmn_mnc VARCHAR(3),
	raw_json TEXT NOT NULL,
	registered_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	sd VARCHAR(6),
	smf_instance_id VARCHAR(255) NOT NULL,
	sst INTEGER,
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	PRIMARY KEY (imsi, pdu_session_id)
);
CREATE TABLE udr_auth_event_dedup (
	event_id CHAR(64) NOT NULL,
	imsi VARCHAR(18) NOT NULL,
	PRIMARY KEY (imsi, event_id)
);
CREATE TABLE udr_data_subscriptions (
	consumer_type VARCHAR(32) DEFAULT 'PCF' NOT NULL,
	expiry DOUBLE NOT NULL,
	id VARCHAR(255) NOT NULL,
	journal_cursor BIGINT DEFAULT '0' NOT NULL,
	owner VARCHAR(255),
	request_json TEXT NOT NULL,
	snapshots TEXT NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE udr_journal_clock (
	CONSTRAINT ck_udr_journal_clock_singleton CHECK (singleton=1),
	last_id BIGINT NOT NULL,
	singleton INTEGER NOT NULL,
	PRIMARY KEY (singleton)
);
CREATE TABLE udr_json_resources (
	dataset VARCHAR(128) NOT NULL,
	revision BIGINT DEFAULT '1' NOT NULL,
	updated DOUBLE NOT NULL,
	uri VARCHAR(512) NOT NULL,
	value_json TEXT NOT NULL,
	PRIMARY KEY (uri)
);
CREATE TABLE udr_notify_outbox (
	attempts INTEGER DEFAULT '0' NOT NULL,
	due DOUBLE NOT NULL,
	id INTEGER NOT NULL,
	last_error TEXT,
	lease_token VARCHAR(64),
	lease_until DOUBLE,
	payload TEXT NOT NULL,
	status VARCHAR(16) DEFAULT 'pending' NOT NULL,
	subscription_id VARCHAR(255) NOT NULL,
	target VARCHAR(1024) NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE udr_resource_journal (
	created DOUBLE NOT NULL,
	id INTEGER NOT NULL,
	new_json TEXT,
	old_json TEXT,
	uri VARCHAR(512) NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE udr_resource_outbox (
	attempts INTEGER DEFAULT '0' NOT NULL,
	callback VARCHAR(1024) NOT NULL,
	consumer VARCHAR(255) NOT NULL,
	due DOUBLE NOT NULL,
	id INTEGER NOT NULL,
	last_error TEXT,
	lease_token VARCHAR(64),
	lease_until DOUBLE,
	payload TEXT NOT NULL,
	status VARCHAR(16) DEFAULT 'pending' NOT NULL,
	sub_id VARCHAR(255) NOT NULL,
	target VARCHAR(1024) NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE udr_resource_subscriptions (
	collection VARCHAR(255) NOT NULL,
	consumer VARCHAR(255) NOT NULL,
	expiry DOUBLE NOT NULL,
	id VARCHAR(255) NOT NULL,
	journal_cursor BIGINT DEFAULT '0' NOT NULL,
	owner VARCHAR(255),
	request_json TEXT NOT NULL,
	snapshots TEXT NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE udr_resource_versions (
	revision BIGINT NOT NULL,
	uri VARCHAR(512) NOT NULL,
	PRIMARY KEY (uri)
);
CREATE TABLE udr_schema_version (
	id INTEGER NOT NULL,
	version INTEGER NOT NULL,
	PRIMARY KEY (id)
);
CREATE INDEX idx_udr_5g_smf_imsi ON udr_5g_smf_registration (imsi);
CREATE INDEX udr_json_dataset ON udr_json_resources (dataset, uri);
CREATE INDEX idx_sm_policy_ipv4 ON sm_policy_association (ue_ipv4);
CREATE INDEX idx_policy_supi ON policy_association (kind, supi);
COMMIT;
