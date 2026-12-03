# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""S-CSCF name comparison and SAR AVPs without M-bit."""
import pytest
from cx import sip_uri_equal
from test_cx_registration import lab,IMPI,IMPU,SERVER,result,mar,sar,snapshot


@pytest.mark.parametrize('first,second,equal',[
    ('sip:scscf.example.org:6060','sip:scscf.example.org:6060',True),
    ('sip:scscf.example.org:6060','SIP:SCSCF.Example.ORG:6060',True),
    ('sip:scscf.example.org:6060','sip:scscf.example.org:6060;lr',True),
    ('sip:scscf.example.org:6060','sip:scscf.example.org',False),
    ('sip:scscf.example.org:6060','sip:scscf.example.org:6061',False),
    ('sip:scscf.example.org','sips:scscf.example.org',False),
    ('sip:scscf.example.org','sip:scscf.example.org;transport=tcp',False),
    ('sip:scscf.example.org;transport=TCP','sip:scscf.example.org;transport=tcp',True),
    ('sip:a@scscf.example.org','sip:A@scscf.example.org',False),
    ('sip:scscf.example.org',None,False),
    (None,None,True),
    ('not a uri','sip:scscf.example.org',False),
])
def test_sip_uri_comparison(first,second,equal):
    assert sip_uri_equal(first,second) is equal and sip_uri_equal(second,first) is equal


def test_same_server_in_other_spelling_is_not_another_server(lab):
    d,_=lab;mar(d);avps,_=sar(d,1);assert result(d,avps)==('base',2001)
    scheme,_,rest=SERVER.partition(':')
    avps,_=sar(d,2,server=scheme.upper()+':'+rest.upper())
    assert result(d,avps)==('base',2001)


def test_sar_with_restoration_info_and_flags_is_not_rejected(lab):
    d,_=lab;mar(d)
    extra=d.cx.grouped(639,d.cx.avp(1,IMPI))+d.cx.avp(655,0,10415,True)
    avps,_=sar(d,1,extra=extra)
    assert result(d,avps)==('base',2001)
    assert not d.get_avp_data(avps,639)


@pytest.mark.parametrize('typ',[5,7])
def test_user_deregistration_without_public_identity_uses_the_private_identity(lab,typ):
    d,_=lab;mar(d);avps,_=sar(d,1);assert result(d,avps)==('base',2001)
    avps,_=sar(d,typ,public=None)
    assert result(d,avps) in (('base',2001),('experimental',2004))
    assert all(not group['registered'] for group in snapshot(d)['groups'].values())


def test_user_deregistration_accepts_several_public_identities(lab):
    d,_=lab;mar(d);avps,_=sar(d,1);assert result(d,avps)==('base',2001)
    avps,_=sar(d,5,extra=d.cx.avp(601,IMPU,10415))
    assert result(d,avps)==('base',2001)


def test_registration_still_needs_exactly_one_public_identity(lab):
    d,_=lab
    avps,_=sar(d,1,extra=d.cx.avp(601,IMPU,10415));assert result(d,avps)==('base',5009)
    avps,_=sar(d,1,public=None);assert result(d,avps)==('base',5005)
