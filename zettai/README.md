# Zettai US website

Bilingual product website for Zettai: CXL resource pooling, RISC-V and XPU systems,
KV-cache offload, Agent API, pilot leasing, and public technical resources.

## Develop and preview

```sh
npm ci
npm test
npm run build
python3 scripts/check-static-site.py dist
npm run preview
```

Open `http://127.0.0.1:4173`. Edit the HTML pages, `assets/design-system.css`,
`assets/experience.css`, and `assets/experience.js`. The five main pages share
the paper-and-green design, navigation, language switch, and mobile menu.
`assets/utility.css` styles pricing links on supporting pages.
Tailwind and Lucide are pinned and built locally;
the generated CSS and icons are tracked so the source directory also serves
as a static website. Rebuild after editing utility classes.

## Publish

Pushes to `main` run tests and build the allowlisted `dist/` directory before
deploying it to GitHub Pages. Only static pages, styles, icons and public PDFs
are packaged. Python API code, databases, backups, credentials and build tools
must not be served as static assets. Keep the repository's Pages source set
to GitHub Actions.

For another static host, deploy the **contents of `dist/`** to the website
document root. Do not replace or remove a running API's database or config.
The supplied API is a separate Python service; see
[the API guide](docs/agent-api-mvp.md) for its configuration and limitations.
GitHub Pages does not execute the API or process checkout/login requests.

## Content and interactions

- English/Chinese preference is shared across existing pages.
- All nine public pages link to the hosted pricing page.
- The home resource diagram supports selecting memory, compute, and data pools.
- The homepage chat uses the visitor's own API key and an OpenAI-compatible
  endpoint (default `https://workspace.zettai.us/v1`). It can list models and
  send multi-turn chat requests, with cancellation and retry controls. Keys
  and conversations are never written to browser storage; refreshing clears
  them. Changing the API configuration resets the conversation context.
  The selected provider must support browser CORS for the site's origin.
- The Agent API page provides documentation and a copyable code example; the
  development login, checkout, and token-creation console has been removed.
- Product tabs support arrow keys, Home and End.
- The pilot inquiry form prepares a `mailto:` draft; it does not submit data.
- The forum uses Issues in `Zettai-US/Zettai-US.github.io`.
- Public PDF links and the investor resource page do not provide access control.
- Zettbridge validation results are identified as functional-model results;
  they do not establish physical hardware performance.

The integration preserves the deployed site's later source history, pricing
link, and Agent API translations. Server databases and backup files are ignored.
