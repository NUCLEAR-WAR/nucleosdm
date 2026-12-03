# NucleoSDM release checklist

1. Pass Linux CI, package/image builds and backend migration tests. Validate
   live Cx and other enabled interfaces separately for the intended deployment.
2. Update `lib/version.py` (`__version__`, PEP 440), `CHANGELOG.md`, and
   `debian/changelog` (Debian version ordering). Keep schema numbering separate.
3. Verify NOTICE, licenses, provenance and corresponding source are included
   in distributions, packages and images.
4. Merge reviewed release changes into `main`. Create a release tag only when
   ready to publish. Example: source `1.0.0rc1`, Debian `1.0.0~rc1`, Git tag
   `v1.0.0-rc.1` and image `1.0.0-rc.1`.
5. The GHCR publisher only runs in `NUCLEAR-WAR/nucleosdm`. It embeds the exact
   source-commit URL. Candidate tags never overwrite `latest`; only a numeric
   stable `vX.Y.Z` tag does so. Builds alone do not publish packages.
6. Publish candidates as GitHub prereleases with validated artifacts and known
   limitations. Source version metadata alone is not a published release.
7. Protect `main` and require test, lint, packaging and image-build checks once
   their first workflow runs have created the checks.

Historical changelog entries remain as provenance, not NucleoSDM releases.
The baseline tag is `migration/pyhss-devel-e824807`. Keep the old fork intact.
