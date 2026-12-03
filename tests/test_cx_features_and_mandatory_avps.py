# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Supported-Features negotiation (TS 29.229 V19.1.0 7.2.1) and unknown AVPs
with the M-bit (RFC 6733 7.1.5) on Cx."""
import pytest
from test_cx_registration import lab,IMPI,IMPU,request,result,mar,sar,snapshot

VENDOR=10415


def features(d,feature_list,mandatory=True,vendor=VENDOR,list_id=1):
    cx=d.cx
    children=cx.avp(266,vendor,integer=True)+cx.avp(629,list_id,VENDOR,True)+cx.avp(630,feature_list,VENDOR,True)
    return d.generate_vendor_avp(628,'c0' if mandatory else '80',VENDOR,children)


def failed_codes(d,avps):
    return [(child['avp_code'],child.get('vendor_id') or 0) for child in d.cx.one(avps,279)['sub_avps']]


@pytest.mark.parametrize('bit',[0,1,2,3])
def test_required_feature_is_answered_with_feature_unsupported(lab,bit):
    d,_=lab;before=snapshot(d)
    avps,_=request(d,300,extra=features(d,1<<bit));assert result(d,avps)==('experimental',5011)
    assert not d.cx.values(avps,628,VENDOR)  # this HSS supports no features
    assert snapshot(d)==before


def test_offered_feature_without_m_bit_is_ignored(lab):
    d,_=lab
    avps,_=request(d,300,extra=features(d,0b1111,mandatory=False));assert result(d,avps)==('experimental',2001)
    assert not d.cx.values(avps,628,VENDOR)


def test_supported_features_without_any_feature_is_accepted(lab):
    d,_=lab
    avps,_=request(d,300,extra=features(d,0));assert result(d,avps)==('experimental',2001)
    avps,_=mar(d);assert result(d,avps)==('base',2001)
    assert not d.cx.values(avps,628,VENDOR)


def test_supported_features_without_feature_list_is_missing_avp(lab):
    d,_=lab;cx=d.cx
    broken=d.generate_vendor_avp(628,'c0',VENDOR,cx.avp(266,VENDOR,integer=True)+cx.avp(629,1,VENDOR,True))
    avps,_=request(d,300,extra=broken);assert result(d,avps)==('base',5005)


@pytest.mark.parametrize('command',[300,302,303,301])
def test_unknown_mandatory_avp_is_avp_unsupported_with_failed_avp(lab,command):
    d,_=lab;before=snapshot(d);unknown=d.generate_vendor_avp(9999,'c0',VENDOR,'00000001')
    if command==301:avps,_=sar(d,1,extra=unknown)
    elif command==302:avps,_=request(d,302,private=None,extra=unknown)  # no User-Name in LIR
    else:avps,_=request(d,command,extra=unknown)
    assert result(d,avps)==('base',5001)
    assert failed_codes(d,avps)==[(9999,VENDOR)]
    assert snapshot(d)==before


def test_unknown_avp_without_m_bit_is_ignored(lab):
    d,_=lab
    avps,_=request(d,300,extra=d.generate_vendor_avp(9999,'80',VENDOR,'00000001')+d.generate_avp(9998,'00','00000002'))
    assert result(d,avps)==('experimental',2001)


def test_avp_of_another_command_is_unknown_there(lab):
    # Server-Assignment-Type (614) belongs to SAR, not to UAR.
    d,_=lab
    avps,_=request(d,300,extra=d.cx.avp(614,1,VENDOR,True));assert result(d,avps)==('base',5001)
    assert failed_codes(d,avps)==[(614,VENDOR)]
