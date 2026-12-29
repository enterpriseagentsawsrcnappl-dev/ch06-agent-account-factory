"""Demo data: synthetic teams, a synthetic landing-zone handbook and a labelled question set.
No customer data; account metadata only.
"""

from __future__ import annotations

from app.store import Store

REQUIRED_GUARDRAILS = (
    "scp:require-cost-centre-tag",
    "scp:deny-leave-organisation",
    "scp:deny-public-s3",
    "bedrock:invocation-logging-on",
)

TEAMS = [
    {"id": "TEAM-CLAIMS", "name": "Claims agents", "lead_id": "LEAD-01", "cost_centres": ["CC-4100"], "status": "active"},
    {"id": "TEAM-RETAIL", "name": "Retail agents", "lead_id": "LEAD-02", "cost_centres": ["CC-5200"], "status": "active"},
]
PLATFORM_ENGINEERS = [{"id": "PE-01", "name": "Platform engineer (synthetic)", "status": "active"}]

LANDING_ZONE_DOCS = [
    {"id": "LZ-01", "title": "Account vending", "text": "A new team account is provisioned from the account product in Service Catalog with a team name and a cost centre tag. The account is ready when the guardrail checks pass."},
    {"id": "LZ-02", "title": "Guardrails and SCPs", "text": "Every agent account gets the standard service control policies: cost centre tag required, no leaving the organisation, and no public S3 buckets."},
    {"id": "LZ-03", "title": "Bedrock invocation logging", "text": "Bedrock model invocation logging is switched on in every new account so model calls can be audited. Logs go to the central log archive."},
    {"id": "LZ-04", "title": "Identity Center access", "text": "Engineers sign in through IAM Identity Center with a permission set. Long-lived access keys are not issued to team members."},
    {"id": "LZ-05", "title": "Tagging and cost allocation", "text": "Tags on every resource include team and cost centre. Untagged resources are reported in the monthly cost review."},
    {"id": "LZ-06", "title": "Drift detection", "text": "Guardrail drift is scanned every few hours. A removed SCP or a disabled logging setting is reported to the platform team within 24 hours."},
    {"id": "LZ-07", "title": "Networking", "text": "Custom network design is out of scope for the factory. Teams use the shared VPC pattern described by the platform team."},
    {"id": "LZ-08", "title": "Approvals", "text": "A team lead requests an account. A platform engineer approves it before provisioning starts."},
]

# (question, expected document id). Synthetic questions written for this project.
LANDING_ZONE_QUESTIONS = [
    ("How do I get a new account for my agent team?", "LZ-01"),
    ("Which account product do we use for provisioning?", "LZ-01"),
    ("When is an account considered ready?", "LZ-01"),
    ("Which guardrails apply to every agent account?", "LZ-02"),
    ("Is leaving the organisation allowed from an agent account?", "LZ-02"),
    ("Are public S3 buckets allowed?", "LZ-02"),
    ("Is model invocation logging turned on by default?", "LZ-03"),
    ("Where do the Bedrock call logs go?", "LZ-03"),
    ("How do engineers sign in to their accounts?", "LZ-04"),
    ("Can team members get long-lived access keys?", "LZ-04"),
    ("Which tags must every resource carry?", "LZ-05"),
    ("How is untagged spend reported?", "LZ-05"),
    ("How often is guardrail drift scanned?", "LZ-06"),
    ("What happens when an SCP is removed?", "LZ-06"),
    ("Can I design a custom network for my account?", "LZ-07"),
    ("What VPC pattern should teams use?", "LZ-07"),
    ("Who approves an account request?", "LZ-08"),
    ("Does a team lead need approval before requesting?", "LZ-08"),
    ("What does the cost centre tag do?", "LZ-05"),
    ("How do I know my account passed the guardrail checks?", "LZ-01"),
    ("What is the process for an SCP change?", "LZ-02"),
    ("Where are Bedrock logs archived?", "LZ-03"),
    ("What should I use instead of access keys?", "LZ-04"),
    ("How long until drift is reported?", "LZ-06"),
    ("What is the approval step for a new account?", "LZ-08"),
]


def seed(store: Store) -> None:
    if store.get("team", TEAMS[0]["id"]) is not None:
        return
    for team in TEAMS:
        store.put("team", team)
    for engineer in PLATFORM_ENGINEERS:
        store.put("platform_engineer", engineer)
    for doc in LANDING_ZONE_DOCS:
        store.put("lz_doc", doc)
