#!/usr/bin/env python3
"""
zotero_to_capacities.py
-----------------------
Sync selected Zotero references into Capacities as Weblinks.

Items with a DOI or URL are synced as Weblinks in Capacities, with title,
description (abstract), tags, and a metadata notes block. Items with neither
a DOI nor a URL are skipped.

Usage:
    python zotero_to_capacities.py --help

Examples:
    # Sync a specific Zotero collection by name
    python zotero_to_capacities.py --collection "My Reading List"

    # Sync items tagged "to-read"
    python zotero_to_capacities.py --tag "to-read"

    # Sync the N most recently added items
    python zotero_to_capacities.py --recent 20

    # Dry run -- show what would be synced without writing to Capacities
    python zotero_to_capacities.py --collection "My Reading List" --dry-run

    # Sync only items not yet synced (tracked in a local state file)
    python zotero_to_capacities.py --collection "My Reading List" --skip-synced

Configuration:
    Either pass credentials as arguments, or set environment variables:
        ZOTERO_USER_ID       Your Zotero numeric user ID
        ZOTERO_USERNAME      Your Zotero username/slug (e.g. jones9876) -- used for web links
        ZOTERO_API_KEY       Your Zotero API key
        CAPACITIES_TOKEN     Your Capacities Bearer token
        CAPACITIES_SPACE_ID  Your Capacities Space ID (UUID)
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from datetime import datetime

try:
    import requests
    from pyzotero import zotero
except ImportError:
    print("Missing dependencies. Run:  pip install requests pyzotero")
    sys.exit(1)

# ---------------------------------------------------------------------------
# State tracking (simple JSON file to avoid re-syncing items)
# ---------------------------------------------------------------------------
STATE_FILE = Path.home() / ".zotero_capacities_sync.json"


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            return {}
    return {}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, indent=2))


def mark_synced(state: dict, zotero_key: str, capacities_id: str):
    state[zotero_key] = {
        "synced_at": datetime.utcnow().isoformat(),
        "capacities_id": capacities_id,
    }


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def authors_string(item_data: dict) -> str:
    creators = item_data.get("creators", [])
    parts = []
    for c in creators:
        if c.get("creatorType") not in ("author", "editor"):
            continue
        last = c.get("lastName", "")
        first = c.get("firstName", "")
        if last:
            parts.append(f"{last}, {first}".strip(", "))
        elif c.get("name"):
            parts.append(c["name"])
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} & {parts[1]}"
    return f"{parts[0]} et al."


def item_url(item_data: dict) -> str | None:
    """Return the best URL for an item (DOI preferred, then URL field)."""
    doi = item_data.get("DOI", "").strip()
    if doi:
        return f"https://doi.org/{doi}"
    url = item_data.get("url", "").strip()
    if url:
        return url
    return None


def item_tags(item_data: dict) -> list[str]:
    return [t["tag"] for t in item_data.get("tags", []) if t.get("tag")]


def build_markdown_notes(item_data: dict, zotero_key: str,
                         zotero_username: str = "", col_key: str = "") -> str:
    """Build a rich markdown notes block from Zotero item metadata."""
    lines = []

    item_type = item_data.get("itemType", "")
    if item_type:
        lines.append(f"**Type:** {item_type.replace('JournalArticle', 'Journal Article')}")

    journal = item_data.get("publicationTitle") or item_data.get("bookTitle") or ""
    if journal:
        lines.append(f"**Publication:** {journal}")

    volume = item_data.get("volume", "")
    issue = item_data.get("issue", "")
    pages = item_data.get("pages", "")
    if volume or issue or pages:
        vol_str = f"Vol. {volume}" if volume else ""
        iss_str = f"No. {issue}" if issue else ""
        pg_str = f"pp. {pages}" if pages else ""
        lines.append("**Volume/Pages:** " + ", ".join(x for x in [vol_str, iss_str, pg_str] if x))

    date = item_data.get("date", "")
    if date:
        lines.append(f"**Date:** {date}")

    publisher = item_data.get("publisher", "")
    if publisher:
        lines.append(f"**Publisher:** {publisher}")

    place = item_data.get("place", "")
    if place:
        lines.append(f"**Place:** {place}")

    isbn = item_data.get("ISBN", "")
    if isbn:
        lines.append(f"**ISBN:** {isbn}")

    issn = item_data.get("ISSN", "")
    if issn:
        lines.append(f"**ISSN:** {issn}")

    abstract = item_data.get("abstractNote", "").strip()
    if abstract:
        # Truncate very long abstracts
        if len(abstract) > 1000:
            abstract = abstract[:997] + "..."
        lines.append(f"\n**Abstract:**\n{abstract}")

    if zotero_username and col_key:
        zotero_web = f"https://www.zotero.org/{zotero_username}/collections/{col_key}/items/{zotero_key}"
    elif zotero_username:
        zotero_web = f"https://www.zotero.org/{zotero_username}/items/{zotero_key}"
    else:
        zotero_web = f"https://www.zotero.org/items/{zotero_key}"
    lines.append(f"\n**Zotero:** [Open in Zotero Web]({zotero_web})")

    return "\n".join(lines)



# ---------------------------------------------------------------------------
# Capacities API
# ---------------------------------------------------------------------------

CAPACITIES_BASE = "https://api.capacities.io"


class CapacitiesClient:
    def __init__(self, token: str, space_id: str):
        self.token = token
        self.space_id = space_id
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        })

    def _respect_rate_limit(self, response: requests.Response):
        remaining = int(response.headers.get("RateLimit-Remaining", 99))
        reset_secs = int(response.headers.get("RateLimit-Reset", 0))
        if remaining < 5:
            wait = max(reset_secs, 2)
            print(f"  [rate limit] Only {remaining} requests remaining. Waiting {wait}s...")
            time.sleep(wait)

    def save_weblink(self, url: str, title: str, description: str,
                     tags: list[str], notes_md: str) -> dict | None:
        payload = {
            "spaceId": self.space_id,
            "url": url,
            "titleOverwrite": title[:500],
            "descriptionOverwrite": description[:1000] if description else "",
            "tags": tags[:30],
            "mdText": notes_md[:200000],
        }
        r = self.session.post(f"{CAPACITIES_BASE}/save-weblink", json=payload)
        self._respect_rate_limit(r)
        if r.status_code == 200:
            return r.json()
        else:
            print(f"  [error] save-weblink failed: {r.status_code} {r.text[:200]}")
            return None

    def get_spaces(self) -> list[dict]:
        r = self.session.get(f"{CAPACITIES_BASE}/spaces")
        if r.status_code == 200:
            return r.json().get("spaces", [])
        return []


# ---------------------------------------------------------------------------
# Main sync logic
# ---------------------------------------------------------------------------

def sync_item(item: dict, cap: CapacitiesClient, state: dict,
              skip_synced: bool, dry_run: bool,
              zotero_username: str = "", col_key: str = "") -> str:
    """
    Sync a single Zotero item to Capacities.
    Returns: 'skipped', 'synced_weblink', 'failed'
    """
    data = item.get("data", {})
    key = item.get("key", "")

    # Skip non-items (attachments, notes)
    if data.get("itemType") in ("attachment", "note"):
        return "skipped"

    title = data.get("title", "(Untitled)").strip()
    if not title:
        return "skipped"

    # Skip already synced items
    if skip_synced and key in state:
        print(f"  Skipping (already synced): {title[:70]}")
        return "skipped"

    authors = authors_string(data)
    display_title = f"{title} — {authors}" if authors else title
    url = item_url(data)
    tags = item_tags(data)
    abstract = data.get("abstractNote", "").strip()
    notes_md = build_markdown_notes(data, key, zotero_username=zotero_username, col_key=col_key)

    if dry_run:
        method = "weblink" if url else "daily-note"
        print(f"  [dry-run] Would sync via {method}: {display_title[:80]}")
        return "skipped"

    if not url:
        print(f"  Skipping (no URL or DOI): {display_title[:70]}")
        return "skipped"

    print(f"  Syncing: {display_title[:70]}")
    result = cap.save_weblink(
        url=url,
        title=display_title[:500],
        description=abstract[:1000] if abstract else "",
        tags=tags,
        notes_md=notes_md,
    )
    if result:
        mark_synced(state, key, result.get("id", "unknown"))
        return "synced_weblink"
    return "failed"


def run(args):
    # Resolve credentials
    zotero_user_id = args.zotero_user_id or os.environ.get("ZOTERO_USER_ID")
    zotero_username = args.zotero_username or os.environ.get("ZOTERO_USERNAME", "")
    zotero_api_key = args.zotero_api_key or os.environ.get("ZOTERO_API_KEY")
    cap_token = args.capacities_token or os.environ.get("CAPACITIES_TOKEN")
    cap_space_id = args.capacities_space_id or os.environ.get("CAPACITIES_SPACE_ID")

    missing = []
    if not zotero_user_id:
        missing.append("--zotero-user-id / ZOTERO_USER_ID")
    if not zotero_api_key:
        missing.append("--zotero-api-key / ZOTERO_API_KEY")
    if not cap_token:
        missing.append("--capacities-token / CAPACITIES_TOKEN")
    if not cap_space_id:
        missing.append("--capacities-space-id / CAPACITIES_SPACE_ID")
    if missing:
        print("Missing required credentials:")
        for m in missing:
            print(f"  {m}")
        sys.exit(1)

    # Connect to Zotero
    zot = zotero.Zotero(zotero_user_id, "user", zotero_api_key)

    # Fetch items based on filter
    print("\nFetching items from Zotero...")
    items = []
    col_key = ""

    if args.collection:
        # Find collection by name
        collections = zot.collections()
        match = next(
            (c for c in collections if c["data"]["name"].lower() == args.collection.lower()),
            None
        )
        if not match:
            names = [c["data"]["name"] for c in collections]
            print(f"Collection '{args.collection}' not found.")
            print(f"Available collections: {', '.join(names)}")
            sys.exit(1)
        col_key = match["key"]
        print(f"  Found collection: {match['data']['name']} ({col_key})")
        items = zot.collection_items(col_key)

    elif args.tag:
        print(f"  Fetching items with tag: {args.tag}")
        items = zot.items(tag=args.tag)

    elif args.recent:
        print(f"  Fetching {args.recent} most recently added items")
        items = zot.items(limit=args.recent, sort="dateAdded", direction="desc")

    elif args.item_keys:
        keys = [k.strip() for k in args.item_keys.split(",")]
        print(f"  Fetching {len(keys)} items by key")
        items = [zot.item(k) for k in keys]

    else:
        print("No filter specified. Use --collection, --tag, --recent, or --item-keys.")
        print("Use --help for usage information.")
        sys.exit(1)

    # Filter out attachments/notes from the top level
    items = [i for i in items if i.get("data", {}).get("itemType") not in ("attachment", "note")]
    print(f"  Found {len(items)} item(s) to process\n")

    if not items:
        print("Nothing to sync.")
        return

    # Connect to Capacities
    cap = CapacitiesClient(cap_token, cap_space_id)

    if not args.dry_run:
        # Verify space ID is valid
        spaces = cap.get_spaces()
        space_ids = [s["id"] for s in spaces]
        if cap_space_id not in space_ids:
            print(f"Space ID '{cap_space_id}' not found in your Capacities account.")
            if spaces:
                print("Your spaces:")
                for s in spaces:
                    print(f"  {s['title']} → {s['id']}")
            sys.exit(1)

    # Load sync state
    state = load_state()

    # Sync
    counts = {"synced_weblink": 0, "failed": 0, "skipped": 0}
    for i, item in enumerate(items, 1):
        title = item.get("data", {}).get("title", "(Untitled)")
        print(f"[{i}/{len(items)}] {title[:80]}")
        result = sync_item(item, cap, state, args.skip_synced, args.dry_run,
                           zotero_username=zotero_username, col_key=col_key)
        counts[result] = counts.get(result, 0) + 1

        # Small delay between items to be polite to both APIs
        if not args.dry_run and i < len(items):
            time.sleep(0.5)

    # Save state
    if not args.dry_run:
        save_state(state)

    # Summary
    print(f"\nDone.")
    print(f"   Weblinks created : {counts['synced_weblink']}")
    print(f"   Skipped          : {counts['skipped']}")
    print(f"   Failed           : {counts['failed']}")
    if not args.dry_run and counts["synced_weblink"] > 0:
        print(f"\n   Sync state saved to: {STATE_FILE}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Sync Zotero references to Capacities",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    # Filter options (pick one)
    filter_group = parser.add_mutually_exclusive_group()
    filter_group.add_argument("--collection", metavar="NAME",
        help="Sync all items in a Zotero collection (by name)")
    filter_group.add_argument("--tag", metavar="TAG",
        help="Sync all items with a specific Zotero tag")
    filter_group.add_argument("--recent", type=int, metavar="N",
        help="Sync the N most recently added items")
    filter_group.add_argument("--item-keys", metavar="KEY1,KEY2,...",
        help="Sync specific items by their Zotero item keys (comma-separated)")

    # Behaviour flags
    parser.add_argument("--skip-synced", action="store_true",
        help="Skip items already synced (tracked in ~/.zotero_capacities_sync.json)")
    parser.add_argument("--dry-run", action="store_true",
        help="Show what would be synced without writing to Capacities")

    # Credentials (can also use env vars)
    creds = parser.add_argument_group("credentials (can also use environment variables)")
    creds.add_argument("--zotero-user-id", metavar="ID",
        help="Zotero numeric user ID (env: ZOTERO_USER_ID)")
    creds.add_argument("--zotero-username", metavar="NAME",
        help="Zotero username/slug for web links, e.g. jones9876 (env: ZOTERO_USERNAME)")
    creds.add_argument("--zotero-api-key", metavar="KEY",
        help="Zotero API key (env: ZOTERO_API_KEY)")
    creds.add_argument("--capacities-token", metavar="TOKEN",
        help="Capacities Bearer token (env: CAPACITIES_TOKEN)")
    creds.add_argument("--capacities-space-id", metavar="UUID",
        help="Capacities Space ID (env: CAPACITIES_SPACE_ID)")

    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
