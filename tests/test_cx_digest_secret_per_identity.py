# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One number on a SIM (AKA) and on a SIP client (SIP Digest): separate credentials."""
import hashlib
from copy import deepcopy
from test_cx_registration import lab,REALM,MOBILE_IMPI,MOBILE_IMPU,digits,result,mar

PASSWORD='correct-horse-battery'


def add_digest_identity(d,record,passwords=None):
    repo=d.cx.repo;second='softclient'+digits(6)+'@'+REALM;public='sip:shared'+digits(8)+'@'+REALM
    with repo.engine.connect() as c:definition=deepcopy(repo.definition(record,c))
    definition['private_identities']=list(definition['private_identities'])+[second]
    schemes=dict(definition.get('authentication_schemes',{}));schemes[second]='SIP Digest'
    definition['authentication_schemes']=schemes
    definition['public_identities']=list(definition['public_identities'])+[
        {'identity':public,'set_id':'shared','barred':False,'private_identities':[MOBILE_IMPI,second]}]
    if passwords:definition['digest_passwords']={second:PASSWORD}
    repo.provision(record['ims_subscriber_id'],repo.prepare_definition(record,definition),replace=True)
    return second,public


def test_digest_identity_beside_a_sim_needs_its_own_secret(lab):
    d,profiles=lab;second,public=add_digest_identity(d,profiles[1][0])
    avps,_=mar(d,second,public,'SIP Digest')
    assert result(d,avps)==('base',5012)
    assert not d.get_avp_data(avps,121)


def test_digest_identity_uses_its_own_secret_not_the_sim_key(lab):
    d,profiles=lab;record=profiles[1][0];second,public=add_digest_identity(d,record,passwords=True)
    with d.cx.repo.engine.connect() as c:stored=d.cx.repo.definition(record,c)
    own=hashlib.md5(f'{second}:{REALM}:{PASSWORD}'.encode()).hexdigest()
    assert stored['digest_ha1']=={second:own} and 'digest_passwords' not in stored
    avps,_=mar(d,second,public,'SIP Digest')
    assert result(d,avps)==('base',2001)
    from_sim_key=hashlib.md5(f'{second}:{REALM}:{profiles[1][1]["ki"]}'.encode()).hexdigest()
    assert bytes.fromhex(d.get_avp_data(avps,121)[0]).decode()==own!=from_sim_key


def test_sim_identity_of_the_same_subscription_still_uses_aka(lab):
    d,profiles=lab;add_digest_identity(d,profiles[1][0],passwords=True)
    avps,_=mar(d,MOBILE_IMPI,MOBILE_IMPU,'Digest-AKAv1-MD5')
    assert result(d,avps)==('base',2001)
    assert len(bytes.fromhex(d.get_avp_data(avps,609)[0]))==32
