"""Chat answers about schemes: Gemma explains, the backend quotes the documents.

Gemma 3 4B moved one scheme's rule onto another and dropped page numbers when it copied
facts itself, so it writes only the explanation. The benefits, conditions and pages are
added from the indexed documents, word for word.
"""

from __future__ import annotations

import re
from typing import Any

FIGURE_RE = re.compile(r"₹|\bRs\b|%|\bper ?cent\b|\b(?:lakh|crore)s?\b|लाख|करोड़|प्रतिशत", re.I)
ELIGIBILITY_CLAIM_RE = re.compile(
    r"\byou (?:are|'re|would be|will be|do|should be|clearly|definitely|already)\b[^.!?\n]{0,40}\b(?:eligible|qualify)\b|"
    r"\byou qualify\b|\b(?:guaranteed|assured)\b|\bwill (?:get|receive|be (?:given|granted|approved))\b|"
    r"आप[^।\n]{0,20}पात्र (?:हैं|हो)|गारंटी(?:शुदा)?",
    re.I,
)
NOT_A_CLAIM_RE = re.compile(
    r"\b(?:if|whether|cannot|can't|not|may|might|could)\b|यदि|अगर|क्या|नहीं|सकत|पुष्टि", re.I
)


def _short_name(name: str) -> str:
    acronym = re.search(r"\(([A-Z][A-Za-z-]+)\)", name)
    return acronym.group(1) if acronym else name


def scheme_answer_outline(question: str, matches: list[dict[str, Any]], language: str) -> str:
    """The shape of the answer, placed beside the question where Gemma follows it best."""
    names = [match["scheme"]["scheme_name"] for match in matches]
    hindi = language == "hi"
    common = (
        "Never say the founder is eligible or will receive money. Never say applications are open. "
        "Write no links, page numbers, tables or labels in square brackets. "
        + ("Write in simple Hindi; keep scheme names in English. " if hindi else "")
        + "The exact benefits, conditions and document pages are added below your answer automatically."
    )
    if any(match.get("asked_by_name") for match in matches):
        return (
            "\n\n[Answer shape: at most 150 words in plain language. First answer the question above, using only the "
            f"facts supplied for {', '.join(names)}. If the facts do not contain the answer, say the documents do "
            "not state it. If the founder asks about eligibility, say it cannot be confirmed here and name the "
            "two or three conditions they should check. Then one line on what to do next. Use a figure only if it is "
            f"written in those facts. {common}]"
        )
    def described(match: dict[str, Any]) -> str:
        facts = match["document_facts"]
        return " ".join(item["text"] for item in [*facts["benefits"][:1], *facts["supports"][:1]]
                        if not FIGURE_RE.search(item["text"]))[:330]

    points = "\n".join(
        f"**{match['scheme']['scheme_name']}**: one sentence on what it helps with, then one sentence on how it "
        f"could fit this business. The document says: {described(match)}"
        for match in matches
    )
    return (
        "\n\n[Answer shape: at most 170 words in plain language. One opening sentence, then exactly these parts:\n"
        f"{points}\n"
        "**What to do next**: two or three short steps to check these schemes with the official office or a bank.\n"
        f"Write no amounts or percentages and do not list eligibility rules. {common}]"
    )


def _numbers(text: str) -> set[str]:
    return {
        number.replace(",", "").rstrip("0").rstrip(".") if "." in number else number.replace(",", "")
        for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text)
    }


def check_scheme_explanation(reply: str, matches: list[dict[str, Any]], founder_text: str) -> str:
    """Drop sentences that promise eligibility or money, or carry figures not in the documents."""
    by_name = any(match.get("asked_by_name") for match in matches)
    known = _numbers(" ".join(
        str(item.get("passage") or "") for match in matches for item in match.get("evidence") or []
    )) | _numbers(founder_text)
    lines = []
    # Pages are quoted below the answer, so Gemma's own page tags are left out.
    reply = re.sub(r"\s*[\[(][^\[\]()\n]*\.pdf[^\[\]()\n]*[\])]", "", reply)
    for match in matches:
        name = match["scheme"]["scheme_name"]
        if _short_name(name) != name:
            # Gemma sometimes garbles the name in a Hindi heading.
            reply = re.sub(
                rf"\*\*[^*\n]*\({re.escape(_short_name(name))}\)[^*\n:]*(:?)\*\*",
                lambda found, name=name: f"**{name}{found.group(1)}**", reply,
            )
    for line in reply.split("\n"):
        kept = []
        for sentence in re.split(r"(?<=[.!?।])\s+", line):
            if ELIGIBILITY_CLAIM_RE.search(sentence) and not NOT_A_CLAIM_RE.search(sentence):
                continue
            if re.search(r"[\u0900-\u097f]", sentence) and re.search(r"[\u00c0-\u024f]", sentence):
                continue  # A word from another language slipped into the Hindi.
            figures = _numbers(re.sub(r"^\W*\d{1,2}[.)]\s", "", sentence))
            if FIGURE_RE.search(sentence) and figures and (not by_name or not figures <= known):
                continue
            kept.append(sentence)
        text = " ".join(kept).strip()
        # A line left with only its number, bullet or label says nothing.
        if line.strip() and not re.sub(r"^\W*(?:\d{1,2}[.)])?\W*|\*\*[^*]+\*\*:?", "", text).strip() and text != line.strip():
            continue
        lines.append(text if line.strip() else "")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def scheme_facts_block(matches: list[dict[str, Any]], language: str) -> str:
    """The documents' own words on each scheme, with PDF and page."""
    hindi = language == "hi"

    def say(english: str, hindi_text: str) -> str:
        return hindi_text if hindi else english

    missing = say("Not available in the retrieved document.", "प्राप्त दस्तावेज़ में उपलब्ध नहीं।")

    def quotes(title: str, items: list[dict[str, Any]], limit: int) -> list[str]:
        if not items:
            return [f"- **{title}:** {missing}"]
        return [f"- **{title}:**"] + [
            f"  - {item['text']} ({item['source_document']}, {say('PDF page', 'PDF पृष्ठ')} {item['page_number']})"
            for item in items[:limit]
        ]

    parts = [say(
        "**What the government documents say**\n\nQuoted from the indexed PDFs. This is not a decision on your eligibility.",
        "**सरकारी दस्तावेज़ क्या कहते हैं**\n\nइंडेक्स किए गए PDF से उद्धृत। यह आपकी पात्रता का फ़ैसला नहीं है।",
    )]
    for match in matches:
        scheme, facts = match["scheme"], match["document_facts"]
        # Measurable conditions first; the full list is on the Support > Schemes page.
        rules = sorted(
            (item for item in facts["eligibility"] if len(item["text"]) <= 200),
            key=lambda item: not re.search(r"\d|\b(?:existing|only|individual)", item["text"], re.I),
        )
        lines = [
            f"**{scheme['scheme_name']}**",
            f"- **{say('Ministry or department', 'मंत्रालय या विभाग')}:** {scheme.get('ministry') or missing}",
            *quotes(say("Benefits", "लाभ"), facts["benefits"], 6),
            *quotes(say("Who can apply", "कौन आवेदन कर सकता है"), rules or facts["eligibility"], 6),
        ]
        if facts["conditions"]:
            lines += quotes(say("Important condition", "ज़रूरी शर्त"), facts["conditions"], 2)
        lines += quotes(say("How to apply", "आवेदन कैसे करें"), facts["application_process"], 2)
        if match.get("documented_end"):
            lines.append(say(
                f"- **End date in the document:** {match['documented_end']}",
                f"- **दस्तावेज़ में अंतिम तारीख:** {match['documented_end']}",
            ))
        notes = [note[1 if hindi else 0] for note in match.get("needs_confirmation") or []]
        if notes:
            lines.append(f"- **{say('Confirm officially', 'आधिकारिक पुष्टि करें')}:** {' '.join(notes)}")
        link = str(scheme.get("official_source_url") or "")
        if link.startswith("https://"):
            label = (
                say("Official page", "सरकारी पेज") if match.get("official_link_checked")
                else say("Website printed in the document", "दस्तावेज़ में छपी वेबसाइट")
            )
            lines.append(f"- **{label}:** {link}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def scheme_opening(matches: list[dict[str, Any]], language: str) -> str:
    """Used when Gemma's own explanation fails the checks."""
    names = ", ".join(_short_name(match["scheme"]["scheme_name"]) for match in matches)
    return (
        f"ये योजनाएँ आपके कारोबार के लिए प्रासंगिक हो सकती हैं: {names}। मैं यहाँ पात्रता की पुष्टि नहीं कर सकता।"
        if language == "hi" else
        f"The indexed documents describe these schemes, which may be relevant to you: {names}. "
        "I cannot confirm eligibility here."
    )
