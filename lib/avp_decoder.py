# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Diameter AVP decoding (RFC 6733 4.1, 4.4) for diameter.py and diameterAsync.py.

Every AVP keeps the shape callers already use: avp_code, avp_flags (two hex
digits), avp_length, vendor_id (int, or '' without the V-bit), misc_data (hex
payload; '' for a Grouped AVP) and sub_avps (all descendants of a Grouped AVP,
flat, in wire order). New: children, the direct sub-AVPs only, so that nested
groups keep their structure.

An AVP is decoded as Grouped when its code is a known Grouped AVP. For codes
not in the tables it is Grouped only if the whole payload parses as a
complete, exactly padded AVP list; known string and octet AVPs never are.
There is no limit on the number of AVPs; the nesting depth is limited.
"""

MAX_DEPTH = 16

# Grouped AVPs: RFC 6733, RFC 4006 (Credit-Control) and RFC 7683 (overload).
GROUPED_BASE = frozenset((260, 279, 284, 297, 413, 423, 430, 431, 434, 437, 440, 443, 445, 446, 456, 458,
                          621, 623))
# 3GPP (vendor 10415) Grouped AVPs of Cx/Dx (TS 29.229), Sh (TS 29.329), S6a/S6d
# (TS 29.272), Gx (TS 29.212) and Rx (TS 29.214) that NucleoSDM handles.
GROUPED_3GPP = frozenset((
    603, 612, 615, 618, 628, 632, 635, 639, 642, 647, 651,                            # Cx
    700, 708,                                                                           # Sh
    1400, 1401, 1408, 1409, 1413, 1414, 1415, 1416, 1423, 1429, 1430, 1431, 1432,       # S6a
    1436, 1437, 1440, 1446, 1447, 1450, 1452, 1453, 1455, 1458, 1459, 1460, 1461, 1462,
    1468, 1469, 1474, 1475, 1476, 1477, 1478, 1481, 1486, 1487, 1489, 1490, 1492,
    1001, 1002, 1003, 1004, 1006, 1016, 1018, 1021, 1022, 1028, 1034, 1038, 1040,      # Gx
    1041, 1043, 1044, 1048, 1050, 1053, 1054, 1056, 1058, 1060, 1061, 1066,
    505, 517, 518, 519, 528, 540, 547, 549, 550,                                        # Rx
))
# String and opaque AVPs that may look like an encoded AVP by chance.
NEVER_GROUPED_BASE = frozenset((1, 33, 263, 264, 280, 283, 293, 296))
NEVER_GROUPED_3GPP = frozenset((600, 601, 602, 606, 608, 609, 610, 611, 617, 619, 620, 621, 622, 625, 626, 634,
                                640, 641, 702))


def _header(data, pos):
    if len(data) - pos < 16:
        raise ValueError('Truncated AVP header')
    code = int(data[pos:pos + 8], 16)
    flags = data[pos + 8:pos + 10]
    length = int(data[pos + 10:pos + 16], 16)
    vendor_bit = int(flags, 16) & 0x80
    header = 24 if vendor_bit else 16
    if length * 2 < header or pos + length * 2 > len(data):
        raise ValueError('Invalid AVP length')
    vendor = int(data[pos + 16:pos + 24], 16) if vendor_bit else ''
    return code, flags, length, vendor, data[pos + header:pos + length * 2]


def parses_exactly(payload):
    """True if payload is one or more complete AVPs with correct padding."""
    if len(payload) < 16 or len(payload) % 8:
        return False
    pos = 0
    try:
        while pos < len(payload):
            _, flags, length, _, _ = _header(payload, pos)
            if int(flags, 16) & 0x1f:
                return False
            pos += ((length + 3) & ~3) * 2
    except ValueError:
        return False
    return pos == len(payload)


def is_grouped(code, vendor, payload):
    vendor = vendor or 0
    if (vendor == 0 and code in GROUPED_BASE) or (vendor == 10415 and code in GROUPED_3GPP):
        return True
    if (vendor == 0 and code in NEVER_GROUPED_BASE) or (vendor == 10415 and code in NEVER_GROUPED_3GPP):
        return False
    return parses_exactly(payload)


def decode_avps(data, depth=0, *, strict=False):
    """Decode a hex string of AVPs. A malformed AVP ends the list; with
    strict=True it raises ValueError instead."""
    avps = []
    pos = 0
    while len(data) - pos >= 16:
        try:
            code, flags, length, vendor, payload = _header(data, pos)
        except ValueError:
            if strict:
                raise
            break
        avp = {'avp_code': code, 'avp_flags': flags, 'avp_length': length, 'vendor_id': vendor,
               'misc_data': payload, 'sub_avps': [], 'children': []}
        if depth < MAX_DEPTH and is_grouped(code, vendor, payload):
            try:
                children = decode_avps(payload, depth + 1, strict=True)
            except ValueError:
                children = None  # a known Grouped AVP with a broken payload stays octets
            if children is not None:
                avp['misc_data'] = ''
                avp['children'] = children
                for child in children:
                    avp['sub_avps'].append(child)
                    avp['sub_avps'].extend(child['sub_avps'])
        avps.append(avp)
        pos += ((length + 3) & ~3) * 2
    return avps
