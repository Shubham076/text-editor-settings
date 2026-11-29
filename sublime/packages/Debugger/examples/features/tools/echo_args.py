"""Environments: prints the arguments the configuration was started with.

Expected: with no environment selected, starting offers the environments first. Then it asks
"What to say": the text is used twice in the arguments and asked once, and `--api` is the URL of
the selected environment. Escape on either question cancels the start.
"""

import sys

print("arguments:", sys.argv[1:])
