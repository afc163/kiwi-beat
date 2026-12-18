# KiwiBeat site

English | [简体中文](./README-zh_CN.md)

## Development

Requires Node.js 24+, pnpm 10+ and GNU Make. Run from the repository root:

```bash
make install-site
make dev-site
```

Open [localhost:8081](http://localhost:8081). After editing manuals or navigation, run
`pnpm --dir site run site-data` and refresh.

Checks: `make check-site` (types), `make test-site` (tests).

## Key files

| Purpose | Location |
| --- | --- |
| Locales, routes and metadata | `docs.config.json`, `site.config.ts` |
| Homepage sections | `src/pages/home/` |
| Homepage translations | `src/i18n/messages/` |
| Manuals and navigation | `content/manual/<locale>/`, `content/manual/navigation.json` |
| Illustrations and static assets | `src/assets/`, `public/` |

Prefix public asset URLs with `siteConfig.baseURL` to support subpath hosting.

## Build and deploy

To check the GitHub Pages build locally:

```bash
export SITE_BASE_PATH=/kiwi-beat/
export VITE_SITE_ORIGIN=https://galacean.github.io
make check-site
make build-site
make test-site
```

Output: `site/dist/`, including manuals, search indexes and route HTML.
Use `/` for root hosting; otherwise, surround `SITE_BASE_PATH` with slashes.
Set `VITE_SITE_ORIGIN` to the origin without a path.

In **Settings → Pages → Build and deployment → Source**, select **GitHub Actions**.
The [deployment workflow](../.github/workflows/deploy-site.yml) builds and deploys on pushes to `main`
or manual runs from `main`, using the Pages URL for the base path and origin.

## License

[MIT](../LICENSE) · [Design Bridge, Remix Icon and highlight.js notices](./public/licenses)
