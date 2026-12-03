# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One lookup rule for stored and derived lookup names.

A lookup name is a User-Name that is not a private identity: the S-CSCF
derived it from the public identity because the REGISTER had no
Authorization header (TS 24.229 V19.7.0 5.4.1.1 item 3; mapping it to a real
private identity is operator policy). Stored names
(digest_identity_aliases) and names derived from the public identity follow
the same rule (CxRepository.lookup_target): the target is a real private
identity of the public identity that allows SIP Digest. The name serves the
first SIP Digest challenge only: never AKA, never as the IMPI of a SAR.
"""
import hashlib,sys
import pytest
from sqlalchemy import select
from cx_repository import CxRepository
from cx_provisioning import CxProvisioning
from nucleosdm_config import config
from test_cx_registration import (lab,REALM,MOBILE_IMPI,MOBILE_IMPU,MOBILE_MSISDN,IMPI,
    digits,request,result,mar,sar,snapshot,NullLog)
from test_cx_associations import tool_module
from test_cx_api_provisioning import bundle

NUMBER_IMPU='sip:+'+MOBILE_MSISDN+'@'+REALM+';user=phone'
DERIVED='+'+MOBILE_MSISDN+'@'+REALM
SECRET='client-secret-'+digits(6)


def digest_beside_sim(d,record,aliases=None,extra_private=None,extra_public=None):
    """The lab goal: one number used by a SIM (AKA) and a SIP client (Digest).

    The mobile subscription keeps its IMSI identity with AKA and gets a
    second private identity with SIP Digest and its own password; both are
    associated with the same public identities.
    """
    repo=d.cx.repo;client='client-'+digits(8)+'@'+REALM
    with repo.engine.connect() as c:definition=repo.definition(record,c)
    definition['private_identities'].append(client)
    definition.setdefault('authentication_schemes',{})[client]='SIP Digest'
    definition['digest_passwords']={client:SECRET}
    for item in definition['public_identities']:item['private_identities']=[MOBILE_IMPI,client]
    for private,scheme in (extra_private or {}).items():
        definition['private_identities'].append(private);definition['authentication_schemes'][private]=scheme
    definition['public_identities']+=extra_public or []
    definition['digest_identity_aliases']=dict(aliases or {})
    repo.provision(record['ims_subscriber_id'],definition,replace=True)
    return client


def stored(repo):
    with repo.engine.connect() as c:
        return {t.name:list(c.execute(select(t))) for t in (repo.profiles,repo.identities,repo.states,repo.auc)}


def sqn(d,auc_id):
    with d.cx.repo.engine.connect() as c:
        return c.scalar(select(d.cx.repo.auc.c.sqn).where(d.cx.repo.auc.c.auc_id==auc_id))


def ha1(private,secret):
    return hashlib.md5(f'{private}:{REALM}:{secret}'.encode()).hexdigest()


def register_with_lookup_name(d,lookup,client):
    repo=d.cx.repo;before=stored(repo)
    avps,_=request(d,300,lookup,NUMBER_IMPU);assert result(d,avps)==('experimental',2001)
    assert stored(repo)==before  # UAR is read-only
    avps,_=mar(d,lookup,NUMBER_IMPU,'SIP Digest',count=3);assert result(d,avps)==('base',2001)
    assert bytes.fromhex(d.get_avp_data(avps,1)[0]).decode()==client
    assert bytes.fromhex(d.get_avp_data(avps,121)[0]).decode()==ha1(client,SECRET)
    assert int(d.get_avp_data(avps,607)[0],16)==1
    assert snapshot(d,client,NUMBER_IMPU)['groups']['mobile']['pending']==[client]
    # The lookup name is not a private identity: never the IMPI of a SAR.
    before=stored(repo)
    avps,_=sar(d,1,lookup,NUMBER_IMPU);assert result(d,avps)==('experimental',5002)
    assert stored(repo)==before
    avps,_=sar(d,1,client,NUMBER_IMPU);assert result(d,avps)==('base',2001)
    assert snapshot(d,client,NUMBER_IMPU)['groups']['mobile']['registered']==[client]
    avps,_=request(d,300,lookup,NUMBER_IMPU);assert result(d,avps)==('experimental',2002)


@pytest.mark.parametrize('kind',['derived','stored'])
def test_lookup_name_on_a_mobile_subscription_reaches_its_digest_identity(lab,kind):
    d,profiles=lab
    if kind=='derived':
        client=digest_beside_sim(d,profiles[1][0]);lookup=DERIVED
    else:
        lookup='pbx-'+digits(6)+'@'+REALM
        client=digest_beside_sim(d,profiles[1][0])
        digest_beside_sim_alias(d,profiles[1][0],lookup,client)
    register_with_lookup_name(d,lookup,client)


def digest_beside_sim_alias(d,record,lookup,client):
    repo=d.cx.repo
    with repo.engine.connect() as c:definition=repo.definition(record,c)
    definition['digest_identity_aliases']={lookup:client}
    repo.provision(record['ims_subscriber_id'],definition,replace=True)


@pytest.mark.parametrize('kind',['derived','stored'])
def test_lookup_name_never_selects_aka(lab,kind):
    d,profiles=lab;client=digest_beside_sim(d,profiles[1][0]);lookup=DERIVED
    if kind=='stored':
        lookup='pbx-'+digits(6)+'@'+REALM;digest_beside_sim_alias(d,profiles[1][0],lookup,client)
    auc_id=profiles[1][1]['auc_id'];before=sqn(d,auc_id)
    avps,_=mar(d,lookup,NUMBER_IMPU,'Digest-AKAv1-MD5');assert result(d,avps)==('experimental',5006)
    assert not d.get_avp_data(avps,609) and sqn(d,auc_id)==before
    avps,_=mar(d,MOBILE_IMPI,MOBILE_IMPU,'Digest-AKAv1-MD5');assert result(d,avps)==('base',2001)
    assert bytes.fromhex(d.get_avp_data(avps,1)[0]).decode()==MOBILE_IMPI
    assert len(bytes.fromhex(d.get_avp_data(avps,609)[0]))==32


def test_derived_name_needs_exactly_one_digest_identity(lab):
    d,profiles=lab;repo=d.cx.repo;record=profiles[1][0]
    client=digest_beside_sim(d,record)
    with repo.engine.connect() as c:definition=repo.definition(record,c)
    second='client-'+digits(8)+'@'+REALM
    definition['private_identities'].append(second);definition['authentication_schemes'][second]='SIP Digest'
    definition['digest_passwords']={second:SECRET}
    for item in definition['public_identities']:item['private_identities']=[MOBILE_IMPI,client,second]
    repo.provision(record['ims_subscriber_id'],definition,replace=True)
    before=stored(repo)
    avps,_=request(d,300,DERIVED,NUMBER_IMPU);assert result(d,avps)==('experimental',5001)
    assert stored(repo)==before


def test_aka_only_subscription_has_no_derived_name(lab):
    d,_=lab
    avps,_=request(d,300,DERIVED,NUMBER_IMPU);assert result(d,avps)==('experimental',5001)


def test_private_identity_of_the_subscription_is_never_a_lookup_name(lab):
    # +number@realm is a real private identity of this subscription here,
    # in another registration set. It must not be read as the derived name.
    d,profiles=lab
    digest_beside_sim(d,profiles[1][0],extra_private={DERIVED:'SIP Digest'},extra_public=[
        {'identity':'sip:other-'+digits(6)+'@'+REALM,'set_id':'other','barred':False,'private_identities':[DERIVED]}])
    avps,_=request(d,300,DERIVED,NUMBER_IMPU);assert result(d,avps)==('experimental',5002)


def test_stored_name_for_a_public_identity_without_its_target_is_unknown(lab):
    d,profiles=lab;other='sip:other-'+digits(6)+'@'+REALM;lookup='pbx-'+digits(6)+'@'+REALM
    client=digest_beside_sim(d,profiles[1][0],extra_public=[
        {'identity':other,'set_id':'other','barred':False,'private_identities':[MOBILE_IMPI]}])
    digest_beside_sim_alias(d,profiles[1][0],lookup,client)
    avps,_=request(d,300,lookup,other);assert result(d,avps)==('experimental',5001)
    avps,_=request(d,300,lookup,NUMBER_IMPU);assert result(d,avps)==('experimental',2001)


def test_lookup_name_owned_by_another_subscription_is_refused(lab):
    d,profiles=lab;repo=d.cx.repo;client=digest_beside_sim(d,profiles[1][0])
    # Stored: refused when provisioned.
    with pytest.raises(ValueError):digest_beside_sim_alias(d,profiles[1][0],IMPI,client)
    # Derived: refused at runtime when another subscription owns that IMPI.
    with repo.engine.begin() as c:
        c.execute(repo.identities.insert().values(identity=DERIVED,kind='private',ims_subscriber_id=profiles[0][0]['ims_subscriber_id']))
    before=stored(repo)
    avps,_=request(d,300,DERIVED,NUMBER_IMPU);assert result(d,avps)==('experimental',5002)
    assert stored(repo)==before


def test_generated_fixed_profile_uses_the_same_rule(lab):
    d,_=lab;svc=CxProvisioning(d.database,config);payload=bundle(d)
    ims=svc.create_service(payload)['ims_subscriber'];definition=ims['cx']
    private=definition['provisioning']['private_identity']
    lookup='+'+payload['subscriber']['msisdn']+'@'+REALM;public='sip:'+lookup
    assert not definition['digest_identity_aliases']
    for source in (lookup,lookup.lstrip('+')):
        avps,_=request(d,300,source,public);assert result(d,avps)==('experimental',2001)
    avps,_=mar(d,lookup.lstrip('+'),public);assert result(d,avps)==('base',2001)
    assert bytes.fromhex(d.get_avp_data(avps,1)[0]).decode()==private
    avps,_=request(d,300,'unknown-'+digits(5)+'@'+REALM,public);assert result(d,avps)==('experimental',5001)
    avps,_=request(d,300,'sip:'+lookup,public);assert result(d,avps)==('experimental',5001)


def test_stored_name_survives_a_generated_save(lab):
    d,_=lab;svc=CxProvisioning(d.database,config);payload=bundle(d)
    ims=svc.create_service(payload)['ims_subscriber'];ident=ims['ims_subscriber_id']
    private=ims['cx']['provisioning']['private_identity'];lookup='pbx-'+digits(6)+'@'+REALM
    definition=dict(ims['cx'],digest_identity_aliases={lookup:private})
    svc.repo.provision(ident,definition,replace=True)
    updated=svc.save({'ifc_path':'default_ifc.xml','cx':{'authentication':'sip_digest'}},ident)
    assert updated['cx']['digest_identity_aliases']=={lookup:private}
    with svc.repo.engine.connect() as c:
        ids=list(c.scalars(select(svc.repo.identities.c.identity).where(
            svc.repo.identities.c.kind=='private',svc.repo.identities.c.ims_subscriber_id==ident)))
    assert ids==[private]  # the index holds private identities only


def run_cli(monkeypatch,d,record,client,lookup,with_lookup_as_private):
    tool=tool_module()
    monkeypatch.setattr(tool,'Database',lambda *args,**kwargs:d.database)
    monkeypatch.setattr(tool,'LogTool',lambda cfg:NullLog())
    argv=['provision_cx_profile.py','--ims-subscriber-id',str(record['ims_subscriber_id']),
        '--private-identity',client,'--public-identity',NUMBER_IMPU,
        '--authentication-scheme','SIP Digest','--visited-network',REALM,'--set-id','mobile',
        '--preserve-existing','--associate-existing-public',
        '--digest-identity-alias',lookup,client,'--digest-password',client,SECRET,'--replace']
    if with_lookup_as_private:argv[3:3]=['--private-identity',lookup]
    monkeypatch.setattr(sys,'argv',argv)
    tool.main()


def test_cli_stores_a_lookup_name_and_refuses_it_as_a_private_identity(lab,monkeypatch):
    d,profiles=lab;repo=d.cx.repo;record=profiles[1][0]
    client='client-'+digits(8)+'@'+REALM;lookup='pbx-'+digits(6)+'@'+REALM
    with pytest.raises(ValueError):run_cli(monkeypatch,d,record,client,lookup,True)
    run_cli(monkeypatch,d,record,client,lookup,False)
    with repo.engine.connect() as c:assert repo.definition(record,c)['digest_identity_aliases']=={lookup:client}
    register_with_lookup_name(d,lookup,client)


@pytest.mark.parametrize('invalid',['unprovisioned','chained','aka_only','is_private'])
def test_invalid_stored_name_is_rejected_before_provisioning(invalid):
    client='client@'+REALM;sim='001010000000001@'+REALM
    definition={'private_identities':[sim,client],
        'public_identities':[{'identity':'sip:+4930123@'+REALM,'set_id':'s'}],
        'authentication_scheme':'Digest-AKAv1-MD5','authentication_schemes':{client:'SIP Digest'},
        'digest_realm':REALM,'digest_identity_aliases':{'pbx@'+REALM:client}}
    CxRepository.validate_definition(definition)
    if invalid=='unprovisioned':definition['digest_identity_aliases']={'pbx@'+REALM:'nobody@'+REALM}
    elif invalid=='chained':definition['digest_identity_aliases'][client]=sim
    elif invalid=='aka_only':definition['digest_identity_aliases']={'pbx@'+REALM:sim}
    else:definition['digest_identity_aliases']={sim:client}
    with pytest.raises(ValueError):CxRepository.validate_definition(definition)


@pytest.mark.parametrize('kind',['derived','stored'])
def test_diagnostics_names_the_private_identity_behind_a_lookup_name(lab,kind):
    from test_cx_diagnostics import diagnostics
    d,profiles=lab;client=digest_beside_sim(d,profiles[1][0]);lookup=DERIVED
    if kind=='stored':
        lookup='pbx-'+digits(6)+'@'+REALM;digest_beside_sim_alias(d,profiles[1][0],lookup,client)
    before=stored(d.cx.repo);report=diagnostics.diagnose(d.cx.repo.engine,lookup,NUMBER_IMPU)
    assert report['private_identity']['role']=='digest_lookup_alias'
    assert report['identity_association']=='valid'
    assert report['digest_authentication_identity']==client
    assert stored(d.cx.repo)==before
