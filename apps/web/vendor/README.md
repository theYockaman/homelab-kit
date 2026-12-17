# Vendored packages

`theyockaman-ui-0.7.0-a987a0c.tgz` is `@theyockaman/ui` (the owner's component library, repo theYockaman/ui-kit)
built from `main` at commit `a987a0c`. The kit is published only to GitHub Packages, which needs a token, so the web app
depends on this file instead (`"@theyockaman/ui": "file:vendor/theyockaman-ui-0.7.0-a987a0c.tgz"`). `npm install` and
the Docker build then work without one.

To update it:

1. In a ui-kit checkout: `npm run build && npm pack -w @theyockaman/ui`. (On Windows the build's index step fails on a
   path bug in `scripts/gen-index.mjs`; build in WSL or a `node:24` container instead.)
2. Copy the new `.tgz` here, named with the commit (`theyockaman-ui-<version>-<commit>.tgz`), and delete the old one.
3. Point `apps/web/package.json` at the new file, run `npm install` in `apps/web`, and commit the lockfile.

Once the kit can be installed without a token, switch to the registry version and delete this folder.
