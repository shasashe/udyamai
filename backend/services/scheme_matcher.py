"""Evidence-first scheme matching; eligibility is never inferred from relevance alone."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from backend.services.scheme_ingestion import (
    list_scheme_metadata,
    search_scheme_evidence,
)
from backend.services.scheme_profiles import scheme_profiles

MIN_SCHEME_RELEVANCE = 0.52
SCHEME_CITATION_RE = re.compile(
    r"(?P<document>[A-Za-z0-9][A-Za-z0-9 _.-]*\.pdf)\s*,?\s*"
    r"(?:PDF\s*)?(?:page|p\.?)\s*(?P<page>\d+)",
    re.IGNORECASE,
)


ASSISTANCE_PATTERNS = (
    ("credit_guarantee", re.compile(r"\bcredit guarantee\b", re.IGNORECASE)),
    ("subsidy", re.compile(r"\bsubsid(?:y|ies|ised|ized|isation|ization)\b", re.IGNORECASE)),
    ("grant", re.compile(r"\bgrant\b", re.IGNORECASE)),
    ("loan", re.compile(r"\bloan|lending|credit facility\b", re.IGNORECASE)),
    ("training", re.compile(r"\btraining|capacity building\b", re.IGNORECASE)),
    ("market_access", re.compile(r"\bmarket access|market linkage|marketing support\b", re.IGNORECASE)),
    ("infrastructure_support", re.compile(r"\binfrastructure|common facility\b", re.IGNORECASE)),
)


def _founder_terms(founder: dict[str, Any]) -> str:
    return " ".join(
        str(founder.get(key, "")).strip()
        for key in ("industry", "business_type", "stage", "location", "business_stage")
        if founder.get(key)
    )


def _assistance_from_evidence(passages: list[str]) -> list[str]:
    text = "\n".join(passages)
    return [label for label, pattern in ASSISTANCE_PATTERNS if pattern.search(text)]


def _eligibility_excerpt(passages: list[str]) -> str | None:
    for passage in passages:
        match = re.search(
            r"(?is)(?:eligibility|who can apply|eligible applicants|"
            r"eligible entities|conditions for assistance)\s*[:\-]?\s*(.{0,1100})",
            passage,
        )
        if match:
            excerpt = re.split(
                r"(?i)\n\s*(?:benefits?|application process|how to apply|documents required)\b",
                match.group(1),
            )[0].strip()
            return excerpt[:900] if excerpt else None
    return None


LOCATION_TERMS = (
    "location", "state", "district", "bihar", "resident", "domicile",
)
# Documents routinely say "new or existing units", so a mention of existing
# businesses is not an exclusion. Require wording that shuts new founders out.
EXISTING_BUSINESS_ONLY_RE = re.compile(
    r"(?<!not )\bonly\s+(?:for\s+|to\s+)?(?:existing|operating|already (?:started|operating))\b|"
    r"\b(?:existing|operating)\b(?:\s+[\w-]+){0,4}\s+only\b|"
    r"\bnew\s+(?:units?|enterprises?|businesses)\s+(?:are\s+)?(?:not\s+eligible|ineligible|excluded)\b",
    re.IGNORECASE,
)
STAGE_TERMS = (
    "idea stage", "startup", "existing", "operating", "micro enterprise",
    "small enterprise", "new enterprise", "women",
)


def evaluate_scheme_match(
    record: dict[str, Any],
    evidence: list[dict[str, Any]],
    founder: dict[str, Any],
    relevance_score: float,
) -> dict[str, Any]:
    """Deterministically classify recommendation suitability using founder and evidence only."""
    passages = [str(item.get("passage") or "") for item in evidence]
    evidence_text = "\n".join(passages).casefold()
    eligibility = record.get("eligibility_conditions") or _eligibility_excerpt(passages)

    industry = str(founder.get("industry") or founder.get("business_type") or "").strip().casefold()
    business_idea = str(founder.get("business_idea") or founder.get("goal") or "").strip().casefold()
    location = str(founder.get("location") or "").strip().casefold()
    stage = str(founder.get("business_stage") or founder.get("stage") or "").strip().casefold()

    record_industries = record.get("applicable_industries") or []
    if not isinstance(record_industries, list):
        record_industries = [str(record_industries)]
    industry_tokens = set(re.findall(r"[a-z0-9]+", industry))
    industry_match = bool(industry and any(
        industry in str(value).casefold()
        or str(value).casefold() in industry
        or bool(industry_tokens.intersection(set(re.findall(r"[a-z0-9]+", str(value).casefold()))))
        for value in record_industries
    ))
    if not industry_match and industry:
        for token in re.split(r"[^a-z0-9]+", industry):
            if len(token) >= 4 and token in evidence_text:
                industry_match = True
                break
    if not industry_match and business_idea:
        industry_match = any(
            token in evidence_text
            for token in re.split(r"[^a-z0-9]+", business_idea)
            if len(token) >= 5
        )

    location_supported = True
    missing_location = not bool(location)
    if location:
        location_terms = re.findall(r"\b(?:bihar|jharkhand|uttar pradesh|up|maharashtra|delhi|[a-z]{4,})\b", location)
        state_mentions = [term for term in location_terms if term in evidence_text]
        if state_mentions:
            location_supported = True

    stage_missing = not bool(stage)
    known_exclusion = False
    exclusion_text = str(record.get("exclusions") or "").casefold()
    eligibility_text = " ".join((exclusion_text, eligibility or "", evidence_text)).casefold()
    if (
        EXISTING_BUSINESS_ONLY_RE.search(eligibility_text)
        and re.search(r"\b(?:idea|starting|pre[- ]?startup|not started|new founder)\b", stage)
    ):
        known_exclusion = True

    if known_exclusion:
        classification = "not_eligible_based_on_documented_conditions"
        recommendation = False
        clarification = None
    elif not evidence_text or relevance_score < MIN_SCHEME_RELEVANCE:
        classification = "insufficient_information"
        recommendation = False
        clarification = None
    elif record_industries and industry and not industry_match:
        classification = "not_relevant"
        recommendation = False
        clarification = None
    elif eligibility and industry_match:
        classification = "potentially_relevant_eligibility_unverified"
        recommendation = True
        clarification = None
    else:
        classification = "insufficient_information"
        recommendation = False
        clarification = "Please share the business stage and location if they are missing, because the retrieved evidence does not establish eligibility."

    essential_missing = []
    if stage_missing:
        essential_missing.append("business stage")
    if missing_location:
        essential_missing.append("state or city")

    return {
        "eligibility_classification": classification,
        "eligibility_conditions_evidence": eligibility,
        "recommendation_suitable": recommendation,
        "missing_founder_information": essential_missing,
        "clarification_question": clarification,
        "business_relevance_supported": industry_match,
        "location_supported_by_evidence": location_supported,
        "relevance_evaluation": {
            "business_relevance": "supported" if industry_match else "not_established",
            "founder_location": "supported" if location_supported else "not_established",
            "business_stage": "provided" if not stage_missing else "missing",
        },
    }


# The search form sends a few everyday words ("Food Rajasthan Women Founder"), while the
# PDFs say "micro food processing enterprise". Each everyday idea is searched in the
# documents' own wording, and a scheme about one sector must really be about that sector.
SECTORS = (
    (
        "food",
        re.compile(
            r"(?i)\b(?:food|pickles?|achaar|achar|papad|masala|spices?|snacks?|namkeen|bakery|baking|"
            r"cakes?|sweets?|mithai|jam|sauces?|chutney|tiffin|catering|millets?|dairy products?)\b|"
            r"खाद्य|अचार|पापड़|मसाल|नमकीन|मिठाई|बेकरी|टिफिन"
        ),
        "micro food processing enterprise scheme eligibility and subsidy",
        re.compile(r"(?i)food[\s-]+processing"),
    ),
    (
        "craft",
        re.compile(
            r"(?i)\b(?:handicrafts?|handmade|artisans?|pottery|weav\w+|handlooms?|bamboo|embroidery|"
            r"craft\w*|khadi|carpentry|blacksmith)\b|हस्तशिल्प|कारीगर|बुनाई|कढ़ाई"
        ),
        "traditional artisans and craftspeople handicraft scheme support",
        re.compile(r"(?i)\bartisans?\b|\bcraftspeople\b|handicraft"),
    ),
    (
        "livestock",
        re.compile(r"(?i)\b(?:livestock|dairy farm\w*|poultry|goat|cattle|animal husbandry)\b|पशुपालन|मुर्गी|बकरी"),
        "livestock and animal husbandry entrepreneur scheme",
        re.compile(r"(?i)livestock|animal husbandry"),
    ),
)
# Ordinary small businesses, for schemes that are open to any trade.
SMALL_BUSINESS_RE = re.compile(
    r"(?i)\b(?:tailor\w*|boutique|cloth\w*|garments?|textiles?|beauty|salon|parlou?r|cosmetics?|soaps?|"
    r"candles?|jewell?ery|toys?|stationery|agarbatti|incense|paper bags?|shop|store|retail|trading|"
    r"kirana|services?|repair|tuition|home[- ]?(?:made|based)|micro|small business|self[- ]?employ\w*|"
    r"manufacturing|making)\b|दुकान|सिलाई|सेवा|ब्यूटी|छोटा|कपड़|साबुन|मोमबत्ती"
)
SPECIALISED_SECTOR_RE = re.compile(
    r"(?i)\b(?:aerospace|space|satellites?|rockets?|defen[cs]e|weapons?|nuclear|mining|oil|petroleum|"
    r"drilling|semiconductors?|chips?|quantum|biotech\w*|pharma\w*|aviation|shipbuilding)\b"
)
WOMEN_RE = re.compile(r"(?i)\b(?:women|woman|female|mahila|lady|ladies)\b|महिला")
NEW_BUSINESS_RE = re.compile(
    r"(?i)\b(?:new|first|start(?:ing)?|aspiring|idea|not started|set(?:ting)? up|launch)\b|नया|नई|पहला|शुरू"
)
EXISTING_BUSINESS_RE = re.compile(r"(?i)\b(?:existing|running|operating|established|already)\b|चल रहा")
SHG_RE = re.compile(r"(?i)\b(?:shgs?|self[- ]help|rural|village)\b|स्वयं सहायता|गाँव|ग्रामीण")
WOMEN_QUERY = "women entrepreneurs loan to set up a new enterprise"
NEW_BUSINESS_QUERY = "new micro enterprise first-time entrepreneur credit linked subsidy"
SMALL_BUSINESS_QUERY = "collateral-free loans for small businesses and entrepreneurs to start or expand"
SHG_QUERY = "rural self help group members start small enterprise support"

# Who the document says a scheme is for. Anything not open to an ordinary founder is
# returned only when the founder names it.
OPEN_TO_FOUNDERS_RE = re.compile(
    r"(?i)any individual|\bindividuals?\b|aspiring entrepreneurs?|women entrepreneurs?|or a woman|"
    r"micro and small enterprises"
)
RESTRICTED_RE = re.compile(
    r"(?i)DPIIT|\bstart-?ups?\b|technolog|incubat|institut|agenc|researchers?|students?|companies\b|"
    r"co-?operative societ|registered MSMEs?|innovat|scheduled caste|\bexport"
)


# Shown in the founder's language by the Schemes page, so each note is an English/Hindi pair.
NOTES = {
    "food": ("The document describes this scheme for food processing businesses.",
             "दस्तावेज़ इस योजना को खाद्य प्रसंस्करण कारोबार के लिए बताता है।"),
    "craft": ("The document describes this scheme for artisans and craftspeople.",
              "दस्तावेज़ इस योजना को कारीगरों और शिल्पकारों के लिए बताता है।"),
    "livestock": ("The document describes this scheme for animal husbandry.",
                  "दस्तावेज़ इस योजना को पशुपालन के लिए बताता है।"),
    "entered_sector": ("The document describes this scheme for the sector you entered.",
                       "दस्तावेज़ इस योजना को आपके लिखे क्षेत्र के लिए बताता है।"),
    "any_trade": ("It is open to small businesses in general; the document does not limit it to one trade.",
                  "यह सामान्य छोटे कारोबारों के लिए है; दस्तावेज़ इसे किसी एक काम तक सीमित नहीं करता।"),
    "group": ("The document describes this scheme for self-help group members.",
              "दस्तावेज़ इस योजना को स्वयं सहायता समूह के सदस्यों के लिए बताता है।"),
    "women": ("The document mentions women entrepreneurs or applicants.",
              "दस्तावेज़ में महिला उद्यमियों या आवेदकों का उल्लेख है।"),
    "new": ("The document mentions starting a new business.",
            "दस्तावेज़ में नया कारोबार शुरू करने का उल्लेख है।"),
    "named": ("You asked about this scheme.", "आपने इस योजना के बारे में पूछा।"),
    "running": ("Is your business already running? The document lists existing units, and supports new "
                "units only for the district's One District One Product (ODOP).",
                "क्या आपका कारोबार पहले से चल रहा है? दस्तावेज़ मौजूदा इकाइयों की बात करता है, और नई इकाइयों को "
                "केवल ज़िले के ODOP उत्पाद के लिए सहायता देता है।"),
    "odop": ("Is your product the One District One Product (ODOP) of your district?",
             "क्या आपका उत्पाद आपके ज़िले का ODOP उत्पाद है?"),
    "period": ("Is the scheme still running? The indexed guidelines cover 2020-21 to 2024-25 only.",
               "क्या योजना अभी चल रही है? इंडेक्स किए गए दिशानिर्देश केवल 2020-21 से 2024-25 के हैं।"),
    "open": ("Are applications open now? The document does not confirm this.",
             "क्या आवेदन अभी खुले हैं? दस्तावेज़ इसकी पुष्टि नहीं करता।"),
    "decision": ("Do you meet every condition? The implementing office or bank decides, not UdyamAI.",
                 "क्या आप सभी शर्तें पूरी करती हैं? फ़ैसला कार्यान्वयन कार्यालय या बैंक का है, UdyamAI का नहीं।"),
}


def _named_profiles(text: str, profiles: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Schemes the founder asked about by name or abbreviation."""
    plain = re.sub(r"[^a-z0-9]+", " ", text.casefold())
    named = []
    for profile in profiles.values():
        title = re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", "", profile["name"]).casefold()).strip()
        names = {title, re.sub(r"\b(?:scheme|programme|pradhan mantri)\b", "", title).strip()}
        if re.search(rf"(?<!\w){re.escape(profile['key'])}(?!\w)", text, re.I if len(profile["key"]) > 4 else 0):
            named.append(profile)
        elif any(len(name) > 9 and f" {name} " in f" {plain} " for name in names):
            named.append(profile)
        elif profile["key"] == "PMMY" and re.search(r"(?i)\bmudra\b|मुद्रा", text):
            named.append(profile)
    return named


def _profile_scores(
    queries: list[str], profiles: dict[str, dict[str, Any]]
) -> tuple[dict[str, float], dict[str, list[dict[str, Any]]]]:
    """Best score per scheme, and the passages found for the founder's own question,
    using the pages that really belong to each scheme."""
    owners = {page: key for key, profile in profiles.items() for page in profile["pages"]}
    scores: dict[str, float] = {}
    passages: dict[str, list[dict[str, Any]]] = {}
    for index, query in enumerate(queries):
        for item in search_scheme_evidence(query, limit=20):
            metadata = item["metadata"]
            key = owners.get((metadata.get("source_document"), metadata.get("page_number")))
            if key:
                scores[key] = max(scores.get(key, 0.0), item["relevance_score"])
                if index == 0:
                    passages.setdefault(key, []).append(item)
    return scores, passages


def _profile_match(
    profile: dict[str, Any],
    score: float,
    reasons: list[str],
    to_confirm: list[str],
    missing: list[str],
    record: dict[str, Any] | None,
    passages: list[dict[str, Any]],
) -> dict[str, Any]:
    facts = {
        "supports": profile["supports"],
        "eligibility": profile["eligibility"],
        "benefits": profile["benefits"],
        "conditions": profile["conditions"],
        "application_process": profile["application_process"],
        "documented_period": profile["period_note"],
    }
    pages: dict[tuple[str, int], list[str]] = {}
    for items in facts.values():
        for item in items:
            pages.setdefault((item["source_document"], item["page_number"]), []).append(item["text"])
    evidence = [
        {
            "passage": "\n".join(texts),
            "source_document": document,
            "page_number": page,
            "scheme_name": profile["name"],
            "relevance_score": score,
        }
        for (document, page), texts in pages.items()
    ]
    # A question about one scheme ("what fee does CGTMSE charge?") may need a page that the
    # summary facts do not use.
    extra = [
        {
            "passage": item["passage"],
            "source_document": item["metadata"]["source_document"],
            "page_number": item["metadata"]["page_number"],
            "scheme_name": profile["name"],
            "relevance_score": item["relevance_score"],
        }
        for item in passages
        if item["relevance_score"] >= MIN_SCHEME_RELEVANCE
        and (item["metadata"]["source_document"], item["metadata"]["page_number"]) not in pages
    ][:2]
    eligibility = "\n".join(item["text"] for item in profile["eligibility"]) or None
    ended = profile["ended"]
    sources: dict[str, list[int]] = {}
    for document, page in pages:
        sources.setdefault(document, []).append(page)
    scheme = {
        **(record or {}),
        "scheme_name": profile["name"],
        "ministry": profile["ministry"],
        "benefit_details": "\n".join(item["text"] for item in profile["benefits"]) or None,
        "application_process": "\n".join(
            item["text"] for item in profile["application_process"]
        ) or None,
        "application_url": None,
        "official_source_url": profile["checked_link"] or profile["document_link"],
        "application_status": "documented_period_ended" if ended else "status_under_review",
    }
    return {
        "scheme": scheme,
        "document_facts": facts,
        "relevance_reasons": [NOTES[reason] for reason in reasons],
        "needs_confirmation": to_confirm,
        "documented_end": ended,
        "official_link_checked": bool(profile["checked_link"]),
        "source_records": [
            {
                "source_document": document,
                "source_page_numbers": sorted(numbers),
                "document_publication_date": None,
                "application_status": scheme["application_status"],
                "official_source_url": scheme["official_source_url"],
            }
            for document, numbers in sources.items()
        ],
        "eligibility_classification": "potentially_relevant_eligibility_unverified",
        "eligibility_conditions_evidence": eligibility,
        "recommendation_suitable": True,
        "missing_founder_information": missing,
        "clarification_question": None,
        "business_relevance_supported": bool(reasons),
        "location_supported_by_evidence": False,
        "relevance_evaluation": {
            "business_relevance": "supported" if reasons else "not_established",
            "founder_location": "not_established",
            "business_stage": "missing" if "business stage" in missing else "provided",
        },
        "assistance_types_evidence": _assistance_from_evidence(
            [item["text"] for item in profile["supports"] + profile["benefits"]]
        ),
        "evidence": evidence + extra,
        "relevance_score": score,
        "verification_warning": (
            "The source document does not establish current application status or "
            "confirm this founder's eligibility."
        ),
    }


def _profile_matches(
    question: str, founder: dict[str, Any], limit: int, include_ended: bool
) -> list[dict[str, Any]] | None:
    """Schemes from the indexed pages, or None when the index has no readable scheme pages."""
    rows = list_scheme_metadata(limit=1000)
    documents = {row["source_document"] for row in rows}
    profiles = {
        key: profile for key, profile in scheme_profiles().items()
        if any(document in documents for document, _ in profile["pages"])
    }
    if not profiles:
        return None
    about = " ".join([question, *(
        str(founder.get(key) or "")
        for key in ("industry", "business_type", "business_idea", "founder_category", "stage", "business_stage")
    )]).replace("_", " ")
    # What this question says wins over the sector saved in the founder's profile.
    sector = next((item for item in SECTORS if item[1].search(question)), None)
    if sector is None and not SMALL_BUSINESS_RE.search(question) and not SPECIALISED_SECTOR_RE.search(question):
        sector = next((item for item in SECTORS if item[1].search(about)), None)
    women = bool(WOMEN_RE.search(about))
    existing = bool(EXISTING_BUSINESS_RE.search(about))
    new_business = bool(NEW_BUSINESS_RE.search(about)) and not existing
    reserved = bool(re.search(r"(?i)\b(?:sc/?st|scheduled (?:caste|tribe)|dalit|adivasi)\b", about))
    group = bool(SHG_RE.search(about))
    small_business = bool(sector or SMALL_BUSINESS_RE.search(about)) and not SPECIALISED_SECTOR_RE.search(question)

    missing = []
    if not new_business and not existing:
        missing.append("business stage")
    if not str(founder.get("location") or "").strip():
        missing.append("state or city")

    named = _named_profiles(question, profiles)
    queries = [question.strip()]
    if sector:
        queries.append(sector[2])
    if small_business:
        queries.append(SMALL_BUSINESS_QUERY)
        queries += [query for wanted, query in (
            (women, WOMEN_QUERY), (new_business, NEW_BUSINESS_QUERY), (group, SHG_QUERY),
        ) if wanted]
    scores, passages = _profile_scores(list(dict.fromkeys(query for query in queries if query)), profiles)
    record_by_page: dict[str, dict[str, Any]] = {}
    for row in rows:
        record_by_page.setdefault(re.sub(r"\s+", " ", row["scheme_name"]).casefold(), row)

    # The distinctive words of a sector not listed above, e.g. "satellite".
    sector_words = [
        word for word in re.findall(
            r"[a-z]{5,}", str(founder.get("industry") or question).casefold()
        ) if SPECIALISED_SECTOR_RE.search(word)
    ]
    found = []
    for key, profile in profiles.items():
        audience = profile["audience"]
        everything = f"{profile['name']} {audience}"
        is_named = profile in named
        score = scores.get(key, 0.0)
        if named:
            if not is_named:
                continue
        elif score < MIN_SCHEME_RELEVANCE or (profile["ended"] and not include_ended):
            continue
        reasons, rank = [], 0
        about_sector = bool(sector and sector[3].search(everything))
        if about_sector and (sector[0] != "livestock" or not re.search(r"(?i)institut", audience) or is_named):
            reasons.append(sector[0])
            rank = 3
        elif sector_words and any(word in everything.casefold() for word in sector_words):
            reasons.append("entered_sector")
            rank = 3
        elif small_business and OPEN_TO_FOUNDERS_RE.search(audience) and (
            not RESTRICTED_RE.search(audience)
            and (women or reserved or not re.search(r"(?i)SC/ST category or a woman", audience))
        ):
            reasons.append("any_trade")
            rank = 1
        elif group and small_business and re.search(r"(?i)\bSHG\b|self-help", audience):
            reasons.append("group")
            rank = 1
        elif is_named:
            reasons.append("named")
        else:
            continue
        text = " ".join(
            item["text"] for field in ("supports", "eligibility", "benefits", "conditions")
            for item in profile[field]
        )
        if women and WOMEN_RE.search(text):
            reasons.append("women")
            rank += 1
        if new_business and re.search(
            r"(?i)\bnew (?:units|micro|business|enterprise)|greenfield|aspiring|\bstart\b", text
        ):
            reasons.append("new")
            rank += 1
        to_confirm = []
        if re.search(r"(?i)\bnew units\b[^.]{0,80}only", text) and not existing:
            to_confirm.append(NOTES["running"])
        if "ODOP" in text:
            to_confirm.append(NOTES["odop"])
        if profile["ended"]:
            to_confirm.append((
                f"Was this scheme continued? The document gives an end date of {profile['ended']}.",
                f"क्या यह योजना आगे बढ़ाई गई? दस्तावेज़ में अंतिम तारीख {profile['ended']} है।",
            ))
        else:
            to_confirm.append(NOTES["period" if profile["period_note"] else "open"])
        to_confirm.append(NOTES["decision"])
        record = next((
            row for name, row in record_by_page.items()
            if name == profile["name"].casefold()
        ), None)
        found.append((
            bool(profile["ended"]), -rank, -score,
            _profile_match(profile, score, reasons, to_confirm, missing, record,
                passages.get(key, []) if is_named else [],
            ) | {"asked_by_name": is_named},
        ))
    found.sort(key=lambda item: item[:3])
    return [item[3] for item in found[:max(1, min(limit, 10))]]


def match_schemes(
    question: str,
    founder: dict[str, Any] | None = None,
    limit: int = 5,
    include_ended: bool = False,
) -> list[dict[str, Any]]:
    """Return evidence-ranked schemes and cautious eligibility classifications."""
    founder = founder or {}
    profile_matches = _profile_matches(question, founder, limit, include_ended)
    if profile_matches is not None:
        return profile_matches
    enriched_query = " ".join(part for part in (question.strip(), _founder_terms(founder)) if part)
    evidence = search_scheme_evidence(enriched_query, limit=max(8, limit * 3))
    metadata_rows = list_scheme_metadata(limit=1000)
    by_id = {row["scheme_id"]: row for row in metadata_rows}

    grouped: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for item in evidence:
        scheme_id = item["metadata"].get("scheme_id")
        record = by_id.get(scheme_id)
        if not record:
            continue
        key = re.sub(r"\s+", " ", record["scheme_name"]).casefold()
        grouped.setdefault(key, []).append((item, record))

    matches = []
    for entries in grouped.values():
        records = {record["scheme_id"]: record for _, record in entries}
        record = max(
            records.values(),
            key=lambda item: max(
                (int(year) for year in re.findall(r"\b20\d{2}\b", item.get("document_publication_date") or "")),
                default=0,
            ),
        )
        passages = [item for item, _ in entries]
        passages.sort(key=lambda item: item["relevance_score"], reverse=True)
        if passages[0]["relevance_score"] < MIN_SCHEME_RELEVANCE:
            continue
        snippets = [item["passage"][:1800] for item in passages[:3]]
        eligibility = record.get("eligibility_conditions") or _eligibility_excerpt(snippets)

        evaluation = evaluate_scheme_match(record, passages, founder, passages[0]["relevance_score"])
        classification = evaluation["eligibility_classification"]

        matches.append({
            "scheme": record,
            "source_records": [
                {
                    "source_document": item.get("source_document"),
                    "source_page_numbers": item.get("source_page_numbers"),
                    "document_publication_date": item.get("document_publication_date"),
                    "application_status": item.get("application_status"),
                    "official_source_url": item.get("official_source_url"),
                }
                for item in records.values()
            ],
            "eligibility_classification": classification,
            "eligibility_conditions_evidence": eligibility,
            "recommendation_suitable": evaluation["recommendation_suitable"],
            "missing_founder_information": evaluation["missing_founder_information"],
            "clarification_question": evaluation["clarification_question"],
            "business_relevance_supported": evaluation["business_relevance_supported"],
            "location_supported_by_evidence": evaluation["location_supported_by_evidence"],
            "relevance_evaluation": evaluation["relevance_evaluation"],
            "assistance_types_evidence": _assistance_from_evidence(snippets),
            "evidence": [
                {
                    "passage": item["passage"],
                    "source_document": item["metadata"].get("source_document"),
                    "page_number": item["metadata"].get("page_number"),
                    "scheme_name": item["metadata"].get("scheme_name"),
                    "relevance_score": item["relevance_score"],
                }
                for item in passages[:3]
            ],
            "relevance_score": passages[0]["relevance_score"],
            "verification_warning": (
                "The source document does not establish current application status or "
                "confirm this founder's eligibility."
            ),
        })
    matches.sort(
        key=lambda item: (
            item["scheme"]["application_status"] == "historical_reference",
            -item["relevance_score"],
        )
    )
    return matches[:max(1, min(limit, 10))]


REGISTRATION_SCHEME_NAMES = (
    "udyam registration",
    "udyam registration certificate",
)


def get_approved_scheme_recommendations(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return only evidence-assessed schemes that the backend permits for recommendation."""
    approved = []
    for match in matches:
        record = match.get("scheme") or {}
        name = str(record.get("scheme_name") or "").strip()
        if not name:
            continue
        name_folded = name.casefold()
        if any(registration_name in name_folded for registration_name in REGISTRATION_SCHEME_NAMES):
            continue
        if match.get("recommendation_suitable") is not True:
            continue
        if match.get("eligibility_classification") not in {
            "eligible_supported_by_evidence",
            "potentially_relevant_eligibility_unverified",
        }:
            continue
        approved.append(match)
    return approved


def get_safe_application_url(record: dict[str, Any]) -> str | None:
    """Accept only a syntactically valid HTTPS URL supplied by trusted structured metadata."""
    url = str(record.get("application_url") or "").strip()
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    lowered = url.casefold()
    if any(token in lowered for token in ("example", "placeholder", "invalid", "your-", "{", "}")):
        return None
    if any(char.isspace() for char in url):
        return None
    return url


def validate_scheme_response(
    reply: str,
    matches: list[dict[str, Any]],
) -> tuple[str, bool]:
    """Conservatively remove scheme claims that are unsupported by approved structured evidence."""
    approved = get_approved_scheme_recommendations(matches)
    approved_names = {
        str(match.get("scheme", {}).get("scheme_name") or "").strip().casefold()
        for match in approved
    }

    # Any named scheme in the retrieved corpus is allowed only if it is backend-approved.
    forbidden_names = {
        str(match.get("scheme", {}).get("scheme_name") or "").strip()
        for match in matches
        if str(match.get("scheme", {}).get("scheme_name") or "").strip().casefold() not in approved_names
    }
    cleaned = reply

    for forbidden in forbidden_names:
        if forbidden and re.search(re.escape(forbidden), cleaned, re.I):
            return build_no_supported_scheme_response(), False

    if not approved:
        scheme_claim_patterns = (
            r"\b(?:udyam|pmkvy|startup india|mudra|pmegp|pmfme|cg tmse|cg tmse|cgtmse)\b",
            r"\b(?:government scheme|subsidy|grant|credit guarantee|application status)\b",
        )
        if any(re.search(pattern, cleaned, re.I) for pattern in scheme_claim_patterns):
            return build_no_supported_scheme_response(), False
        return cleaned, True

    banned_patterns = (
        r"applications?\s+(?:are\s+)?currently\s+open",
        r"currently\s+accepting\s+applications",
        r"as\s+of\s+(?:January|February|March|April|May|June|July|August|September|October|November|December|\d{4})",
        r"mandatory\s+(?:for|to)",
        r"bank\s+account\s+in\s+the\s+founder['’]?s\s+name",
        # Only the working labels: "must be confirmed with the bank" is good advice.
        r"\[(?:Founder-provided|Confirmed)\]",
        r"PMKVY.{0,120}(?:grant|₹\s*[0-9])",
        r"PMKVY.{0,120}(?:cost|fee)",
        r"Startup India.{0,120}(?:tax benefit|tax exemption)",
    )

    # "Check whether the scheme is currently accepting applications" is advice, not a claim.
    claims = re.sub(
        r"(?i)\b(?:whether|if)\b[^.!?\n]*?\b(?:currently open|currently accepting applications)", "", cleaned
    )
    for pattern in banned_patterns:
        if re.search(pattern, claims, re.I):
            return build_no_supported_scheme_response(), False

    # URLs in model text are kept only when they exactly match a validated source URL.
    # An unverified link is removed on its own; the checked guidance around it stays.
    allowed_urls = set()
    for match in approved:
        record = match.get("scheme") or {}
        for field in ("application_url", "official_source_url"):
            safe_url = get_safe_application_url({"application_url": record.get(field)})
            if safe_url:
                allowed_urls.add(safe_url.rstrip(".,;"))

    return remove_unverified_urls(cleaned, allowed_urls), True


MARKDOWN_LINK_RE = re.compile(r"\[(?P<label>[^\]\n]*)\]\(\s*(?P<url>[^)\s]+)[^)\n]*\)")
URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>()\[\]\"'“”‘’`*|]+"
    r"|(?<![\w@./-])(?:[a-z0-9-]+\.)+(?:gov|nic|org|co)\.in\b(?:/[^\s<>()\[\]\"'“”‘’`*|]*)?",
    re.I,
)
UNVERIFIED_LINK_TEXT = "(link not verified)"


def remove_unverified_urls(text: str, allowed_urls: set[str]) -> str:
    """Drop each URL that is not a verified source link, keeping the surrounding text."""

    def replace_url(found: re.Match[str]) -> str:
        url = found.group(0)
        candidate = url.rstrip(".,;:!?")
        if candidate in allowed_urls:
            return url
        return UNVERIFIED_LINK_TEXT + url[len(candidate):]

    def replace_markdown_link(found: re.Match[str]) -> str:
        if found.group("url").rstrip(".,;") in allowed_urls:
            return found.group(0)
        label = found.group("label").strip()
        if not label or URL_RE.search(label):
            return UNVERIFIED_LINK_TEXT
        return label

    # Verified Markdown links are set aside so only the remaining text is searched.
    parts = []
    position = 0
    for link in MARKDOWN_LINK_RE.finditer(text):
        parts.append(URL_RE.sub(replace_url, text[position:link.start()]))
        parts.append(replace_markdown_link(link))
        position = link.end()
    parts.append(URL_RE.sub(replace_url, text[position:]))
    return "".join(parts)


def build_no_supported_scheme_response() -> str:
    return (
        "I could not confirm a matching government scheme in the documents I have, "
        "but that does not mean there is no support for you.\n"
        "Here is how to keep moving:\n"
        "- Search the official myScheme portal (https://www.myscheme.gov.in/) using your "
        "state, sector and business stage.\n"
        "- Note what you need support for, such as equipment, working capital or training.\n"
        "- Tell me your product, your state and whether your business is new or already running, "
        "so I can search the documents again.\n"
        "- Share an official scheme document or its details here and I can help you understand it.\n"
        "I have not verified eligibility, benefits or whether applications are open, "
        "so please check these on the official portal before you apply."
    )


def enforce_scheme_citations(
    reply: str,
    matches: list[dict[str, Any]],
) -> str:
    """Keep model citations aligned with retrieved PDF/page pairs."""
    references = {
        (
            item.get("source_document"),
            int(item["page_number"]),
        )
        for match in matches
        for item in match.get("evidence", [])
        if item.get("source_document") and item.get("page_number") is not None
    }
    if not references:
        return reply

    documents_by_page: dict[int, set[str]] = {}
    for document, page in references:
        documents_by_page.setdefault(page, set()).add(document)

    def replace_citation(citation: re.Match[str]) -> str:
        document = citation.group("document").strip()
        page = int(citation.group("page"))
        if (document, page) in references:
            return citation.group(0)
        alternatives = documents_by_page.get(page, set())
        if len(alternatives) == 1:
            return f"{next(iter(alternatives))}, PDF page {page}"
        return "[citation not present in retrieved evidence]"

    corrected = SCHEME_CITATION_RE.sub(replace_citation, reply)
    verified = sorted(references, key=lambda item: (item[0].casefold(), item[1]))
    source_list = "; ".join(
        f"{document}, PDF page {page}"
        for document, page in verified
    )
    return (
        f"{corrected.rstrip()}\n\n"
        f"Retrieved source references: {source_list}."
    )
