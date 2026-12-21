"""Duplicate detection. Deterministic, no AI. Uses stdlib difflib only."""
import re
from difflib import SequenceMatcher
from urllib.parse import urlparse

STOPWORDS = {
    "the", "a", "an", "and", "of", "for", "to", "fund", "funding", "grant", "grants", "programme",
    "program", "scheme", "foundation", "trust", "charitable", "uk", "ltd", "limited", "plc", "&",
}

LIKELY = 0.82
POSSIBLE = 0.62


def norm(text):
    text = (text or "").lower()
    text = text.replace("&", " and ")
    text = re.sub(r"\(.*?\)", " ", text)  # drop bracketed asides e.g. "(formerly Allchurches)"
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return " ".join(w for w in text.split() if w not in STOPWORDS)


def _ratio(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    seq = SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    jacc = len(ta & tb) / max(1, len(ta | tb))
    # One shared generic word ("schools") is not evidence of a duplicate.
    contain = 1.0 if min(len(ta), len(tb)) >= 2 and (ta <= tb or tb <= ta) else 0.0
    return max(seq, jacc, 0.9 * contain)


def _url_key(url):
    if not url:
        return None
    p = urlparse(url if "://" in url else "https://" + url)
    host = (p.netloc or "").lower().removeprefix("www.")
    path = p.path.rstrip("/").lower()
    return host + path


def similarity(grant_a, funder_a, url_a, grant_b, funder_b, url_b):
    """0..1 similarity between two opportunity descriptions."""
    f = _ratio(funder_a, funder_b)
    if not norm(grant_a) or not norm(grant_b):
        # Generic programme name such as "Grants": rely on the funder name.
        return round(0.85 * f, 3)
    g = _ratio(grant_a, grant_b)
    # Grant similarity dominates; a matching funder boosts it. Two different programmes from the same
    # funder (e.g. two Community Foundation funds) must not look like duplicates.
    score = g * (0.55 + 0.45 * f)
    # One source may put the programme name in the funder field ("Tesco" / "Tesco Fruit & Veg grants").
    cross = _ratio(f"{funder_a} {grant_a}", f"{funder_b} {grant_b}")
    if cross >= 0.9 and g >= 0.5:
        score = max(score, cross * 0.9)
    # Same specific page is strong evidence, but funders often share one listing page, so require
    # some name similarity too.
    ua, ub = _url_key(url_a), _url_key(url_b)
    if ua and ub and ua == ub and g >= 0.7:
        score = max(score, 0.85)
    return round(min(score, 1.0), 3)


def classify(score):
    if score >= LIKELY:
        return "likely"
    if score >= POSSIBLE:
        return "possible"
    return None


def find_candidates(payload, opportunities, staged=None, limit=5):
    """Return duplicate candidates for a staged payload.

    opportunities: iterable of FundingOpportunity
    staged: iterable of ImportedRecord (other batches / rows) to compare research sessions
    """
    out = []
    g, f, u = payload.get("grant_name"), payload.get("funder_name"), payload.get("official_source_url")
    for o in opportunities:
        s = similarity(g, f, u, o.name, o.funder.name if o.funder else "", o.source_url)
        k = classify(s)
        if k:
            out.append({"kind": "opportunity", "id": o.id, "name": f"{o.name} — {o.funder.name}", "score": s,
                        "level": k})
    for r in staged or []:
        p = r.payload or {}
        s = similarity(g, f, u, p.get("grant_name"), p.get("funder_name"), p.get("official_source_url"))
        k = classify(s)
        if k:
            out.append({"kind": "staged", "id": r.id, "batch_id": r.batch_id,
                        "name": f"{p.get('grant_name')} — {p.get('funder_name')}", "score": s, "level": k})
    out.sort(key=lambda c: -c["score"])
    return out[:limit]
