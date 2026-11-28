"""Connector registry."""

from __future__ import annotations

from indexer.connectors.adp import AdpConnector
from indexer.connectors.applicantpro import ApplicantProConnector, IsolvedHireConnector
from indexer.connectors.ashby import AshbyConnector
from indexer.connectors.avature import AvatureConnector
from indexer.connectors.bamboohr import BambooHRConnector
from indexer.connectors.base import Connector, SourceRef
from indexer.connectors.brassring import BrassRingConnector
from indexer.connectors.breezy import BreezyConnector
from indexer.connectors.careerplug import CareerPlugConnector
from indexer.connectors.careersitecloud import CareerSiteCloudConnector
from indexer.connectors.comeet import ComeetConnector
from indexer.connectors.csod import CsodConnector
from indexer.connectors.dayforce import DayforceConnector
from indexer.connectors.deel import DeelConnector
from indexer.connectors.dover import DoverConnector
from indexer.connectors.eightfold import EightfoldConnector
from indexer.connectors.ejobsitesoftware import EjobsiteSoftwareConnector
from indexer.connectors.firststage import FirstStageConnector
from indexer.connectors.freshteam import FreshteamConnector
from indexer.connectors.gem import GemConnector
from indexer.connectors.gohire import GoHireConnector
from indexer.connectors.greenhouse import GreenhouseConnector
from indexer.connectors.hibob import HiBobConnector
from indexer.connectors.hirebridge import HireBridgeConnector
from indexer.connectors.hirehive import HireHiveConnector
from indexer.connectors.hireology import HireologyConnector
from indexer.connectors.hiringthing import HiringThingConnector
from indexer.connectors.icims import ICIMSConnector
from indexer.connectors.jazzhr import JazzHRConnector
from indexer.connectors.jboard import JBoardConnector
from indexer.connectors.jobboardcom import JobBoardComConnector
from indexer.connectors.jobboardhq import JobBoardHqConnector
from indexer.connectors.jobboardio import JobBoardIoConnector
from indexer.connectors.jobboardly import JobboardlyConnector
from indexer.connectors.jobiqo import JobiqoConnector
from indexer.connectors.jobkit import JobKitConnector
from indexer.connectors.jobvite import JobviteConnector
from indexer.connectors.join import JoinConnector
from indexer.connectors.kula import KulaConnector
from indexer.connectors.lever import LeverConnector
from indexer.connectors.madgex import MadgexConnector
from indexer.connectors.manatal import ManatalConnector
from indexer.connectors.niceboard import NiceboardConnector
from indexer.connectors.nodex import NodexConnector
from indexer.connectors.oracle import OracleConnector
from indexer.connectors.pageup import PageUpConnector
from indexer.connectors.paycom import PaycomConnector
from indexer.connectors.paycor import PaycorConnector
from indexer.connectors.paylocity import PaylocityConnector
from indexer.connectors.personio import PersonioConnector
from indexer.connectors.phenom import PhenomConnector
from indexer.connectors.pinpoint import PinpointConnector
from indexer.connectors.polymer import PolymerConnector
from indexer.connectors.recooty import RecootyConnector
from indexer.connectors.recruitee import RecruiteeConnector
from indexer.connectors.rippling import RipplingConnector
from indexer.connectors.rival import RivalConnector
from indexer.connectors.smartjobboard import SmartJobBoardConnector
from indexer.connectors.smartrecruiters import SmartRecruitersConnector
from indexer.connectors.successfactors import SuccessFactorsConnector
from indexer.connectors.talentreef import TalentReefConnector
from indexer.connectors.taleo import TaleoConnector
from indexer.connectors.teamtailor import TeamtailorConnector
from indexer.connectors.trakstar import TrakstarConnector
from indexer.connectors.trinet import TriNetConnector
from indexer.connectors.ultipro import UltiProConnector
from indexer.connectors.werecruit import WeRecruitConnector
from indexer.connectors.workable import WorkableConnector
from indexer.connectors.workday import WorkdayConnector
from indexer.connectors.wpjobmanager import WpJobManagerConnector
from indexer.connectors.zohorecruit import ZohoRecruitConnector

CONNECTORS: dict[str, Connector] = {
    c.platform: c
    for c in (
        GreenhouseConnector(),
        LeverConnector(),
        AshbyConnector(),
        SmartRecruitersConnector(),
        WorkableConnector(),
        RecruiteeConnector(),
        PersonioConnector(),
        TeamtailorConnector(),
        PinpointConnector(),
        BreezyConnector(),
        RipplingConnector(),
        JoinConnector(),
        GemConnector(),
        TrakstarConnector(),
        DayforceConnector(),
        WorkdayConnector(),
        BambooHRConnector(),
        JazzHRConnector(),
        ICIMSConnector(),
        JobviteConnector(),
        PageUpConnector(),
        TaleoConnector(),
        PaylocityConnector(),
        SuccessFactorsConnector(),
        EightfoldConnector(),
        OracleConnector(),
        CsodConnector(),
        PhenomConnector(),
        UltiProConnector(),
        PaycomConnector(),
        AdpConnector(),
        AvatureConnector(),
        JBoardConnector(),
        SmartJobBoardConnector(),
        NiceboardConnector(),
        WpJobManagerConnector(),
        JobiqoConnector(),
        JobboardlyConnector(),
        MadgexConnector(),
        JobKitConnector(),
        ComeetConnector(),
        DoverConnector(),
        ManatalConnector(),
        HiBobConnector(),
        FreshteamConnector(),
        ZohoRecruitConnector(),
        HireologyConnector(),
        ApplicantProConnector(),
        IsolvedHireConnector(),
        CareerPlugConnector(),
        RivalConnector(),
        PaycorConnector(),
        TalentReefConnector(),
        JobBoardHqConnector(),
        BrassRingConnector(),
        HireBridgeConnector(),
        KulaConnector(),
        FirstStageConnector(),
        GoHireConnector(),
        HireHiveConnector(),
        PolymerConnector(),
        EjobsiteSoftwareConnector(),
        JobBoardIoConnector(),
        WeRecruitConnector(),
        DeelConnector(),
        HiringThingConnector(),
        RecootyConnector(),
        CareerSiteCloudConnector(),
        TriNetConnector(),
        JobBoardComConnector(),
        NodexConnector(),
    )
}


def get_connector(platform: str) -> Connector:
    try:
        return CONNECTORS[platform]
    except KeyError:
        raise KeyError(f"no connector for platform '{platform}'") from None


def detect_source(url: str) -> SourceRef | None:
    """Ask each connector whether it recognises the URL.

    Custom-domain fingerprinting comes later.
    """
    for connector in CONNECTORS.values():
        ref = connector.detect(url)
        if ref is not None:
            return ref
    return None
