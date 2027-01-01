"""Check where chat statements come from before they are shown as facts.

Founder facts come from the confirmed profile and the founder's own messages.
Outside facts must appear in evidence the backend retrieved for this answer.
"""

import re
from typing import Any

AMOUNT_RE = re.compile(
    r"(?:₹|\bINR|\bRs\.?|\bUSD|\$|\brupees?\s)\s*(?P<before>\d[\d,]*(?:\.\d+)?)"
    r"|(?<![\d,.])(?P<after>\d[\d,]*(?:\.\d+)?)\s*(?:rupees?\b|rupa(?:ye|y|iye|iya|ya)\b|Rs\b|INR\b|रुपये|रुपए|रुपया)",
    re.I,
)
BUDGET_WORDS_RE = re.compile(r"\b(?:budget|savings|capital)\b|बजट|बचत|पूँजी|पूंजी", re.I)
OTHER_FIGURE_RE = re.compile(
    r"\b(?:profit|revenue|sales|margin|break[- ]?even|contribution|cash flow|turnover|"
    r"earn\w*|income|loan|subsidy|grant|price|costs?|expenses?)\b|"
    r"लाभ|मुनाफ|राजस्व|बिक्री|मार्जिन|ब्रेक|कमाई|आय|ऋण|लोन|सब्सिडी|कीमत|लागत|खर्च",
    re.I,
)


def amounts_in(text: str) -> list[float]:
    return [
        round(float((match.group("before") or match.group("after")).replace(",", "")), 2)
        for match in AMOUNT_RE.finditer(text or "")
    ]


# "लागत लगभग 3000-4000" and "पाँच हज़ार रुपये" are amounts too.
BARE_COST_RE = re.compile(
    r"(?:\b(?:costs?|price|expenses?|spend)\b|लागत|खर्च|कीमत|दाम)[^.।\n\d₹]{0,25}(?P<first>\d[\d,]{2,})"
    r"(?:\s*(?:-|–|to|से)\s*(?P<second>\d[\d,]{2,}))?(?!\s*(?:ml|g|kg|gm|grams?|litres?|ग्राम|किलो|मिली|लीटर))",
    re.I,
)
AMOUNT_IN_WORDS_RE = re.compile(
    r"\b(?:hundred|thousand|lakh|crore)\s+(?:rupees?|rs)\b|(?:सौ|हज़ार|हजार|लाख|करोड़)\s+रुप", re.I
)


def unmarked_amounts_in(text: str) -> list[float]:
    """Amounts written next to a cost word without a rupee sign."""
    return [
        round(float(number.replace(",", "")), 2)
        for match in BARE_COST_RE.finditer(text or "")
        for number in (match.group("first"), match.group("second"))
        if number
    ]


def restates_founder_budget(sentence: str, budget: float | None) -> bool:
    """True only when every amount is the founder's budget and is described as the budget."""
    amounts = amounts_in(sentence)
    return bool(
        budget is not None
        and amounts
        and all(amount == budget for amount in amounts)
        and BUDGET_WORDS_RE.search(sentence)
        and not OTHER_FIGURE_RE.search(sentence)
    )


def states_budget_as_cost(sentence: str, budget: float | None) -> bool:
    """True when the spending limit is written as if it were a cost, price or earning."""
    return bool(
        budget is not None
        and budget in amounts_in(sentence)
        and re.search(r"\b(?:costs?|expenses?|spen[dt]|invest\w*|earn\w*|profit)\b|लागत|खर्च|कमाई|लाभ", sentence, re.I)
        and not BUDGET_WORDS_RE.search(sentence)
        and not re.search(r"\b(?:cap|limit|maximum|at most|up to|within|under)\b|सीमा|ज़्यादा से ज़्यादा|अधिकतम|तक|भीतर|अंदर", sentence, re.I)
    )


# ---------- what the founder has told us ----------

STATED_BUDGET_RE = re.compile(
    r"(?:\bbudget\b|बजट)(?:\s+(?:is|was|now|of|to|only|about|around|has|changed|increased|अब|है|सिर्फ|केवल)|\s*[:=])*"
    r"\s*(?:₹|INR|Rs\.?)?\s*(\d[\d,]*(?:\.\d+)?)(?!\s*(?:%|months?|days?|weeks?|years?|महीने|दिन))"
    r"|(?:₹|INR|Rs\.?)\s*(\d[\d,]*(?:\.\d+)?)\s+(?:budget|बजट)"
    # "₹10,000 के बजट से" and "10000 rupaye ke budget se"
    r"|(\d[\d,]{2,}(?:\.\d+)?)\s*(?:rupees?|rupaye|rupay|रुपये|रुपए)?\s+(?:ke|ka|ki|के|का|की)\s+(?:budget|बजट)",
    re.I,
)
MOVED_RE = re.compile(
    r"\b(?:moved|shifted|relocated)\s+to\s+([A-Z][\w-]+(?:\s+[A-Z][\w-]+)?)"
)


def founder_facts(profile: dict[str, Any], founder_messages: list[str]) -> dict[str, Any]:
    """Return recallable facts. A later message replaces the saved profile value."""
    budget = None
    saved = str(profile.get("budget") or "").replace(",", "")
    numbers = re.findall(r"\d+(?:\.\d+)?", saved)
    if len(numbers) == 1 and not re.search(r"lakh|crore|लाख|करोड़|under|below|over|above|\+", saved, re.I):
        budget = round(float(numbers[0]), 2)
    location = str(profile.get("location") or "").strip()
    for message in founder_messages:
        for match in STATED_BUDGET_RE.finditer(message):
            budget = round(float((match.group(1) or match.group(2) or match.group(3)).replace(",", "")), 2)
        moved = MOVED_RE.search(message)
        if moved:
            location = moved.group(1)
    return {
        "budget": budget,
        "budget_text": "" if budget is not None else str(profile.get("budget") or "").strip(),
        "location": location,
        "business_idea": str(profile.get("business_idea") or profile.get("industry") or "").strip(),
    }


RECALL_TOPICS = {
    "budget": r"\bbudget\b|\bsavings\b|बजट|बचत",
    "location": r"\bcity\b|\blocation\b|\bbased\b|\blive\b|शहर|स्थान|कहाँ|कहां|जगह",
    "business_idea": r"\bbusiness\b|\bidea\b|\bproduct\b|कारोबार|व्यवसाय|बिज़नेस|आइडिया",
}
_TOPIC = r"(?:budget|savings|city|location|business|idea|product)"
RECALL_RE = re.compile(
    rf"\b{_TOPIC}\b.{{0,50}}\b(?:I|we)\s+(?:have\s+)?(?:told|gave|given|said|mentioned|shared|entered)\b"
    rf"|\b(?:remind me|do you (?:remember|know|recall)|can you (?:remember|recall|repeat))\b.{{0,60}}\bmy\b.{{0,30}}\b{_TOPIC}\b"
    rf"|\bwhat(?:['’]s| is| was| were| are)\s+my\s+(?:\w+\s+)?{_TOPIC}(?:\s+and\s+(?:my\s+)?{_TOPIC})?\s*\??\s*$"
    r"|\bwhere\s+(?:am\s+I|do\s+I)\s+(?:based|live|located)\b"
    r"|(?:मेरा|मेरी|मैंने|हमने).{0,50}(?:बजट|शहर|स्थान|व्यवसाय|कारोबार).{0,40}(?:बताया|बताई|था|थी|याद|क्या है|कितना है)"
    r"|(?:बजट|शहर|स्थान).{0,40}(?:मैंने|हमने).{0,20}(?:बताया|बताई)",
    re.I,
)
NOT_RECALL_RE = re.compile(
    r"\b(?:calculate|enough|should|allocate|split|remaining|left|spend|need|how (?:can|do|much profit))\b|काफी|काफ़ी|चाहिए|कैसे",
    re.I,
)


def is_recall_question(question: str) -> bool:
    return bool(RECALL_RE.search(question or "")) and not NOT_RECALL_RE.search(question or "")


def _rupees(value: float) -> str:
    whole = str(int(value))
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        tail, head = f"{head[-2:]},{tail}", head[:-2]
    fraction = f"{value:.2f}"[-3:]
    return f"₹{head + ',' if head else ''}{tail}{'' if fraction == '.00' else fraction}"


def complete_recall_answer(reply: str, question: str, facts: dict[str, Any]) -> str:
    """Add any requested founder fact that the checked answer does not state."""
    hindi = bool(re.search(r"[\u0900-\u097f]", question))
    known, unknown = [], []
    for key, pattern in RECALL_TOPICS.items():
        if not re.search(pattern, question, re.I):
            continue
        label = {
            "budget": ("budget", "बजट"),
            "location": ("location", "स्थान"),
            "business_idea": ("business", "व्यवसाय"),
        }[key][hindi]
        if key == "budget" and facts["budget"] is not None:
            if facts["budget"] not in amounts_in(reply):
                known.append(f"{label} {_rupees(facts['budget'])}")
            continue
        value = facts["budget_text"] if key == "budget" else facts[key]
        if not value:
            unknown.append(label)
        elif value.split(",")[0].casefold() not in reply.casefold():
            known.append(f"{label} {value}")
    lines = []
    if known:
        lines.append(
            f"आपने मुझे बताया है: {'; '.join(known)}।" if hindi
            else f"You told me: {'; '.join(known)}."
        )
    if unknown:
        lines.append(
            f"आपने अभी यह नहीं बताया है: {', '.join(unknown)}।" if hindi
            else f"You have not told me this yet: {', '.join(unknown)}."
        )
    return "\n".join(part for part in (reply.strip(), *lines) if part)


# ---------- names, labels and price records ----------

_WORD = r"[A-Z][\w&'’.-]*"
_MARKET = r"(?:Market|Mandi|Bazaar|Bazar|Haat|Chowk|Ganj|Mall)"
_SELLER = (
    r"(?:Glassware|Traders?|Trading|Enterprises?|Stores?|Suppliers?|Wholesalers?|Industries|"
    r"Packaging|Packagers|Mart|Emporium|Agency|Agencies|Distributors?|Exports?|Brothers|Bros|"
    r"Foods|Spices|Masala|Textiles|Fabrics|Pvt\.? Ltd\.?|Ltd\.?|Company)"
)
NAMED_PLACE_RE = re.compile(
    rf"(?:\b[Tt]he\s+)?\b(?P<name>{_WORD}(?:[ ]+{_WORD}){{0,3}}[ ]+(?P<kind>{_MARKET}|{_SELLER}))\b"
    # "Patna Market Research" is a task, not a market.
    r"(?!\s+(?:[Rr]esearch|[Aa]nalysis|[Aa]ssessment|[Ss]urvey|[Dd]emand|[Tt]rends|[Pp]rices?|[Cc]osts?|[Ss]ize|[Ee]ntry|[Vv]isits?)\b)"
    # "District Industries Centre" is a public office.
    r"(?!\s+(?:Cent(?:re|er)s?|Corporation|Schemes?|Boards?|Department|Association|Development|Bank|Act|Rules)\b)"
    r"(?P<area>[ ]*\([A-Z][\w-]*(?:[ ]+[A-Z][\w-]*){0,2}\))?"
)
NAMED_STREET_RE = re.compile(
    rf"\b(?P<name>{_WORD}(?:[ ]+{_WORD}){{0,2}})[ ]+(?:Marg|Road|Nagar|Colony|Industrial (?:Area|Estate))\b"
)
MARKET_CLAIM_RE = re.compile(
    r"\s*\b(?:This|It) is (?:the|a|one of the) (?:primary|main|largest|biggest|major|popular|central|well-known)\b"
    r"[^.!?]*\bmarkets?\b[^.!?]*[.!?]?", re.I
)
# "**Secure Packaging:**" or "| Bulk Spices |" labels a topic; it does not name a seller.
TOPIC_KINDS = {"packaging", "foods", "spices", "masala", "textiles", "fabrics", "exports", "trading"}
NAMED_AFTER_RE = re.compile(
    r"(?P<noun>\b(?:suppliers?|vendors?|wholesalers?|shops?|stores?|markets?|competitors?|brands?|distributors?|manufacturers?)\b)"
    r"(?P<link>\s*(?:[–—:-]|,?\s*(?:called|named|such as|like|including|e\.g\.,?))\s*)"
    rf"(?P<names>{_WORD}(?:[ ]+{_WORD}){{0,3}}(?:(?:,\s*(?:and\s+)?|\s+and\s+|\s+or\s+){_WORD}(?:[ ]+{_WORD}){{0,3}})*)"
)
# Ordinary words that are capitalised in headings, and platforms founders already know.
GENERIC_WORDS = set(
    "a an the your our my this that these those local nearby target wholesale retail community weekly "
    "farmers farmer's village city town street main central online digital new other small big food pickle "
    "spice spices general potential potentially initial existing direct mass niche indian india market markets mandi bazaar "
    "key first start check visit find contact research consider test use try sell buy talk ask offer look compare "
    "primary main total raw material materials jar jars glass packaging label labels stock stores store supplier "
    "suppliers and or of for in at to with from on by you we they it if what where when which how "
    "glassware manufacturers traders workshops small-scale large-scale grocery vegetable fruit fabric clothing craft handicraft product price pricing customer customers founder "
    # Words in the names of schemes, ministries and support offices.
    "micro medium national district state ministry implementing applicable nodal processing formalisation "
    "enterprise enterprises industry industries agency agencies development support "
    "government official public private daily monthly step phase option example note tip "
    "whatsapp facebook instagram google youtube linkedin telegram amazon flipkart meesho myntra indiamart justdial etsy "
    "shopify jiomart blinkit zomato swiggy ondc gem udyam fssai gst msme agmarknet canva upi paytm phonepe olx quikr".split()
)
# "[Verified source: AGMARKNET – Mango Prices]" is a source label with extra words in it.
SOURCE_LABEL_RE = re.compile(r"\s*\[(?:verified|confirmed|fact)\b(?! by you)[^\]\n]*\](?!\()", re.I)
FOUNDER_LABEL_RE = re.compile(r"\s*\[founder[- ]provided\]", re.I)
PRICE_RECORD_FIELD_RE = re.compile(
    r"^\W*(?:Commodity|Market|District and State|Variety and Grade|Arrival Date|Minimum Price|"
    r"Maximum Price|Modal Price|Source|Data limitation)\b[^\n]*$|"
    r"^\W*(?:This is|Explicitly state that this is) a historical recorded wholesale[^\n]*$|"
    r"^\W*for the stated arrival date, not a live quotation[^\n]*$",
    re.I,
)


PRICE_QUESTION_RE = re.compile(
    r"\b(?:prices?|rates?|costs?|suppliers?|vendors?|buy|purchase|mandi|market)\b|कीमत|दाम|भाव|मंडी|खरीद|सप्लायर", re.I
)


def _content_words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z\u0900-\u097f]{4,}", text.casefold())} - GENERIC_WORDS - {
        "have", "been", "your", "you've", "this", "that", "with", "mentioned", "provided", "stated",
        "okay", "confirm", "also", "will", "business",
    }


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))


def check_reply_provenance(
    reply: str,
    founder_text: str,
    evidence_text: str,
    has_price_records: bool,
    question: str = "",
) -> str:
    """Remove outside names, source labels and price records that nothing supports."""
    known = f"{founder_text}\n{evidence_text}".casefold()
    hindi = len(re.findall(r"[\u0900-\u097f]", reply)) > len(re.findall(r"[a-z]", reply, re.I))
    removed_name = removed_record = False

    def supported(name: str) -> bool:
        words = [word for word in re.findall(r"[\w'’-]+", name.casefold())]
        specific = [word for word in words if word not in GENERIC_WORDS and word not in known]
        return name.casefold() in known or not specific

    def replace_place(match: re.Match[str]) -> str:
        nonlocal removed_name
        name = re.sub(r"\s+", " ", match.group("name")).casefold()
        # The founder's city does not vouch for a "Patna Wholesale Market".
        named_after_city = (
            re.fullmatch(_MARKET, match.group("kind"))
            and (len(name.split()) > 2 or match.group("area"))
            and name not in known
            and any(
                word not in GENERIC_WORDS and word not in evidence_text.casefold()
                for word in name.split()
            )
        )
        if supported(match.group("name").rsplit(" ", 1)[0]) and not named_after_city:
            return match.group(0)
        before, after = match.string[:match.start()], match.string[match.end():]
        if (
            match.group("kind").casefold() in TOPIC_KINDS
            and re.search(r"(?:^[\s\d.*#-]*|\*\*|\|)\s*$", before)
            and re.match(r"\s*(?::|\*\*|\||&|$)", after)
        ):
            return match.group(0)
        removed_name = True
        return "a local market" if re.fullmatch(_MARKET, match.group("kind")) else "a local supplier"

    def replace_named(match: re.Match[str]) -> str:
        nonlocal removed_name
        names = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s+or\s+", match.group("names"))
        worded = re.search(r"[a-z]", match.group("link"))
        if (
            all(supported(name) for name in names)
            # "Shops: Approach owners" starts a sentence; it does not name a shop.
            or (not worded and " " not in names[0].strip())
            # "markets like Delhi" suggests an area, not a business.
            or (worded and match.group("noun").casefold().startswith("market")
                and not re.search(r"called|named", match.group("link")))
        ):
            return match.group(0)
        removed_name = True
        return match.group("noun")

    # A label split from its sentence belongs to the line before it.
    text = re.sub(r"\n\s*(\[(?:Founder-provided|Verified(?: source)?|Confirmed)\])(?=\s*(?:\n|$))", r" \1", reply, flags=re.I)

    def check_sentence(sentence: str) -> str:
        nonlocal removed_name, removed_record
        if any(not supported(match.group("name")) for match in NAMED_STREET_RE.finditer(sentence)):
            removed_name = True
            return ""
        if not has_price_records and re.search(
            r"\bthis is (?:a |an )?historical (?:recorded|record)\b", sentence, re.I
        ):
            removed_record = True
            return ""
        if (
            not has_price_records
            and re.search(r"\bAGMARKNET\b", sentence)
            and re.search(
                r"\b(?:shows?|indicates?|according to|records? (?:show|say)|reports?|suggests?|data (?:show|confirm))",
                sentence, re.I,
            )
            and not re.search(
                r"\b(?:no (?:matching )?records?|not available|check|look up|unavailable)\b", sentence, re.I
            )
        ):
            removed_record = True
            return ""
        # Names after "supplier –" are handled first so the wording stays natural.
        sentence = NAMED_PLACE_RE.sub(replace_place, NAMED_AFTER_RE.sub(replace_named, sentence))
        if removed_name:
            sentence = MARKET_CLAIM_RE.sub("", sentence)
        if SOURCE_LABEL_RE.search(sentence):
            bare = SOURCE_LABEL_RE.sub("", sentence)
            words = _content_words(bare)
            matching = [word for word in words if word in evidence_text.casefold()]
            if not (
                evidence_text.strip()
                and _numbers(bare) <= _numbers(evidence_text)
                and len(matching) * 2 >= max(2, len(words))
            ):
                sentence = bare
        if FOUNDER_LABEL_RE.search(sentence):
            bare = FOUNDER_LABEL_RE.sub("", sentence)
            numbers = _numbers(bare)
            matching = [word for word in _content_words(bare) if word in founder_text.casefold()]
            if not (numbers <= _numbers(founder_text) and (numbers or len(matching) >= 2)):
                sentence = bare
        return "" if sentence.strip() in {".", ",", ";", ":"} else sentence

    kept = []
    in_record = False
    for line in text.split("\n"):
        if not has_price_records:
            if re.search(r"AGMARKNET\s+Wholesale\s+Price\s+Record", line, re.I):
                in_record = True
                continue
            if in_record and (not line.strip() or PRICE_RECORD_FIELD_RE.match(line)):
                continue
            in_record = False
        # A label that ends the line belongs to the sentence before it.
        sentences = re.split(r"(?<=[.!?।])\s+(?!\[[^\]\n]+\]\s*$)", line)
        line = " ".join(part for part in map(check_sentence, sentences) if part.strip())
        if line.strip() or (kept and kept[-1].strip()):
            kept.append(line)
    text = re.sub(r"\ba local (market|supplier)((?:,| and| or)) a local \1\b", r"a local \1", "\n".join(kept)).strip()
    text = re.sub(r"\s*\((?:e\.g\.,?|such as|like)\s*a local (?:market|supplier)\)", "", text)
    text = re.sub(r"\b(markets?|suppliers?)\s+(?:like|such as)\s+a local (?:market|supplier)\b", r"\1", text)

    notes = []
    if removed_record and PRICE_QUESTION_RE.search(question):
        notes.append(
            "मेरे पास इसका कोई पुष्ट मूल्य रिकॉर्ड नहीं है, इसलिए मैंने वह कीमत हटा दी है।"
            if hindi else
            "I do not have a confirmed price record for this, so I left that price out."
        )
    if removed_name:
        notes.append(
            "मैंने वे नाम हटा दिए हैं जिनकी मैं पुष्टि नहीं कर सकी। अपने आसपास के बाज़ार और सप्लायर खुद देखकर चुनें।"
            if hindi else
            "I left out market or supplier names I could not confirm. Please check which ones operate near you."
        )
    return "\n\n".join(part for part in (text, " ".join(notes)) if part)


def remove_unsupported_amounts(reply: str, unsupported, known_values: set[float]) -> str:
    """Drop sentences and table rows with unsupported amounts, and headings left empty."""
    kept: list[str] = []
    removed_after: set[int] = set()  # kept lines that were followed by removed text
    money_table = False
    lines = (reply or "").split("\n")
    for position, line in enumerate(lines):
        bare = line.strip()
        if not bare:
            kept.append("")
            continue
        if bare.startswith("|"):
            header = position == 0 or not lines[position - 1].strip().startswith("|")
            if header:
                money_table = bool(re.search(
                    r"₹|\b(?:INR|Rs|cost|price|amount|budget)\b|लागत|खर्च|कीमत|राशि", bare, re.I
                ))
            elif money_table and not re.fullmatch(r"[|\s:–-]+", bare):
                numbers = [
                    round(float(number.replace(",", "")), 2)
                    for cell in bare.strip("|").split("|")
                    if re.fullmatch(r"[\W_]*\d[\d,.\s₹–-]*[\W_]*", cell)
                    for number in re.findall(r"\d[\d,]*(?:\.\d+)?", cell)
                ]
                if any(number not in known_values for number in numbers):
                    removed_after.add(len(kept) - 1)
                    continue
        indent = line[:len(line) - len(line.lstrip())]
        # "Sourcing (Estimated Cost: ₹8,000)" keeps its heading and loses the guess.
        text = re.sub(r"\s*\([^()\n]*\)", lambda part: "" if unsupported(part.group(0)) else part.group(0), bare)
        # A step keeps its number and heading even when the sentence after it is removed.
        step = re.match(r"(?:[*•-]\s+|\d+[.)]\s+)?\*\*[^*\n]+\*\*:?\s*(?=\S)", text)
        start = step.group(0).rstrip() if step and not unsupported(step.group(0)) else ""
        sentences = [
            part for part in re.split(r"(?<=[.!?।])\s+", text[step.end():] if start else text)
            if not unsupported(part)
        ]
        if start and not re.sub(r"[\d\W_]+", "", " ".join(sentences)):
            sentences = []
            removed_after.add(len(kept))
        text = " ".join([start, *sentences]).strip()
        if not re.sub(r"[\d\W_]+", "", text) and re.sub(r"[\d\W_]+", "", bare):
            removed_after.add(len(kept) - 1)
            continue
        kept.append(indent + text)

    def next_text(index: int) -> str:
        return next((item.strip() for item in kept[index + 1:] if item.strip()), "")

    heading = re.compile(r"^(?:#+\s|(?:\d+\.\s*)?\*\*|---)")
    for index, line in enumerate(kept):
        above = kept[index - 1].strip() if index else ""
        below = kept[index + 1].strip() if index + 1 < len(kept) else ""
        last = index + 2 >= len(kept) or not kept[index + 2].strip().startswith("|")
        if line.strip().startswith("|") and not above.startswith("|") and last and re.fullmatch(r"\|[|\s:–-]+", below):
            # Every row was removed, so the table header goes too.
            kept[index] = kept[index + 1] = ""
            removed_after.add(index + 1)
    result = []
    for index, line in enumerate(kept):
        bare = line.strip()
        following = next_text(index)
        emptied = any(
            position == index or (position > index and not any(item.strip() for item in kept[index + 1:position + 1]))
            for position in removed_after
        )
        if (
            emptied
            and re.search(r"[:：]\W*$|\*\*\W*$", bare)
            and (not following or heading.match(following) or re.match(r"[*•-]\s+\*\*", following))
        ):
            continue
        result.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(result)).strip()


def add_missing_cost_note(reply: str, hindi: bool, gave_costs: bool = False, start_advice: bool = False) -> str:
    """Say why an answer has no cost figures and what would be needed for them."""
    steps_cover_it = re.search(r"\bquot(?:e|ation)s?\b|कोटेशन", reply, re.I) and re.search(
        r"\b(?:pilot|small (?:quantity|batch|amount)|limited quantity)\b|थोड़ी मात्रा|कम मात्रा|छोटा बैच", reply, re.I
    )
    if start_advice and not gave_costs and steps_cover_it:
        return f"{reply.rstrip()}\n\n" + (
            "**अभी पता नहीं है:** असली दाम और एक बैच में कितनी इकाइयाँ बनेंगी। इसलिए यहाँ लागत या कमाई का कोई अनुमान नहीं दिया है।"
            if hindi else
            "**Not known yet:** real prices and how many units one batch makes, so no cost or earnings are estimated here."
        )
    if start_advice and not gave_costs:
        return f"{reply.rstrip()}\n\n" + (
            "**लागत या लाभ का हिसाब लगाने से पहले ये जानकारी चाहिए:** सामग्री, पैकेजिंग और परिवहन के असली कोटेशन, "
            "और एक बैच में कितनी इकाइयाँ बनती हैं। पहले इनसे एक इकाई की लागत निकालें, फिर कीमत तय करें, और बाकी बजट लगाने से "
            "पहले एक छोटा बैच बेचकर देखें।"
            if hindi else
            "**Still needed before any cost or profit projection:** real quotes for materials, packaging and "
            "transport, and how many units one batch makes. Work out the cost of one unit from these first, then "
            "decide your price, and sell a small pilot batch before committing the rest of your budget."
        )
    if gave_costs:
        return f"{reply.rstrip()}\n\n" + (
            "मैंने वे राशियाँ हटा दी हैं जो आपके दिए आँकड़ों में नहीं थीं।" if hindi else
            "I left out amounts that were not in the figures you gave me."
        )
    return f"{reply.rstrip()}\n\n" + (
        "आपने लागत के आँकड़े नहीं दिए हैं, इसलिए मैंने कोई राशि नहीं लिखी है। सही हिसाब के लिए सामग्री, पैकेजिंग "
        "और दूसरे ज़रूरी खर्चों के असली दाम पूछकर मुझे बताएँ।"
        if hindi else
        "You have not supplied cost figures, so I have not written any. For a real calculation, get quotes for "
        "your materials, packaging and other main costs and share them with me."
    )


def add_food_safety_note(reply: str, hindi: bool) -> str:
    """Gemma often forgets this, so a new food business always gets the same careful wording."""
    if re.search(r"food[- ]?grade|फ़?ू?ड[- ]?ग्रेड|फूड[- ]?ग्रेड", reply, re.I):
        return f"{reply.rstrip()}\n\n" + (
            "**खाना बेचने से पहले:** FSSAI की सरकारी वेबसाइट पर देखें कि आप पर कौन-सा पंजीकरण या लाइसेंस लागू है, और जाँचे बिना "
            "यह न लिखें कि उत्पाद कितने दिन चलेगा।"
            if hindi else
            "**Before you sell food:** check on the official FSSAI website which registration or licence applies to "
            "you, and do not print a shelf life until you have tested it."
        )
    return f"{reply.rstrip()}\n\n" + (
        "**खाना बेचने से पहले:** साफ़-सफ़ाई रखें, फ़ूड-ग्रेड डिब्बे या जार इस्तेमाल करें, और जाँचे बिना यह न लिखें कि उत्पाद "
        "कितने दिन चलेगा। आप पर कौन-सा FSSAI पंजीकरण या लाइसेंस लागू है, यह FSSAI की सरकारी वेबसाइट पर देखें।"
        if hindi else
        "**Before you sell food:** keep preparation hygienic, use food-grade containers, and do not print a "
        "shelf life until you have tested it. Check on the official FSSAI website which registration or licence "
        "applies to you."
    )


# ---------- answer language, length and format ----------

_HI_SCRIPT = r"(?:हिंदी|हिन्दी)"
_EN_SCRIPT = r"(?:अंग्रेज़ी|अंग्रेजी|इंग्लिश)"


def _language_request(latin: str, script: str) -> re.Pattern[str]:
    """Match a request about the answer itself, not "print the label in Hindi"."""
    ask = r"(?:answer|reply|respond|explain|tell me|jawab|jawaab|uttar|bata\w*|samjha\w*)"
    ask_script = r"(?:जवाब|जबाब|उत्तर|बता\w*|समझा\w*)"
    return re.compile(
        rf"\b{ask}\b[^.?!।\n]{{0,25}}\b{latin}\b|"
        rf"\b{latin}\s+(?:mein|main|mai|me)\b[^.?!।\n]{{0,15}}\b{ask}\b|"
        rf"{ask_script}[^.?!।\n]{{0,25}}{script}|{script}\s+में[^.?!।\n]{{0,15}}{ask_script}",
        re.I,
    )


HINDI_REQUEST_RE = _language_request("hindi", _HI_SCRIPT)
ENGLISH_REQUEST_RE = _language_request("(?:english|angrezi|angreji)", _EN_SCRIPT)
# Hindi words typed in English letters. Words that are also English ("main", "are") are left out.
ROMAN_HINDI_WORDS = set(
    "mein hai hain hun hoon ho kya kyun kyon kaise kaun kitna kitne kitni kahan kab karna karni karne karo karu "
    "karun karke chahti chahta chahte chahiye mujhe mera meri mere maine aap aapko aapka humein hamara aur ya ke ki "
    "ka ko se par per liye nahin nahi mat bataiye bataye batao dijiye dijie shuru shuruaat banana banane wala wali "
    "ek teen kadam paisa paise kharch kamai vyavsay jaruri zaroori sakti sakta".split()
)


def answer_language(question: str) -> str | None:
    """The language the founder wants, whatever letters they typed it in. None when unclear."""
    text = question or ""
    asked = [
        (match.end(), code)
        for code, pattern in (("hi", HINDI_REQUEST_RE), ("en", ENGLISH_REQUEST_RE))
        for match in pattern.finditer(text)
    ]
    if asked:
        return max(asked)[1]
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    words = re.findall(r"[a-z]+", text.casefold())
    roman = sum(word in ROMAN_HINDI_WORDS for word in words)
    return "hi" if roman >= 3 and roman * 4 >= len(words) else None


COUNT_WORDS = {
    "two": 2, "दो": 2, "three": 3, "teen": 3, "तीन": 3, "four": 4, "char": 4, "chaar": 4, "चार": 4,
    "five": 5, "paanch": 5, "panch": 5, "पाँच": 5, "पांच": 5,
}
STEP_COUNT_RE = re.compile(
    rf"(?<![\w₹,.])(?P<count>[2-9]|{'|'.join(COUNT_WORDS)})\s+(?:[^\s.?!।,]+\s+){{0,3}}?"
    r"(?:steps?|tips?|points?|ways|ideas|kadam|tarike|tareeke|कदम|क़दम|तरीके|तरीक़े|सुझाव|बातें)(?!\w)",
    re.I,
)


def requested_count(question: str) -> int | None:
    match = STEP_COUNT_RE.search(question or "")
    if not match:
        return None
    count = match.group("count").casefold()
    return COUNT_WORDS.get(count) or int(count)


def keep_requested_count(reply: str, count: int | None) -> str:
    """End the answer after the number of points asked for; extra sections are dropped."""
    if not count:
        return reply
    lines = reply.split("\n")
    wanted = 1
    needs_body = False
    for index, line in enumerate(lines):
        number = re.match(r"(?:#+\s*)?(?:\*\*)?(\d+)[.)]", line)
        if number and wanted <= count and int(number.group(1)) == wanted:
            wanted += 1
            needs_body = bool(re.search(r"(?:\*\*|:)\s*$", line))
            continue
        if wanted <= count:
            continue
        if needs_body and line.strip() and not number:
            needs_body = False  # The last step's text may sit below its heading, after a blank line.
            continue
        starts_something_new = (
            line.strip() and not line[0].isspace() and not re.match(r"[*•-]\s", line)
            and (not lines[index - 1].strip() or number)
        )
        if starts_something_new:
            return "\n".join(lines[:index]).rstrip()
    return reply


def show_step_numbers(reply: str) -> str:
    """Number the main steps 1, 2, 3 and make each number bold, as the chat shows "1." lists as bullets."""
    last = 0
    lines = reply.split("\n")
    for index, line in enumerate(lines):
        step = re.match(r"(?:#+[ \t]*)?(\*\*)?(\d{1,2})[.)](?:[ \t]+|(?=\*\*))(?=\S)", line)
        if not step:
            if re.match(r"#+\s|\*\*[^*]+\*\*:?\s*$", line):
                last = 0  # A new section may start its own list.
            continue
        if re.match(r"(?:\*\*)?\s*(?:Week|सप्ताह|हफ़्ता|हफ्ता)\s*\d", line[step.end():], re.I):
            # "1. Week 1:" below section 9 is a week of the plan, not section 10.
            lines[index] = (step.group(1) or "") + line[step.end():]
            continue
        last = last + 1 if last or step.group(2) != "1" else 1
        rest = line[step.end():]
        if step.group(1):
            lines[index] = f"**{last}. {rest}" if not rest.startswith("**") else f"**{last}.{rest}"
        elif re.match(r"\*\*[^*\n]+\*\*", rest):
            lines[index] = f"**{last}. {rest[2:]}"
        else:
            lines[index] = f"**{last}.** {rest}"
    return "\n".join(lines)


START_RE = re.compile(
    r"\b(?:start(?:ing)?|begin|launch|set(?:ting)? up|first steps?|shuru|shuruaat)\b|शुरू|शुरुआत", re.I
)
FOOD_RE = re.compile(
    r"\b(?:pickles?|a?a?chaa?r|papads?|namkeen|snacks?|sweets|bakery|cakes?|cookies|biscuits|jams?|chutneys?|masalas?|"
    r"spices?|tiffins?|food|catering|makhana|juices?|ghee)\b|अचार|पापड़|नमकीन|मिठाई|बेकरी|केक|जैम|चटनी|मसाल|टिफ़?िन|खाने|खाद्य|मखान",
    re.I,
)


def is_start_question(question: str) -> bool:
    return bool(START_RE.search(question or ""))


def start_advice_outline(question: str, language: str | None, food: bool) -> str:
    """What the steps must cover. Sent beside the question: in the system rules Gemma skipped half of it."""
    count = requested_count(question)
    # Gemma copies the outline's markers, so they match the numbers the answer needs.
    first, second, third = ("1.", "2.", "3.") if count in (None, 3) else ("-", "-", "-")
    if language == "hi":
        make = (
            "पहले थोड़ा-सा बनाकर रेसिपी जाँचना, सामग्री की मात्रा लिखना ताकि हर बार स्वाद एक जैसा रहे, अच्छी और ताज़ी सामग्री, "
            "बनाते समय साफ़-सफ़ाई, फ़ूड-ग्रेड डिब्बे।"
            if food else
            "छोटा नमूना या सेवा तैयार करके कुछ लोगों को दिखाना, गुणवत्ता जाँचना और उनकी राय से सुधार करना।"
        )
        pack = (
            " पैकेजिंग साफ़ और मज़बूत रखना, लेबल पर सामग्री और बनाने की तारीख सही लिखना।"
            if food else ""
        )
        return (
            "\n\n(जवाब \"नमस्ते!\" और एक छोटे वाक्य से शुरू कीजिए कि ये कदम किस काम के लिए हैं। फिर ये बातें इसी क्रम में, आसान और "
            "स्वाभाविक हिंदी में समझाइए" + (f", कुल {count} कदमों में" if count else "")
            + "। हर कदम ऐसे लिखिए: \"**1. छोटा शीर्षक:** और उसी पंक्ति में तीन छोटे वाक्य\"।\n"
            f"{first} खर्च से पहले संभावित ग्राहकों से बात: सिर्फ़ परिवार और दोस्त नहीं, अलग-अलग तरह के असली खरीदार भी, जिनके उदाहरण दीजिए। "
            f"उनसे {'स्वाद और पैकिंग की पसंद' if food else 'उनकी ज़रूरत और पसंद'} पूछना, और यह कि क्या वे इसे आज़माना चाहेंगे।\n"
            f"{second} {make}\n"
            f"{third} छोटी शुरुआत: {'सामग्री और पैकेजिंग' if food else 'ज़रूरी चीज़ों'} के असली कोटेशन लेना, क्योंकि उनके बिना विस्तृत बजट नहीं "
            f"बन सकता। ग्राहकों की रुचि और गुणवत्ता जाँचने के बाद ही थोड़ी मात्रा से बिक्री शुरू करना।{pack}\n"
            "तारीफ़, वादे या अंत में कोई सवाल न लिखें।)"
        )
    make = (
        "a small test batch to check the recipe, written quantities so the taste stays the same, good fresh ingredients, "
        "hygienic preparation and food-grade containers."
        if food else
        "a small sample of the product or service shown to a few people, a quality check, and improvements from their feedback."
    )
    pack = (
        " Keep packaging clean and sturdy, with correct ingredients and making date on the label but no untested expiry date."
        if food else ""
    )
    return (
        "\n\n(Begin with one short, friendly sentence saying what these steps are for. Then explain these in this order, in "
        "plain natural English" + (f", in {count} steps in total" if count else "")
        + ". Write each step as \"**1. Short heading:** three short sentences on the same line\".\n"
        f"{first} Before spending, talk to potential customers: different kinds of real buyers (give examples), not only family and friends. Ask about their "
        f"{'flavour and packaging preferences' if food else 'needs and preferences'} and whether they would try it.\n"
        f"{second} {make[0].upper() + make[1:]}\n"
        f"{third} Start small: get real quotations for {'ingredients and packaging' if food else 'what you need'}, because a detailed "
        "budget is not possible without them. Sell a small pilot quantity only after checking customer interest and "
        f"quality.{pack}\n"
        "Write no praise, promises or closing question.)"
    )


_OWN_PRICE = r"(?:my|our|the|this|a|proposed|selling|right|fair|final|product)"
PRICING_RE = re.compile(
    rf"\b(?:how|what)\b[^.?!\n]{{0,40}}\bprice\s+(?:my|our|the|this|a|an|homemade|products?)\b"
    rf"|\b(?:set|decide|fix|choose|determine|finali[sz]e|test|validate)\b[^.?!\n]{{0,30}}\b{_OWN_PRICE}\s+(?:\w+\s+)?(?:price|pricing)\b"
    r"|\b(?:my|our)\s+(?:\w+\s+){0,2}(?:price|prices|pricing)\b|\bpricing (?:strategy|advice|help)\b"
    r"|\bprice\s+(?:should|do|can|could|must)\s+(?:I|we)\b"
    r"|(?:कीमत|दाम|मूल्य)\s+(?:कैसे|क्या|कितन[ीाे])[^।?!\n]{0,15}(?:तय|रख)",
    re.I,
)
# "(profit ÷ cost) × 100" turns a share into a percentage; the 100 is not an invented figure.
PERCENT_STEP_RE = re.compile(r"(?<=[A-Za-z)])(?:\s+x|\s*[×*])\s*100\b(?![.,]?\d|\s*[A-Za-z])\s*%?")
COST_PROCESS_RE = re.compile(
    r"\b(?:how|explain)\b[^.?!\n]{0,60}\bcost(?:s|ing)?\b[^.?!\n]{0,40}\b(?:per|each|one|every|a)\s+"
    r"(?:jar|bottle|pack|packet|piece|unit|item|batch|product)\b", re.I
)
WILLING_TO_PAY_RE = re.compile(
    r"\bwilling(?:ness)?\s+to\s+(?:pay|buy)\b|\b(?:customers?|people|buyers?|anyone)\s+(?:\w+\s+){0,3}pay\b|"
    r"(?:देने|खरीदने|ख़रीदने)\s+(?:को|के लिए)\s+(?:तैयार|राज़ी|राजी)",
    re.I,
)
# Words that ask for recorded raw-material prices, not for the founder's own selling price.
RAW_PRICE_RE = re.compile(
    r"\b(?:mandi|wholesale|agmarknet|raw materials?|ingredients?|suppliers?|sourc(?:e|ing)|buy(?:ing)?|purchas(?:e|ing)|"
    r"procure|per (?:kg|kilo|quintal)|market (?:price|rate)s?|rates?)\b|मंडी|थोक|बाज़ार भाव|कच्च",
    re.I,
)


def own_price_question(question: str) -> str | None:
    """"willing" for what customers would pay, "pricing" for setting the founder's own price."""
    question = question or ""
    if WILLING_TO_PAY_RE.search(question):
        return "willing"
    return "pricing" if PRICING_RE.search(question) or COST_PROCESS_RE.search(question) else None


def explains_price_process(question: str) -> bool:
    """True when the founder asks how pricing or costing works and gives no figures to calculate with."""
    question = question or ""
    return bool(
        own_price_question(question)
        and not re.search(r"\d", question)
        and re.search(r"\b(?:how|explain|process|steps?|method|guide)\b|कैसे|समझा", question, re.I)
        and not re.search(r"\b(?:saved|records?|compare|comparison|earlier|previous)\b", question, re.I)
    )


def needs_mandi_records(question: str) -> bool:
    """A question about the founder's own price needs no raw-commodity records unless it asks for them."""
    return not own_price_question(question) or bool(
        RAW_PRICE_RE.search(re.sub(r"\bwilling(?:ness)?\s+to\s+buy\b", "", question, flags=re.I))
    )


def price_item(text: str) -> str:
    """What one saleable item is called in a pricing explanation."""
    return "jar" if re.search(r"\b(?:jars?|pickles?|a?a?chaa?r|jams?|chutneys?|honey)\b", text or "", re.I) else "unit"


def end_after_price_steps(reply: str) -> str:
    """Drop a second summary that Gemma sometimes adds after the sixth and last pricing step."""
    last = re.search(r"^\s*(?:\*\*)?6\.", reply, re.M)
    extra = last and re.search(r"\n\s*(?:-{3,}|#+\s|\*\*(?!\d)[^*\n]+\*\*:?\s*(?:\n|$))", reply[last.end():])
    return reply[:last.end() + extra.start()].rstrip() if extra else reply


def pricing_formulas(item: str) -> str:
    """Fixed wording, so the formulas in a pricing explanation are always complete and correct."""
    packaging = "jar, lid and label for one jar" if item == "jar" else "packaging cost of one unit"
    return (
        "**Formulas to use**\n"
        f"- Packaging cost for the batch = {packaging} × number of {item}s packed\n"
        "- Total batch cost = ingredients or materials + packaging + labour + utilities + other production costs\n"
        f"- Cost per {item} = total batch cost ÷ number of saleable {item}s\n"
        f"- Profit per {item} = selling price − cost per {item}\n"
        f"- Markup % = (profit per {item} ÷ cost per {item}) × 100\n"
        f"- Profit margin % = (profit per {item} ÷ selling price) × 100"
    )


def price_advice_outline(kind: str, language: str | None, food: bool, item: str = "unit") -> str:
    """What a pricing answer must cover when the founder gave no costs. Sent beside the question."""
    if language == "hi":
        if kind == "willing":
            steps = (
                f"1. {'छोटे नमूने चखाना' if food else 'छोटा नमूना दिखाना'}: परिवार और दोस्तों के अलावा असली संभावित खरीदारों को।\n"
                "2. कीमत बताने से पहले उनसे पूछना कि वे कितना देने की उम्मीद करते हैं, फिर अपनी सोची हुई कीमत बताकर प्रतिक्रिया लिखना।\n"
                "3. आसपास की दुकानों और ऑनलाइन मिलते-जुलते उत्पादों की कीमत, मात्रा और पैकिंग की तुलना करना।\n"
                "4. असली रुचि जाँचना: उसी कीमत पर थोड़ी मात्रा बेचना या पहले से ऑर्डर लेना, क्योंकि तारीफ़ खरीद नहीं होती।\n"
                "5. फ़ैसला: लोग खरीदें और कीमत लागत से ऊपर हो तो रखें, वरना कीमत, मात्रा या पैकिंग बदलकर फिर जाँचें।\n"
            )
        else:
            steps = (
                "1. एक बैच की कुल लागत: इसी उत्पाद की सामग्री, पैकेजिंग, अपनी मेहनत, परिवहन और ईंधन जैसे दूसरे खर्च जोड़ना।\n"
                "2. एक इकाई की लागत: कुल लागत को बैच में बनी बिकने लायक इकाइयों की संख्या से भाग देना।\n"
                "3. कीमत में लागत के ऊपर लाभ जोड़ना; कितना, यह लागत और ग्राहकों की प्रतिक्रिया जानने के बाद तय होगा।\n"
                "4. अंतिम कीमत से पहले जाँचना कि ग्राहक उतना देंगे या नहीं: नमूने, मिलते-जुलते उत्पादों से तुलना, थोड़ी बिक्री।\n"
            )
        return (
            "\n\n(एक छोटे वाक्य से शुरू करके ये बातें इसी क्रम में, आसान हिंदी में समझाइए। हर कदम ऐसे लिखिए: "
            "\"**1. छोटा शीर्षक:** और उसी पंक्ति में दो छोटे वाक्य\"।\n" + steps +
            "कोई कीमत, प्रतिशत, मात्रा, घंटे, खाली जगह या उदाहरण के आँकड़े न लिखें। यह न कहें कि मांग है। अंत में कोई सवाल न लिखें।)"
        )
    if kind == "willing":
        steps = (
            f"1. {'Let potential buyers taste small samples' if food else 'Show potential buyers a sample'}, including people who are not family or friends.\n"
            "2. Ask what they would expect to pay before telling them your price, then tell them and note the reaction.\n"
            "3. Compare similar products in local shops and online: their price, pack size, ingredients and packaging.\n"
            "4. Test real purchase interest: offer a small quantity or take pre-orders at the proposed price, because praise is not a purchase.\n"
            "5. Decide: keep the price if people actually buy and it covers the full cost; otherwise change the price, size or packaging and test again.\n"
        )
    else:
        steps = (
            "1. Ingredients: add up what the amounts used in one batch cost. Name only ingredients the founder wrote and call the rest "
            "'the other ingredients in your recipe'.\n"
            f"2. Packaging: work out the packaging of one {item}{', such as the jar, lid and label,' if item == 'jar' else ''} and multiply it by the "
            f"number of {item}s packed in the batch.\n"
            "3. Labour and other costs: add the founder's own time or paid help, utilities such as gas and electricity, transport, and any other "
            "production cost that applies.\n"
            f"4. Cost per {item}: add these together to get the total batch cost, then divide it by the number of {item}s fit for sale. "
            f"Broken, spoiled or sample {item}s are not counted.\n"
            f"5. Markup and profit margin: they are not the same. Both use the same profit per {item}, which is the selling price minus the cost. "
            "Markup compares that profit with the cost; profit margin compares it with the selling price.\n"
            f"6. Selling price: start above the real cost per {item}, compare similar products, show samples to buyers and sell a small "
            "quantity, then adjust from what they say and really pay.\n"
        )
    return (
        "\n\n(Begin with one short, natural sentence. Then explain these in this order, in plain English. Write each step as "
        "\"**1. Short heading:** two or three short sentences on the same line\".\n" + steps +
        "Write no example numbers: no prices, percentages, markup, quantities, hours or blanks to fill in. Mention only ingredients "
        "that belong in the founder's product. Do not say that demand exists. Explain everything without asking the founder for details."
        + (" Explain in words and write no formulas: they are added below your answer. Stop after point 6, with no summary." if kind == "pricing" else "") +
        " No praise and no "
        "closing question.)"
    )


_INVENTED_RE = re.compile(
    r"(?P<number>\d[\d,]*(?:\.\d+)?)\s*(?:[-–]|to\s+)?\s*(?:\d[\d,.]*\s*)?-?"
    r"(?:%|per\s?cent\b|प्रतिशत|hours?\b|hrs?\b|minutes?\b|घंटे|jars?\b|bottles?\b|packs?\b|packets?\b|pieces?\b|"
    r"units?\b|batch(?:es)?\b|kgs?\b|kilos?\b|kilograms?\b|grams?\b|g\b|ml\b|lit(?:re|er)s?\b|जार|किलो|ग्राम|लीटर|बोतल)",
    re.I,
)


def remove_invented_price_examples(reply: str, founder_text: str) -> str:
    """Drop markups, batch sizes and hours the founder never gave, and blanks such as "₹[Get quotes]"."""
    given = {number.replace(",", "") for number in re.findall(r"\d[\d,]*(?:\.\d+)?", founder_text or "")}
    text = re.sub(r"\s*[:–-]?\s*₹\s*\[[^\]\n]*\](?:\s+per\s+\w+)?", "", reply or "")

    def invented(part: str) -> bool:
        return any(match.group("number").replace(",", "") not in given for match in _INVENTED_RE.finditer(PERCENT_STEP_RE.sub("", part)))

    return remove_unsupported_amounts(text, invented, set()) if invented(text) else text


def answer_format_rules(question: str, language: str | None, start_advice: bool = False, food: bool = False) -> str:
    """Short final instructions. Gemma follows the last rules it reads most closely."""
    rules = []
    if language == "hi":
        rules.append(
            "LANGUAGE: Write the whole answer in simple, natural Hindi in Devanagari script, even if the question "
            "uses English letters. Write no English sentences, headings or translations in brackets. Write city "
            "and food names in Devanagari. Keep only terms such as GST or FSSAI, and explain each in a few Hindi words. "
            "Address the founder respectfully as आप."
        )
    elif language == "en":
        rules.append("LANGUAGE: Write the whole answer in English.")
    count = requested_count(question)
    if count:
        rules.append(
            f"LENGTH: The founder asked for {count}. Give exactly {count} numbered points, each with a short heading "
            f"and {'two to four short' if start_advice else 'two or three'} sentences about this exact business. "
            "Add no other sections, lists or extra points."
        )
    if start_advice:
        rules.append(
            "KNOWN AND UNKNOWN: Only what the founder wrote is known. Demand in their city is not known, so never say "
            "that it exists or is high, or that people there like the product. Name no market, shop or supplier. If you must assume something, such as a "
            "usable kitchen or workspace, say so in one plain sentence. Use no labels in square brackets."
        )
        rules.append(
            "STYLE: Begin with one short sentence, then the points. No praise, no promises, no repeated ideas, and no "
            "closing remark or question."
        )
    rules.append(
        "FIGURES: Write no amount, price, cost, earning or percentage unless the founder wrote it or it is in the "
        "records supplied above, not even as an estimate or example. Say what still has to be found out instead. A stated budget is the most the "
        "founder can spend, not a cost and not money already spent. Never divide the budget or say how much of it to "
        "spend on anything."
    )
    rules.append(
        "RULES: Mention a registration, licence or tax only as something to check on the official source. "
        "Name no government scheme unless it is in the approved list above. Do not promise success."
    )
    return "FINAL INSTRUCTIONS FOR THIS ANSWER\n" + "\n".join(f"- {rule}" for rule in rules)


def ignores_hindi(reply: str) -> bool:
    """True when an answer that should be Hindi is mostly in English letters."""
    return len(re.findall(r"[a-z]", reply, re.I)) > len(re.findall(r"[\u0900-\u097f]", reply))


def tidy_hindi_answer(reply: str) -> str:
    """Remove English repeats of Hindi headings and English working labels."""
    text = re.sub(r"\s*\[(?:Estimated?|Assumption|Illustrative estimate)\]\s*[-–:]?", "", reply, flags=re.I)
    text = re.sub(r"(?<![₹\d,.])(\d[\d,]{2,})(?=\s+(?:के|का|की)\s+बजट)", r"₹\1", text)
    # "बाज़ार की जाँच (Market Research & Product Identification):" keeps the Hindi part.
    return re.sub(
        r"(?<=[\u0900-\u097f])\s*\((?!(?:GST|FSSAI|WhatsApp|UPI)\b)[A-Za-z][A-Za-z\s&/,'’-]*\)", "", text
    )
