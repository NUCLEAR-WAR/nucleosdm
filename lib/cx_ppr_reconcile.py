# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Post-PPA HSS cleanup for a private identity the S-CSCF does not know.

A Push-Profile-Answer with the 3GPP Experimental-Result-Code
DIAMETER_ERROR_USER_UNKNOWN (5001, 3GPP TS 29.229 6.2.2.1) comes from the
S-CSCF the HSS has stored for the registration set: that S-CSCF holds no
registration of the private identity the request named. The HSS state that
lists it as registered is stale, for example after a restart of the S-CSCF,
which loses its registrations without a Server-Assignment-Request.

Only a correlated answer may invoke this operation. All writes occur under the
subscriber lock, and only if the identity is still listed for the S-CSCF the
request was sent to.
"""
from copy import deepcopy

VENDOR_3GPP = 10415
DIAMETER_ERROR_USER_UNKNOWN = 5001


def is_user_unknown(result):
    """True for a correlated PPA that carries the 3GPP experimental 5001.

    The base Result-Code 5001 is DIAMETER_AVP_UNSUPPORTED (RFC 6733 7.1.5) and
    says nothing about the registration.
    """
    if not isinstance(result, dict):
        return False
    return (result.get('experimental_vendor_id') == VENDOR_3GPP
            and result.get('experimental_result_code') == DIAMETER_ERROR_USER_UNKNOWN)


def reconcile_ppr_user_unknown(repo, subscriber_id, registration_set, private_identity, scscf):
    with repo.transaction([subscriber_id]) as connection:
        record = repo.record(subscriber_id, connection)
        definition = repo.definition(record, connection)
        current = repo.state({'record': record, 'definition': definition}, connection)
        actual_group = (current.get('groups') or {}).get(registration_set)
        if actual_group is None or actual_group.get('scscf') != scscf:
            return {'hss_state_reconciled': False, 'reconciliation_status': 'state_changed',
                    'message': 'Concurrent Cx change; registration state not overwritten'}
        registered = list(actual_group.get('registered') or [])
        if private_identity not in registered:
            return {'hss_state_reconciled': False, 'reconciliation_status': 'identity_not_registered'}
        group = deepcopy(actual_group)
        group['registered'] = [i for i in registered if i != private_identity]
        group['pending'] = [i for i in group.get('pending', []) if i != private_identity]
        group['known_private'] = [i for i in group.get('known_private', []) if i != private_identity]
        if group['registered']:
            group['state'] = 'registered'
        else:
            # The S-CSCF knows none of this set's identities any more: the
            # set is no longer assigned to it. Other sets are not touched.
            group.update(state='not_registered', registered=[], pending=[], known_private=[])
            for key in ('scscf', 'realm', 'peer', 'registered_at'):
                group.pop(key, None)
        current['groups'][registration_set] = group
        active = [g for g in current['groups'].values()
                  if g.get('registered') or g.get('state') == 'unregistered' or g.get('pending')]
        if not active:
            current.update(scscf=None, realm=None, peer=None, registered_at=None)
        else:
            remaining_servers = {g.get('scscf') for g in active if g.get('scscf')}
            if remaining_servers and current.get('scscf') not in remaining_servers:
                if len(remaining_servers) == 1:
                    current['scscf'] = next(iter(remaining_servers))
                else:
                    current.update(scscf=None, realm=None, peer=None)
        repo.save(current, connection)
        return {'hss_state_reconciled': True, 'reconciliation_status': 'updated',
                'affected_registration_set': registration_set,
                'affected_private_identity': private_identity,
                'scscf_assignment_cleared': not bool(group.get('scscf')) and not group.get('registered'),
                'remaining_registered_impis': sum(len(g.get('registered') or []) for g in current['groups'].values())}
