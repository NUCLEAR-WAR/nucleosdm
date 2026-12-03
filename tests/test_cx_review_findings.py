# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Review findings 7, 9-11 (Cx), S4-S6 (API, database) and B3-B5 (decoder,
legacy lookup)."""
import secrets
import xml.etree.ElementTree as ET

import pytest
from sqlalchemy import select, func

from nucleosdm_config import config
from test_cx_registration import lab, IMPI, IMPU, REALM, SERVER, request, result, mar, sar
from test_cx_api_provisioning import api_client

VENDOR = 10415
SCSCF_HOST = SERVER.split(':', 1)[1]


def register(d):
    avps, _ = mar(d); assert result(d, avps) == ('base', 2001)
    avps, _ = sar(d, 1); assert result(d, avps) == ('base', 2001)
    return avps


def set_definition(d, profile_id, **changes):
    repo = d.cx.repo
    with repo.engine.connect() as c:
        definition = repo.definition(repo.record(profile_id, c), c)
    definition.update(changes)
    repo.provision(profile_id, definition, replace=True)


# --- 7: Charging-Information -------------------------------------------------

def test_saa_carries_the_subscriptions_charging_information(lab):
    d, profiles = lab
    set_definition(d, profiles[0][0]['ims_subscriber_id'],
                   charging={'primary_event_charging_function_name': 'aaa://ecf.' + REALM,
                             'primary_charging_collection_function_name': 'aaa://ccf.' + REALM})
    avps = register(d)
    item = d.cx.one(avps, 618, VENDOR)
    names = {child['avp_code']: bytes.fromhex(child['misc_data']).decode() for child in item['children']}
    assert names == {619: 'aaa://ecf.' + REALM, 621: 'aaa://ccf.' + REALM}


def test_no_charging_information_without_addresses(lab):
    d, _ = lab
    assert not d.cx.values(register(d), 618, VENDOR)


def test_charging_needs_a_primary_function(lab):
    d, profiles = lab
    with pytest.raises(ValueError):
        set_definition(d, profiles[0][0]['ims_subscriber_id'],
                       charging={'secondary_event_charging_function_name': 'aaa://ecf2'})


# --- 11: PPR after a SIP Digest password change ------------------------------

def test_ppr_digest_update_carries_auth_data_not_user_data(lab):
    d, profiles = lab
    register(d)
    ident = profiles[0][0]['ims_subscriber_id']
    set_definition(d, ident, digest_passwords={IMPI: 'a-new-password-1'})
    wire = d.cx.ppr(ident, SCSCF_HOST, REALM, 'voice', IMPI, digest_update=True)
    _, avps = d.decode_diameter_packet(bytes.fromhex(wire))
    assert not d.cx.values(avps, 606, VENDOR)
    item = d.cx.one(avps, 612, VENDOR)
    by_code = {a['avp_code']: a for a in item['sub_avps']}
    assert bytes.fromhex(by_code[608]['misc_data']).decode() == 'SIP Digest'
    expected = d.cx.repo.digest_ha1(IMPI, REALM, 'a-new-password-1')
    assert bytes.fromhex(by_code[121]['misc_data']).decode() == expected


# --- 10: RTA with emergency registrations ------------------------------------

def rta(d, wire, code, pairs=()):
    cx = d.cx
    header = bytes.fromhex(wire)
    payload = cx.avp(263, 'sid') + cx.avp(268, code, integer=True)
    for private, public in pairs:
        payload += cx.grouped(651, cx.avp(1, private) + cx.avp(601, public, VENDOR))
    answer = d.generate_diameter_packet('01', '40', 304, 16777216, header[12:16].hex(), header[16:20].hex(), payload)
    return answer


def test_limited_success_rta_keeps_emergency_identities(lab):
    from cx_outbound_results import evaluate_answer
    from cx_rtr_reconcile import reconcile_rtr
    d, profiles = lab
    register(d)
    record = profiles[0][0]
    wire = d.cx.rtr(record['imsi'], SCSCF_HOST, REALM, registration_sets=['voice'], private_identity=IMPI)
    outcome = evaluate_answer(wire, rta(d, wire, 2002, [(IMPI, IMPU)]), 'RTR')
    assert outcome['status'] == 'limited_success' and outcome['emergency_registrations'] == [[IMPI, IMPU]]
    repo = d.cx.repo
    with repo.engine.connect() as c:
        state = repo.state({'record': repo.record(record['ims_subscriber_id'], c),
                            'definition': repo.definition(repo.record(record['ims_subscriber_id'], c), c)}, c)
    kept = reconcile_rtr(repo, record['ims_subscriber_id'], 'voice', IMPI, 0, state, outcome['emergency_registrations'])
    assert kept['reconciliation_status'] == 'emergency_registration_kept'


def test_unable_to_comply_rta_reports_emergency_identities(lab):
    from cx_outbound_results import evaluate_answer
    d, profiles = lab
    register(d)
    wire = d.cx.rtr(profiles[0][0]['imsi'], SCSCF_HOST, REALM, registration_sets=['voice'], private_identity=IMPI)
    outcome = evaluate_answer(wire, rta(d, wire, 5012, [(IMPI, IMPU)]), 'RTR')
    assert outcome['status'] == 'diameter_error' and outcome['emergency_registrations'] == [[IMPI, IMPU]]


# --- B3/B4: AVP decoder --------------------------------------------------------

def test_decoder_keeps_nesting_and_has_no_avp_limit(lab):
    d, _ = lab
    cx = d.cx
    nested = cx.grouped(612, cx.avp(608, 'SIP Digest', VENDOR) +
                        cx.grouped(635, cx.avp(104, REALM) + cx.avp(121, '0' * 32)))
    many = ''.join(cx.avp(601, f'sip:{n}@{REALM}', VENDOR) for n in range(300))
    wire = d.generate_diameter_packet('01', 'c0', 303, 16777216, '00000001', '00000002', nested + many)
    _, avps = d.decode_diameter_packet(bytes.fromhex(wire))
    assert len(avps) == 301
    assert [a['avp_code'] for a in avps[0]['children']] == [608, 635]
    assert [a['avp_code'] for a in avps[0]['children'][1]['children']] == [104, 121]
    assert [a['avp_code'] for a in avps[0]['sub_avps']] == [608, 635, 104, 121]


def test_string_that_looks_like_an_avp_is_not_grouped(lab):
    d, _ = lab
    cx = d.cx
    inner = cx.avp(1, 'x')  # a complete AVP used as the value of a string AVP
    avps = d.decodeAvpPacket(cx.avp(601, bytes.fromhex(inner), VENDOR))
    assert avps[0]['misc_data'] == inner and not avps[0]['children']


# --- S6: no eval -----------------------------------------------------------------

def test_update_obj_without_eval(lab):
    from database import AUC
    d, profiles = lab
    auc_id = profiles[1][1]['auc_id']
    d.database.UpdateObj(AUC, {'sqn': 77}, auc_id, True)
    assert d.database.GetObj(AUC, auc_id)['sqn'] == 77


# --- S4/S5: API --------------------------------------------------------------------

def test_no_cors_by_default_and_only_for_configured_origins(api_client, monkeypatch):
    client, module, _ = api_client
    response = client.get('/apn/list', headers={'Origin': 'http://evil.example'})
    assert 'Access-Control-Allow-Origin' not in response.headers
    monkeypatch.setitem(config, 'api', {**config.get('api', {}), 'cors_origins': ['http://admin.lab']})
    response = client.get('/apn/list', headers={'Origin': 'http://admin.lab'})
    assert response.headers.get('Access-Control-Allow-Origin') == 'http://admin.lab'


def test_example_provisioning_key_is_never_accepted(api_client, monkeypatch):
    client, module, _ = api_client
    monkeypatch.setattr(module, 'lockProvisioning', True)
    monkeypatch.setitem(config['hss'], 'provisioning_key', 'changeThisKeyInProduction')
    response = client.get('/apn/list', headers={'Provisioning-Key': 'changeThisKeyInProduction'})
    assert response.status_code == 401


def test_database_errors_are_not_returned_to_the_caller(api_client):
    import sqlalchemy
    _, module, _ = api_client
    body, status = module.handle_exception(sqlalchemy.exc.OperationalError('SELECT secret FROM auc', {}, Exception('boom')))
    assert status == 500 and 'auc' not in str(body) and body.get('error_id')


# --- B5: legacy lookup ------------------------------------------------------------

def test_unknown_identity_miss_is_remembered_until_ims_rows_change(lab):
    from cx_repository import CxError
    d, profiles = lab
    repo = d.cx.repo
    unknown = 'nobody@' + REALM
    with repo.engine.connect() as c, pytest.raises(CxError):
        repo.find(unknown, 'private', c)
    assert ('private', unknown) in repo._legacy_misses
    stamp = repo._legacy_misses[('private', unknown)][1]
    from sqlalchemy import update
    with repo.engine.begin() as c:  # an IMS row changed (later timestamp)
        c.execute(update(repo.ims).where(repo.ims.c.ims_subscriber_id == profiles[0][0]['ims_subscriber_id'])
                  .values(last_modified='2099-01-01T00:00:00Z'))
    with repo.engine.connect() as c, pytest.raises(CxError):
        repo.find(unknown, 'private', c)
    assert repo._legacy_misses[('private', unknown)][1] != stamp  # a changed row: looked up again


def test_password_change_is_allowed_while_registered_but_identities_are_not(lab):
    d, profiles = lab
    register(d)
    ident = profiles[0][0]['ims_subscriber_id']
    set_definition(d, ident, digest_passwords={IMPI: 'another-password-2'})
    with pytest.raises(ValueError):
        set_definition(d, ident, private_identities=[IMPI, 'extra@' + REALM])
