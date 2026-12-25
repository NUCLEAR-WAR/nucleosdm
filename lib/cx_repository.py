# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Provisioned Cx identities and registration state in the native NucleoSDM DB.

Identity provisioning is separate from registration. No UAR/MAR/SAR handler
inserts a private/public identity association. Legacy IFCs remain a read-only
source of provisioned identities until explicit profiles are provisioned.
"""
from contextlib import contextmanager,nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json,re,uuid,hashlib,time
import xml.etree.ElementTree as ET
import jinja2
from sqlalchemy import (bindparam,MetaData,Table,Column,Integer,String,Text,DateTime,
                        ForeignKey,select,update,delete,inspect,func)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.dialects.mysql import VARCHAR
import time

class CxError(Exception):
    def __init__(self,code,experimental=True,failed_avp=None,server_name=None,reason=None,raw_failed=None):
        self.code=code;self.experimental=experimental;self.failed_avp=failed_avp;self.raw_failed=raw_failed
        self.server_name=server_name;self.reason=reason
        super().__init__(f'Cx result {code}')

def public_key(identity):
    """Preserve user/number and URI parameters; normalize scheme and SIP host."""
    if not isinstance(identity,str) or identity!=identity.strip() or any(c.isspace() for c in identity):
        raise ValueError('Invalid provisioned public identity')
    scheme,sep,rest=identity.partition(':')
    if not sep or scheme.lower() not in ('sip','sips','tel') or not rest:raise ValueError('Invalid public URI')
    if scheme.lower() in ('sip','sips'):
        user,at,host=rest.partition('@')
        if not at or not user or not host:raise ValueError('Public SIP identity requires user and host')
        hostpart,semi,params=host.partition(';')
        rest=user+'@'+hostpart.lower()+(semi+params if semi else '')
    return scheme.lower()+':'+rest

def validate_provisioned_public_uri(identity,private_derived=False):
    """Validate new TEL provisioning without invalidating legacy reads.

    SIP service users need no plus. Local TEL numbers require an explicit
    phone-context; global TEL numbers start with plus (RFC 3966 section 5.1).
    """
    identity=public_key(identity)
    if identity.startswith(('sip:','sips:')):
        user,_,host=identity.partition(':')[2].partition('@')
        number,*user_parameters=user.split(';')
        uri_parameters=host.split(';')[1:]
        users=[p.partition('=')[2].lower() for p in uri_parameters if p.partition('=')[0].lower()=='user']
        if len(users)>1:raise ValueError('SIP identity has duplicate user parameter: '+identity)
        if any(p.partition('=')[0].lower()=='phone-context' for p in uri_parameters):
            raise ValueError('SIP telephone phone-context must precede @: '+identity)
        phone_context=any(p.partition('=')[0].lower()=='phone-context' for p in user_parameters)
        if users==['phone']:
            validate_provisioned_public_uri('tel:'+user)
        # Bare SIP userinfo is provisioned as supplied, not rewritten into a
        # telephone URI. An explicit user=phone URI still needs valid TEL form.
        return identity
    if not identity.startswith('tel:'):return identity
    number,*parameters=identity[4:].split(';')
    global_number=number.startswith('+')
    digits=number[1:] if global_number else number
    pattern=r'[0-9().-]*[0-9][0-9().-]*' if global_number else r'[0-9A-Fa-f*#().-]*[0-9A-Fa-f*#][0-9A-Fa-f*#().-]*'
    if not re.fullmatch(pattern,digits):raise ValueError('Invalid TEL telephone number: '+identity)
    contexts=[parameter.partition('=')[2] for parameter in parameters if parameter.partition('=')[0].lower()=='phone-context']
    if not global_number and not contexts:raise ValueError('Local TEL public identity requires phone-context: '+identity)
    if len(contexts)>1:raise ValueError('TEL public identity has duplicate phone-context: '+identity)
    if contexts:
        context=contexts[0]
        if context.startswith('+'):
            valid=re.fullmatch(r'\+[0-9().-]*[0-9][0-9().-]*',context)
        else:
            valid=re.fullmatch(r'(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.?',context)
        if not valid:raise ValueError('Invalid TEL phone-context: '+identity)
    return identity

def private_key(identity):
    if not isinstance(identity,str) or identity!=identity.strip() or any(c.isspace() for c in identity):
        raise ValueError('Invalid provisioned private identity')
    user,at,realm=identity.rpartition('@')
    if not at or not user or not realm or ':' in user:raise ValueError('Private identity must be a full NAI')
    return user+'@'+realm.lower()

class CxState(dict):
    """The registration state of a subscription. stored is its row in the
    database as it was read, or None without a row."""
    stored=None

class CxRepository:
    def __init__(self,database,config,root=None,initialize_schema=True):
        from database import IMS_SUBSCRIBER,SUBSCRIBER,AUC
        self._legacy_misses={}
        self.db=database;self.engine=database.engine;self.config=config
        self.settings=config.get('hss',{}).get('cx',{})
        self.ims=IMS_SUBSCRIBER.__table__;self.sub=SUBSCRIBER.__table__;self.auc=AUC.__table__
        self.root=Path(root or Path(__file__).resolve().parents[1])
        self.metadata=MetaData()
        self.profiles=Table('ims_cx_profile',self.metadata,
            Column('ims_subscriber_id',Integer,ForeignKey(self.ims.c.ims_subscriber_id,ondelete='CASCADE'),primary_key=True),
            Column('definition',Text,nullable=False))
        self.identities=Table('ims_cx_identity',self.metadata,
            Column('identity',String(512).with_variant(VARCHAR(512,collation='utf8mb4_bin'),'mysql'),primary_key=True),Column('kind',String(8),primary_key=True),
            Column('ims_subscriber_id',Integer,ForeignKey(self.profiles.c.ims_subscriber_id,ondelete='CASCADE'),nullable=False),mysql_charset='utf8mb4')
        self.live_ifc=Table('ims_cx_live_ifc',self.metadata,
            Column('ims_subscriber_id',Integer,ForeignKey(self.ims.c.ims_subscriber_id,ondelete='CASCADE'),primary_key=True),
            Column('set_id',String(255),primary_key=True),
            Column('version',Integer,nullable=False),
            Column('ifc_xml',Text,nullable=False),
            Column('updated_at',DateTime,nullable=False))
        self.ppr_audit=Table('ims_cx_ppr_audit',self.metadata,
            Column('operation_id',String(64),primary_key=True),
            Column('ims_subscriber_id',Integer,ForeignKey(self.ims.c.ims_subscriber_id,ondelete='CASCADE'),nullable=False),
            Column('set_id',String(255),nullable=False),Column('private_identity',String(512),nullable=False),
            Column('scscf',String(512)),Column('profile_version',Integer,nullable=False),
            Column('profile_sha256',String(64),nullable=False),Column('status',String(48),nullable=False),
            Column('response_json',Text),Column('created_at',DateTime,nullable=False),
            Column('completed_at',DateTime))
        self.states=Table('ims_cx_state',self.metadata,
            Column('ims_subscriber_id',Integer,ForeignKey(self.ims.c.ims_subscriber_id,ondelete='CASCADE'),primary_key=True),
            Column('scscf',String(512)),Column('realm',String(255)),Column('peer',String(512)),
            Column('groups_json',Text,nullable=False),Column('registered_at',DateTime),
            Column('updated_at',DateTime,nullable=False))
        # Public Service Identities hosted directly at an application server
        # (TS 23.228 4.3.6 and 5.7.1 "direct routing"; TS 29.228 7.2a, 7.2b,
        # 6.1.4.1 step 2). A PSI has no IMS subscription and no registration:
        # it is a distinct SIP or TEL URI or a wildcarded PSI (TS 23.003 13.5),
        # with the name of the AS that hosts it and its activation state.
        self.psis=Table('ims_cx_psi',self.metadata,
            Column('psi',String(512).with_variant(VARCHAR(512,collation='utf8mb4_bin'),'mysql'),primary_key=True),
            Column('wildcard',Integer,nullable=False),
            Column('as_name',String(512),nullable=False),
            Column('activated',Integer,nullable=False),
            Column('updated_at',DateTime,nullable=False),mysql_charset='utf8mb4')
        # Independent audit ledger: deliberately no FK to the IMS subscriber,
        # so evidence survives a later subscriber deletion.
        self.force_audit=Table('ims_cx_force_audit',self.metadata,
            Column('audit_id',String(36),primary_key=True),
            Column('ims_subscriber_id',Integer,nullable=False),
            Column('operator',String(255),nullable=False),
            Column('reason',Text,nullable=False),
            Column('previous_state',Text,nullable=False),
            Column('created_at',DateTime,nullable=False))
        # Built once: building a query takes longer than the database needs for it
        self._provisioned=self.provisioned_query();self._ims_columns=[column.name for column in self.ims.c]
        self._state=select(self.states).where(self.states.c.ims_subscriber_id==bindparam('ident'))
        self._lock=select(self.ims.c.ims_subscriber_id).where(self.ims.c.ims_subscriber_id==bindparam('ident')).with_for_update()
        self._save_state=update(self.states).where(self.states.c.ims_subscriber_id==bindparam('ident'))
        self._save_record=update(self.ims).where(self.ims.c.ims_subscriber_id==bindparam('ident'))
        if not initialize_schema:return
        # Startup-only additive DDL, never a migration of provisioned identities.
        # The API, Diameter and HSS services start together, so with an empty
        # database they would create the same tables at the same time.
        for attempt in range(4):
            try:
                with self._schema_lock() as connection:self.metadata.create_all(connection)
                break
            except SQLAlchemyError as error:
                # Retry only an actual sibling startup's duplicate-table race;
                # permission, connection and incompatible-schema errors still fail.
                original=getattr(error,'orig',None)
                duplicate=(getattr(original,'pgcode',None)=='42P07' or
                    getattr(original,'args',(None,))[0]==1050 or 'already exists' in str(original).lower())
                if not duplicate or attempt==3:raise
                time.sleep(0.05)

    @contextmanager
    def _schema_lock(self):
        """A connection to create tables with, one service after the other."""
        lock={'mysql':("SELECT GET_LOCK(LEFT(CONCAT('ims_cx_schema.',DATABASE()),64),60)",
                       "SELECT RELEASE_LOCK(LEFT(CONCAT('ims_cx_schema.',DATABASE()),64))"),
              'postgresql':("SELECT pg_advisory_lock(hashtext('ims_cx_schema'))",
                            "SELECT pg_advisory_unlock(hashtext('ims_cx_schema'))")}.get(self.engine.dialect.name)
        with self.engine.connect() as connection:
            if lock:connection.exec_driver_sql(lock[0])
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback();raise
            finally:
                # The lock belongs to the session, and the pool keeps the session.
                if lock:connection.exec_driver_sql(lock[1]);connection.commit()

    @contextmanager
    def transaction(self,profile_ids=()):
        with self.engine.connect() as c:
            if c.dialect.name=='sqlite':c.exec_driver_sql('BEGIN IMMEDIATE')
            else:c.begin()
            try:
                for ident in sorted(set(profile_ids)):
                    # Lock an existing parent even before its first runtime row exists.
                    c.execute(self._lock,{'ident':ident}).first()
                yield c
                c.commit()
            except BaseException:
                c.rollback();raise

    def record(self,ident,c):
        row=c.execute(select(self.ims).where(self.ims.c.ims_subscriber_id==ident)).mappings().first()
        if row is None:raise CxError(5001,reason='ims_subscription_not_found')
        return dict(row)

    def network_codes(self):
        """Require the operator's configured PLMN; never guess a lab network."""
        hss=self.config.get('hss',{})
        mcc=str(hss.get('MCC',''));mnc=str(hss.get('MNC',''))
        if len(mcc)!=3 or not mcc.isascii() or not mcc.isdigit():
            raise ValueError('Configure hss.MCC as a three-digit string')
        if len(mnc) not in (2,3) or not mnc.isascii() or not mnc.isdigit():
            raise ValueError('Configure hss.MNC as a two- or three-digit string')
        return mcc,mnc

    def xml(self,record):
        path=record.get('ifc_path') or 'default_ifc.xml'
        loaders=[str(self.root),str(self.root/'templates'),str(Path.cwd().parent)]
        if Path(path).is_absolute():loaders.insert(0,str(Path(path).parent));path=Path(path).name
        env=jinja2.Environment(loader=jinja2.FileSystemLoader(loaders),autoescape=True)
        values=dict(record);mcc,mnc=self.network_codes()
        values.update(mcc=mcc,mnc=mnc.zfill(3))
        return ET.fromstring(env.get_template(path).render(iFC_vars=values))

    @staticmethod
    def ifc_has_terminating_unregistered_service(root):
        """Could an active iFC apply to INVITE / TERMINATING_UNREGISTERED?

        Method/session case are known. Header/URI/SDP conditions may match a
        call and are treated as possible, respecting the iFC CNF/DNF groups.
        This discovers provisioned service eligibility, not an S-CSCF trigger.
        """
        def boolean(value):
            if value in ('0','false'):return False
            if value in ('1','true'):return True
            raise ValueError('Invalid IFC boolean')
        for rule in root.findall('./ServiceProfile/InitialFilterCriteria'):
            if rule.findtext('ProfilePartIndicator')=='0':continue
            if not rule.findtext('./ApplicationServer/ServerName'):continue
            trigger=rule.find('TriggerPoint')
            if trigger is None:return True
            cnf=boolean(trigger.findtext('ConditionTypeCNF','0'))
            groups={}
            for item in trigger.findall('SPT'):
                value=None
                if item.find('Method') is not None:value=item.findtext('Method')=='INVITE'
                elif item.find('SessionCase') is not None:value=item.findtext('SessionCase')=='2'
                if boolean(item.findtext('ConditionNegated','0')) and value is not None:value=not value
                members=item.findall('Group')
                if not members:raise ValueError('IFC SPT requires a group')
                for group in members:groups.setdefault(group.text,[]).append(value)
            if not groups:continue
            # Unknown predicates can match; impossible known predicates cannot.
            possible=[any(value is not False for value in values) if cnf else all(value is not False for value in values)
                for values in groups.values()]
            if (all(possible) if cnf else any(possible)):return True
        return False

    @staticmethod
    def unregistered_service_policy(definition):
        mode=definition.get('unregistered_service_policy')
        if mode is not None:
            if mode not in ('auto','enabled','disabled'):raise ValueError('Invalid unregistered service policy')
            return mode
        # The older auto-provisioner always wrote false without reading IFC.
        # Only those identifiable generated profiles inherit the IFC default.
        if definition.get('provisioning') and not definition.get('unregistered_service',False):return 'auto'
        return 'enabled' if definition.get('unregistered_service',False) else 'disabled'

    def terminating_unregistered_service(self,profile):
        mode=self.unregistered_service_policy(profile['definition'])
        if mode!='auto':return mode=='enabled'
        return self.ifc_has_terminating_unregistered_service(ET.fromstring(self.user_data(profile)))

    def legacy_profile(self,record):
        root=self.xml(record);private=root.findtext('PrivateID')
        if not private:raise ValueError('IFC must contain a provisioned PrivateID')
        public=[]
        for element in root.findall('./ServiceProfile/PublicIdentity'):
            identity=element.findtext('Identity')
            if identity:public.append({'identity':identity,'set_id':'default','barred':element.findtext('BarringIndication','0')=='1'})
        return {'private_identities':[private],'public_identities':public,
                'authentication_scheme':'Digest-AKAv1-MD5','digest_realm':private.rpartition('@')[2],
                'unregistered_service':self.ifc_has_terminating_unregistered_service(root),
                'unregistered_service_policy':'auto'}

    def definition(self,record,c):
        row=c.execute(select(self.profiles.c.definition).where(self.profiles.c.ims_subscriber_id==record['ims_subscriber_id'])).first()
        return self.validate_definition(json.loads(row[0]) if row else self.legacy_profile(record))

    def provisioned_query(self):
        """All that a Cx request needs of one explicitly provisioned identity:
        the subscription with its definition, the subscription that owns the
        private identity "private", the subscriber, and the registration state."""
        asked=self.identities.alias('asked');states=self.states.c;ident=self.identities.c
        owner=select(asked.c.ims_subscriber_id).where(
            asked.c.identity==bindparam('private'),asked.c.kind=='private').scalar_subquery()
        return (select(self.ims,self.profiles.c.definition.label('cx_definition'),owner.label('cx_private_owner'),
                self.sub.c.subscriber_id.label('cx_subscriber'),self.sub.c.enabled.label('cx_enabled'),
                *[column.label('cx_state_'+column.name) for column in states])
            .select_from(self.identities
                .join(self.ims,self.ims.c.ims_subscriber_id==ident.ims_subscriber_id)
                .join(self.profiles,self.profiles.c.ims_subscriber_id==ident.ims_subscriber_id)
                .outerjoin(self.sub,self.sub.c.imsi==self.ims.c.imsi)
                .outerjoin(self.states,states.ims_subscriber_id==ident.ims_subscriber_id))
            .where(ident.identity==bindparam('key'),ident.kind==bindparam('kind')))

    def provisioned(self,key,kind,c,private=None):
        """The record, the definition and the rest of provisioned_query() as a
        dict: private_owner, subscriber, enabled, state (the row or None). None
        for an identity that is not explicitly provisioned."""
        row=c.execute(self._provisioned,{'key':key,'kind':kind,'private':private}).mappings().first()
        if row is None:return None
        record={column:row[column] for column in self._ims_columns}
        state={column.name:row['cx_state_'+column.name] for column in self.states.c}
        return record,self.validate_definition(json.loads(row['cx_definition'])),{
            'private_owner':row['cx_private_owner'],'subscriber':row['cx_subscriber'] is not None,
            'enabled':row['cx_enabled'],'state':state if state['ims_subscriber_id'] is not None else None}

    @staticmethod
    def validate_definition(definition,allow_partial_sets=False):
        d=deepcopy(definition)
        d['private_identities']=[private_key(x) for x in d['private_identities']]
        if not d['private_identities'] or len(set(d['private_identities']))!=len(d['private_identities']):raise ValueError('Duplicate/empty private identities')
        for item in d['public_identities']:
            item['identity']=public_key(item['identity']);item.setdefault('set_id','default');item.setdefault('barred',False)
            if not isinstance(item['set_id'],str) or not 1<=len(item['set_id'])<=64:raise ValueError('Invalid implicit registration set')
            item.setdefault('private_identities',d['private_identities'])
            item['private_identities']=[private_key(x) for x in item['private_identities']]
            if not item['private_identities'] or not set(item['private_identities'])<=set(d['private_identities']):raise ValueError('Invalid provisioned identity association')
            if type(item['barred']) is not bool or type(item.get('can_register',True)) is not bool:raise ValueError('Identity policy flags must be booleans')
        ids=[x['identity'] for x in d['public_identities']]
        if not ids or len(ids)!=len(set(ids)):raise ValueError('Duplicate/empty public identities')
        sets={}
        for item in d['public_identities']:
            associations=set(item['private_identities'])
            if sets.setdefault(item['set_id'],associations)!=associations:raise ValueError('Implicitly registered identities must have consistent private associations')
        # Preserve the fork's barring rule: an implicit set must remain usable.
        for set_id in sets:
            if not allow_partial_sets and not any(not item['barred'] for item in d['public_identities'] if item['set_id']==set_id):
                raise ValueError('Implicit registration set has no non-barred public identity: '+set_id)
        d.setdefault('authentication_scheme','Digest-AKAv1-MD5')
        if d['authentication_scheme'] not in ('Digest-AKAv1-MD5','SIP Digest'):raise ValueError('Unsupported provisioned authentication scheme')
        schemes=d.get('authentication_schemes',{})
        if not isinstance(schemes,dict):raise ValueError('authentication_schemes must map private identities to schemes')
        d['authentication_schemes']={private_key(identity):scheme for identity,scheme in schemes.items()}
        if not set(d['authentication_schemes'])<=set(d['private_identities']):raise ValueError('Authentication policy references an unprovisioned private identity')
        for schemes in d['authentication_schemes'].values():
            allowed=[schemes] if isinstance(schemes,str) else schemes
            if not isinstance(allowed,list) or not allowed or len(allowed)!=len(set(allowed)):
                raise ValueError('Private authentication policy must contain distinct scheme names')
            if any(scheme not in ('Digest-AKAv1-MD5','SIP Digest') for scheme in allowed):
                raise ValueError('Unsupported private identity authentication scheme')
        aliases=d.get('digest_identity_aliases',{})
        if not isinstance(aliases,dict):raise ValueError('digest_identity_aliases must map lookup identities to authentication identities')
        d['digest_identity_aliases']={private_key(source):private_key(target) for source,target in aliases.items()}
        for source,target in d['digest_identity_aliases'].items():
            if source==target or target not in d['private_identities'] or source in d['private_identities']:
                raise ValueError('Digest aliases must be lookup-only and point to real private identities')
            if target in d['digest_identity_aliases']:
                raise ValueError('Chained Digest aliases are not supported')
            schemes=d['authentication_schemes'].get(target,d['authentication_scheme'])
            if 'SIP Digest' not in ([schemes] if isinstance(schemes,str) else schemes):
                raise ValueError('Digest alias target must support SIP Digest')
        d.setdefault('digest_realm',d['private_identities'][0].rpartition('@')[2])
        if not isinstance(d['digest_realm'],str) or not d['digest_realm']:raise ValueError('Digest realm must be provisioned')
        # SIP Digest authentication data per private identity (TS 29.228 6.3,
        # 6.5.2.4). Stored as H(A1), never as a password. digest_passwords is an
        # input-only field: it is converted here and not kept.
        stored=d.get('digest_ha1',{})
        if not isinstance(stored,dict):raise ValueError('digest_ha1 must map private identities to H(A1)')
        d['digest_ha1']={private_key(identity):value for identity,value in stored.items()}
        passwords=d.pop('digest_passwords',None) or {}
        if not isinstance(passwords,dict):raise ValueError('digest_passwords must map private identities to passwords')
        for identity,password in passwords.items():
            identity=private_key(identity)
            if password in (None,''):d['digest_ha1'].pop(identity,None);continue
            if not isinstance(password,str) or len(password)<8 or len(password)>128:
                raise ValueError('A SIP Digest password needs 8 to 128 characters')
            d['digest_ha1'][identity]=CxRepository.digest_ha1(identity,d['digest_realm'],password)
        for identity,value in d['digest_ha1'].items():
            if identity not in d['private_identities'] or identity in d['digest_identity_aliases']:
                raise ValueError('SIP Digest authentication data references an unprovisioned private identity')
            if not isinstance(value,str) or len(value)!=32 or any(c not in '0123456789abcdef' for c in value):
                raise ValueError('digest_ha1 values are 32 lowercase hex digits')
            schemes=d['authentication_schemes'].get(identity,d['authentication_scheme'])
            if 'SIP Digest' not in ([schemes] if isinstance(schemes,str) else schemes):
                raise ValueError('SIP Digest authentication data requires the SIP Digest scheme for that private identity')
        if 'charging' in d:
            # TS 29.229 6.3.19-6.3.23: charging function names (DiameterURI).
            names={'primary_event_charging_function_name','secondary_event_charging_function_name',
                   'primary_charging_collection_function_name','secondary_charging_collection_function_name'}
            charging=d['charging']
            if not isinstance(charging,dict) or set(charging)-names or any(not isinstance(v,str) or not v.strip() for v in charging.values()):
                raise ValueError('charging maps charging function names to DiameterURIs')
            if charging and not (charging.get('primary_event_charging_function_name') or charging.get('primary_charging_collection_function_name')):
                raise ValueError('charging needs a primary event or collection function name')
        d.setdefault('unregistered_service',False)
        if type(d['unregistered_service']) is not bool:raise ValueError('unregistered_service must be a boolean')
        if 'unregistered_service_policy' in d and d['unregistered_service_policy'] not in ('auto','enabled','disabled'):
            raise ValueError('Invalid unregistered service policy')
        CxRepository.unregistered_service_policy(d)
        return d

    @staticmethod
    def digest_ha1(private,realm,password):
        import hashlib
        return hashlib.md5(f'{private}:{realm}:{password}'.encode()).hexdigest()

    @staticmethod
    def shares_sim_credential(definition,private):
        """True if this SIP Digest identity has no authentication data of its
        own while another private identity of the subscription uses AKA. The
        only secret left would be the SIM's K, which must not become a password."""
        if private in definition.get('digest_ha1',{}):return False
        default=definition['authentication_scheme'];schemes=definition.get('authentication_schemes',{})
        aliases=definition.get('digest_identity_aliases',{})
        for other in definition['private_identities']:
            if other==private or other in aliases:continue
            allowed=schemes.get(other,default)
            if 'Digest-AKAv1-MD5' in ([allowed] if isinstance(allowed,str) else allowed):return True
        return False

    @staticmethod
    def default_authentication_identity(profile):
        aliases=profile['definition'].get('digest_identity_aliases',{})
        return next(identity for identity in profile['public']['private_identities'] if identity not in aliases)

    @staticmethod
    def authentication_scheme(profile):
        return CxRepository.authentication_schemes(profile)[0]

    @staticmethod
    def authentication_schemes(profile):
        # A lookup name, stored or derived, only ever allows SIP Digest.
        if profile.get('private') in profile['definition'].get('digest_identity_aliases',{}):return ['SIP Digest']
        if profile.get('requested_private') not in (None,profile.get('canonical_private')):return ['SIP Digest']
        definition=profile['definition']
        value=definition.get('authentication_schemes',{}).get(profile.get('private'),definition['authentication_scheme'])
        return [value] if isinstance(value,str) else list(value)

    def prepare_definition(self,record,definition,allow_partial_sets=False):
        # Missing flags inherit rendered IFC barring. Explicit booleans win.
        definition=deepcopy(definition)
        try:
            template_barring={item['identity']:item['barred'] for item in self.legacy_profile(record)['public_identities']}
        except (ValueError,ET.ParseError,jinja2.TemplateError):template_barring={}
        for item in definition.get('public_identities',[]):
            native_private=set(definition.get('private_identities',[]))-set(definition.get('digest_identity_aliases',{}))
            private_derived=item['identity'] in {'sip:'+private for private in native_private}|{'sips:'+private for private in native_private}
            key=validate_provisioned_public_uri(item['identity'],private_derived=private_derived)
            if 'barred' not in item and key in template_barring:item['barred']=template_barring[key]
        return self.validate_definition(definition,allow_partial_sets=allow_partial_sets)

    def provision(self,profile_id,definition,replace=False,clear_authentication_pending=False,connection=None):
        self._legacy_misses.clear()
        with (nullcontext(connection) if connection is not None else self.transaction([profile_id])) as c:
            record=self.record(profile_id,c)
            d=self.prepare_definition(record,definition)
            present=c.execute(select(self.profiles).where(self.profiles.c.ims_subscriber_id==profile_id)).first()
            if present and not replace:raise ValueError('Cx profile exists; use explicit replacement')
            if present and not clear_authentication_pending:
                current=self.validate_definition(json.loads(present._mapping['definition']))
                before=deepcopy(current);after=deepcopy(d)
                # Fields that may change while registered: routing policy, SIP
                # Digest authentication data (pushed to the S-CSCF, TS 29.228
                # 6.5.2.4) and charging addresses (TS 29.228 6.5.2.3).
                for field in ('unregistered_service','unregistered_service_policy','digest_ha1','charging'):
                    before.pop(field,None);after.pop(field,None)
                if before==after and current!=d:
                    # Policy-only edit: do not rebuild the identity index
                    # or disturb an assigned/registered subscriber's runtime state.
                    c.execute(update(self.profiles).where(self.profiles.c.ims_subscriber_id==profile_id).values(definition=json.dumps(d)))
                    return d
            state=c.execute(select(self.states).where(self.states.c.ims_subscriber_id==profile_id)).mappings().first()
            clear_pending=False
            if state and state['scscf']:
                if not clear_authentication_pending:raise ValueError('De-register before changing the provisioned Cx profile')
                groups=json.loads(state['groups_json'])
                if state['registered_at'] or any(group.get('registered') or group.get('state') in ('registered','unregistered') for group in groups.values()):
                    raise ValueError('Cannot clear authentication pending on a registered or stored unregistered subscription')
                if not any(group.get('pending') for group in groups.values()):
                    raise ValueError('Assignment has no unfinished authentication to clear')
                clear_pending=True
            if not state and record.get('scscf') and record.get('scscf_timestamp'):raise ValueError('De-register the legacy active subscription before changing its Cx profile')
            for kind,identities in [('private',d['private_identities']),('public',[p['identity'] for p in d['public_identities']])]:
                for identity in identities:
                    other=c.execute(select(self.identities.c.ims_subscriber_id).where(self.identities.c.identity==identity,self.identities.c.kind==kind)).first()
                    if other and other[0]!=profile_id:raise ValueError('Identity already provisioned under another subscription')
            # A stored lookup name must not be another subscription's private
            # identity; resolve() would refuse it with 5002 on every UAR.
            for source in d.get('digest_identity_aliases',{}):
                other=c.execute(select(self.identities.c.ims_subscriber_id).where(self.identities.c.identity==source,self.identities.c.kind=='private')).first()
                if other and other[0]!=profile_id:raise ValueError('Lookup name is a private identity of another subscription')
            if clear_pending:
                # This is an explicit OAM operation in the profile transaction.
                # SQN and native AuC/subscriber data are never reset here.
                c.execute(delete(self.states).where(self.states.c.ims_subscriber_id==profile_id))
                c.execute(update(self.ims).where(self.ims.c.ims_subscriber_id==profile_id).values(
                    scscf=None,scscf_realm=None,scscf_peer=None,scscf_timestamp=None))
            c.execute(delete(self.identities).where(self.identities.c.ims_subscriber_id==profile_id))
            if present:c.execute(update(self.profiles).where(self.profiles.c.ims_subscriber_id==profile_id).values(definition=json.dumps(d)))
            else:c.execute(self.profiles.insert().values(ims_subscriber_id=profile_id,definition=json.dumps(d)))
            for kind,values in [('private',[identity for identity in d['private_identities'] if identity not in d.get('digest_identity_aliases',{})]),('public',[p['identity'] for p in d['public_identities']])]:
                c.execute(self.identities.insert(),[{'identity':i,'kind':kind,'ims_subscriber_id':profile_id} for i in values])
        return d

    def find(self,identity,kind,c):
        try:key=private_key(identity) if kind=='private' else public_key(identity)
        except ValueError:raise CxError(5001,reason='invalid_'+kind+'_identity_format')
        explicit=self.provisioned(key,kind,c)
        if explicit:return explicit[:2]
        matches=[]
        # Legacy transition: subscriptions without an explicit Cx profile are
        # found through their provisioned XML. Only those rows are read, in one
        # query, and an identity that matched none of them is remembered for a
        # short time, so that repeated unknown identities do not render every
        # legacy template on every request (finding B5).
        miss=(kind,key)
        ttl=float(self.config.get('hss',{}).get('cx',{}).get('legacy_miss_cache_seconds',30))
        now=time.monotonic()
        # A new or changed IMS row makes every remembered miss stale.
        stamp=tuple(c.execute(select(func.count(),func.max(self.ims.c.ims_subscriber_id),
                                     func.max(self.ims.c.last_modified))).first())
        cached=self._legacy_misses.get(miss)
        if ttl>0 and cached and cached[0]>now and cached[1]==stamp:
            raise CxError(5001,reason=kind+'_identity_not_provisioned')
        records=c.execute(select(self.ims).outerjoin(self.profiles,self.profiles.c.ims_subscriber_id==self.ims.c.ims_subscriber_id)
                          .where(self.profiles.c.ims_subscriber_id.is_(None))).mappings().all()
        for row in records:
            record=dict(row)
            try:d=self.validate_definition(self.legacy_profile(record))
            except (ValueError,ET.ParseError,jinja2.TemplateError):continue
            values=d['private_identities'] if kind=='private' else [p['identity'] for p in d['public_identities']]
            if key in values:matches.append((record,d))
        if not matches:
            if ttl>0:
                if len(self._legacy_misses)>10000:self._legacy_misses.clear()
                self._legacy_misses[miss]=(now+ttl,stamp)
            raise CxError(5001,reason=kind+'_identity_not_provisioned')
        if len(matches)!=1:raise CxError(5012,False)
        return matches[0]

    @staticmethod
    def psi_parts(psi):
        """A provisioned PSI in its stored form: (key, wildcard).

        TS 23.003 13.5: a wildcarded PSI carries, in the user part of a SIP
        URI, one extended regular expression between two exclamation marks
        ("sip:chatlist!.*!@example.com"). URI parameters are not part of a
        PSI here; the comparison uses scheme, user part and host."""
        key=public_key(psi)
        scheme,_,rest=key.partition(':')
        if scheme in ('sip','sips'):
            user,_,host=rest.partition('@')
            key=scheme+':'+user+'@'+host.partition(';')[0]
            marks=user.count('!')
            if marks==0:return key,False
            if marks!=2:raise ValueError('Wildcarded PSI needs one regular expression between two "!": '+psi)
            before,expression,after=user.split('!')
            if not expression:raise ValueError('Wildcarded PSI with an empty regular expression: '+psi)
            try:re.compile(expression)
            except re.error as error:raise ValueError('Invalid regular expression in wildcarded PSI: '+str(error))
            return key,True
        if '!' in rest:raise ValueError('A wildcarded PSI is a SIP URI (TS 23.003 13.5): '+psi)
        return key,False

    @staticmethod
    def psi_lookup_key(identity):
        """The requested identity in the form PSIs are compared in, or None."""
        try:key=public_key(identity)
        except ValueError:return None
        scheme,_,rest=key.partition(':')
        if scheme in ('sip','sips'):
            user,_,host=rest.partition('@')
            return scheme+':'+user+'@'+host.partition(';')[0]
        return key

    @staticmethod
    def psi_matches(psi,key):
        before,expression,after=psi.split('!')
        try:return re.fullmatch(re.escape(before)+'(?:'+expression+')'+re.escape(after),key) is not None
        except re.error:return False

    @staticmethod
    def psi_row(row):
        return {'psi':row['psi'],'wildcard':bool(row['wildcard']),'as_name':row['as_name'],
                'activated':bool(row['activated']),'updated_at':row['updated_at']}

    def psi_list(self):
        with self.engine.connect() as c:
            return [self.psi_row(r) for r in c.execute(select(self.psis).order_by(self.psis.c.psi)).mappings()]

    def psi_get(self,psi,c=None):
        if c is None:
            with self.engine.connect() as conn:return self.psi_get(psi,conn)
        key,_=self.psi_parts(psi)
        row=c.execute(select(self.psis).where(self.psis.c.psi==key)).mappings().first()
        return self.psi_row(row) if row else None

    def psi_save(self,psi,as_name,activated=True):
        """Provision or replace a PSI hosted at the AS as_name."""
        key,wildcard=self.psi_parts(psi)
        if not isinstance(as_name,str) or not re.fullmatch(r'sips?:[^\s@;]+(?::[0-9]+)?(?:;[^\s]*)?',as_name):
            raise ValueError('AS name must be a SIP URI of the AS host, e.g. sip:as.example.com')
        if type(activated) is not bool:raise ValueError('activated must be true or false')
        with self.transaction() as c:
            # A distinct identity is either a public user identity of a
            # subscription or a PSI, never both (TS 23.003 13.5).
            # PSIs are compared without URI parameters, so a public user
            # identity with parameters (e.g. ";user=phone") counts as well.
            if not wildcard:
                prefix=key.replace('/','//').replace('%','/%').replace('_','/_')+';%'
                if c.execute(select(self.identities.c.ims_subscriber_id).where(
                        self.identities.c.kind=='public',
                        (self.identities.c.identity==key)|self.identities.c.identity.like(prefix,escape='/'))).first():
                    raise ValueError('Identity is a public user identity of a subscription: '+key)
            values={'wildcard':int(wildcard),'as_name':as_name,'activated':int(activated),
                    'updated_at':datetime.now(timezone.utc).replace(tzinfo=None)}
            if c.execute(select(self.psis.c.psi).where(self.psis.c.psi==key)).first():
                c.execute(update(self.psis).where(self.psis.c.psi==key).values(**values))
            else:c.execute(self.psis.insert().values(psi=key,**values))
        return self.psi_get(key)

    def psi_delete(self,psi):
        key,_=self.psi_parts(psi)
        with self.transaction() as c:
            if not c.execute(delete(self.psis).where(self.psis.c.psi==key)).rowcount:
                raise ValueError('PSI not provisioned: '+key)

    def psi_find(self,identity):
        """The PSI a requested public identity refers to, or None.

        A distinct PSI takes precedence over wildcarded PSIs (TS 29.228
        Table 6.1.4.2, Wildcarded-Public-Identity); of several wildcarded
        PSIs that match, the longest one is taken, as the most specific."""
        key=self.psi_lookup_key(identity)
        if key is None:return None
        with self.engine.connect() as c:
            row=c.execute(select(self.psis).where(self.psis.c.psi==key,self.psis.c.wildcard==0)).mappings().first()
            if row:return self.psi_row(row)
            matches=[self.psi_row(r) for r in c.execute(select(self.psis).where(self.psis.c.wildcard!=0)).mappings()
                     if self.psi_matches(r['psi'],key)]
        if not matches:return None
        return sorted(matches,key=lambda r:(-len(r['psi']),r['psi']))[0]

    @staticmethod
    def lookup_user(identity):
        """User part and host of a SIP or SIPS public identity, without URI
        parameters; None for a TEL URI (a REGISTER never carries one in To)."""
        scheme,_,rest=identity.partition(':')
        if scheme not in ('sip','sips'):return None
        user,at,host=rest.partition('@')
        if not at:return None
        return user.partition(';')[0],host.partition(';')[0].lower()

    @staticmethod
    def lookup_target(definition,item,requested):
        """The one lookup rule, for stored and derived names alike.

        A User-Name that is not a private identity of the subscription is a
        lookup name. The S-CSCF sends one when the REGISTER has no
        Authorization header: it derives the private identity from the To
        URI by removing scheme, port and URI parameters, or by an alternative
        mechanism under operator policy (TS 24.229 V19.7.0 5.4.1.1 item 3).
        Mapping that name to another, real private identity is this HSS's
        operator policy. It resolves to the private identity that
        authenticates, or None:

        - stored: digest_identity_aliases maps it to that private identity;
        - derived: its user part equals the user part of the public identity
          (with or without a leading +) and its domain equals that identity's
          host, and exactly one private identity of the public identity
          allows SIP Digest.

        In both cases the target must be associated with the public identity
        and allow SIP Digest. The name is not a private identity (TS 29.228
        6.3.1): it only serves the first SIP Digest challenge, never AKA,
        and is never accepted in SAR. A name that is a real private identity
        of another subscription is refused by the caller (5002).
        """
        # A private identity of the subscription is never a lookup name, even
        # if it is not associated with this public identity.
        if requested in definition['private_identities']:return None
        aliases=definition.get('digest_identity_aliases',{})
        def digest(identity):
            return 'SIP Digest' in CxRepository.authentication_schemes({'definition':definition,'private':identity})
        candidates=[identity for identity in item['private_identities'] if identity not in aliases]
        target=aliases.get(requested)
        if target is not None:
            return target if target in candidates and digest(target) else None
        public=CxRepository.lookup_user(item['identity'])
        if public is None:return None
        user,_,domain=requested.rpartition('@')
        if not user or domain!=public[1] or user not in (public[0],public[0].lstrip('+')):return None
        eligible=[identity for identity in candidates if digest(identity)]
        return eligible[0] if len(eligible)==1 else None

    def resolve(self,public,private=None,c=None,canonical_private=False):
        if c is None:
            with self.engine.connect() as conn:
                return self.resolve(public,private,conn,canonical_private)
        details={}
        try:explicit=self.provisioned(public_key(public),'public',c,private_key(private) if private is not None else None)
        except ValueError:explicit=None  # find() names the invalid value
        if explicit:record,d,details=explicit
        else:record,d=self.find(public,'public',c)
        item=next(x for x in d['public_identities'] if x['identity']==public_key(public))
        requested=None;target=None
        if private is not None:
            try:requested=private_key(private)
            except ValueError:raise CxError(5001,reason='invalid_private_identity_format')
            target=requested
            if requested not in item['private_identities']:
                target=self.lookup_target(d,item,requested)
                if target is None:
                    # 3GPP TS 29.228 6.1.1.1, 6.1.2.1, 6.3.1: an identity that
                    # does not exist in the HSS is DIAMETER_ERROR_USER_UNKNOWN;
                    # only identities that exist and belong to different users
                    # are DIAMETER_ERROR_IDENTITIES_DONT_MATCH.
                    try:self.find(requested,'private',c)
                    except CxError as error:
                        if error.code==5001:raise CxError(5001,reason='private_identity_not_provisioned')
                    raise CxError(5002,reason='private_public_identity_mismatch')
                # Do not allow a bootstrap alias that is actually another
                # subscriber's real IMPI.
                other=c.execute(select(self.identities.c.ims_subscriber_id).where(
                    self.identities.c.identity==requested,self.identities.c.kind=='private')).first()
                if other and other[0]!=record['ims_subscriber_id']:raise CxError(5002)
            if target not in item['private_identities']:raise CxError(5002)
            # The first query has already named the owner of the requested identity.
            owner=details.get('private_owner')
            if target!=requested or owner is None:owner=self.find(target,'private',c)[0]['ims_subscriber_id']
            if owner!=record['ims_subscriber_id']:raise CxError(5002)
        return {'record':record,'definition':d,'public':item,
                'private':target if canonical_private else requested,
                'canonical_private':target,'requested_private':requested,'details':details}

    def resolved_state(self,profile,c):
        """The state as resolve() has read it, for a request that changes nothing.
        A transaction has to read it after its lock, with state()."""
        details=profile['details']
        return self.state_of(profile,details['state'] if details else self.state_row(profile,c))

    def state_row(self,profile,c):
        return c.execute(self._state,{'ident':profile['record']['ims_subscriber_id']}).mappings().first()

    def state(self,profile,c):
        return self.state_of(profile,self.state_row(profile,c))

    def state_of(self,profile,row):
        ident=profile['record']['ims_subscriber_id']
        if row:
            value=CxState(row);value.stored=dict(row)
            value['groups']=json.loads(value.pop('groups_json'));return value
        record=profile['record'];registered=bool(record.get('scscf') and record.get('scscf_timestamp'))
        groups={}
        if registered:
            try:legacy=self.legacy_profile(record)['private_identities'][0]
            except (ValueError,KeyError,IndexError):legacy=None
            for public in profile['definition']['public_identities']:
                groups[public['set_id']]={'state':'registered','pending':[],
                    'registered':self.legacy_registered(profile['definition'],public,legacy)}
        # scscf without a registration timestamp is a legacy provisioning hint,
        # not proof of an assignment. Never learn state from an initial UAR.
        return {'ims_subscriber_id':ident,'scscf':record.get('scscf') if registered else None,
                'realm':record.get('scscf_realm') if registered else None,
                'peer':record.get('scscf_peer') if registered else None,
                'registered_at':record.get('scscf_timestamp') if registered else None,'groups':groups}

    @staticmethod
    def legacy_registered(definition,public,legacy_private):
        """Who is registered when only the legacy record says "registered".

        That record has one S-CSCF name and one timestamp and no private
        identity. With one private identity in the set it is that one. With
        several, exactly one is named: the private identity of the legacy
        record when the set has it, else the first that is not a lookup
        alias. Naming all of them would list registrations that never took
        place, and Cx operations (PPR, RTR) would address identities the
        S-CSCF does not know.
        """
        aliases=definition.get('digest_identity_aliases',{})
        candidates=[identity for identity in public['private_identities'] if identity not in aliases]
        if len(candidates)<=1:return list(candidates)
        if legacy_private in candidates:return [legacy_private]
        return candidates[:1]

    @staticmethod
    def group(state,set_id):
        return state['groups'].get(set_id,{'state':'not_registered','registered':[],'pending':[]})

    def is_saved(self,state,record):
        """True when the state and its copy in the IMS record are in the database
        already. A phone that registers again usually changes nothing."""
        stored=getattr(state,'stored',None)
        if not stored or not stored['registered_at'] or not any(g['registered'] for g in state['groups'].values()):return False
        mirror={'scscf':'scscf','realm':'scscf_realm','peer':'scscf_peer','registered_at':'scscf_timestamp'}
        return (all(state.get(name)==stored[name]==record.get(column) for name,column in mirror.items())
                and json.loads(stored['groups_json'])==state['groups'])

    def save(self,state,c,record=None):
        """record is the IMS record as the request has read it. With it, nothing
        is written when nothing changes."""
        if record is not None and self.is_saved(state,record):return
        state=deepcopy(dict(state));ident=state['ims_subscriber_id'];now=datetime.now(timezone.utc).replace(tzinfo=None)
        groups=state.pop('groups');state.update(groups_json=json.dumps(groups),updated_at=now)
        registered=any(g['registered'] for g in groups.values())
        if not registered:state['registered_at']=None
        elif not state.get('registered_at'):state['registered_at']=now
        # Fully released state has no reason to retain a runtime row.
        empty = (not any(g.get('registered') or g.get('pending') or
                         g.get('state') == 'unregistered' or g.get('scscf')
                         for g in groups.values()) and not state.get('scscf'))
        if empty:
            c.execute(delete(self.states).where(self.states.c.ims_subscriber_id==ident))
        # rowcount is the number of rows found, also when nothing in them changes
        elif not c.execute(self._save_state,dict(state,ident=ident)).rowcount:
            c.execute(self.states.insert().values(**state))
        # Keep existing Admin/statistics/API consumers synchronized. Pending
        # authentication stores routing but never stamps a successful registration.
        c.execute(self._save_record,dict(ident=ident,scscf=state['scscf'],scscf_realm=state['realm'],
            scscf_peer=state['peer'],scscf_timestamp=state['registered_at']))

    def force_clear_registration(self, ident, operator, reason, audit_id):
        """Explicit administrative HSS-only cleanup; never contacts S-CSCF."""
        if not operator or not operator.strip():raise ValueError('Operator identity is required')
        if not reason or len(reason.strip()) < 12:raise ValueError('Reason must contain at least 12 characters')
        with self.transaction([ident]) as c:
            record=self.record(ident,c)
            row=c.execute(select(self.states).where(self.states.c.ims_subscriber_id==ident).with_for_update()).mappings().first()
            previous={'ims':{'scscf':record.get('scscf'), 'scscf_peer':record.get('scscf_peer'),
                             'scscf_realm':record.get('scscf_realm'),
                             'scscf_timestamp':str(record.get('scscf_timestamp') or '')},
                      'cx_state':dict(row) if row else None}
            # Persist the complete previous state and audit before clearing it,
            # in the same database transaction.
            c.execute(self.force_audit.insert().values(audit_id=audit_id,
                ims_subscriber_id=ident,operator=operator.strip(),reason=reason.strip(),
                previous_state=json.dumps(previous,default=str),
                created_at=datetime.now(timezone.utc).replace(tzinfo=None)))
            c.execute(delete(self.states).where(self.states.c.ims_subscriber_id==ident))
            c.execute(update(self.ims).where(self.ims.c.ims_subscriber_id==ident).values(
                scscf=None,scscf_realm=None,scscf_peer=None,scscf_timestamp=None))
        return {'status':'locally_cleared','audit_id':audit_id,'ims_subscriber_id':ident,
                'scscf_notified':False,'subscriber_deleted':False,
                'warning':'HSS state cleared only. S-CSCF SIP contacts may remain active.'}

    def emergency_delete_subscriber(self, subscriber_id, operator, reason, audit_id):
        """Last-resort native deletion without loading/validating corrupt Cx JSON.

        Only known subscriber-owned rows are removed. Database FK errors roll
        back the entire native deletion; unknown dependent tables are NOT
        bypassed with FOREIGN_KEY_CHECKS=0.
        """
        if not operator or not operator.strip():raise ValueError('Operator identity is required')
        if not reason or len(reason.strip()) < 12:raise ValueError('Reason must contain at least 12 characters')
        with self.transaction() as c:
            subscriber=c.execute(select(self.sub).where(
                self.sub.c.subscriber_id==subscriber_id).with_for_update()).mappings().first()
            if not subscriber:raise CxError(5001,reason='subscriber_not_found')
            subscriber=dict(subscriber)
            imsi=subscriber['imsi']
            ims_rows=[dict(r) for r in c.execute(select(self.ims).where(
                self.ims.c.imsi==imsi).with_for_update()).mappings()]
            ids=[r['ims_subscriber_id'] for r in ims_rows]
            prior=[]
            for ident in ids:
                state=c.execute(select(self.states).where(
                    self.states.c.ims_subscriber_id==ident)).mappings().first()
                profile=c.execute(select(self.profiles).where(
                    self.profiles.c.ims_subscriber_id==ident)).mappings().first()
                prior.append({'ims_subscriber_id':ident,'legacy':next(x for x in ims_rows if x['ims_subscriber_id']==ident),
                              'cx_state':dict(state) if state else None,
                              'profile_present':profile is not None})
            # Audit survives deletion and is written in the SAME transaction.
            c.execute(self.force_audit.insert().values(
                audit_id=audit_id,ims_subscriber_id=ids[0] if ids else 0,
                operator=operator.strip(),reason='EMERGENCY_DELETE: '+reason.strip(),
                previous_state=json.dumps({'subscriber_id':subscriber_id,'imsi':imsi,
                    'ims_subscriptions':prior,'scscf_notified':False},default=str),
                created_at=datetime.now(timezone.utc).replace(tzinfo=None)))
            for ident in ids:
                c.execute(delete(self.identities).where(self.identities.c.ims_subscriber_id==ident))
                c.execute(delete(self.profiles).where(self.profiles.c.ims_subscriber_id==ident))
                c.execute(delete(self.states).where(self.states.c.ims_subscriber_id==ident))
                c.execute(delete(self.ims).where(self.ims.c.ims_subscriber_id==ident))
            c.execute(delete(self.sub).where(self.sub.c.subscriber_id==subscriber_id))
            # Delete credentials only if no other subscriber owns them.
            auc_id=subscriber.get('auc_id')
            if auc_id is not None and not c.execute(select(self.sub.c.subscriber_id).where(
                    self.sub.c.auc_id==auc_id)).first():
                c.execute(delete(self.auc).where(self.auc.c.auc_id==auc_id))
        return {'status':'native_deleted','subscriber_id':subscriber_id,
                'ims_subscriber_ids':ids,'audit_id':audit_id,
                'scscf_notified':False,'network_registration_may_remain':True,
                'warning':'Native NucleoSDM subscriber deleted. External UDR/PCF state is not part of this transaction.'}

    def credential(self,profile,c):
        subscriber=c.execute(select(self.sub).where(self.sub.c.imsi==profile['record']['imsi'])).mappings().first()
        if not subscriber:raise CxError(5001,reason='native_subscriber_not_found')
        auc=c.execute(select(self.auc).where(self.auc.c.auc_id==subscriber['auc_id']).with_for_update()).mappings().first()
        if not auc:raise CxError(5001,reason='native_auc_not_found')
        return dict(subscriber),dict(auc)

    @staticmethod
    def validate_live_ifc(xml_text):
        """Only iFC nodes are editable; public identities and registration state are not."""
        if not isinstance(xml_text,str) or len(xml_text)>131072 or '<!DOCTYPE' in xml_text.upper() or '<!ENTITY' in xml_text.upper():
            raise ValueError('Invalid or oversized iFC XML')
        try:root=ET.fromstring('<IFCList>'+xml_text+'</IFCList>')
        except ET.ParseError as error:raise ValueError('Invalid iFC XML') from error
        if (root.text or '').strip() or any((child.tail or '').strip() for child in root):
            raise ValueError('Unexpected text outside InitialFilterCriteria')
        if any(child.tag!='InitialFilterCriteria' for child in root):
            raise ValueError('Only InitialFilterCriteria elements are allowed')
        for ifc in root:
            if ifc.find('Priority') is None or ifc.find('ApplicationServer/ServerName') is None:
                raise ValueError('Each iFC needs Priority and ApplicationServer/ServerName')
        return ''.join(ET.tostring(child,encoding='unicode') for child in root)

    def live_ifc_get(self,profile_id,set_id):
        with self.engine.connect() as c:
            record=self.record(profile_id,c);d=self.definition(record,c)
            if set_id not in {p['set_id'] for p in d['public_identities']}:raise ValueError('Unknown IRS')
            row=c.execute(select(self.live_ifc).where(self.live_ifc.c.ims_subscriber_id==profile_id,self.live_ifc.c.set_id==set_id)).mappings().first()
            profile={'record':record,'definition':d,'public':next(p for p in d['public_identities'] if p['set_id']==set_id)}
            if row:return {'set_id':set_id,'version':row['version'],'ifc_xml':row['ifc_xml'],'source':'override'}
            root=ET.fromstring(self.user_data(profile,connection=c))
            fragment=''.join(ET.tostring(x,encoding='unicode') for sp in root.findall('ServiceProfile') for x in sp.findall('InitialFilterCriteria'))
            return {'set_id':set_id,'version':0,'ifc_xml':fragment,'source':'template'}

    def live_ifc_save(self,profile_id,set_id,xml_text,expected_version):
        fragment=self.validate_live_ifc(xml_text)
        with self.transaction([profile_id]) as c:
            record=self.record(profile_id,c);d=self.definition(record,c)
            if not c.execute(select(self.profiles.c.ims_subscriber_id).where(self.profiles.c.ims_subscriber_id==profile_id)).first():
                raise ValueError('Explicit Cx profile required for live edits')
            if set_id not in {p['set_id'] for p in d['public_identities']}:raise ValueError('Unknown IRS')
            row=c.execute(select(self.live_ifc).where(self.live_ifc.c.ims_subscriber_id==profile_id,self.live_ifc.c.set_id==set_id).with_for_update()).mappings().first()
            version=row['version'] if row else 0
            if version!=expected_version:raise ValueError('Version conflict: reload before saving')
            values={'ifc_xml':fragment,'version':version+1,'updated_at':datetime.now(timezone.utc).replace(tzinfo=None)}
            if row:c.execute(update(self.live_ifc).where(self.live_ifc.c.ims_subscriber_id==profile_id,self.live_ifc.c.set_id==set_id).values(**values))
            else:c.execute(self.live_ifc.insert().values(ims_subscriber_id=profile_id,set_id=set_id,**values))
            return {'set_id':set_id,'version':version+1,'saved':True}

    def live_ifc_version(self,profile_id,set_id):
        with self.engine.connect() as c:
            row=c.execute(select(self.live_ifc.c.version).where(
                self.live_ifc.c.ims_subscriber_id==profile_id,self.live_ifc.c.set_id==set_id)).first()
            return int(row[0]) if row else 0

    def ppr_history(self,profile_id,set_id=None,limit=50):
        with self.engine.connect() as c:
            query=select(self.ppr_audit).where(self.ppr_audit.c.ims_subscriber_id==profile_id)
            if set_id is not None:query=query.where(self.ppr_audit.c.set_id==set_id)
            rows=c.execute(query.order_by(self.ppr_audit.c.created_at.desc()).limit(min(max(int(limit),1),100))).mappings()
            return [dict(r) for r in rows]

    def ppr_begin(self,profile_id,set_id,private_identity,scscf,expected_version=None,*,realm,peer):
        """Lock version and registration state; snapshot immutable effective user-data."""
        with self.transaction([profile_id]) as c:
            record=self.record(profile_id,c);definition=self.definition(record,c)
            state=self.state({'record':record,'definition':definition},c)
            group=(state.get('groups') or {}).get(set_id) or {}
            if private_identity not in (group.get('registered') or []):raise ValueError('Selected IMPI is not registered in this IRS')
            if not all((scscf,realm,peer)) or (scscf,realm,peer)!=tuple(group.get(k) for k in ('scscf','realm','peer')):
                raise ValueError('Assigned S-CSCF route changed; reload')
            row=c.execute(select(self.live_ifc).where(self.live_ifc.c.ims_subscriber_id==profile_id,self.live_ifc.c.set_id==set_id)).mappings().first()
            version=int(row['version']) if row else 0
            if expected_version is not None and version!=expected_version:raise ValueError('Version conflict; reload before push')
            aliases=definition.get('digest_identity_aliases') or {}
            public=next((p for p in definition['public_identities'] if p['set_id']==set_id and
                         private_identity in {aliases.get(i,i) for i in p['private_identities']}),None)
            if public is None:raise ValueError('IMPI not associated with selected IRS')
            profile={'record':record,'definition':definition,'public':public}
            digest=hashlib.sha256(self.user_data(profile,private_identity,connection=c).encode('utf-8')).hexdigest()
            operation_id=uuid.uuid4().hex
            c.execute(self.ppr_audit.insert().values(operation_id=operation_id,ims_subscriber_id=profile_id,
                set_id=set_id,private_identity=private_identity,scscf=scscf,profile_version=version,
                profile_sha256=digest,status='pending',created_at=datetime.now(timezone.utc).replace(tzinfo=None)))
            return {'operation_id':operation_id,'version':version,'sha256':digest}

    def ppr_finish(self,operation_id,status,result):
        now=datetime.now(timezone.utc).replace(tzinfo=None)
        with self.engine.begin() as c:
            row=c.execute(select(self.ppr_audit).where(self.ppr_audit.c.operation_id==operation_id).with_for_update()).mappings().first()
            if row is None:raise ValueError('Unknown PPR operation')
            if row['status']!='pending':raise ValueError('PPR already finalized')
            c.execute(update(self.ppr_audit).where(self.ppr_audit.c.operation_id==operation_id).values(
                status=status,response_json=json.dumps({key:result.get(key) for key in
                    ('status','operation','elapsed_seconds','diagnostics','result')},default=str),completed_at=now))
            current=c.execute(select(self.live_ifc.c.version).where(self.live_ifc.c.ims_subscriber_id==row['ims_subscriber_id'],
                self.live_ifc.c.set_id==row['set_id'])).first()
            return {'saved_version':int(current[0]) if current else 0,
                    'acknowledged_version':row['profile_version'] if status=='success' else None,
                    'stale_after_push':(int(current[0]) if current else 0)!=row['profile_version']}

    def user_data(self,profile,private=None,*,connection=None,alias_ind=False):
        root=self.xml(profile['record']);d=profile['definition'];set_id=profile['public']['set_id']
        private=private or d['private_identities'][0]
        # TS 29.228 Annex A: PrivateID is the first element of IMSSubscription.
        if root.find('PrivateID') is None:root.insert(0,ET.Element('PrivateID'))
        root.find('PrivateID').text=private
        wanted=[x for x in d['public_identities'] if x['set_id']==set_id]
        by_key={x['identity']:x for x in wanted};seen=set()
        service_profiles=root.findall('ServiceProfile')
        if not service_profiles:service_profiles=[ET.SubElement(root,'ServiceProfile')]
        for sp in service_profiles:
            for element in list(sp.findall('PublicIdentity')):
                try:key=public_key(element.findtext('Identity',''))
                except ValueError:key=''
                if key not in by_key:sp.remove(element);continue
                seen.add(key);bar=element.find('BarringIndication')
                if bar is None:bar=ET.Element('BarringIndication');element.insert(0,bar)
                bar.text='1' if by_key[key]['barred'] else '0'
        for item in wanted:
            if item['identity'] in seen:continue
            element=ET.Element('PublicIdentity')
            # TS 29.228 Annex A: PublicIdentity precedes InitialFilterCriteria.
            service_profiles[0].insert(len(service_profiles[0].findall('PublicIdentity')),element)
            ET.SubElement(element,'BarringIndication').text='1' if item['barred'] else '0'
            ET.SubElement(element,'Identity').text=item['identity']
        # Replace only iFC nodes in the selected IRS; preserve PublicIdentity and barring.
        with (nullcontext(connection) if connection is not None else self.engine.connect()) as c:
            row=c.execute(select(self.live_ifc.c.ifc_xml).where(
                self.live_ifc.c.ims_subscriber_id==profile['record']['ims_subscriber_id'],
                self.live_ifc.c.set_id==set_id)).first()
        if row:
            overrides=ET.fromstring('<IFCList>'+row[0]+'</IFCList>')
            for sp in service_profiles:
                for element in list(sp.findall('InitialFilterCriteria')):sp.remove(element)
            for element in overrides:
                service_profiles[0].append(element)
        for sp in service_profiles:
            if not sp.findall('PublicIdentity'):root.remove(sp)
        if alias_ind:self.alias_groups(root,set_id)
        else:self.strip_alias_groups(root)
        return ET.tostring(root,encoding='unicode')

    @staticmethod
    def strip_alias_groups(root):
        """Without AliasInd negotiated no AliasIdentityGroupID is sent (TS 29.229
        7.2.1); a template may carry some. Extensions left empty go too."""
        for identity in root.iter('PublicIdentity'):
            first=identity.find('Extension')
            second=first.find('Extension') if first is not None else None
            if second is None:continue
            for element in second.findall('AliasIdentityGroupID'):second.remove(element)
            if not len(second):first.remove(second)
            if not len(first):identity.remove(first)

    @staticmethod
    def alias_groups(root,set_id):
        """AliasInd (TS 29.229 7.2.1): every Public User Identity gets an
        AliasIdentityGroupID (TS 29.228 7.7). Identities that share a service
        profile within an implicit registration set are aliases (TS 23.008), so
        the group is the service profile: one ID per ServiceProfile of the set.
        The element goes to PublicIdentity/Extension/Extension, after
        IdentityType and WildcardedPSI, and after DisplayName (Annex A)."""
        def child(parent,tag,after):
            found=parent.find(tag)
            if found is not None:return found
            element=ET.Element(tag);position=0
            for index,existing in enumerate(list(parent)):
                if existing.tag in after:position=index+1
            parent.insert(position,element);return element
        for number,sp in enumerate(root.findall('ServiceProfile'),start=1):
            for identity in sp.findall('PublicIdentity'):
                first=child(identity,'Extension',('BarringIndication','Identity'))
                second=child(first,'Extension',('IdentityType','WildcardedPSI'))
                group=child(second,'AliasIdentityGroupID',('DisplayName',))
                group.text=f'{set_id}-{number}'
