# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""S-CSCF restoration over Cx (TS 23.380 clause 4, TS 29.228 6.1.2.1): the backup
of a registration, and the S-CSCF that has lost its data."""
import pytest
from test_cx_registration import lab,IMPI,IMPU,SERVER,REALM,request,result,mar,sar,snapshot
from test_cx_features_and_mandatory_avps import features

VENDOR=10415
NEEDS=0b100


def info(d,private=IMPI,contact='<sip:user@192.0.2.1:5060;transport=tcp>;+sip.instance="<urn:uuid:1>";expires=3600'):
    """SCSCF-Restoration-Info as Kamailio sends it: no M-bit (TS 29.229 table 6.3.1)."""
    child=lambda code,value:d.generate_vendor_avp(code,'80',VENDOR,value.encode().hex())
    one=child(640,'<sip:term@pcscf.'+REALM+';lr>')+child(641,contact)+child(643,'call-1@192.0.2.1')
    return d.generate_vendor_avp(639,'80',VENDOR,d.cx.avp(1,private)+d.generate_vendor_avp(649,'80',VENDOR,one))


def register(d,typ=1,**kw):
    mar(d)
    avps,_=sar(d,typ,extra=features(d,NEEDS)+info(d,**kw));assert result(d,avps)==('base',2001)
    return avps


def returned(d,typ,**kw):
    kw.setdefault('extra',features(d,NEEDS))
    avps,wire=sar(d,typ,**kw)
    return result(d,avps),d.cx.values(avps,639,VENDOR),avps,wire


def test_a_registration_stores_the_backup_and_does_not_get_it_back(lab):
    d,_=lab;avps=register(d)
    assert not d.cx.values(avps,639,VENDOR)
    assert snapshot(d)['groups']['voice']['restoration']=={IMPI:info(d)}


@pytest.mark.parametrize('typ,expected',[(0,('base',2001)),(3,('experimental',5007))])
def test_the_backup_comes_back_unchanged_with_the_profile(lab,typ,expected):
    """TS 23.380 4.4.2 for a call of the user, 4.3.2 for a call to him."""
    d,_=lab;register(d);before=snapshot(d)
    code,found,avps,wire=returned(d,typ)
    assert code==expected and len(found)==1
    assert info(d).lower() in wire.lower()
    assert d.get_avp_data(avps,606)
    assert snapshot(d)==before  # still registered


def test_a_call_to_the_user_asks_without_a_private_identity(lab):
    d,_=lab;register(d)
    code,found,_,_=returned(d,3,private=None)
    assert code==('experimental',5007) and len(found)==1


def test_a_new_backup_replaces_the_old_one(lab):
    d,_=lab;register(d);other='<sip:user@192.0.2.9>;expires=600'
    avps,_=sar(d,2,available=1,extra=features(d,NEEDS)+info(d,contact=other));assert result(d,avps)==('base',2001)
    _,found,_,wire=returned(d,0)
    assert len(found)==1 and info(d,contact=other).lower() in wire.lower()


def test_a_registration_without_backup_removes_the_old_contact(lab):
    d,_=lab;register(d)
    avps,_=sar(d,1,extra=features(d,NEEDS));assert result(d,avps)==('base',2001)
    assert returned(d,0)[:2]==(('base',2001),[])


def test_without_a_backup_the_user_becomes_unregistered_as_before(lab):
    """TS 29.228 6.1.2.1: no restoration information, so UNREGISTERED_USER is granted."""
    d,_=lab;mar(d);sar(d,1)
    assert returned(d,3)[:2]==(('base',2001),[])
    assert snapshot(d)['groups']['voice']['state']=='unregistered'


@pytest.mark.parametrize('typ',[0,3])
def test_an_scscf_without_the_feature_sees_no_difference(lab,typ):
    d,_=lab;register(d)
    assert returned(d,typ,extra='')[:2]==(('base',2001),[])


def test_the_backup_is_ignored_from_an_scscf_without_the_feature(lab):
    d,_=lab;mar(d);avps,_=sar(d,1,extra=info(d));assert result(d,avps)==('base',2001)
    assert 'restoration' not in snapshot(d)['groups']['voice']


@pytest.mark.parametrize('typ',[4,5,6,7,8])
def test_a_deregistration_deletes_the_backup(lab,typ):
    d,_=lab;register(d);sar(d,typ)
    assert 'restoration' not in snapshot(d)['groups'].get('voice',{})
    assert returned(d,3)[:2]==(('base',2001),[])


@pytest.mark.parametrize('typ,expected',[(0,('base',5012)),(3,('experimental',5005))])
def test_another_scscf_gets_no_backup(lab,typ,expected):
    d,_=lab;register(d);before=snapshot(d)
    assert returned(d,typ,server='sip:other.'+REALM)[:2]==(expected,[])
    assert snapshot(d)==before


def test_a_further_registration_does_not_overwrite_the_backup(lab):
    """TS 23.380 4.2.3, Multiple-Registration-Indication (648)."""
    d,_=lab;register(d);before=snapshot(d)
    more=features(d,NEEDS)+info(d,contact='<sip:user@192.0.2.9>')+d.cx.avp(648,1,VENDOR,True)
    code,found,_,wire=returned(d,1,extra=more)
    assert code==('experimental',5007) and len(found)==1 and info(d).lower() in wire.lower()
    assert snapshot(d)==before
