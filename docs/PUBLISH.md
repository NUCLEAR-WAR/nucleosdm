# Publishing the prepared repository

The original `NUCLEAR-WAR/pyhss` fork must remain intact. These commands target
only `NUCLEAR-WAR/nucleosdm`; do not mirror-push to the fork.

## From the prepared Git bundle

Create an empty public GitHub repository named `nucleosdm` under `NUCLEAR-WAR`.
Do not initialize it with a README, license or gitignore, because the imported
history already contains those files. Authenticate Git to your own account.

Place `nucleosdm.bundle` beside the directory where you want the checkout:

```sh
git clone --branch main nucleosdm.bundle nucleosdm
cd nucleosdm
git branch devel origin/devel
git remote set-url origin https://github.com/NUCLEAR-WAR/nucleosdm.git
git push --atomic origin main devel refs/tags/migration/pyhss-devel-e824807
```

The bundle contains both new branch heads, the baseline tag and the complete
reachable Git ancestry. A source ZIP does not contain Git history and must not
be used as a replacement for the bundle when preserving authorship.

Set `main` as the default branch. Run and inspect the Actions checks. Configure
branch protections after check names exist. Review package visibility and
permissions before running the separate image publisher. No release tag is
included in the prepared migration; release publication is a later step.

Issues, pull requests, stars, secrets and old release assets are not copied
by a Git push. Existing URLs and branches in the historical fork remain in
place. Add a forwarding notice there only as a separate intentional change.
