# Publishing ainovel-cli artifacts to Fable (Supabase)

`scripts/publish-to-fable.py` turns an ainovel-cli artifact directory into a
payload that matches Fable's Supabase schema. It is stdlib-only and performs
**no network calls unless `--publish` is passed**.

## Field mapping

| Fable field | Source | Notes |
| --- | --- | --- |
| `stories.slug` | `--slug`, else slugified `meta/book.json` title | PK. NFKD normalization strips Vietnamese diacritics; `đ`/`Đ` are mapped to `d`/`D`. |
| `stories.title` | `meta/book.json` → `title` | |
| `stories.tag` | `--tag`, else `""` | Override only. |
| `stories.color` | `--color`, else `""` | Override only. |
| `stories.band` | `--band`, else `forest` | Must be `forest`, `sky`, `plum`, or `cream`. |
| `stories.author` | `--author`, else `""` | Override only. |
| `stories.summary` | `--summary`, else `meta/book.json` → `synopsis` | |
| `stories.position` | `0` | Stable default; no CLI flag needed. |
| `stories.published` | `--published` flag, else `false` | Explicit opt-in. |
| `stories.created_at` / `updated_at` | database defaults | Omitted so the payload stays deterministic. |
| `chapters.story_slug` | same slug as the story | FK to `stories.slug`. |
| `chapters.number` | numeric prefix of `chapters/NN.md`, else `outline.json` order | Sorts ascending, deterministic. |
| `chapters.title` | `outline.json` entry for that number, else `# Heading` in the file, else `Chapter N` | |
| `chapters.body` | markdown file with a leading `# Title` line removed, split on blank lines | Each non-empty paragraph becomes one `text[]` element; internal line breaks are joined with a space. |
| `chapters.id` | database default (`gen_random_uuid()`) | Omitted; upsert conflicts resolve on `(story_slug, number)`. |

Only chapters that have a `chapters/*.md` file and a non-empty body are
emitted. Outline entries without a written file are skipped.

## Dry-run

```sh
python3 scripts/publish-to-fable.py path/to/artifact \
  --out /tmp/fable-payload.json
```

The payload goes to stdout when `--out` is omitted. Shape:

```json
{"story": {...}, "chapters": [{"story_slug": "...", "number": 1, "title": "...", "body": ["..."]}]}
```

No environment variables are read and no socket is opened in this mode.

## Publishing with runtime credentials

`--publish` requires two environment variables to be present **in the
process environment at run time**:

- `FABLE_SUPABASE_URL` — the Supabase project URL.
- `FABLE_SUPABASE_SERVICE_ROLE_KEY` — the service-role key (bypasses RLS).

```sh
FABLE_SUPABASE_URL=... FABLE_SUPABASE_SERVICE_ROLE_KEY=... \
  python3 scripts/publish-to-fable.py path/to/artifact --published --publish
```

Prefer injecting secrets from a secret manager or an interactive shell
variable rather than a command line: the script never prints, writes, or
commits a credential, and error messages name only the endpoint path. Without
either variable it exits with a clear message **before** opening a connection.

The script POSTs to `/rest/v1/stories` and then `/rest/v1/chapters` with
`Prefer: resolution=merge-duplicates`. Chapters use `on_conflict=story_slug,number`
so re-running is safe. The service role has ALL on both tables; the publishable
keys in Fable's `.env` are not sufficient — the owner must inject the
service-role key (or supply an authenticated admin login and switch the script
to that flow) before any story can actually go live.

## Idempotency and key handling

- Same artifact + same slug re-upserts the story row and replaces chapters by
  `(story_slug, number)`. A changed `--slug` creates a new story, not an update.
- Deleting a chapter file does **not** delete an already-published chapter row;
  remove it in Fable manually if needed.
- No key is stored: the script has no key file, no config file, and never
  serializes secrets into the payload or logs. Keep the export out of shell
  history and CI logs.
