#!/usr/bin/env python3
"""Build a Fable (Supabase) publish payload from an ainovel-cli artifact dir.

Dry-run by default: no network access, no credentials read, no secrets written.
Use --publish with FABLE_SUPABASE_URL and FABLE_SUPABASE_SERVICE_ROLE_KEY
injected in the environment at runtime to upsert into Supabase PostgREST.
"""

import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

VALID_BANDS = {"forest", "sky", "plum", "cream"}
STORY_PATH = "/rest/v1/stories"
CHAPTER_PATH = "/rest/v1/chapters"


def slugify(title):
    """Slugify with NFKD diacritic stripping, including Vietnamese ``d``."""
    text = unicodedata.normalize("NFKD", title)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("đ", "d").replace("Đ", "D")
    ascii_slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.encode("ascii", "ignore").decode("ascii"))
    slug = ascii_slug.strip("-").lower()
    if slug:
        return slug
    # ASCII stripping emptied the slug for non-Latin titles (e.g. 草芥寻凶).
    # Keep Unicode word characters so CJK titles yield a readable, deterministic
    # slug; non-word runs become separators. Last resort: URL-safe UTF-8 hex,
    # which never empties for a non-empty title.
    slug = re.sub(r"[^\w]+", "-", text, flags=re.UNICODE).strip("-").lower()
    return slug or title.encode("utf-8").hex()


def load_json(path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def chapter_number(path):
    """Derive an integer chapter number from a file name such as ``01.md``."""
    match = re.match(r"(\d+)", path.stem)
    return int(match.group(1)) if match else None


def paragraphs_from_markdown(path):
    """Drop a leading ``# Title`` line and split the rest into paragraphs."""
    text = path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    if lines and re.match(r"^\s*#\s+", lines[0]):
        lines = lines[1:]
    blocks = re.split(r"\n\s*\n", "\n".join(lines))
    return [" ".join(block.split()) for block in blocks if block.strip()]


def chapter_title(path, number, outline_titles):
    """Prefer the outline title, then the markdown heading, then a fallback."""
    if number in outline_titles:
        return outline_titles[number]
    first_line = path.read_text(encoding="utf-8-sig").splitlines()
    if first_line:
        heading = re.match(r"^\s*#\s+(.+?)\s*$", first_line[0])
        if heading:
            return heading.group(1)
    return f"Chapter {number}"


def build_payload(args):
    artifact = Path(args.artifact)
    book = load_json(artifact / "meta" / "book.json")
    outline = load_json(artifact / "outline.json")
    outline_titles = {
        int(item["chapter"]): item["title"]
        for item in outline
        if "chapter" in item and "title" in item
    }

    title = book["title"]
    chapters = []
    chapter_files = sorted((artifact / "chapters").glob("*.md"))
    for path in chapter_files:
        number = chapter_number(path)
        if number is None:
            print(f"warning: skip {path.name}: no numeric chapter prefix", file=sys.stderr)
            continue
        body = paragraphs_from_markdown(path)
        if not body:
            print(f"warning: skip {path.name}: empty body", file=sys.stderr)
            continue
        chapters.append(
            {
                "story_slug": args.slug or slugify(title),
                "number": number,
                "title": chapter_title(path, number, outline_titles),
                "body": body,
            }
        )
    chapters.sort(key=lambda item: item["number"])

    story = {
        "slug": args.slug or slugify(title),
        "title": title,
        "tag": args.tag if args.tag is not None else "",
        "color": args.color if args.color is not None else "",
        "band": args.band,
        "author": args.author if args.author is not None else "",
        "summary": args.summary if args.summary is not None else book.get("synopsis", ""),
        "position": 0,
        "published": args.published,
    }
    return {"story": story, "chapters": chapters}


def post_upsert(base_url, key, path, rows, on_conflict=None):
    """Upsert rows into a PostgREST table; never echo the key in errors."""
    url = base_url.rstrip("/") + path
    if on_conflict:
        url += "?on_conflict=" + on_conflict
    request = urllib.request.Request(
        url,
        data=json.dumps(rows, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "apikey": key,
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if not 200 <= response.status < 300:
                raise RuntimeError(f"unexpected HTTP {response.status} at {path}")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} at {path}") from None
    except urllib.error.URLError:
        raise RuntimeError(f"network error at {path}") from None


def publish(payload):
    url = os.environ.get("FABLE_SUPABASE_URL")
    key = os.environ.get("FABLE_SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError(
            "--publish needs FABLE_SUPABASE_URL and FABLE_SUPABASE_SERVICE_ROLE_KEY "
            "in the environment. Inject them at runtime; no key is stored by this script."
        )
    post_upsert(url, key, STORY_PATH, [payload["story"]])
    post_upsert(url, key, CHAPTER_PATH, payload["chapters"], on_conflict="story_slug,number")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", help="ainovel-cli artifact directory")
    parser.add_argument("--slug", help="story slug (default: slugified title)")
    parser.add_argument("--tag", help="story tag override")
    parser.add_argument("--color", help="story color override")
    parser.add_argument("--band", default="forest", help="one of forest|sky|plum|cream")
    parser.add_argument("--author", help="story author override")
    parser.add_argument("--summary", help="story summary override (default: synopsis)")
    parser.add_argument("--published", action="store_true", help="set story.published = true")
    parser.add_argument("--out", help="write payload JSON to file instead of stdout")
    parser.add_argument("--publish", action="store_true", help="upsert payload to Fable")
    args = parser.parse_args()

    if args.band not in VALID_BANDS:
        parser.error(f"--band must be one of: {', '.join(sorted(VALID_BANDS))}")

    payload = build_payload(args)
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(rendered, encoding="utf-8")
        print(f"payload written to {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(rendered)

    if args.publish:
        publish(payload)
        print(f"published to Fable: {payload['story']['slug']}", file=sys.stderr)
    else:
        print("dry-run: no network calls made", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
