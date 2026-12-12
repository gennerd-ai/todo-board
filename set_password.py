"""Set or change the password for view-only access from other devices. Changing it signs everyone out."""
import getpass, sys

import config, share

if not config.SHARE:
    sys.exit('Add "share" to config.json first. See README.md.')
one = getpass.getpass("New password for the board (12 characters or more; it stays hidden as you type): ")
if len(one) < 12:
    sys.exit("Not saved: use 12 characters or more.")
if getpass.getpass("Type it again: ") != one:
    sys.exit("Not saved: the two didn't match.")
share.save_password(one)
print(f"Saved. Within a few seconds, open http://{config.SHARE['address']}:8787/ on another device.")
