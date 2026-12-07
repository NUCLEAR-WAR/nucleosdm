# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
# TS 23.003 13.4B (derived per 13.3) / TS 24.229: the barred Temporary Public
# User Identity (sip:<IMSI>@home-domain) is provisioned only for a USIM-only IMS
# registration - one with the IMSI-derived default IMPI, where the UE registers
# with the temporary IMPU and learns its real IMPUs from the 200 OK. It is
# derived from the IMSI, never from the IMPI. A subscriber with an explicit
# Private Identity (ISIM, or an AKA/Digest line that registers with its number)
# has none. 13.4B derivation is defined only for a real IMSI, so an AKA default
# IMPI with a malformed IMSI is rejected rather than used to fabricate one.
import pytest
from cx_provisioning import CxProvisioning
from test_cx_registration import lab,REALM,digits
from test_cx_api_provisioning import bundle
from nucleosdm_config import config

def test_usim_only_aka_gets_imsi_derived_barred_temporary_impu(lab):
    d,_=lab;svc=CxProvisioning(d.database,config);payload=bundle(d,'aka')  # default IMPI
    imsi=payload['subscriber']['imsi']
    profile=svc.create_service(payload)['ims_subscriber']['cx']
    temp='sip:'+imsi+'@'+REALM
    publics={x['identity']:x for x in profile['public_identities']}
    assert temp in publics and publics[temp]['barred'] is True
    assert imsi+'@'+REALM in profile['private_identities']

def test_aka_with_explicit_impi_registers_with_its_number_and_has_no_temporary_impu(lab):
    # ISIM / number-registering AKA: From/To is the telephone number (an
    # explicit, non-barred IMPU); the explicit IMPI is only the auth name.
    d,_=lab;svc=CxProvisioning(d.database,config);payload=bundle(d,'aka')
    imsi=payload['subscriber']['imsi'];number=payload['subscriber']['msisdn']
    impi='isimuser'+digits(6)+'@'+REALM
    payload['ims_subscriber']['cx']['private_identity']=impi
    profile=svc.create_service(payload)['ims_subscriber']['cx']
    publics={x['identity']:x for x in profile['public_identities']}
    assert impi in profile['private_identities']                     # IMPI stays private
    assert 'sip:'+impi not in publics                                # never a public identity
    assert 'sip:'+imsi+'@'+REALM not in publics                      # no 13.4 temporary IMPU
    assert publics['sip:+'+number+'@'+REALM]['barred'] is False      # registers with its number
    assert profile['provisioning']['bar_private_impu'] is False

def test_sip_digest_fixed_line_has_no_temporary_impu(lab):
    d,_=lab;svc=CxProvisioning(d.database,config);payload=bundle(d,'sip_digest')
    key=payload['subscriber']['imsi']
    profile=svc.create_service(payload)['ims_subscriber']['cx']
    publics={x['identity'] for x in profile['public_identities']}
    assert 'sip:'+key+'@'+REALM not in publics
    assert profile['provisioning']['bar_private_impu'] is False

def test_aka_default_impi_with_malformed_imsi_is_rejected_not_derived(lab):
    # 13.4B derives from a real IMSI (TS 23.003 2.2: 6-15 digits). An AKA
    # subscriber with the default IMPI and a malformed IMSI (here 16 digits)
    # must be rejected, never used to fabricate a temporary IMPU. A genuine
    # non-IMSI AKA identity is served by provisioning an explicit private_identity.
    d,_=lab;svc=CxProvisioning(d.database,config);payload=bundle(d,'aka')
    bad=digits(16)
    payload['auc']['imsi']=payload['subscriber']['imsi']=payload['ims_subscriber']['imsi']=bad
    with pytest.raises(ValueError,match='IMSI'):svc.create_service(payload)
