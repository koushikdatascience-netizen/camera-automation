"""Enable local demo licensing for the manager-review EXE only."""

import os


os.environ["SNAPKEY_REVIEW_BUILD"] = "1"
