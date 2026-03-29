#!/bin/bash

export ZOTERO_USER_ID="107604"
export ZOTERO_API_KEY="`cat .zotero_api`"
export CAPACITIES_TOKEN="`cat .capacities_bearer`"
export CAPACITIES_SPACE_ID="`cat .capacities_ref_space`"


python3 ./zotero_to_capacities.py "$@"
