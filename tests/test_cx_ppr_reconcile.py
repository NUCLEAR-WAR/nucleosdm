# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A PPA with DIAMETER_ERROR_USER_UNKNOWN removes the stale registration."""
import copy
from contextlib import contextmanager

from cx_ppr_reconcile import is_user_unknown, reconcile_ppr_user_unknown
from cx_repository import CxRepository

SCSCF = 'sip:scscf.example.invalid'


class Repo:
    def __init__(self, groups):
        self.saved = 0
        self.value = {'ims_subscriber_id': 7, 'scscf': SCSCF, 'realm': 'example.invalid', 'peer': 'peer',
                      'registered_at': 'time', 'groups': copy.deepcopy(groups)}

    @contextmanager
    def transaction(self, ids):
        yield None

    def record(self, ident, c):
        return {'ims_subscriber_id': ident}

    def definition(self, record, c):
        return {}

    def state(self, profile, c):
        return copy.deepcopy(self.value)

    def save(self, state, c):
        self.saved += 1
        self.value = copy.deepcopy(state)


def group(*registered, **more):
    value = {'state': 'registered', 'registered': list(registered), 'pending': [],
             'known_private': list(registered), 'scscf': SCSCF, 'realm': 'example.invalid', 'peer': 'peer'}
    value.update(more)
    return value


def test_only_the_3gpp_experimental_5001_counts():
    assert is_user_unknown({'status': 'diameter_error', 'experimental_vendor_id': 10415,
                            'experimental_result_code': 5001})
    # RFC 6733 Result-Code 5001 is DIAMETER_AVP_UNSUPPORTED
    assert not is_user_unknown({'status': 'diameter_error', 'result_code': 5001})
    assert not is_user_unknown({'status': 'diameter_error', 'experimental_vendor_id': 10415,
                                'experimental_result_code': 5012})
    assert not is_user_unknown({'status': 'diameter_error', 'experimental_vendor_id': 0,
                                'experimental_result_code': 5001})
    assert not is_user_unknown({'status': 'success', 'result_code': 2001})
    assert not is_user_unknown(None)


def test_stale_identity_leaves_and_the_registered_one_stays():
    repo = Repo({'voice': group('real@example.invalid', 'stale@example.invalid')})
    result = reconcile_ppr_user_unknown(repo, 7, 'voice', 'stale@example.invalid', SCSCF)
    assert result['hss_state_reconciled'] and result['reconciliation_status'] == 'updated'
    assert result['remaining_registered_impis'] == 1 and not result['scscf_assignment_cleared']
    voice = repo.value['groups']['voice']
    assert voice['registered'] == ['real@example.invalid'] and voice['state'] == 'registered'
    assert voice['known_private'] == ['real@example.invalid'] and voice['scscf'] == SCSCF
    assert repo.value['scscf'] == SCSCF and repo.value['registered_at'] == 'time'


def test_last_identity_releases_the_set_only():
    other = group('other@example.invalid')
    repo = Repo({'voice': group('stale@example.invalid'), 'data': other})
    result = reconcile_ppr_user_unknown(repo, 7, 'voice', 'stale@example.invalid', SCSCF)
    assert result['hss_state_reconciled'] and result['scscf_assignment_cleared']
    voice = repo.value['groups']['voice']
    assert voice['state'] == 'not_registered' and voice['registered'] == [] and 'scscf' not in voice
    assert repo.value['groups']['data'] == other and repo.value['scscf'] == SCSCF

    repo = Repo({'voice': group('stale@example.invalid')})
    result = reconcile_ppr_user_unknown(repo, 7, 'voice', 'stale@example.invalid', SCSCF)
    assert result['hss_state_reconciled'] and result['remaining_registered_impis'] == 0
    assert repo.value['scscf'] is None and repo.value['registered_at'] is None


def test_nothing_is_written_when_the_state_moved_on():
    # the set was assigned to another S-CSCF while the answer was on its way
    repo = Repo({'voice': group('stale@example.invalid', scscf='sip:other.example.invalid')})
    result = reconcile_ppr_user_unknown(repo, 7, 'voice', 'stale@example.invalid', SCSCF)
    assert result == {'hss_state_reconciled': False, 'reconciliation_status': 'state_changed',
                      'message': 'Concurrent Cx change; registration state not overwritten'}
    # the identity deregistered in the meantime
    repo2 = Repo({'voice': group('real@example.invalid')})
    result = reconcile_ppr_user_unknown(repo2, 7, 'voice', 'stale@example.invalid', SCSCF)
    assert result['reconciliation_status'] == 'identity_not_registered'
    # an unknown set
    repo3 = Repo({'voice': group('real@example.invalid')})
    assert reconcile_ppr_user_unknown(repo3, 7, 'data', 'real@example.invalid', SCSCF)[
        'reconciliation_status'] == 'state_changed'
    assert repo.saved == repo2.saved == repo3.saved == 0


def test_legacy_record_names_one_registered_identity():
    """A legacy "registered" record has no private identity: never list all."""
    public = {'identity': 'sip:user@example.invalid', 'set_id': 'voice',
              'private_identities': ['first@example.invalid', 'second@example.invalid']}
    one = dict(public, private_identities=['only@example.invalid'])
    assert CxRepository.legacy_registered({}, one, None) == ['only@example.invalid']
    assert CxRepository.legacy_registered({}, public, 'second@example.invalid') == ['second@example.invalid']
    assert CxRepository.legacy_registered({}, public, 'elsewhere@example.invalid') == ['first@example.invalid']
    assert CxRepository.legacy_registered({}, public, None) == ['first@example.invalid']
    # a lookup alias is not a registration identity
    aliases = {'digest_identity_aliases': {'first@example.invalid': 'second@example.invalid'}}
    assert CxRepository.legacy_registered(aliases, public, 'first@example.invalid') == ['second@example.invalid']
    assert CxRepository.legacy_registered({}, dict(public, private_identities=[]), None) == []
