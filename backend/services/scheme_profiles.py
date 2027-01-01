"""Read each scheme's own pages in the existing index as quoted, page-numbered facts.

Ingestion gives every page one scheme label, and many labels are wrong: the Stand-Up
India page is labelled "Playbook of Government Schemes". The page layouts are regular,
so the scheme's name, ministry and sections are read from the indexed text here. Nothing
is re-indexed, and every fact stays a quotation with its PDF name and page number.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from backend.services.scheme_ingestion import list_scheme_chunks

PLAYBOOK = "STARTUP_SCHEMES.pdf"
MSME_BOOKLET = "MSMES.pdf"
PMFME_GUIDELINES = "PMFME.pdf"
# Guidelines about a single scheme, whatever heading a page happens to carry.
SINGLE_SCHEME_DOCUMENTS = {
    PMFME_GUIDELINES: "PMFME",
    "CGTMSE .pdf": "CGTMSE",
    "STARTUP_INDIA.pdf": "SISFS",
}
# Official pages opened successfully on 1 January 2027. A link that could not be opened
# is still shown, but only as the link printed in the document.
CHECKED_LINKS = {
    "PMFME": "https://www.mofpi.gov.in/schemes/pmfme",
    "PMMY": "https://www.mudra.org.in/",
    "CGTMSE": "https://www.cgtmse.in/",
}
MONTHS = (
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
)
ENDED_RE = re.compile(
    r"(?:valid/?\s*(?:operational)?\s+till|last date\b[^.]{0,80}?\bwas)\s+"
    r"(?:(?P<day>\d{1,2})\s+)?(?P<month>[A-Z][a-z]+)\s+(?P<year>20\d{2})",
    re.IGNORECASE,
)
PLAYBOOK_SECTIONS = (
    ("what", "📌"), ("objectives", "🎯"), ("who", "✅"), ("get", "💰"),
    ("apply", "🚀"), ("links", "🔗"), ("best", "💡"),
)
SECTION_LABEL_RE = re.compile(
    r"^\s*(?:WHAT IS\s+THIS\?|OBJECTIVES|WHO\s+CAN APPLY\?|WHAT DO\s+YOU GET\?|"
    r"HOW TO\s+APPLY|KEY\s+LINKS|BEST\s+SUITED FOR)\s*"
)
MINISTRY_LINE_RE = re.compile(
    r"^(?:Ministry|Department|APEDA|Agricultural & Farmers|DRDO|Biotechnology Industry Research|"
    r"Indian National Space|IN-SPACe,|Atal Innovation Mission \(|International Financial)"
)
FURNITURE_RE = re.compile(
    r"(?i)^(?:section:.*|page \d+(?: of \d+)?|\d{1,3}|msme schemes|playbook of government schemes "
    r"and initiatives for startups|for more information and regular updates, visit:.*)$"
)
BENEFIT_RE = re.compile(
    r"(?i)subsid|₹|\bRs\.?\s*\d|\d\s*%|collateral|stipend|training of|guarantee coverage"
)


def _clean_lines(text: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return [line for line in lines if line and not FURNITURE_RE.match(line)]


def _points(text: str) -> list[str]:
    """Join wrapped PDF lines back into the document's own bullet points."""
    points: list[str] = []
    fresh = True
    for line in _clean_lines(text):
        starts = line[0] in "•●"
        line = line.lstrip("•● ").strip()
        if starts or fresh or not points:
            points.append(line)
        else:
            points[-1] = f"{points[-1]} {line}".strip()
        fresh = False
    return [point for point in points if len(point) > 3]


def _join_urls(text: str) -> str:
    """A long link can wrap onto the next line in the PDF."""
    text = re.sub(r"(https?://[^\s;]*[-_=&%])\s*\n\s*(?=[^\s•])", r"\1", text)
    return re.sub(r"(https?://[^\s;]*[-/_?=&%])\s*\n\s*(?=[^\s•]+\s*(?:\n|$))", r"\1", text)


def _printed_link(text: str) -> str | None:
    """The scheme's own website as printed. A link the PDF broke over two lines is cut
    back to its site address, because half a link opens the wrong page."""
    for match in re.finditer(r"https?://[^\s;)]+", text):
        link = match.group(0).rstrip(".,")
        host = re.match(r"https?://[^/]+", link).group(0)
        if re.search(r"(?i)static\.pib|google\.com", host):
            continue
        after = text[match.end():]
        complete = re.match(r"[ \t]*(?:\n\s*(?:•|[A-Z][\w ]+:|\n|$)|[;)]|$|[ \t]+\S)", after)
        path = link.casefold().split("?")[0]
        return link if complete and not path.endswith(".pdf") else f"{host}/"
    return None


def _scheme_key(name: str) -> str:
    acronym = re.search(r"\(([A-Z][A-Za-z-]*[A-Z](?:-\s*[A-Z]+)?)\)", name)
    if acronym:
        key = acronym.group(1).replace(" ", "")
        return "international cooperation scheme" if key == "IC" else key
    return re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()


def _fact(points: list[str], document: str, page: int) -> list[dict[str, Any]]:
    return [
        {"text": point, "source_document": document, "page_number": page}
        for point in points
    ]


def _profile(key: str, name: str, ministry: str | None) -> dict[str, Any]:
    return {
        "key": key, "name": name, "ministry": ministry, "pages": set(),
        "supports": [], "eligibility": [], "benefits": [], "conditions": [],
        "application_process": [], "document_link": None, "audience": "",
        "text": "", "ended": None, "period_note": [],
    }


def documented_end(text: str, today: date | None = None) -> str | None:
    """The document's own closing date, if that date has passed."""
    match = ENDED_RE.search(re.sub(r"\s+", " ", text))
    if not match or match.group("month").casefold() not in MONTHS:
        return None
    month = MONTHS.index(match.group("month").casefold()) + 1
    day = int(match.group("day") or 31)
    now = today or date.today()
    if (int(match.group("year")), month, day) >= (now.year, now.month, now.day):
        return None
    return " ".join(part for part in (
        match.group("day"), match.group("month"), match.group("year")
    ) if part)


def _read_playbook_page(text: str, page: int) -> dict[str, Any] | None:
    if "📌" not in text or "✅" not in text:
        return None
    text = _join_urls(text)
    heading = _clean_lines(text.split("📌", 1)[0])
    split = next(
        (index for index, line in enumerate(heading) if index and MINISTRY_LINE_RE.match(line)),
        len(heading),
    )
    name = re.sub(r"-\s+(?=[A-Z]+\))", "-", " ".join(heading[:split]))
    ministry = " ".join(heading[split:]) or None
    if not name:
        return None
    sections = {}
    for index, (label, mark) in enumerate(PLAYBOOK_SECTIONS):
        if mark not in text:
            continue
        body = text.split(mark, 1)[1]
        for _, later in PLAYBOOK_SECTIONS[index + 1:]:
            body = body.split(later, 1)[0]
        sections[label] = SECTION_LABEL_RE.sub("", body, count=1)
    profile = _profile(_scheme_key(name), name, ministry)
    who = _points(sections.get("who", ""))
    profile["supports"] = _fact(_points(sections.get("what", "")), PLAYBOOK, page)
    profile["eligibility"] = _fact(who, PLAYBOOK, page)
    profile["benefits"] = _fact(_points(sections.get("get", "")), PLAYBOOK, page)
    profile["application_process"] = _fact(
        _points(sections.get("apply", "")), PLAYBOOK, page
    )
    links = sections.get("links", "")
    website = re.search(r"Website:\s*(?=https?://)", links)
    profile["document_link"] = (
        _printed_link(links[website.end():]) if website
        else _printed_link(links) or _printed_link(sections.get("apply", ""))
    )
    profile["audience"] = " ".join(
        [item["text"] for item in profile["supports"]] + who
    )
    return profile


def _read_booklet(pages: dict[int, str]) -> list[dict[str, Any]]:
    """The MSME booklet: a title above "Objective:", then pages until the next title."""
    profiles: list[dict[str, Any]] = []
    for page in sorted(pages):
        text = _join_urls(pages[page])
        parts = re.split(r"(?m)^\s*Objectives?\s*:\s*$", text, maxsplit=1)
        title_lines: list[str] = []
        if len(parts) == 2:
            above = re.split(r"\n\s*\n", parts[0].rstrip())[-1]
            title_lines = _clean_lines(above)[-3:]
        title = re.sub(r"(?<=\w)\(", " (", " ".join(title_lines))
        title = re.sub(r"\s+", " ", re.sub(r"^A (?=Scheme)", "", title.strip(" -.")))
        if title and len(title) > 8 and "•" not in title and title[0].isupper():
            profile = _profile(
                _scheme_key(title), title,
                "Ministry of Micro, Small and Medium Enterprises",
            )
            profiles.append(profile)
        elif not profiles or page >= 54 or page in (35,):
            continue
        profile = profiles[-1]
        # A second product on a later page ("2nd Loan") has its own rules.
        if re.search(r"(?i)\b2nd loan\b", text):
            continue
        profile["pages"].add((MSME_BOOKLET, page))
        profile["text"] += "\n" + text
        objective = re.split(
            r"(?mi)^\s*(?:Scheme applicable for|Detailed Information|How to apply|Key Benefit|"
            r"MSME SCHEMES|•\s*$)", parts[1].lstrip(" \n•"), maxsplit=1,
        )[0] if title and len(parts) == 2 else ""
        if objective:
            profile["supports"] = _fact(_points(objective)[:1], MSME_BOOKLET, page)
        who = re.search(
            r"(?is)Scheme applicable for:\s*(.*?)(?=Detailed Information|MSME SCHEMES|"
            r"How to apply|\n\s*•\s*\n|$)", text,
        )
        if who and not profile["eligibility"]:
            points = _points(who.group(1))
            profile["eligibility"] = _fact(points, MSME_BOOKLET, page)
            profile["audience"] = " ".join(points)
        # The heading sits in the middle of some pages; facts are read around it.
        above_title = parts[0].rstrip()[:-len(re.split(r"\n\s*\n", parts[0].rstrip())[-1])]
        before_apply = re.split(
            r"(?i)How to apply:", "\n•".join([above_title, parts[1]]) if len(parts) == 2 else text
        )[0]
        before_apply = re.sub(
            r"(?is)Scheme applicable for:.*?(?=Detailed Information|$)", "\n•\n", before_apply
        )
        if page - min(number for _, number in profile["pages"]) < 2:
            known = {item["text"] for item in profile["eligibility"]}
            profile["benefits"] += _fact([
                point for point in _points(before_apply)
                if BENEFIT_RE.search(point) and point not in known
                and len(point) < 420
            ][:5], MSME_BOOKLET, page)
        apply = re.search(r"(?is)How to apply:\s*(.*?)(?=MSME SCHEMES|$)", text)
        if apply and not profile["application_process"]:
            points = [point for point in _points(apply.group(1)) if point]
            profile["application_process"] = _fact(
                [" ".join(points)[:400]], MSME_BOOKLET, page
            )
            profile["document_link"] = _printed_link(apply.group(1))
    for profile in profiles:
        profile["audience"] += " " + " ".join(
            item["text"] for item in profile["supports"]
        )
        profile["benefits"] = profile["benefits"][:5]
    return profiles


def _clause(pages: dict[int, str], start: str, end: str) -> list[dict[str, Any]]:
    """One numbered clause of the PMFME guidelines, quoted from a single page."""
    for page in sorted(pages):
        match = re.search(rf"(?ms)^\s*{start}\s*(?P<body>.*?)(?=^\s*{end}|\Z)", pages[page])
        if match:
            return _fact(
                [" ".join(_clean_lines(match.group("body")))], PMFME_GUIDELINES, page
            )
    return []


def _add_pmfme_guidelines(profile: dict[str, Any], pages: dict[int, str]) -> None:
    eligibility = []
    for item in _clause(pages, r"4\.2\s+(?=Eligibility criteria)", r"4\.3\s"):
        for point in re.split(r"(?:^|\s)(?:[ivx]+)\)\s+", item["text"])[1:]:
            eligibility.append({**item, "text": point.strip(" ;.")})
    capital = _clause(pages, r"4\.1\s+(?=Individual micro food)", r"4\.2\s")
    profile["benefits"] = capital + [
        item for item in profile["benefits"]
        if not (capital and "individual units" in item["text"].casefold())
    ]
    profile["eligibility"] += [
        item for item in eligibility if not re.search(r"(?i)cost of the land", item["text"])
    ]
    profile["conditions"] += (
        _clause(pages, r"2\.5\s+(?=New units)", r"2\.6\s")
        + _clause(pages, r"2\.3\s+(?=With respect)", r"2\.4\s")
    )
    period = _clause(pages, r"1\.4\.1\s+(?=The scheme envisages)", r"1\.5\s")
    profile["period_note"] = [
        {**item, "text": item["text"].split(". The expenditure")[0] + "."} for item in period
    ]
    profile["application_process"] = (
        [
            {**item, "text": re.split(r"(?<=Scheme\.)\s", item["text"])[0]}
            for item in _clause(pages, r"4\.3\.2\s+(?=Applications)", r"4\.3\.3\s")
        ]
        + _clause(pages, r"4\.3\.5\s+(?=For the cases)", r"4\.4\s")
    )


def build_scheme_profiles(chunks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    pages: dict[str, dict[int, str]] = {}
    for chunk in chunks:
        document = pages.setdefault(chunk["source_document"], {})
        body = re.sub(r"\A(?:Section: [^\n]*\n)?Page \d+\n", "", chunk["content"])
        earlier = document.get(chunk["page_number"], "")
        # Long pages are stored as overlapping chunks.
        overlap = next(
            (size for size in range(min(len(earlier), len(body), 400), 20, -1)
             if earlier.endswith(body[:size])), 0,
        )
        document[chunk["page_number"]] = (
            f"{earlier}{body[overlap:]}" if overlap else f"{earlier}\n\n{body}".strip()
        )

    profiles: dict[str, dict[str, Any]] = {}
    for page, text in sorted(pages.get(PLAYBOOK, {}).items()):
        profile = _read_playbook_page(text, page)
        if profile:
            profile["pages"].add((PLAYBOOK, page))
            profile["text"] = text
            profiles.setdefault(profile["key"], profile)
    for profile in _read_booklet(pages.get(MSME_BOOKLET, {})):
        known = profiles.get(profile["key"])
        if known is None:
            profiles[profile["key"]] = profile
            continue
        # The playbook is the newer document, so the booklet only fills its gaps.
        known["pages"] |= profile["pages"]
        for field in ("supports", "eligibility", "benefits", "application_process"):
            known[field] = known[field] or profile[field]
    for document, key in SINGLE_SCHEME_DOCUMENTS.items():
        if key in profiles and document in pages:
            profiles[key]["pages"] |= {(document, page) for page in pages[document]}
    if "PMFME" in profiles and PMFME_GUIDELINES in pages:
        _add_pmfme_guidelines(profiles["PMFME"], pages[PMFME_GUIDELINES])
    for profile in profiles.values():
        profile["ended"] = documented_end(profile["text"])
        profile["checked_link"] = CHECKED_LINKS.get(profile["key"])
    return profiles


_cache: tuple[Any, dict[str, dict[str, Any]]] | None = None


def scheme_profiles() -> dict[str, dict[str, Any]]:
    """Profiles for the current index, rebuilt only when the indexed documents change."""
    global _cache
    chunks = list_scheme_chunks()
    stamp = (date.today(), tuple(sorted({
        (chunk["source_document"], chunk["document_sha256"]) for chunk in chunks
    })))
    if _cache is None or _cache[0] != stamp:
        _cache = (stamp, build_scheme_profiles(chunks))
    return _cache[1]
