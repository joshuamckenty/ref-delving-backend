# backend

[![Pytest](https://github.com/delving-co/backend/actions/workflows/pytest.yml/badge.svg)](https://github.com/delving-co/backend/actions/workflows/pytest.yml)


Run `inv -l` to see available tasks.


Running our backend:

# start virtual environment
source venv/bin/activate
# inv daily sometimes misses Pip:
pip install -r requirements.txt
# starting neo4j
/run docker on your machine/
inv run-neo



API and Engine components


Auth0 for users.
Using https://github.com/dorinclisu/fastapi-auth0 for auth0 management (including Auth0 pipeline rule for email addresses.)

The COMPLICATED part is understanding a set of changed cells:
 - Was it a move, at the row or column level?
 - Has a whole row or column been deleted?

# Algorithm rewrite notes:

WE NEED TO KEEP A LIST OF ROWS THAT HAVE BEEN PROCESSED ALREADY
WHEN WE DETECT A MOVE, WE PROCESS TWO ROWS AT ONCE
Answer questions at the end, like:
 - Is there no move that had this row as a old_idx? If so, this row was deleted.

# POSSIBLE ROW-LEVEL EDITS:
  1. The row is identical
  2. Less than half the cells in the row have changed
  3. Many of the cells have changed, but the PK does not overlap with a previous version of the PK
  4. Everything in this row is different, but the row after is not
  5. Everything in this row is different, but it occurs elsewhere now.

# CONSIDER contributing upstream into OpenPyXL:
I want
 * A hash of the PK values
 * count of cols and rows in the readonly mode

# RequestBin for debugging

Sometimes you just can't figure out what's happening - use RequestBin!
