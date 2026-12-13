# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public Service Identities hosted directly at an AS: LIR answers
(TS 29.228 6.1.4.1 step 2, Table 6.1.4.2) and provisioning (TS 23.003 13.5)."""
import pytest
from test_cx_registration import lab,REALM,IMPU,SERVER,request,result
from test_cx_api_provisioning import api_client

AS='sip:as.'+REALM
FACTORY='sip:Conference-Factory@'+REALM
GROUPS='sip:group-!.*!@'+REALM

def server_name(d,avps):
    return [bytes.fromhex(a['misc_data']).decode() for a in d.cx.values(avps,602,10415)]

def wildcard(d,avps):
    return [bytes.fromhex(a['misc_data']).decode() for a in d.cx.values(avps,634,10415)]

def lir(d,public,originating=False):
    extra=d.cx.avp(633,0,10415,True) if originating else ''
    return request(d,302,private=None,public=public,extra=extra)

def test_distinct_psi_returns_as_name_without_wildcard_avp(lab):
    d,_=lab;d.cx.repo.psi_save(FACTORY,AS)
    avps,_=lir(d,FACTORY)
    assert result(d,avps)==('base',2001)
    assert server_name(d,avps)==[AS] and wildcard(d,avps)==[]

def test_wildcarded_psi_returns_as_name_and_matching_wildcard(lab):
    d,_=lab;d.cx.repo.psi_save(GROUPS,AS)
    avps,_=lir(d,'sip:group-1f2e3d@'+REALM.upper()+';transport=tcp')
    assert result(d,avps)==('base',2001)
    assert server_name(d,avps)==[AS] and wildcard(d,avps)==[GROUPS]

def test_unknown_identity_stays_user_unknown(lab):
    d,_=lab;d.cx.repo.psi_save(GROUPS,AS)
    avps,_=lir(d,'sip:other-1f2e3d@'+REALM)
    assert result(d,avps)==('experimental',5001)

def test_inactive_psi_is_user_unknown(lab):
    d,_=lab;d.cx.repo.psi_save(FACTORY,AS,activated=False)
    avps,_=lir(d,FACTORY)
    assert result(d,avps)==('experimental',5001)

def test_originating_request_for_psi_at_as_is_not_registered(lab):
    d,_=lab;d.cx.repo.psi_save(FACTORY,AS)
    avps,_=lir(d,FACTORY,originating=True)
    assert result(d,avps)==('experimental',5003)

def test_distinct_public_user_identity_precedes_wildcarded_psi(lab):
    d,_=lab
    d.cx.repo.psi_save('sip:!.*!@'+REALM,AS)
    avps,_=lir(d,IMPU)
    assert AS not in server_name(d,avps)

def test_distinct_psi_may_not_be_a_public_user_identity(lab):
    d,_=lab
    with pytest.raises(ValueError):d.cx.repo.psi_save(IMPU,AS)

@pytest.mark.parametrize('bad',['sip:a!b@'+REALM,'sip:a!(!@'+REALM,'sip:a!!@'+REALM,'tel:+49!1!'])
def test_invalid_wildcards_are_refused(lab,bad):
    d,_=lab
    with pytest.raises(ValueError):d.cx.repo.psi_save(bad,AS)

def test_as_name_must_be_a_sip_uri(lab):
    d,_=lab
    with pytest.raises(ValueError):d.cx.repo.psi_save(FACTORY,'as.'+REALM)

def test_api_put_get_delete(api_client):
    client,module,d=api_client
    response=client.put('/provisioning/psi/',json={'psi':GROUPS,'as_name':AS})
    assert response.status_code==200,response.get_json()
    assert response.get_json()['wildcard'] is True and response.get_json()['activated'] is True
    assert [r['psi'] for r in client.get('/provisioning/psi/').get_json()]==[GROUPS]
    assert client.get('/provisioning/psi/',query_string={'psi':GROUPS}).status_code==200
    assert client.put('/provisioning/psi/',json={'psi':'sip:a!(!@x','as_name':AS}).status_code==400
    assert client.delete('/provisioning/psi/',query_string={'psi':GROUPS}).status_code==200
    assert client.get('/provisioning/psi/',query_string={'psi':GROUPS}).status_code==404
