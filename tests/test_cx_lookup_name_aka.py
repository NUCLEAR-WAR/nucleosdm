# SPDX-License-Identifier: AGPL-3.0-or-later
"""A SIP Digest lookup name never obtains AKA vectors."""
from sqlalchemy import select
from test_cx_registration import lab,REALM,MOBILE_IMPI,MOBILE_IMPU,digits,result,mar
from test_cx_associations import tool_module


def configure(d,record):
    repo=d.cx.repo;alias='+'+digits(11)+'@'+REALM;public='sip:'+alias+';user=phone'
    with repo.engine.connect() as c:base=repo.definition(record,c)
    extra={'private_identities':[MOBILE_IMPI],
        'public_identities':[{'identity':public,'set_id':'fixed','barred':False}],
        'authentication_scheme':'SIP Digest','digest_realm':REALM,'visited_networks':[REALM],
        'digest_identity_aliases':{alias:MOBILE_IMPI}}
    definition=tool_module().preserve_definition(base,extra,allow_additional_scheme=True)
    repo.provision(record['ims_subscriber_id'],definition,replace=True)
    return alias,public


def sqn(d,auc_id):
    repo=d.cx.repo
    with repo.engine.connect() as c:
        return c.scalar(select(repo.auc.c.sqn).where(repo.auc.c.auc_id==auc_id))


def test_lookup_name_cannot_select_aka_and_sqn_is_unchanged(lab):
    d,profiles=lab;alias,public=configure(d,profiles[1][0]);auc_id=profiles[1][1]['auc_id']
    before=sqn(d,auc_id)
    avps,_=mar(d,alias,public,'Digest-AKAv1-MD5')
    assert result(d,avps)==('experimental',5006)
    assert not d.get_avp_data(avps,609)
    assert sqn(d,auc_id)==before


def test_real_private_identity_still_gets_aka_vectors(lab):
    d,profiles=lab;configure(d,profiles[1][0])
    avps,_=mar(d,MOBILE_IMPI,MOBILE_IMPU,'Digest-AKAv1-MD5')
    assert result(d,avps)==('base',2001)
    assert len(bytes.fromhex(d.get_avp_data(avps,609)[0]))==32
