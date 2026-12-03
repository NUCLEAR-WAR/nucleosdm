# Copyright 2023-2024 David Kneipp <david@davidkneipp.com>
# Copyright 2024-2025 Lennart Rosam <hello@takuto.de>
# Copyright 2024-2025 Alexander Couzens <lynxis@fe80.eu>
# Copyright 2026 NUCLEAR-WAR and NucleoSDM contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
from version import __version__


class Banners:
    def _banner(self, service):
        return f"\nNucleoSDM {__version__} | {service}\n"

    def diameterService(self):
        return self._banner("Diameter Service")

    def hssService(self):
        return self._banner("HSS Service")

    def georedService(self):
        return self._banner("Geographic Redundancy Service")

    def metricService(self):
        return self._banner("Metric Service")

    def logService(self):
        return self._banner("Log Service")

    def databaseService(self):
        return self._banner("Database Service")

    def gsupService(self):
        return self._banner("GSUP Service")
