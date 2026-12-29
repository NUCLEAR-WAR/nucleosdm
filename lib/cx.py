# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cx UAR/MAR/SAR/LIR procedures for provisioned distinct IMS user identities.

Procedure baseline: TS 29.228/29.229 V18.0.0. Provisioning, authentication
pending and successful registration are separate states. S-CSCF restoration
(TS 23.380 clause 4) is supported: the S-CSCF backs up path and contact of a
registration here and gets them back after it has lost its data. Optional
wildcarded public user identity, NASS/GIBA and WebRTC features are not
advertised by this module. Public Service Identities (distinct and wildcarded)
hosted directly at an AS are answered in LIR (TS 29.228 6.1.4.1 step 2); they
need no Supported-Features.
"""
from copy import deepcopy
import hashlib
import hmac
import json
import traceback
from datetime import datetime,timezone
from sqlalchemy import select,update
from database_retry import repeat_on_deadlock
from cx_repository import CxRepository,CxError,public_key,private_key
from milenage import Milenage

CX_APP=16777216

def _sip_uri_parts(uri):
    scheme,sep,rest=uri.partition(':')
    if not sep or scheme.lower() not in ('sip','sips'):raise ValueError('not a SIP URI')
    rest,_,headers=rest.partition('?')
    hostpart,*parameters=rest.split(';')
    user,at,hostport=hostpart.rpartition('@')
    if hostport.startswith('['):
        host,_,port=hostport.partition(']');host+=']';port=port[1:] if port.startswith(':') else ''
    else:host,_,port=hostport.partition(':')
    if not host:raise ValueError('SIP URI without host')
    values={}
    for parameter in parameters:
        name,_,value=parameter.partition('=')
        values[name.lower()]=value.lower()
    return scheme.lower(),user if at else None,host.lower(),port,values,headers

def sip_uri_equal(first,second):
    """S-CSCF names are compared as SIP URIs (TS 29.228 clause 6, RFC 3261 19.1.4)."""
    if first is None or second is None:return first is second
    if first==second:return True
    try:a=_sip_uri_parts(first);b=_sip_uri_parts(second)
    except (ValueError,AttributeError):return False
    # Scheme and host are case-insensitive, the user part is not. A port or
    # header that only one URI has makes them different.
    if a[:4]!=b[:4] or a[5]!=b[5]:return False
    for name in set(a[4])|set(b[4]):
        if name in a[4] and name in b[4]:
            if a[4][name]!=b[4][name]:return False
        elif name in ('transport','user','ttl','method','maddr'):return False
    return True
VENDOR=10415

# AVPs of the Cx request ABNFs (TS 29.229 V19.1.0 6.1.1, 6.1.3, 6.1.5, 6.1.7).
# Anything else falls under *[ AVP ]: ignored without the M-bit, answered with
# DIAMETER_AVP_UNSUPPORTED when the M-bit is set (RFC 6733 4.1, 7.1.5).
_COMMON=frozenset({(263,0),(301,0),(260,0),(277,0),(264,0),(296,0),(293,0),(283,0),
    (621,0),(628,VENDOR),(284,0),(282,0)})
REQUEST_AVPS={
    300:_COMMON|{(1,0),(601,VENDOR),(600,VENDOR),(623,VENDOR),(637,VENDOR)},
    301:_COMMON|{(1,0),(601,VENDOR),(634,VENDOR),(602,VENDOR),(614,VENDOR),(624,VENDOR),
                 (639,VENDOR),(648,VENDOR),(650,VENDOR),(655,VENDOR),(664,VENDOR)},
    302:_COMMON|{(633,VENDOR),(601,VENDOR),(623,VENDOR),(650,VENDOR)},
    303:_COMMON|{(1,0),(601,VENDOR),(612,VENDOR),(607,VENDOR),(602,VENDOR)},
}
# Cx features this HSS supports, by (Vendor-Id, Feature-List-ID).
# TS 29.229 7.2.1 Table 7.2.1.1-1, Feature-List-ID 1: SiFC (bit 0),
# AliasInd (bit 1), IMSRestorationInd (bit 2), P-CSCF-Restoration-mechanism
# (bit 3). Supported: AliasInd and IMSRestorationInd.
ALIAS_IND=1<<1
RESTORATION_IND=1<<2
SUPPORTED_FEATURES={(VENDOR,1):ALIAS_IND|RESTORATION_IND}
# The features a request of this HSS needs (PPR with alias groups)
REQUIRED_FEATURES={(VENDOR,1):ALIAS_IND}

class CxService:
    def __init__(self,diameter,config):
        self.d=diameter;self.repo=CxRepository(diameter.database,config)
        self.settings=config.get('hss',{}).get('cx',{})

    @staticmethod
    def values(avps,code,vendor=0):
        return [a for a in avps if a['avp_code']==code and (a.get('vendor_id') or 0)==vendor]

    def one(self,avps,code,vendor=0,required=True):
        found=self.values(avps,code,vendor)
        if not found:
            if required:raise CxError(5005,False,(code,vendor,''))
            return None
        if len(found)>1:raise CxError(5009,False,(code,vendor,found[-1].get('misc_data','')))
        return found[0]

    def text(self,avps,code,vendor=0,required=True):
        a=self.one(avps,code,vendor,required)
        if a is None:return None
        try:
            data=bytes.fromhex(a['misc_data']).decode('utf-8')
            if not data:raise ValueError()
            return data
        except (ValueError,TypeError,UnicodeError):raise CxError(5004,False,(code,vendor,a.get('misc_data','')))

    def integer(self,avps,code,vendor=VENDOR,default=None):
        a=self.one(avps,code,vendor,required=default is None)
        if a is None:return default
        try:
            data=bytes.fromhex(a['misc_data'])
            if len(data)!=4:raise ValueError()
            return int.from_bytes(data,'big')
        except (ValueError,TypeError):raise CxError(5004,False,(code,vendor,a.get('misc_data','')))

    def avp(self,code,value,vendor=0,integer=False):
        data=f'{value:08x}' if integer else bytes(value).hex() if isinstance(value,(bytes,bytearray,memoryview)) else str(value).encode().hex()
        return self.d.generate_vendor_avp(code,'c0',vendor,data) if vendor else self.d.generate_avp(code,'40',data)

    def grouped(self,code,payload,vendor=VENDOR):
        return self.d.generate_vendor_avp(code,'c0',vendor,payload) if vendor else self.d.generate_avp(code,'40',payload)

    def server(self,name):return self.avp(602,name,VENDOR)

    def capabilities(self):
        caps=self.settings.get('server_capabilities',{})
        children=''.join(self.avp(604,int(x),VENDOR,True) for x in caps.get('mandatory',[]))
        children+=''.join(self.avp(605,int(x),VENDOR,True) for x in caps.get('optional',[]))
        from service_discovery import hostname
        candidates=caps.get('server_names',self.repo.config.get('hss',{}).get('scscf_pool',[])) or []
        if not isinstance(candidates,list):raise ValueError('S-CSCF candidates must be a list')
        names=[]
        for candidate in candidates:
            if not isinstance(candidate,str):raise ValueError('S-CSCF candidate must be a DNS name')
            scheme='sips' if candidate.startswith('sips:') else 'sip'
            domain=candidate[len(scheme)+1:] if candidate.startswith(scheme+':') else candidate
            names.append(scheme+':'+hostname(domain))
        # These are candidates nested inside Server-Capabilities, not assignments.
        children+=''.join(self.server(name) for name in dict.fromkeys(names))
        return self.grouped(603,children) if children else ''

    @staticmethod
    def mandatory(avp):
        return bool(int(avp.get('avp_flags') or '0',16)&0x40)

    def encode_received(self,avp):
        """An AVP as received, for Failed-AVP. Grouped AVPs are rebuilt from
        their decoded children."""
        # Direct children only: sub_avps also holds the grandchildren, flat.
        data=avp.get('misc_data') or ''.join(self.encode_received(child) for child in avp.get('children',avp.get('sub_avps',[])))
        vendor=avp.get('vendor_id') or 0
        flags=avp.get('avp_flags') or ('c0' if vendor else '40')
        return self.d.generate_vendor_avp(avp['avp_code'],flags,vendor,data) if vendor else self.d.generate_avp(avp['avp_code'],flags,data)

    def check_avps(self,command,avps):
        """RFC 6733 7.1.5: an unknown AVP with the M-bit set is answered with
        DIAMETER_AVP_UNSUPPORTED and the AVP in Failed-AVP."""
        known=REQUEST_AVPS[command]
        for avp in avps:
            if (avp['avp_code'],avp.get('vendor_id') or 0) not in known and self.mandatory(avp):
                raise CxError(5001,False,raw_failed=self.encode_received(avp),reason=f'unsupported_mandatory_avp_{avp["avp_code"]}')

    def check_features(self,avps):
        """TS 29.229 7.2.1. A Supported-Features AVP with the M-bit names
        features required for the request; one this HSS does not support gives
        DIAMETER_ERROR_FEATURE_UNSUPPORTED. Without the M-bit it is offered
        only and ignored. Every answer lists the supported features."""
        for item in self.values(avps,628,VENDOR):
            children=item.get('sub_avps',[])
            vendor=self.one(children,266,0)
            identifier=self.one(children,629,VENDOR);features=self.one(children,630,VENDOR)
            try:
                vendor=int(vendor['misc_data'],16);identifier=int(identifier['misc_data'],16);features=int(features['misc_data'],16)
                if not 0<=features<2**32:raise ValueError()
            except (ValueError,TypeError,KeyError):raise CxError(5004,False,raw_failed=self.encode_received(item))
            if self.mandatory(item) and features&~SUPPORTED_FEATURES.get((vendor,identifier),0):
                raise CxError(5011,reason='required_feature_unsupported')

    def offered_features(self,avps,vendor=VENDOR,identifier=1):
        """Feature bits the peer lists in its Supported-Features AVPs for
        (vendor, Feature-List-ID), with or without the M-bit."""
        bits=0
        for item in self.values(avps,628,VENDOR):
            children=item.get('sub_avps',[])
            try:
                if (int(self.one(children,266,0)['misc_data'],16)==vendor and
                        int(self.one(children,629,VENDOR)['misc_data'],16)==identifier):
                    bits|=int(self.one(children,630,VENDOR)['misc_data'],16)
            except (CxError,ValueError,TypeError,KeyError):continue
        return bits

    def supported_features(self,mandatory=False):
        """TS 29.229 7.2.1: every answer lists the complete set of supported
        features, without the M-bit; a request lists the features it needs,
        with the M-bit."""
        result=''
        for (vendor,identifier),bits in sorted((REQUIRED_FEATURES if mandatory else SUPPORTED_FEATURES).items()):
            children=(self.d.generate_avp(266,'40',f'{vendor:08x}')+
                      self.d.generate_vendor_avp(629,'80',VENDOR,f'{identifier:08x}')+
                      self.d.generate_vendor_avp(630,'80',VENDOR,f'{bits:08x}'))
            result+=self.d.generate_vendor_avp(628,'c0' if mandatory else '80',VENDOR,children)
        return result

    def answer(self,packet,avps,code,payload='',experimental=False,failed=None,raw_failed=None):
        sid=self.values(avps,263)
        result=self.d.generate_avp(263,'40',sid[0]['misc_data']) if sid else ''
        result+=self.d.generate_avp(264,'40',self.d.OriginHost)+self.d.generate_avp(296,'40',self.d.OriginRealm)
        result+=self.avp(277,1,integer=True)
        result+=self.grouped(260,self.avp(266,VENDOR,integer=True)+self.avp(258,CX_APP,integer=True),vendor=0)
        if experimental:result+=self.grouped(297,self.avp(266,VENDOR,integer=True)+self.avp(298,code,integer=True),vendor=0)
        else:result+=self.avp(268,code,integer=True)
        result+=payload
        result+=self.supported_features()
        if raw_failed:result+=self.grouped(279,raw_failed,vendor=0)
        elif failed:
            avp_code,vendor,data=failed
            if not data and avp_code in (277,607,614,623,624,633,637):data='00000000'
            child=self.d.generate_vendor_avp(avp_code,'c0',vendor,data) if vendor else self.d.generate_avp(avp_code,'40',data)
            result+=self.grouped(279,child,vendor=0)
        for proxy in self.values(avps,284):
            children=''.join(self.d.generate_avp(a['avp_code'],a['avp_flags'],a['misc_data']) for a in proxy.get('children',proxy.get('sub_avps',[])))
            result+=self.grouped(284,children,vendor=0)
        return self.d.generate_diameter_packet('01','40',packet['command_code'],CX_APP,
            packet['hop-by-hop-identifier'],packet['end-to-end-identifier'],result)

    def handle(self,packet,avps):
        try:
            self.text(avps,263);self.text(avps,264);self.text(avps,296);self.text(avps,283)
            self.one(avps,260)
            if self.integer(avps,277,vendor=0)!=1:raise CxError(5004,False,(277,0,self.one(avps,277)['misc_data']))
            method={300:self.uar,301:self.sar,302:self.lir,303:self.mar}[packet['command_code']]
            self.check_avps(packet['command_code'],avps);self.check_features(avps)
            # A deadlock rolls the whole transaction back: nothing is stored yet.
            code,payload,experimental=repeat_on_deadlock(lambda:method(avps))
            return self.answer(packet,avps,code,payload,experimental)
        except CxError as error:
            if error.reason:
                self.d.logTool.log(service='HSS',level='warning',
                    message=f'Cx {packet["command_code"]} rejected: {error.reason}; result={error.code}; experimental={error.experimental}',
                    redisClient=self.d.redisMessaging)
            return self.answer(packet,avps,error.code,self.server(error.server_name) if error.server_name else '',error.experimental,error.failed_avp,error.raw_failed)
        except Exception as error:
            # Backend/profile failures never become success or mutate partial state.
            self.d.logTool.log(service='HSS',level='error',message=f'Cx {packet["command_code"]} failed ({type(error).__name__}): {error}; traceback={traceback.format_exc()}',redisClient=self.d.redisMessaging)
            return self.answer(packet,avps,5012)

    def authorize(self,profile,c,visited=None,emergency=False,registration=True):
        if emergency:return
        # only a registration depends on the subscriber
        if registration and profile['details']:
            if not profile['details']['subscriber'] or not profile['details']['enabled']:raise CxError(5003,False)
        elif registration:
            sub=c.execute(select(self.repo.sub).where(self.repo.sub.c.imsi==profile['record']['imsi'])).mappings().first()
            if not sub or not sub.get('enabled',True):raise CxError(5003,False)
        public=profile['public'];definition=profile['definition']
        if registration and not public.get('can_register',True):raise CxError(5003,False)
        if public['barred'] and not any(not p['barred'] for p in definition['public_identities'] if p['set_id']==public['set_id']):raise CxError(5003,False)
        if visited is not None:
            allowed=definition.get('visited_networks') or self.settings.get('visited_networks') or [definition['digest_realm']]
            # Visited-Network-Identifier is operator-coded OctetString; the lab
            # uses either the domain or its quoted P-Visited-Network-ID form.
            if visited not in allowed and not (visited.startswith('"') and visited.endswith('"') and visited[1:-1] in allowed):raise CxError(5004)

    def uar(self,avps):
        private=self.text(avps,1);public=self.text(avps,601,VENDOR);visited=self.text(avps,600,VENDOR)
        typ=self.integer(avps,623,default=0);flags=self.integer(avps,637,default=0)
        if typ not in (0,1,2):raise CxError(5004,False,(623,VENDOR,self.one(avps,623,VENDOR)['misc_data']))
        with self.repo.engine.connect() as c:
            profile=self.repo.resolve(public,private,c,canonical_private=True)
            if typ!=1:self.authorize(profile,c,visited,bool(flags&1))
            else:self.authorize(profile,c,emergency=bool(flags&1),registration=False)
            state=self.repo.resolved_state(profile,c)
        if typ==2:return 2001,self.capabilities(),False
        group=self.repo.group(state,profile['public']['set_id'])
        if typ==1:
            if state['scscf'] and (group['state'] in ('registered','unregistered') or profile['private'] in group['pending']):return 2001,self.server(state['scscf']),False
            raise CxError(5003)
        if state['scscf']:return 2002,self.server(state['scscf']),True
        return 2001,self.capabilities(),True

    def authentication_scheme(self,profile,requested):
        allowed=self.repo.authentication_schemes(profile)
        if requested in ('Unknown','unknown'):
            if 'SIP Digest' not in allowed:raise CxError(5006,reason='unknown_scheme_cannot_select_aka')
            return 'SIP Digest'
        if requested=='Digest-MD5' and self.settings.get('accept_legacy_digest_md5',False):requested='SIP Digest'
        if requested not in allowed or requested not in ('SIP Digest','Digest-AKAv1-MD5'):
            raise CxError(5006,reason='requested_authentication_scheme_mismatches_profile')
        return requested

    def mar(self,avps):
        private=self.text(avps,1);public=self.text(avps,601,VENDOR);server=self.text(avps,602,VENDOR)
        count=self.integer(avps,607)
        if count<1:raise CxError(5004,False,(607,VENDOR,self.one(avps,607,VENDOR)['misc_data']))
        item=self.one(avps,612,VENDOR);children=item.get('sub_avps',[]) or item.get('misc_data',[])
        if not isinstance(children,list):raise CxError(5004,False,(612,VENDOR,''))
        requested=self.text(children,608,VENDOR)
        token_avp=self.one(children,610,VENDOR,False)
        # Closed before the transaction below: that one has to read the state
        # after its lock, not as it was before.
        with self.repo.engine.connect() as c:
            profile=self.repo.resolve(public,private,c);canonical=profile.get('canonical_private') or profile['private']
            scheme=self.authentication_scheme(dict(profile,private=canonical),requested)
            # A lookup name (stored alias or derived from the public identity) is
            # not a private identity of the user (TS 29.228 6.3.1 steps 1 and 3). It
            # is accepted for the first SIP Digest challenge only and never selects
            # AKA: no vectors are generated and the SQN is not advanced.
            if profile.get('requested_private')!=canonical and scheme!='SIP Digest':
                raise CxError(5006,reason='lookup_name_cannot_select_aka')
            # The repository has resolved a lookup name to the real private
            # identity by the one lookup rule (CxRepository.lookup_target). The
            # S-CSCF indexes the MAA vector by the returned User-Name, so the
            # first challenge is keyed by that private identity.
            digest_username=canonical if scheme=='SIP Digest' else private
            if scheme=='SIP Digest':profile=dict(profile,private=canonical)
            self.authorize(profile,c)
        maximum=int(self.settings.get('max_auth_items',5))
        if maximum<1:raise ValueError('max_auth_items must be positive')
        count=min(count,maximum)
        if scheme=='SIP Digest':count=1  # TS 29.228 Table 6.3.4
        payload=self.avp(1,digest_username if scheme=='SIP Digest' else private)+self.avp(601,public,VENDOR);vectors=''
        with self.repo.transaction([profile['record']['ims_subscriber_id']]) as c:
            state=self.repo.state(profile,c);sub,auc=self.repo.credential(profile,c)
            if scheme=='SIP Digest':
                if token_avp:raise CxError(5004,False,(610,VENDOR,token_avp['misc_data']))
                realm=profile['definition']['digest_realm']
                # Authentication data belongs to the private identity (TS 29.228
                # 6.3). Its own H(A1) wins; the subscription's AuC secret is the
                # fallback for single-credential subscribers only.
                ha1=profile['definition'].get('digest_ha1',{}).get(digest_username)
                if ha1 is None:
                    if self.repo.shares_sim_credential(profile['definition'],digest_username):
                        raise CxError(5012,False,reason='digest_identity_without_own_secret_on_aka_subscription')
                    secret=auc['ki']
                    ha1=hashlib.md5(f'{digest_username}:{realm}:{secret}'.encode()).hexdigest()
                digest=self.grouped(635,self.avp(104,realm)+self.avp(111,'MD5')+self.avp(110,'auth')+self.avp(121,ha1))
                vectors=self.grouped(612,self.avp(608,'SIP Digest',VENDOR)+digest)
            else:
                key=bytes.fromhex(auc['ki']);opc=bytes.fromhex(auc['opc']);amf=bytes.fromhex(auc['amf'])
                if len(key)!=16 or len(opc)!=16 or len(amf)!=2:raise ValueError('Invalid provisioned AKA credentials')
                sqn=int(auc['sqn'] or 0)
                if token_avp:
                    token=bytes.fromhex(token_avp['misc_data'])
                    if len(token)!=30:raise CxError(5004,False,(610,VENDOR,token_avp['misc_data']))
                    if not sip_uri_equal(state['scscf'],server):raise CxError(5012,False)
                    sqn_ms,mac=Milenage(b'\0\0').generate_resync(token[16:],key,opc,token[:16])
                    if not hmac.compare_digest(mac,token[-8:]):raise CxError(4001,False)
                    # Never roll back SQN on an old valid AUTS replay.
                    sqn=max(sqn,sqn_ms+1)
                sqns,stored=self.sqn_plan(sqn,int(auc['sqn'] or 0),count)
                mcc,mnc=self.repo.network_codes()
                plmn=bytes.fromhex(self.d.EncodePLMN(mcc,mnc))
                crypto=Milenage(amf)
                for number,value in enumerate(sqns):
                    rand,xres,autn,ck,ik=crypto.generate_maa_vector(key,opc,value,plmn)
                    vectors+=self.grouped(612,self.avp(613,number,VENDOR,True)+self.avp(608,scheme,VENDOR)+
                        self.avp(609,rand+autn,VENDOR)+self.avp(610,xres,VENDOR)+self.avp(625,ck,VENDOR)+self.avp(626,ik,VENDOR))
                c.execute(update(self.repo.auc).where(self.repo.auc.c.auc_id==auc['auc_id']).values(sqn=stored))
            group=deepcopy(self.repo.group(state,profile['public']['set_id']))
            if not sip_uri_equal(state['scscf'],server):
                for current in state['groups'].values():current['known_private']=[]
                group['known_private']=[]
            if group['state']!='registered' or not sip_uri_equal(state['scscf'],server):
                if profile['private'] not in group['pending']:group['pending'].append(profile['private'])
            state['groups'][profile['public']['set_id']]=group
            state.update(scscf=server,realm=self.text(avps,296),peer=self.text(avps,264)+';'+bytes.fromhex(self.d.OriginHost).decode())
            self.repo.save(state,c,profile['record'])
        return 2001,payload+self.avp(607,count,VENDOR,True)+vectors,False

    CHARGING_FIELDS=(('primary_event_charging_function_name',619),('secondary_event_charging_function_name',620),
                     ('primary_charging_collection_function_name',621),('secondary_charging_collection_function_name',622))

    def charging_information(self,profile):
        """Charging-Information (TS 29.228 Table 6.1.2.2, TS 29.229 6.3.19): the
        charging function addresses of the subscription (cx definition
        'charging') or, else, of this HSS (hss.cx.charging). '' if none."""
        source=profile['definition'].get('charging') or self.settings.get('charging') or {}
        if not isinstance(source,dict):raise ValueError('charging must be a mapping')
        children=''.join(self.avp(code,str(source[name]),VENDOR) for name,code in self.CHARGING_FIELDS if source.get(name))
        if not children:return ''
        if not (source.get('primary_event_charging_function_name') or source.get('primary_charging_collection_function_name')):
            raise ValueError('Charging-Information needs a primary event or collection function')
        return self.grouped(618,children)

    def sqn_plan(self,start,stored,count):
        """SQNs for count IMS AKA vectors and the SQN stored afterwards.

        start is the stored SQN, raised after a verified resynchronisation.
        Without cx.sqn_index the vectors take start, start+1, ... as before.

        With cx.sqn_index (0..31) the vectors use the array scheme of TS 33.102
        Annex C: SQN = SEQ || IND with a 5-bit IND, IMS vectors with their own
        IND (C.3.4: per requesting node type). The AuC row is shared with the
        5G UDM, which reads the SQN without a lock, generates its vector with it
        and stores it advanced by one SEQ (and its UDR by up to one more) only
        afterwards. IMS vectors therefore start three SEQ above the stored one,
        so no IMS SQN can equal one the UDM is using at that moment, and the
        stored SQN ends one SEQ above the last IMS vector with the UDM's own IND
        bits kept, so its next vector is newer than all of them."""
        index=self.settings.get('sqn_index')
        if index is None:
            sqns=[start+number for number in range(count)];final=start+count
        else:
            if type(index) is not int or not 0<=index<32:raise ValueError('cx.sqn_index must be 0..31')
            base=(start>>5)+3
            sqns=[((base+number)<<5)|index for number in range(count)]
            final=((base+count)<<5)|(stored&31)
        if start<0 or final>0xffffffffffff:raise CxError(5012,False)
        return sqns,final

    def sar(self,avps):
        typ=self.integer(avps,614);available=self.integer(avps,624)
        if typ not in range(12):raise CxError(5007)
        if available not in (0,1):raise CxError(5004,False,(624,VENDOR,self.one(avps,624,VENDOR)['misc_data']))
        private=self.text(avps,1,required=False);server=self.text(avps,602,VENDOR)
        public_avps=self.values(avps,601,VENDOR)
        # TS 29.228 Table 6.1.2.1: exactly one Public Identity for every type
        # except the de-registration types 4, 5, 6, 7, 8 and 11, which may carry
        # several, or none when the Private Identity is present.
        if typ in (0,1,2,3,9,10) and len(public_avps)!=1:
            raise CxError(5009 if len(public_avps)>1 else 5005,False,(601,VENDOR,''))
        if typ in (1,2,9,10) and private is None:raise CxError(5005,False,(1,0,''))
        publics=[bytes.fromhex(a['misc_data']).decode() for a in public_avps]
        if not publics:
            if not private:raise CxError(5005,False,(1,0,''))
            with self.repo.engine.connect() as c:
                _,definition=self.repo.find(private,'private',c)
            publics=[p['identity'] for p in definition['public_identities'] if private_key(private) in p['private_identities']]
        with self.repo.engine.connect() as c:
            profiles=[self.repo.resolve(p,private,c,canonical_private=True) for p in publics]
        if private and any(private_key(private) in p['definition'].get('digest_identity_aliases',{})
                or p['requested_private']!=p['canonical_private'] for p in profiles):
            # MAA identifies the real authentication IMPI. A bootstrap lookup
            # name must not become a successful registration's private identity.
            # This holds for a stored alias and for a lookup name derived from
            # the public identity alike.
            raise CxError(5002)
        # Wildcarded-Public-Identity and SAR-Flags carry no M-bit: a receiver
        # that does not implement them must not reject the request (TS 29.229
        # Table 6.3.0.1 NOTE 1a). They are ignored; 5011 is reserved for
        # Supported-Features negotiation (TS 29.229 7.2.1).
        # SCSCF-Restoration-Info is used only with an S-CSCF that supports it.
        restoration=bool(self.offered_features(avps)&RESTORATION_IND)
        backup=self.one(avps,639,VENDOR,False) if restoration and typ in (1,2) else None
        several=restoration and typ==1 and self.integer(avps,648,default=0)==1
        payload='';code=2001;experimental=False
        # TS 29.229 7.2.1 AliasInd: with an S-CSCF that supports it, every
        # Public User Identity carries its AliasIdentityGroupID (TS 29.228 7.7).
        alias_ind=bool(self.offered_features(avps)&ALIAS_IND)
        if typ in (0,1,2,3) and not available:
            profile=profiles[0];chosen=profile['private'] or self.repo.default_authentication_identity(profile)
            payload=self.avp(1,chosen)+self.avp(606,self.repo.user_data(profile,chosen,alias_ind=alias_ind),VENDOR)
            # TS 29.228 6.6: charging information is downloaded with the profile.
            payload+=self.charging_information(profile)
            real_private=[identity for identity in profile['definition']['private_identities'] if identity not in profile['definition'].get('digest_identity_aliases',{})]
            if len(real_private)>1:
                payload+=self.grouped(632,''.join(self.avp(1,x) for x in real_private))
        with self.repo.transaction([p['record']['ims_subscriber_id'] for p in profiles]) as c:
            states={};seen=set();restored=''  # set again when the transaction is repeated
            for profile in profiles:
                ident=profile['record']['ims_subscriber_id'];set_id=profile['public']['set_id']
                if (ident,set_id) in seen:continue
                seen.add((ident,set_id))
                state=states.setdefault(ident,self.repo.state(profile,c));group=deepcopy(self.repo.group(state,set_id))
                if typ==0:
                    if not sip_uri_equal(state['scscf'],server):raise CxError(5012,False)
                    if restoration:restored+=self.restoration_info(group,profile['private'])
                    continue
                if state['scscf'] and not sip_uri_equal(state['scscf'],server):raise CxError(5005,server_name=state['scscf'])
                if restoration and typ==3 or several and profile['private'] in group.get('restoration',{}):
                    # TS 23.380 4.3.2, 4.5.2 and 4.2.3, TS 29.228 6.1.2.1: the
                    # S-CSCF has lost this registration. It gets the backup, and
                    # nothing changes here.
                    restored=self.restoration_info(group,profile['private'])
                    if restored:code=5007;experimental=True;continue
                if typ in (1,2):
                    private=profile['private'];group['state']='registered'
                    if private not in group['registered']:group['registered'].append(private)
                    group['pending']=[p for p in group['pending'] if p!=private]
                    known=group.setdefault('known_private',[])
                    if private not in known:known.append(private)
                    # One set of data for each private identity, a new one replaces
                    # it (TS 23.380 4.6.2). A registration without: the old contact
                    # is no longer valid.
                    saved=dict(group.pop('restoration',{}))
                    if backup is not None:saved[private]=self.encode_received(backup)
                    elif typ==1:saved.pop(private,None)
                    if saved:group['restoration']=saved
                elif typ==3:
                    chosen=private or self.repo.default_authentication_identity(profile)
                    group={'state':'unregistered','registered':[],'pending':[],'known_private':[chosen]}
                elif typ in (9,10):
                    group['pending']=[p for p in group['pending'] if p!=profile['private']]
                else:
                    if private is None and len(group['registered'])>1:raise CxError(5005,False,(1,0,''))
                    had_service_assignment=group['state'] in ('registered','unregistered')
                    group['registered']=[p for p in group['registered'] if private and p!=profile['private']]
                    group['pending']=[p for p in group['pending'] if private and p!=profile['private']]
                    keep=typ in (6,7) and self.settings.get('store_server_on_deregistration',True)
                    if group['registered']:group['state']='registered'
                    elif keep:group['state']='unregistered'
                    else:
                        group['state']='not_registered'
                        if had_service_assignment:
                            # TS 29.228 6.1.2: removing the last registration
                            # without STORE_SERVER_NAME releases this set's
                            # assignment. Incomplete authentication for a
                            # bootstrap/other IMPI in the same set cannot pin it.
                            group['pending']=[]
                            group['known_private']=[]
                    if typ in (6,7) and not keep:code=2004;experimental=True
                    saved={name:data for name,data in group.pop('restoration',{}).items() if name in group['registered']}
                    if saved:group['restoration']=saved
                if typ in (1,2,3):
                    route=dict(scscf=server,realm=self.text(avps,296),
                               peer=self.text(avps,264)+';'+bytes.fromhex(self.d.OriginHost).decode())
                    # Scoped RTR and PPR must use the route learned for this IRS,
                    # and PPR the features this S-CSCF negotiated.
                    group.update(route,alias_ind=alias_ind)
                    state.update(route)
                elif group['state']=='not_registered':
                    for key in ('scscf','realm','peer'):
                        group.pop(key,None)
                state['groups'][set_id]=group
                if not any(g['state'] in ('registered','unregistered') or g['pending'] for g in state['groups'].values()):
                    state.update(scscf=None,realm=None,peer=None)
            if typ!=0:
                records={p['record']['ims_subscriber_id']:p['record'] for p in profiles}
                for ident,state in states.items():self.repo.save(state,c,records[ident])
        return code,payload+restored,experimental

    @staticmethod
    def restoration_info(group,private):
        """The stored SCSCF-Restoration-Info AVPs, one for each private identity
        that is registered (TS 23.380 4.3.2, 4.4.2), first the one of the request.
        '' without a registration or without a backup."""
        if group['state']!='registered':return ''
        saved=group.get('restoration',{})
        return ''.join(saved[name] for name in sorted(group['registered'],key=lambda name:name!=private) if name in saved)

    def lir(self,avps):
        public=self.text(avps,601,VENDOR);originating_avp=self.one(avps,633,VENDOR,False)
        originating=originating_avp is not None
        if originating and self.integer(avps,633)!=0:
            raise CxError(5004,False,(633,VENDOR,originating_avp['misc_data']))
        try:
            with self.repo.engine.connect() as c:
                profile=self.repo.resolve(public,c=c);state=self.repo.resolved_state(profile,c)
        except CxError as error:
            # Distinct public user identities first, then PSIs (TS 29.228
            # Table 6.1.4.2: distinct identities take precedence over
            # wildcarded ones).
            if error.code!=5001:raise
            psi=self.repo.psi_find(public)
            if psi is None:raise
            return self.lir_psi(psi,originating)
        group=self.repo.group(state,profile['public']['set_id'])
        if group['state'] in ('registered','unregistered') and state['scscf']:return 2001,self.server(state['scscf']),False
        if originating or self.repo.terminating_unregistered_service(profile):
            if state['scscf']:return 2001,self.server(state['scscf']),False
            return 2003,self.capabilities(),True
        raise CxError(5003,reason='terminating_unregistered_service_not_available')

    def lir_psi(self,psi,originating):
        """TS 29.228 6.1.4.1 step 2 for a PSI: an inactive PSI is unknown
        (DIAMETER_ERROR_USER_UNKNOWN); without Originating-Request the name of
        the AS that hosts it is returned in Server-Name for direct routing
        (TS 23.228 5.7.1, TS 24.229 5.3.2.1), with the matching
        Wildcarded-Public-Identity for a wildcarded PSI (Table 6.1.4.2). A PSI
        served by an S-CSCF is not provisioned here, so an originating
        request gets DIAMETER_ERROR_IDENTITY_NOT_REGISTERED (step 3)."""
        if not psi['activated']:raise CxError(5001,reason='psi_not_activated')
        if originating:raise CxError(5003,reason='psi_hosted_at_as_has_no_scscf')
        payload=self.server(psi['as_name'])
        if psi['wildcard']:payload+=self.avp(634,psi['psi'],VENDOR)
        return 2001,payload,False

    def digest_auth_item(self, definition, private_identity, auc=None):
        """SIP-Auth-Data-Item with SIP-Digest-Authenticate for a SIP Digest
        identity (TS 29.229 6.3.13, 6.3.36): its own H(A1), else for a
        subscription without a SIM identity the AuC secret, as in the MAA."""
        realm = definition['digest_realm']
        ha1 = (definition.get('digest_ha1') or {}).get(private_identity)
        if ha1 is None:
            if auc is None or self.repo.shares_sim_credential(definition, private_identity):
                raise ValueError('No SIP Digest authentication data for this private identity')
            ha1 = hashlib.md5(f'{private_identity}:{realm}:{auc["ki"]}'.encode()).hexdigest()
        digest = self.grouped(635, self.avp(104, realm) + self.avp(111, 'MD5') + self.avp(110, 'auth') + self.avp(121, ha1))
        return self.grouped(612, self.avp(608, 'SIP Digest', VENDOR) + digest)

    def ppr(self, ims_subscriber_id, destination_host, destination_realm, registration_set, private_identity,
            *, expected_profile_sha256=None, digest_update=False):
        """Build Cx PPR (305) from saved IMS subscription; never synthesize IMPUs.

        digest_update: update the SIP Digest authentication data of
        private_identity after a password change (TS 29.228 6.5.2.4, Table
        6.2.2.1): SIP-Auth-Data-Item instead of User-Data."""
        with self.repo.engine.connect() as connection:
            record = self.repo.record(ims_subscriber_id, connection)
            definition = self.repo.definition(record, connection)
            profile = {'record': record, 'definition': definition}
            state = self.repo.state(profile, connection)
            group = (state.get('groups') or {}).get(registration_set)
            if not group or private_identity not in (group.get('registered') or []):
                raise ValueError('Selected IMPI is not registered in the requested IRS')
            from cx_outbound_peer import _host
            if (_host(group.get('scscf')) != _host(destination_host)
                    or group.get('realm') != destination_realm):
                raise ValueError('Assigned S-CSCF route changed; reload')
            aliases = definition.get('digest_identity_aliases') or {}
            associated = [p for p in definition['public_identities']
                          if p['set_id'] == registration_set and private_identity in
                          [aliases.get(i, i) for i in p.get('private_identities', definition['private_identities'])]]
            if not associated:
                raise ValueError('IMPI is not associated with any IMPU in selected IRS')
            profile['public'] = associated[0]
            if digest_update:
                _, auc = self.repo.credential(profile, connection)
                auth_item = self.digest_auth_item(definition, private_identity, auc)
            xml = self.repo.user_data(profile, private=private_identity, connection=connection)
            if expected_profile_sha256 is not None and hashlib.sha256(xml.encode('utf-8')).hexdigest()!=expected_profile_sha256:
                raise ValueError('Effective IMS profile changed; reload before push')
            # AliasInd only towards an S-CSCF that listed it in its SAR.
            alias_ind = bool(group.get('alias_ind'))
            if alias_ind:
                xml = self.repo.user_data(profile, private=private_identity, connection=connection, alias_ind=True)
        import uuid
        sid = bytes.fromhex(self.d.OriginHost).decode() + ';cx-ppr;' + uuid.uuid4().hex
        payload = self.avp(263, sid)
        payload += self.grouped(260, self.avp(266, VENDOR, integer=True) + self.avp(258, CX_APP, integer=True), vendor=0)
        payload += self.avp(277, 1, integer=True)
        payload += self.d.generate_avp(264, '40', self.d.OriginHost)
        payload += self.d.generate_avp(296, '40', self.d.OriginRealm)
        payload += self.avp(293, destination_host) + self.avp(283, destination_realm)
        payload += self.avp(1, private_identity)
        if digest_update:
            payload += auth_item
            alias_ind = False
        else:
            payload += self.avp(606, xml, VENDOR)
        if alias_ind:
            # The request is built with AliasInd: list it with the M-bit (TS 29.229 7.2.1).
            payload += self.supported_features(mandatory=True)
        return self.d.generate_diameter_packet('01', 'c0', 305, CX_APP,
                                               self.d.generate_id(4), self.d.generate_id(4), payload)

    def rtr(self,imsi,destination_host,destination_realm,*,registration_sets=None,
            private_identity=None,reason_code=0,reason_info=None):
        """Terminate a provisioned IMS subscription using its actual private IDs."""
        with self.repo.engine.connect() as c:
            records=c.execute(select(self.repo.ims).where(self.repo.ims.c.imsi==imsi)).mappings().all()
            if len(records)!=1:raise CxError(5001)
            definition=self.repo.definition(dict(records[0]),c)
            profile={'record':dict(records[0]),'definition':definition}
            state=self.repo.state(profile,c)
            known=[]
            for group in state['groups'].values():
                for identity in group.get('known_private',group['registered']):
                    if identity not in known:known.append(identity)
            target=known[0] if known else definition['private_identities'][0]
            target=definition.get('digest_identity_aliases',{}).get(target,target)
        scoped=registration_sets is not None or private_identity is not None
        publics=[]
        if type(reason_code) is not int or reason_code not in (0,1,2,3):
            raise ValueError('Invalid RTR reason code')
        if reason_info is not None and (not isinstance(reason_info,str) or len(reason_info.encode())>512):
            raise ValueError('Invalid RTR reason info')
        if scoped:
            if (not isinstance(registration_sets,(list,tuple)) or len(registration_sets)!=1
                    or not isinstance(registration_sets[0],str) or not private_identity):
                raise ValueError('Scoped RTR requires one registration set and a private identity')
            set_id=registration_sets[0]
            aliases=definition.get('digest_identity_aliases',{})
            target=aliases.get(private_identity,private_identity)
            group=state['groups'].get(set_id,{})
            publics=[item['identity'] for item in definition['public_identities']
                     if item['set_id']==set_id and target in
                     {aliases.get(i,i) for i in item['private_identities']}]
            if target not in definition['private_identities'] or not publics:
                raise ValueError('RTR private identity does not belong to the selected registration set')
            registered=group.get('registered') or []
            if reason_code==3:
                if group.get('state')!='unregistered' or registered or not group.get('scscf'):
                    raise ValueError('RTR reason 3 requires a retained unregistered assignment')
            elif target not in {aliases.get(i,i) for i in registered}:
                raise ValueError('RTR private identity is no longer registered in the selected set')
        sid=bytes.fromhex(self.d.OriginHost).decode()+';cx-rtr;'+__import__('uuid').uuid4().hex
        payload=self.avp(263,sid)+self.d.generate_avp(264,'40',self.d.OriginHost)+self.d.generate_avp(296,'40',self.d.OriginRealm)
        payload+=self.grouped(260,self.avp(266,VENDOR,integer=True)+self.avp(258,CX_APP,integer=True),vendor=0)
        payload+=self.avp(277,1,integer=True)+self.avp(293,destination_host)+self.avp(283,destination_realm)+self.avp(1,target)
        payload+=''.join(self.avp(601,public,VENDOR) for public in publics)
        reason=self.avp(616,reason_code,VENDOR,True)
        if reason_info is not None or not scoped:
            reason+=self.avp(617,reason_info if reason_info is not None else 'Administrative de-registration',VENDOR)
        payload+=self.grouped(615,reason)
        associated=[] if scoped else [x for x in definition['private_identities'] if x!=target and x not in definition.get('digest_identity_aliases',{})]
        if associated:payload+=self.grouped(632,''.join(self.avp(1,x) for x in associated))
        return self.d.generate_diameter_packet('01','c0',304,CX_APP,self.d.generate_id(4),self.d.generate_id(4),payload)
