"""Shared base for Kling platform clients, which call its API (kling_api.py) with the key set on the settings page.

The account's resource packages, read from the API (SubscriptionInfo), say what's left of the units it paid for, for a
deployment that bills Kling by a package's allowance (set on the settings page).
"""

import time
from datetime import UTC, datetime
from typing import Any

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.kling_client import kling_api
from server.clients.usage import Subscription, SubscriptionInfo

# How far back packages bought are looked for: Kling's last a year at most.
PACKAGES_SINCE_DAYS = 365
# The status of a package whose units can be used.
IN_USE = "online"


class KlingClient(BaseClient[InputT, OutputT], SubscriptionInfo, KeyCheck, platform="kling", api_key=ApiKey("Kling")):
    """Shared base for clients of Kling's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        """Lists one of the preset voices, which costs nothing."""
        kling_api.get(key, "/v1/general/presets-voices", {"pageNum": 1, "pageSize": 1})

    def subscription(self) -> Subscription:
        """The resource packages in use, as one plan: their names, their units together, how many are used, and when
        the first ends (https://kling.ai/document-api/api/account/costs, checked in a call on 2026-12-10)."""
        now = int(time.time() * 1000)
        since = now - PACKAGES_SINCE_DAYS * 86_400_000
        answer = kling_api.get(self.api_key(), "/account/costs", {"start_time": since, "end_time": now})
        return packages_plan(answer.get("resource_pack_subscribe_infos") or [])


def packages_plan(packages: list[dict[str, Any]]) -> Subscription:
    """The packages in use as one plan; "no package in use", allowing nothing, when none is."""
    using = [package for package in packages if package.get("status") == IN_USE]
    if not using:
        return Subscription("no package in use", 0, used=0)
    total = sum(float(package.get("total_quantity") or 0) for package in using)
    left = sum(float(package.get("remaining_quantity") or 0) for package in using)
    ends = [package["invalid_time"] for package in using if isinstance(package.get("invalid_time"), int)]
    name = ", ".join(str(package.get("resource_pack_name") or package.get("resource_pack_id")) for package in using)
    return Subscription(
        name, total, used=total - left, ends_at=datetime.fromtimestamp(min(ends) / 1000, UTC) if ends else None
    )
