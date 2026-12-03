# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AVP decoding: vendor flag with other flag bits, and string AVPs that look like AVPs."""
from test_cx_registration import lab


def test_vendor_id_is_read_when_p_flag_is_set_too(lab):
    d, _ = lab
    value = b'sip:a@b'
    # Public-Identity (601), flags V+M+P (0xe0), length 12 + 7, one byte of padding.
    encoded = '00000259' + 'e0' + '000013' + '000028af' + value.hex() + '00'
    avps = d.decodeAvpPacket(encoded)
    assert len(avps) == 1
    assert avps[0]['avp_code'] == 601 and avps[0]['vendor_id'] == 10415
    assert bytes.fromhex(avps[0]['misc_data']) == value


def test_user_name_that_looks_like_an_avp_stays_a_string(lab):
    d, _ = lab
    inner = d.generate_avp(264, 40, b'abcd'.hex())
    avps = d.decodeAvpPacket(d.generate_avp(1, 40, inner))
    assert len(avps) == 1
    assert avps[0]['avp_code'] == 1 and avps[0]['misc_data'] == inner and avps[0]['sub_avps'] == []


def test_grouped_avp_is_still_decoded(lab):
    d, _ = lab
    child = d.generate_vendor_avp(608, 'c0', 10415, b'SIP Digest'.hex())
    avps = d.decodeAvpPacket(d.generate_vendor_avp(612, 'c0', 10415, child))
    assert len(avps) == 1 and avps[0]['avp_code'] == 612
    assert [bytes.fromhex(x).decode() for x in d.get_avp_data(avps, 608)] == ['SIP Digest']
