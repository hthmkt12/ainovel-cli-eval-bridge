# Fable deploy + publish runbook (no-secret)

Owner-run procedure for the `ainovel-cli` → Fable publishing pipeline. This file
documents **names only**. No key, token, or connection string value belongs in
this repo, in a payload, in a log, or in shell history.

## Credentials: names and injection points

All credentials are read from files outside the repo and injected into the
process environment **at runtime**, never written to disk by a script:

| Variable | Source file | Used by |
| --- | --- | --- |
| `FABLE_SUPABASE_URL` | `~/.config/fable-publish.env` | publisher (`--publish`), service-role writes |
| `FABLE_SUPABASE_SERVICE_ROLE_KEY` | `~/.config/fable-publish.env` | publisher (`--publish`), bypasses RLS |
| `FABLE_DATABASE_URL` | `~/.config/fable-db.env` | one-off `psql` migrations (password percent-encoded in memory) |
| `FABLE_NEW_SUPABASE_URL` | `~/.config/fable-new.env` | read-only REST verification (anon/publishable) |
| `FABLE_NEW_PUBLISHABLE_KEY` | `~/.config/fable-new.env` | read-only REST verification (anon/publishable) |

Injection pattern (no value on the command line, no `set -x`):

```sh
set -a; . ~/.config/fable-publish.env; set +a
python3 scripts/publish-to-fable.py <artifact> --published --publish \
  --tag "tien hiep" --color "#c2654a" --band forest --author "ainovel-cli"
```

`scripts/publish-to-fable.py` is stdlib-only, defaults to dry-run, and opens no
socket unless `--publish` is passed. It never prints or serializes a credential;
errors name only the endpoint path.

Runtime vars consumed by the deployed Fable Worker (names only):
`SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` (SSR via `process.env`) and
`VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` (baked into the client
bundle by Vite via `import.meta.env`). The generated `.output/server/wrangler.json`
contains no committed `vars`/secrets block.

## Supabase migrations applied

All 7 applied with `psql -v ON_ERROR_STOP=1` against the new project; all
succeeded. Names only:

1. `20260704052307_7d8dd400-a4c0-475a-ae59-231b304ecc13.sql`
2. `20260704052324_6872bc97-f5a2-4b46-a66c-a7314c3e1204.sql`
3. `20260805031104_8cc3f552-8188-4904-9d16-45d918f4a458.sql`
4. `20260805031129_a53a8bad-dae7-45ea-848e-cbfeafd47e7d.sql`
5. `20260805031502_4df526d3-4e04-4645-930f-6b462747c99a.sql`
6. `20260805031824_7270236d-bea6-421b-906a-1188ad8d4834.sql`
7. `20261119080000_revoke_public_first_admin_claim.sql`

## Cloudflare Worker

- Worker name: `hthmkt12-the-literary-canvas`
- Account label: `Hthmkt1@gmail.com`
- Public URL: `https://hthmkt12-the-literary-canvas.worldnew.workers.dev`

Build target is the Nitro `cloudflare-module` preset, output under `.output/`.

Build and deploy (from the Fable app root; `<PLACEHOLDERS>` are supplied at
deploy time, never committed):

```sh
npm run build

npx wrangler --cwd .output/ deploy \
  --var SUPABASE_URL:<SUPABASE_URL> \
  --var SUPABASE_PUBLISHABLE_KEY:<SUPABASE_PUBLISHABLE_KEY> \
  --var VITE_SUPABASE_URL:<SUPABASE_URL> \
  --var VITE_SUPABASE_PUBLISHABLE_KEY:<SUPABASE_PUBLISHABLE_KEY>
```

The `VITE_*` values are baked into the bundle at build time, so they must be
present for the build as well as the deploy. The `--var` values were passed at
deploy time and are **not** stored in this repo or in `wrangler.json`; a later
rebuild that regenerates `.output/` can lose them — re-pass them or store them
in the Cloudflare dashboard / an external secrets store. Local preview uses
`CLOUDFLARE_INCLUDE_PROCESS_ENV=true npm run preview -- --env-file .env`; that
`.env` belongs to the Fable app and must not be copied here.

## Read-only verification (after publish)

```sh
set -a; . ~/.config/fable-new.env; set +a
# GET $FABLE_NEW_SUPABASE_URL/rest/v1/stories?slug=eq.<slug>&select=slug,title,published
# GET $FABLE_NEW_SUPABASE_URL/rest/v1/chapters?story_slug=eq.<slug>&select=number,title
```

Expect one story row with `published=true` and at least one chapter. Then fetch
`https://hthmkt12-the-literary-canvas.worldnew.workers.dev/truyen/<slug>` and
confirm 200 plus the story title and first chapter title in the HTML. Use `curl`
for the public page: Cloudflare rejects Python's default `urllib` user-agent
with 403.

## Rule

No API key, service-role key, publishable/anon key, or full database/Supabase
connection string may be printed, written to any repo, or committed — including
in logs, payload files, or commit messages. Inject at runtime and keep values in
the owner's `~/.config/` files or the Cloudflare dashboard only.
