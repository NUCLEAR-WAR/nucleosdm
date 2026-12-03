# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from types import SimpleNamespace
from lib.cx_outbound_transactions import await_correlated_answer

def packet(request, end_to_end=456):
    # An RTA carries Result-Code 2001; the RTR itself carries no AVPs here.
    avps = b'' if request else (268).to_bytes(4, 'big') + bytes([0x40]) + (12).to_bytes(3, 'big') + (2001).to_bytes(4, 'big')
    return (bytes([1]) + (20 + len(avps)).to_bytes(3, 'big') + bytes([0x80 if request else 0]) +
            (304).to_bytes(3, 'big') + (16777216).to_bytes(4, 'big') +
            (123).to_bytes(4, 'big') + end_to_end.to_bytes(4, 'big') + avps).hex()

PEER = {'Hostname': 'scscf', 'Connected': True, 'IpAddress': '10.0.0.1', 'Port': 3868}

class Redis:
    def __init__(self, answer): self.answer = answer
    def getList(self, **kwargs):
        return [json.dumps({'SenderIp':'10.0.0.1','SenderPort':3868,'InboundHex':self.answer})]
    # Connected-peer registry read by cx_outbound_peer.resolve_peer.
    def getAllHashData(self, **kwargs): return {'scscf': json.dumps(PEER)}

class Diameter:
    hostname = 'hss'
    diameterPeerKey = 'diameterPeers'
    def __init__(self, answer): self.redisMessaging = Redis(answer)
    def getPeerByHostname(self, hostname): return SimpleNamespace(**PEER)
    def sendDiameterRequest(self, **kwargs): return packet(True)

def test_matching_rta():
    answer = await_correlated_answer(Diameter(packet(False)), 'RTR', 'scscf', timeout=.1)
    assert answer['status'] == 'success' and answer['result']['result_code'] == 2001

def test_wrong_rta_times_out():
    wrong = packet(False, end_to_end=457)  # another transaction's End-to-End-Identifier
    assert await_correlated_answer(Diameter(wrong), 'RTR', 'scscf', timeout=.02, poll_interval=.005)['status'] == 'timeout'
