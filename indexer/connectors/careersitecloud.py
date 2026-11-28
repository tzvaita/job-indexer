"""CareerSiteCloud career sites ({client}.careersitecloud.com; sitemap + JSON-LD). See
docs/connectors/careersitecloud.md.

Checked live on 2026-11-28 (WPP's careers site): `/sitemap.xml` lists every job page
(`/job-{24 hex id}-{slug}`) and each has `JobPosting` JSON-LD with place, employment type,
posting date and `validThrough`. A removed job answers 404. Places use "-" for empty
address parts, which the location cleaner drops.
"""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class CareerSiteCloudConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "careersitecloud"
    name: ClassVar[str] = "CareerSiteCloud"
    kind = "ats"
    # wpp.careersitecloud.com/job-6b02d97f6f0c362170f68207-account-manager-toronto
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job-(?P<id>[0-9a-f]{24})(-[^/]*)?/?$")
    hosted_suffixes: ClassVar[tuple[str, ...]] = (".careersitecloud.com",)
