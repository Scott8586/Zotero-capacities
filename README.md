zotero_to_capacities
====================

A command-line script that syncs selected Zotero references into Capacities
as Weblinks. Items with a DOI or URL are created in Capacities with their
title, abstract, tags, and a metadata notes block including authors, journal,
volume/pages, date, and a direct link back to the item in Zotero Web. Items
with neither a DOI nor a URL are skipped.


Requirements
------------

Python 3.10 or later is required. Install the two dependencies with:

    pip install requests pyzotero


Environment Variables
---------------------

The script requires five environment variables. Set them in your shell profile
(e.g. ~/.zshrc or ~/.bashrc) or export them before running the script.

ZOTERO_USER_ID
    Your Zotero numeric user ID. Find this at zotero.org/settings/keys -- it
    appears in the URL when you visit your profile, and is listed on the API
    keys page. Example: 1234567

ZOTERO_USERNAME
    Your Zotero username slug (the human-readable part of your profile URL).
    Example: if your profile is zotero.org/scott8586 then this is scott8586.
    This is used to construct correct direct links to items in Zotero Web.
    The Zotero API does not expose this value, so it must be set manually.

ZOTERO_API_KEY
    A Zotero API key with read access to your personal library. Create one at
    zotero.org/settings/keys.

CAPACITIES_TOKEN
    Your Capacities API Bearer token. Generate one in the Capacities desktop
    app under Settings > Capacities API. Requires a Pro or Believer plan.

CAPACITIES_SPACE_ID
    The UUID of the Capacities space you want to sync into. Find this in the
    Capacities desktop app under Settings > Space settings.

Example setup in your shell profile:

    export ZOTERO_USER_ID=1234567
    export ZOTERO_USERNAME=jones9876
    export ZOTERO_API_KEY=your_zotero_api_key
    export CAPACITIES_TOKEN=your_capacities_token
    export CAPACITIES_SPACE_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx

All five variables can also be passed as command-line arguments instead. Run
the script with --help for details.


Usage
-----

Sync a Zotero collection by name:

    python zotero_to_capacities.py --collection "My Reading List"

Sync all items with a given tag:

    python zotero_to_capacities.py --tag "to-read"

Sync the N most recently added items:

    python zotero_to_capacities.py --recent 20

Sync specific items by their Zotero item keys (comma-separated):

    python zotero_to_capacities.py --item-keys 8H84QBGX,AB12CDEF

Do a dry run first to see what would be synced without writing anything:

    python zotero_to_capacities.py --collection "My Reading List" --dry-run

On subsequent runs, skip items that were already synced:

    python zotero_to_capacities.py --collection "My Reading List" --skip-synced


State Tracking
--------------

When items are synced successfully, their Zotero item keys are recorded in a
local state file at ~/.zotero_capacities_sync.json. Pass --skip-synced on
future runs to avoid creating duplicate entries in Capacities.
