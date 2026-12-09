"""Print a new pair of Web Push (VAPID) keys as .env lines: `python -m app.scripts.generate_vapid`.

Nothing is written anywhere: copy the lines into the root .env yourself (never commit it),
then restart the backend and the worker. Changing the keys later invalidates every
subscription: browsers must subscribe again (the onboarding page does it).
"""

import sys
from datetime import UTC, datetime
from typing import TextIO

from app.services.alerts.webpush import generate_vapid_keys


def main(out: TextIO = sys.stdout) -> int:
    public, private = generate_vapid_keys()
    today = datetime.now(UTC).date().isoformat()
    print(f"# Web Push (VAPID) keys generated {today}. Keep VAPID_PRIVATE_KEY secret.", file=out)
    print(f"VAPID_PUBLIC_KEY={public}", file=out)
    print(f"VAPID_PRIVATE_KEY={private}", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
