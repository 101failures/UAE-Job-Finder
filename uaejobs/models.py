from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import hashlib


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def stable_id(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


@dataclass
class Job:
    id: str
    source: str
    source_id: str
    title: str
    employer: str
    url: str
    apply_url: str = ''
    careers_url: str = ''
    description: str = ''
    location: str = ''
    country: str = ''
    arrangement: str = 'unknown'
    employment: str = 'unknown'
    published: str = ''
    published_note: str = 'Published date not found'
    updated: str = ''
    expires: str = ''
    first_discovered: str = field(default_factory=now)
    last_checked: str = ''
    salary: dict = field(default_factory=dict)
    experience: dict = field(default_factory=dict)
    nationality: str = 'No nationality restriction stated'
    nationality_evidence: str = ''
    qualifications: list = field(default_factory=list)
    eligibility: str = 'unverified'
    eligibility_reasons: list = field(default_factory=list)
    presence_evidence: dict = field(default_factory=dict)
    location_evidence: dict = field(default_factory=dict)
    status: str = 'Unable to verify'
    verification_evidence: list = field(default_factory=list)
    verification_url: str = ''
    alternate_links: list = field(default_factory=list)
    requisition: str = ''
    employer_owned: bool = True
    cache: str = 'fresh'
    state: str = ''
    discovery_evidence: list = field(default_factory=list)
    company_site: str = ''
    application_verified: bool = False
    application_note: str = ''

    def dict(self):
        return asdict(self)
