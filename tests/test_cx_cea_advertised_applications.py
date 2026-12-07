# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RFC 6733 5.3: the CER/CEA must advertise only the applications this node
actually answers. hss.enabled_diameter_applications already rejects commands
for other applications; the capabilities answer must not keep claiming support
for them, or a peer routes requests the HSS then refuses."""
import pytest
import diameter as DiameterLib
from logtool import LogTool
from nucleosdm_config import config
from test_Diameter import Diameter_Tests

pytestmark = pytest.mark.usefixtures("create_test_db")

CX, S6A, S13, SLH, SH, RX, GX = 16777216, 16777251, 16777252, 16777291, 16777217, 16777236, 16777238


def vsai(application):
    # The 8-hex application id as it appears inside a Vendor-Specific-Application-Id.
    return ('000001024000000c' + format(application, 'x').zfill(8)).lower()


def cea(enabled):
    inst = DiameterLib.Diameter(LogTool(config), 'OriginHost', 'OriginRealm', 'UnitTest', '001', '001')
    inst.enabledDiameterApplications = enabled
    packet_vars, avps = inst.decode_diameter_packet(Diameter_Tests.Diameter_CER)
    return inst.Answer_257(packet_vars, avps).lower()


def test_cea_advertises_only_enabled_applications():
    answer = cea({CX})
    assert vsai(CX) in answer                                   # Cx is served and advertised
    for off in (S6A, S13, SLH, SH, RX, GX):
        assert vsai(off) not in answer                          # the rest are neither served nor advertised
    assert '000000' + format(10, 'x').zfill(2) in answer        # base Diameter app still present


def test_cea_advertises_all_when_unset():
    answer = cea(None)                                          # None = legacy, advertise everything
    for application in (S6A, CX, S13, SLH, SH, RX, GX):
        assert vsai(application) in answer
