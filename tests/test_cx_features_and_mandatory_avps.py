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


def listed(d,avps):
    """Feature bits of the answer's Supported-Features (vendor 10415, list 1),
    which never carries the M-bit (TS 29.229 7.2.1)."""
    items=d.cx.values(avps,628,VENDOR)
    assert len(items)==1 and not int(items[0]['avp_flags'],16)&0x40
    return d.cx.offered_features(avps)


@pytest.mark.parametrize('bit',[0,3])
def test_required_feature_is_answered_with_feature_unsupported(lab,bit):
    d,_=lab;before=snapshot(d)
    avps,_=request(d,300,extra=features(d,1<<bit));assert result(d,avps)==('experimental',5011)
    assert listed(d,avps)==0b110  # the answer still lists what the HSS supports: AliasInd, IMSRestorationInd
    assert snapshot(d)==before


def test_required_alias_ind_is_supported(lab):
    d,_=lab
    avps,_=request(d,300,extra=features(d,0b10));assert result(d,avps)==('experimental',2001)
    assert listed(d,avps)==0b110


def test_offered_feature_without_m_bit_is_ignored(lab):
    d,_=lab
    avps,_=request(d,300,extra=features(d,0b1111,mandatory=False));assert result(d,avps)==('experimental',2001)
    assert listed(d,avps)==0b110


def test_supported_features_without_any_feature_is_accepted(lab):
    d,_=lab
    avps,_=request(d,300,extra=features(d,0));assert result(d,avps)==('experimental',2001)
    avps,_=mar(d);assert result(d,avps)==('base',2001)
    # Without Supported-Features in the request the answer lists them all.
    assert listed(d,avps)==0b110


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


def alias_ids(d,avps):
    import xml.etree.ElementTree as ET
    root=ET.fromstring(bytes.fromhex(d.cx.one(avps,606,VENDOR)['misc_data']).decode())
    return {p.findtext('Identity'):p.findtext('Extension/Extension/AliasIdentityGroupID')
            for p in root.iter('PublicIdentity')}


def test_alias_ind_adds_an_alias_group_to_every_public_identity(lab):
    """TS 29.228 7.7: with AliasInd every Public User Identity has an
    AliasIdentityGroupID; identities sharing a service profile are aliases."""
    d,_=lab
    avps,_=mar(d);assert result(d,avps)==('base',2001)
    avps,_=sar(d,1,extra=features(d,0b10));assert result(d,avps)==('base',2001)
    groups=alias_ids(d,avps)
    assert groups and all(groups.values()) and len(set(groups.values()))==1
    assert snapshot(d)['groups']['voice']['alias_ind'] is True


def test_without_alias_ind_no_alias_group_is_sent(lab):
    d,_=lab
    avps,_=mar(d);assert result(d,avps)==('base',2001)
    avps,_=sar(d,1);assert result(d,avps)==('base',2001)
    assert set(alias_ids(d,avps).values())=={None}
    assert snapshot(d)['groups']['voice']['alias_ind'] is False


def test_alias_group_element_order_follows_annex_a(lab):
    import xml.etree.ElementTree as ET
    root=ET.fromstring('<IMSSubscription><ServiceProfile><PublicIdentity><BarringIndication>0</BarringIndication>'
        '<Identity>sip:a@x</Identity><Extension><IdentityType>0</IdentityType><Extension><DisplayName>A</DisplayName>'
        '<Extension><WildcardedIMPU>sip:!.*!@x</WildcardedIMPU></Extension></Extension></Extension></PublicIdentity>'
        '</ServiceProfile><ServiceProfile><PublicIdentity><Identity>sip:b@x</Identity></PublicIdentity></ServiceProfile>'
        '</IMSSubscription>')
    lab[0].cx.repo.alias_groups(root,'voice')
    first,second=root.findall('ServiceProfile')
    inner=first.find('PublicIdentity/Extension/Extension')
    assert [e.tag for e in inner]==['DisplayName','AliasIdentityGroupID','Extension']
    assert inner.findtext('AliasIdentityGroupID')=='voice-1'
    assert [e.tag for e in second.find('PublicIdentity')]==['Identity','Extension']
    assert second.findtext('PublicIdentity/Extension/Extension/AliasIdentityGroupID')=='voice-2'


def test_missing_private_id_is_inserted_first(lab):
    """B6: TS 29.228 Annex A orders PrivateID before ServiceProfile."""
    import xml.etree.ElementTree as ET
    d,_=lab
    repo=d.cx.repo
    original=repo.xml
    def without_private(record):
        root=original(record)
        for element in root.findall('PrivateID'):root.remove(element)
        return root
    repo.xml=without_private
    avps,_=mar(d);assert result(d,avps)==('base',2001)
    avps,_=sar(d,1);assert result(d,avps)==('base',2001)
    root=ET.fromstring(bytes.fromhex(d.cx.one(avps,606,VENDOR)['misc_data']).decode())
    assert root[0].tag=='PrivateID' and root[0].text


def test_template_alias_groups_are_not_sent_without_alias_ind(lab):
    """default_ifc.xml carries AliasIdentityGroupID 1; without AliasInd none is sent."""
    import xml.etree.ElementTree as ET
    root=ET.fromstring('<IMSSubscription><ServiceProfile><PublicIdentity><Identity>sip:a@x</Identity>'
        '<Extension><IdentityType>0</IdentityType><Extension><AliasIdentityGroupID>1</AliasIdentityGroupID>'
        '</Extension></Extension></PublicIdentity><PublicIdentity><Identity>sip:b@x</Identity><Extension><Extension>'
        '<AliasIdentityGroupID>1</AliasIdentityGroupID></Extension></Extension></PublicIdentity></ServiceProfile>'
        '</IMSSubscription>')
    lab[0].cx.repo.strip_alias_groups(root)
    first,second=root.iter('PublicIdentity')
    assert [e.tag for e in first.find('Extension')]==['IdentityType']
    assert [e.tag for e in second]==['Identity']
