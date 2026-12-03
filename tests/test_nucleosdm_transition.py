# Copyright 2026 NUCLEAR-WAR and NucleoSDM contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuration transition and public source access without opening subscriber data."""
import pytest

from test_cx_api_provisioning import api_client  # noqa: F401
from test_cx_registration import lab  # noqa: F401


def test_new_config_takes_precedence_over_legacy(tmp_path, monkeypatch):
    import nucleosdm_config as cfg

    monkeypatch.setattr(cfg, 'config', cfg.config)
    new = tmp_path / 'new.yaml'
    old = tmp_path / 'old.yaml'
    new.write_text('project: new\n')
    old.write_text('project: old\n')
    monkeypatch.setenv('NUCLEOSDM_CONFIG', str(new))
    monkeypatch.setenv('PYHSS_CONFIG', str(old))
    cfg.load_config()
    assert cfg.config == {'project': 'new'}
    monkeypatch.delenv('NUCLEOSDM_CONFIG')
    cfg.load_config()
    assert cfg.config == {'project': 'old'}


def test_missing_explicit_new_config_does_not_silently_use_legacy(tmp_path, monkeypatch):
    import nucleosdm_config as cfg

    old = tmp_path / 'old.yaml'
    old.write_text('project: old\n')
    monkeypatch.setenv('NUCLEOSDM_CONFIG', str(tmp_path / 'missing.yaml'))
    monkeypatch.setenv('PYHSS_CONFIG', str(old))
    with pytest.raises(SystemExit):
        cfg.load_config()


def test_redis_new_credentials_and_legacy_fallback(monkeypatch):
    from messaging import redis_auth

    monkeypatch.setenv('NUCLEOSDM_REDIS_USERNAME', 'new-user')
    monkeypatch.setenv('NUCLEOSDM_REDIS_PASSWORD', 'new-test-only')
    monkeypatch.setenv('PYHSS_REDIS_USERNAME', 'old-user')
    monkeypatch.setenv('PYHSS_REDIS_PASSWORD', 'old-test-only')
    assert redis_auth() == {'username': 'new-user', 'password': 'new-test-only'}
    monkeypatch.delenv('NUCLEOSDM_REDIS_USERNAME')
    monkeypatch.delenv('NUCLEOSDM_REDIS_PASSWORD')
    assert redis_auth() == {'username': 'old-user', 'password': 'old-test-only'}


def test_corresponding_source_is_public_but_subscriber_data_stays_locked(api_client, monkeypatch):
    client, module, _ = api_client
    monkeypatch.setattr(module, 'lockProvisioning', True)
    monkeypatch.setattr(module, 'sourceUrl', 'https://example.invalid/nucleosdm/source')
    response = client.get('/source')
    assert response.status_code == 302
    assert response.headers['Location'] == 'https://example.invalid/nucleosdm/source'
    assert client.get('/subscriber/1').status_code == 401
