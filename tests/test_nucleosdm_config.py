# Copyright 2025 Lennart Rosam <hello@takuto.de>
# SPDX-License-Identifier: AGPL-3.0-or-later
from unittest import TestCase

from nucleosdm_config import config, validate_config


class ConfigValidationTest(TestCase):
    def setUp(self):
        import nucleosdm_config
        self._saved_config = dict(nucleosdm_config.config) if nucleosdm_config.config else {}

    def tearDown(self):
        import nucleosdm_config
        nucleosdm_config.config = self._saved_config

    def test_valid_reject_causes(self):
        """Valid reject cause values should pass validation."""
        import nucleosdm_config
        for value in ('IMSI_UNKNOWN', 'ROAMING_NOT_ALLOWED'):
            with self.subTest(value=value):
                nucleosdm_config.config = {
                    'hss': {
                        'roaming': {
                            'inbound': {
                                'reject_unknown_imsis_with': value
                            }
                        }
                    }
                }
                validate_config()

    def test_config_passes_with_empty_or_nested_missing(self):
        """Config should pass validation when nested keys are missing."""
        import nucleosdm_config
        for cfg in ({}, {'hss': {}}, {'hss': {'roaming': {}}}, {'hss': {'roaming': {'inbound': {}}}}):
            with self.subTest(config=cfg):
                nucleosdm_config.config = cfg
                validate_config()

    def test_invalid_value_raises(self):
        """Invalid value should cause sys.exit."""
        import nucleosdm_config
        nucleosdm_config.config = {
            'hss': {
                'roaming': {
                    'inbound': {
                        'reject_unknown_imsis_with': 'INVALID_CAUSE'
                    }
                }
            }
        }
        with self.assertRaises(SystemExit):
            validate_config()
