"""Deletes media files that no take points to.

    python -m server.production.cleanup --dry-run     # list them
    python -m server.production.cleanup               # delete them
"""

import argparse
from datetime import timedelta

from server.logs import configure_logging
from server.production.store import ORPHAN_MIN_AGE, ProjectStore


def main(argv: list[str] | None = None, store: ProjectStore | None = None) -> list[str]:
    parser = argparse.ArgumentParser(description="Delete media files that no take points to.")
    parser.add_argument("--dry-run", action="store_true", help="only list the files that would be deleted")
    parser.add_argument(
        "--min-age-hours",
        type=float,
        default=ORPHAN_MIN_AGE.total_seconds() / 3600,
        help="skip files newer than this, since a run may be about to record them (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    configure_logging()
    store = store or ProjectStore.from_settings()
    min_age = timedelta(hours=args.min_age_hours)

    keys = store.orphaned_media(min_age) if args.dry_run else store.delete_orphaned_media(min_age)
    for key in keys:
        print(key)
    print(f"{'Would delete' if args.dry_run else 'Deleted'} {len(keys)} orphaned media file(s)")
    return keys


if __name__ == "__main__":
    main()
