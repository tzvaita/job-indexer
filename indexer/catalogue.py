"""The 78 platforms from CLAUDE.md section 12.

Every platform gets a `platforms` row from this list, so the dashboard can show the
whole grid before connectors exist. Rows start as `planned`; a platform with a
connector becomes `building`. `family` is a planning guess from the endpoint leads
until a connector is built and the platform's own row is refreshed from it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Group = Literal["A1", "A2", "B", "C", "D"]

GROUPS: dict[Group, str] = {
    "A1": "Group A1: public JSON or feed",
    "A2": "Group A2: HTML or token flows",
    "B": "Group B: endpoint leads only",
    "C": "Group C: no open reference found",
    "D": "Group D: job board platforms",
}


@dataclass(frozen=True)
class CataloguePlatform:
    slug: str
    name: str
    group: Group
    family: str

    @property
    def kind(self) -> Literal["ats", "board"]:
        return "board" if self.group == "D" else "ats"


def _p(slug: str, name: str, group: Group, family: str) -> CataloguePlatform:
    return CataloguePlatform(slug, name, group, family)


CATALOGUE: tuple[CataloguePlatform, ...] = (
    # A1
    _p("greenhouse", "Greenhouse", "A1", "public_feed"),
    _p("lever", "Lever", "A1", "public_feed"),
    _p("ashby", "Ashby", "A1", "public_feed"),
    _p("smartrecruiters", "SmartRecruiters", "A1", "public_feed"),
    _p("workable", "Workable", "A1", "public_feed"),
    _p("recruitee", "Recruitee", "A1", "public_feed"),
    _p("personio", "Personio", "A1", "public_feed"),
    _p("teamtailor", "Teamtailor", "A1", "public_feed"),
    _p("pinpoint", "Pinpoint", "A1", "public_feed"),
    _p("breezy", "Breezy HR", "A1", "public_feed"),
    _p("rippling", "Rippling", "A1", "public_feed"),
    _p("join", "JOIN.com", "A1", "hidden_json"),
    _p("gem", "Gem.com", "A1", "hidden_json"),
    _p("trakstar", "Trakstar", "A1", "public_feed"),
    _p("dayforce", "Dayforce", "A1", "public_feed"),
    _p("workday", "Workday", "A1", "hidden_json"),
    # A2
    _p("bamboohr", "BambooHR", "A2", "html_template"),
    _p("jazzhr", "JazzHR", "A2", "html_template"),
    _p("ultipro", "UltiPro (UKG)", "A2", "hidden_json"),
    _p("eightfold", "Eightfold AI", "A2", "hidden_json"),
    _p("oracle", "Oracle Recruiting", "A2", "hidden_json"),
    _p("successfactors", "SAP SuccessFactors", "A2", "public_feed"),
    _p("csod", "CSOD", "A2", "hidden_json"),
    _p("phenom", "Phenom People", "A2", "hidden_json"),
    _p("paycom", "Paycom", "A2", "hidden_json"),
    _p("paylocity", "Paylocity", "A2", "html_template"),
    _p("adp", "ADP", "A2", "hidden_json"),
    _p("icims", "iCIMS", "A2", "html_template"),
    _p("jobvite", "Jobvite", "A2", "html_template"),
    _p("pageup", "PageUp", "A2", "html_template"),
    _p("taleo", "Taleo", "A2", "html_template"),
    _p("avature", "Avature", "A2", "hard"),
    # B
    _p("applicantpro", "ApplicantPro", "B", "unknown"),
    _p("isolvedhire", "iSolvedHire", "B", "unknown"),
    _p("brassring", "BrassRing", "B", "unknown"),
    _p("careerplug", "CareerPlug", "B", "unknown"),
    _p("comeet", "Comeet", "B", "unknown"),
    _p("dover", "Dover", "B", "unknown"),
    _p("freshteam", "Freshteam", "B", "unknown"),
    _p("hibob", "HiBob", "B", "unknown"),
    _p("hirebridge", "HireBridge", "B", "unknown"),
    _p("hireology", "Hireology", "B", "unknown"),
    _p("manatal", "Manatal", "B", "unknown"),
    _p("paycor", "Paycor", "B", "unknown"),
    _p("rival", "Rival", "B", "unknown"),
    _p("talentreef", "talentReef", "B", "unknown"),
    _p("zohorecruit", "Zoho Recruit", "B", "unknown"),
    # C
    _p("deel", "Deel", "C", "jsonld"),
    _p("gohire", "GoHire", "C", "unknown"),
    _p("hiringthing", "HiringThing", "C", "jsonld"),
    _p("kula", "Kula.ai", "C", "unknown"),
    _p("paradox", "Paradox", "C", "unknown"),
    _p("polymer", "Polymer", "C", "public_feed"),
    _p("recooty", "Recooty", "C", "jsonld"),
    _p("trinet", "TriNet", "C", "html_template"),
    _p("werecruit", "WeRecruit", "C", "jsonld"),
    _p("firststage", "FirstStage", "C", "unknown"),
    _p("hirehive", "HireHive", "C", "unknown"),
    # D
    _p("niceboard", "Niceboard", "D", "jsonld"),
    _p("wpjobmanager", "WP Job Manager", "D", "jsonld"),
    _p("jobkit", "JobKit", "D", "jsonld"),
    _p("jobboardly", "Jobboardly", "D", "jsonld"),
    _p("jobiqo", "Jobiqo", "D", "jsonld"),
    _p("jboard", "JBoard.io", "D", "jsonld"),
    _p("jobboardio", "JobBoard.io", "D", "jsonld"),
    _p("jobboardfire", "JobBoardFire", "D", "jsonld"),
    _p("smartjobboard", "SmartJobBoard", "D", "jsonld"),
    _p("madgex", "Wiley Madgex", "D", "jsonld"),
    _p("talenetic", "Talenetic", "D", "jsonld"),
    _p("jobmount", "JobMount", "D", "jsonld"),
    _p("careersitecloud", "CareerSiteCloud", "D", "jsonld"),
    _p("jobboardcom", "JobBoard.com", "D", "jsonld"),
    _p("artha", "Artha", "D", "jsonld"),
    _p("jobboardsoftware", "jobboardsoftware.com", "D", "jsonld"),
    _p("jobboardhq", "jobBoardHQ", "D", "jsonld"),
    _p("nodex", "Nodex", "D", "jsonld"),
    _p("ejobboard", "eJobBoard", "D", "jsonld"),
    _p("ejobsitesoftware", "ejobsitesoftware.com", "D", "jsonld"),
)

BY_SLUG: dict[str, CataloguePlatform] = {p.slug: p for p in CATALOGUE}


def group_of(slug: str) -> Group | None:
    entry = BY_SLUG.get(slug)
    return entry.group if entry else None
