"""Controlled vocabularies shared by the schema, forms, importer and matching engine.

Convention used everywhere: a list value of None means UNKNOWN. An empty list means
"explicitly none". Unknown is never treated as satisfied.
"""

PHASES = ["nursery", "primary", "middle", "secondary", "all_through", "special", "pru", "post_16"]

SCHOOL_TYPES = [
    "community", "voluntary_controlled", "voluntary_aided", "foundation",
    "academy", "free_school", "special", "independent", "other",
]

APPLICANT_TYPES = ["school", "pta", "charity", "church", "community_group", "local_authority", "other"]

FUNDER_TYPES = [
    "government", "lottery", "national_charity", "community_foundation", "local_authority",
    "parish_council", "business", "religious", "trust_foundation", "other", "unknown",
]

AWARD_TYPES = ["cash", "equipment", "training", "in_kind", "mixed", "unknown"]

OPP_STATUSES = ["open", "upcoming", "rolling", "closed", "discontinued", "unknown"]

GEO_SCOPES = ["uk", "gb", "england", "region", "county", "local", "radius", "unknown"]

DEPRIVATION = ["required", "priority", "none", "unknown"]

YES_NO_UNKNOWN = ["yes", "no", "unknown"]

AI_DRAFTING = ["permitted", "prohibited", "applicant_must_write", "unknown"]
THIRD_PARTY = ["permitted", "prohibited", "unknown"]

VERIFICATION_STATUSES = ["unverified", "pending", "verified", "disputed", "rejected"]
PUBLICATION_STATUSES = ["draft", "published", "archived"]

CONFIDENCE = ["high", "medium", "low"]

CATEGORIES = [
    ("sport", "Sport and PE"), ("trips", "Trips and residentials"), ("stem", "STEM and science"),
    ("reading", "Reading and libraries"), ("maths", "Maths"), ("outdoor_learning", "Outdoor learning"),
    ("technology", "Technology and computing"), ("arts", "Arts and culture"), ("music", "Music"),
    ("dance", "Dance and performance"), ("wellbeing", "Wellbeing and mental health"), ("send", "SEND"),
    ("disadvantaged", "Disadvantaged children"), ("food", "Food and nutrition"),
    ("environment", "Environment and nature"), ("grounds", "Buildings and grounds"),
    ("community", "Community projects"), ("cpd", "Staff training / CPD"), ("equipment", "Equipment"),
    ("general", "General / unrestricted"),
]
CATEGORY_SLUGS = [c[0] for c in CATEGORIES]

MATCH_CLASSES = ["strong", "potential", "upcoming", "further_info", "ineligible"]
MATCH_LABELS = {
    "strong": "Strong match",
    "potential": "Potential match",
    "upcoming": "Upcoming opportunity",
    "further_info": "Further information needed",
    "ineligible": "Ineligible",
}

PROVENANCE = ["public_verified", "school_supplied", "inferred", "unverified"]
PROVENANCE_LABELS = {
    "public_verified": "Publicly verified",
    "school_supplied": "Supplied by school",
    "inferred": "Inferred",
    "unverified": "Unverified",
}

PROVIDERS = ["manual", "script", "anthropic", "openai", "gemini", "ollama"]

APPLICATION_STATUSES = ["idea", "preparing", "submitted", "successful", "unsuccessful", "withdrawn"]

PLANS = [
    ("free", "Free", None),
    ("standard", "Standard", 149),
    ("pro", "Pro", 249),
    ("mat", "Multi-academy trust", None),
]

GIAS_PHASE_MAP = {
    "primary": "primary", "secondary": "secondary", "nursery": "nursery", "middle deemed primary": "middle",
    "middle deemed secondary": "middle", "all-through": "all_through", "16 plus": "post_16",
    "not applicable": None,
}

GIAS_TYPE_MAP = {
    "community school": "community", "voluntary controlled school": "voluntary_controlled",
    "voluntary aided school": "voluntary_aided", "foundation school": "foundation",
    "academy converter": "academy", "academy sponsor led": "academy", "free schools": "free_school",
    "community special school": "special", "foundation special school": "special",
    "academy special converter": "special", "other independent school": "independent",
}
