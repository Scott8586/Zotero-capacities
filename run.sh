#!/bin/bash

export ZOTERO_USERNAME="`cat .zotero_username`"
export ZOTERO_USER_ID="`cat .zotero_userid`"
export ZOTERO_API_KEY="`cat .zotero_api`"
export CAPACITIES_TOKEN="`cat .capacities_bearer`"
export CAPACITIES_SPACE_ID="`cat .capacities_ref_space`"


python3 ./zotero_to_capacities.py "$@"
