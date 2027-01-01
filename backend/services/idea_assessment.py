"""Keep a chat answer to "evaluate my business idea" honest, complete and easy to follow.

Gemma writes the advice. This module gives it the sections to cover, then removes claims the
founder did not make and nothing supports, and puts the sections in a fixed, numbered order.
"""

import re
from typing import Any

_IDEA = r"(?:idea|concept|business|venture|vichaa?r)"
EVALUATION_RE = re.compile(
    rf"\b(?:evaluat\w+|assess\w*|validat\w+|test|review|judge|critique)\s+(?:\w+\s+){{0,4}}?(?:idea|concept|venture)\b"
    rf"|\b(?:evaluate|assess)\s+(?:my|this|the|our)\s+(?:\w+\s+){{0,4}}?{_IDEA}\b"
    r"|\bis\s+(?:this|my|it)\s+(?:a\s+)?(?:\w+\s+){0,5}?(?:good|viable|workable|feasible)\s+(?:business\s+)?idea\b"
    r"|(?:विचार|आइडिया|आइडिये)[^।?\n]{0,40}(?:परख|मूल्यांकन|जाँच|जांच|आकलन)|(?:मूल्यांकन|आकलन)[^।?\n]{0,40}(?:विचार|आइडिया)",
    re.I,
)
# "How do I validate my idea?" asks for a method, not for an assessment.
METHOD_QUESTION_RE = re.compile(r"\bhow\s+(?:do|can|could|should|would|to)\b[^.?!\n]{0,30}\b(?:evaluat|assess|validat|test)", re.I)


def is_idea_evaluation(question: str) -> bool:
    return bool(EVALUATION_RE.search(question or "")) and not METHOD_QUESTION_RE.search(question or "")


# ---------- the sections of an assessment ----------
# key, English heading, Hindi heading, how Gemma may word the heading, what Gemma is asked to write.
# {item} and {food_*} parts are chosen in assessment_outline().
SECTIONS = (
    ("told", "What you told me", "आपने मुझे क्या बताया", r"what you (?:have )?told|confirmed|आपने (?:मुझे )?(?:क्या )?बताया",
     "short bullets that only repeat facts from the founder's message: product, place, experience, budget, stage."),
    ("assumed", "What I am assuming", "मैं क्या मानकर चल रही हूँ", r"(?:what i am |my |reasonable )?assum|.*मानकर",
     "two short bullets, each starting \"I am assuming\", about how she might sell or work at the start. Never assume a "
     "ready kitchen or workspace, equipment, recipe, skill, supplier or safety knowledge."),
    ("customers", "Potential customers", "संभावित ग्राहक", r"(?:potential|target|possible) customer|(?:संभावित|लक्षित) ग्राहक",
     "three bullets naming kinds of people who might buy and use this exact product, and when they might use it."),
    ("demand", "Checking demand", "माँग की जाँच", r"(?:checking |validating )?demand|माँग|मांग",
     "how to have a few conversations, get honest feedback on a sample, and then run a small paid pilot. "
     "Kind words are not orders; a paid order is stronger evidence."),
    ("different", "Standing out", "अलग पहचान", r"standing out|differentiation|अलग",
     "two ideas that could make this product different, each written as something to test with buyers."),
    ("materials", "Materials and equipment", "सामग्री और उपकरण", r"materials?|सामग्री",
     "the kinds of materials and basic tools this product needs, and a check of what she already has or can borrow. "
     "No recipe details, such as ripeness or quantities."),
    ("packaging", "Packaging", "पैकेजिंग", r"packag|पैकेजिंग|पैकिंग",
     "what suits this product and what the label should say."),
    ("operations", "Operations", "रोज़ का काम", r"operations?|रोज़|संचालन",
     "how to work in small, repeatable steps, with written records of quantities used and units made."),
    ("costs", "Costs", "लागत", r"costs?|लागत|खर्च",
     "which real prices to collect. Write no amounts and no split of the budget."),
    ("risks", "Risks", "जोखिम", r"(?:main |key )?risks?|जोखिम",
     "three short bullets, each with a risk and one simple way to reduce it."),
    ("rules", "Food safety and compliance", "खाद्य सुरक्षा और नियम", r"food safety|safety|compliance|rules|खाद्य|सुरक्षा|नियम",
     "two sentences on clean, safe working only. The app adds the registration information itself."),
    ("plan", "Your first 30 days", "आपके पहले 30 दिन", r"(?:your |practical )?first (?:30|thirty) days|practical|30[- ]day|.*(?:30|तीस) दिन",
     "exactly four lines: \"**Week 1:** ...\", \"**Week 2:** ...\", \"**Week 3:** ...\", \"**Week 4:** ...\". Each has two short "
     "actions a beginner can do herself. Week 1 talk to buyers and ask for quotes, Week 2 make and check a small test "
     "batch, Week 3 collect feedback and improve, Week 4 offer a small pilot if the checks went well, then review."),
    ("unknown", "Still to be checked", "अभी क्या जाँचना बाकी है", r"still (?:to|needs?)|unknown|needs? validation|अभी",
     "three short bullets of things that are not known yet."),
    ("questions", "To help me next", "आगे मदद के लिए", r"to help me|next steps|questions?|आगे",
     "one question, asking what equipment, workspace and making experience she already has."),
)
NUMBERED = {"customers", "demand", "different", "materials", "packaging", "operations", "costs", "risks", "rules", "plan"}
_HEADING = {key: re.compile(rf"(?:{pattern})", re.I) for key, _, _, pattern, _ in SECTIONS}


def _heading(key: str, hindi: bool, food: bool) -> str:
    if key == "rules" and not food:
        return "सुरक्षा और नियम" if hindi else "Safety and compliance"
    return next(row[2] if hindi else row[1] for row in SECTIONS if row[0] == key)


def assessment_outline(language: str | None, food: bool) -> str:
    """Sent beside the question, where Gemma follows it most closely."""
    hindi = language == "hi"
    lines = [
        f"**{_heading(key, hindi, food)}:** {task}" for key, _, _, _, task in SECTIONS
    ]
    return (
        "\n\n(Write the assessment for the founder as \"you\", in plain, friendly "
        + ("Hindi in Devanagari" if hindi else "English")
        + ", in 550 to 700 words. Use exactly these headings in this order, each on its own line in bold, with no "
        "numbers. The text after each heading below says what to write; do not copy it.\n"
        + "\n".join(lines)
        + "\nOnly the founder's message is known. Never say what people in her city like, what the city is known for, or "
        "that demand or competition exists there. Give no number of jars, units, batches, kilograms or customers, and no "
        "shelf life; write \"a small test batch\" and \"a few people\" instead. Say each thing once. No praise and no promises."
        + (" Pickle sellers and cooks are not the customers; people who eat the product are.)" if food else ")")
    )


# ---------- fixed wording ----------

COMPLIANCE = {
    ("en", True): (
        "**Registration:** the FSSAI registration or licence you need depends on the nature and scale of your food "
        "business and the requirements that apply to it. The steps also differ from case to case, so do not assume that an inspection is "
        "or is not part of yours. Check the current requirements on the official FSSAI website (fssai.gov.in) before you "
        "sell. This is general information, not legal advice."
    ),
    ("hi", True): (
        "**पंजीकरण:** आपको FSSAI का कौन-सा पंजीकरण या लाइसेंस चाहिए, यह आपके खाद्य व्यवसाय के प्रकार, आकार और उस पर लागू नियमों पर निर्भर "
        "करता है। प्रक्रिया भी हर मामले में एक जैसी नहीं होती, इसलिए यह न मान लें कि निरीक्षण होगा ही या नहीं होगा। बेचने से पहले FSSAI की "
        "सरकारी वेबसाइट (fssai.gov.in) पर मौजूदा नियम देखें। यह सामान्य जानकारी है, कानूनी सलाह नहीं।"
    ),
    ("en", False): (
        "**Registration:** which registrations, permissions or taxes apply depends on what you do, where you work and how "
        "much you sell. Check the official government portals or ask your municipal office before you start. This is general "
        "information, not legal advice."
    ),
    ("hi", False): (
        "**पंजीकरण:** कौन-सा पंजीकरण, अनुमति या कर लागू है, यह आपके काम, जगह और बिक्री पर निर्भर करता है। शुरू करने से पहले सरकारी "
        "पोर्टल देखें या नगर निगम कार्यालय से पूछें। यह सामान्य जानकारी है, कानूनी सलाह नहीं।"
    ),
}
CHECK_RULES = {
    ("en", True): "Check the official FSSAI website for what applies to you.",
    ("hi", True): "FSSAI की सरकारी वेबसाइट पर देखें कि आप पर क्या लागू है।",
    ("en", False): "Check the official portals for what applies to you.",
    ("hi", False): "सरकारी पोर्टल पर देखें कि आप पर क्या लागू है।",
}
ADVICE_NOTE = {
    "en": "**My practical recommendations**\n\nThese are suggestions to try, not confirmed facts about your market.",
    "hi": "**मेरे व्यावहारिक सुझाव**\n\nये आज़माने के लिए सुझाव हैं, आपके बाज़ार के बारे में पक्के तथ्य नहीं।",
}
CUSTOMER_NOTE = {
    "en": "These are potential customer groups to check, not confirmed customers or proof of demand.",
    "hi": "ये संभावित ग्राहक समूह हैं जिनसे बात करनी है। ये पक्के ग्राहक या माँग का सबूत नहीं हैं।",
}
COST_NOTE = {
    "en": (
        "The real cost of one unit can only be worked out from supplier quotes, packaging costs, transport costs and "
        "the number of sellable units one batch gives you. Until you have these, treat your budget as a limit, not as "
        "a plan for spending."
    ),
    "hi": (
        "एक इकाई की असली लागत सप्लायर के कोटेशन, पैकेजिंग और परिवहन के खर्च, और एक बैच से बिकने लायक कितनी इकाइयाँ मिलती हैं, इन्हीं से "
        "निकलेगी। ये पता होने तक अपने बजट को खर्च की सीमा मानें, खर्च की योजना नहीं।"
    ),
}
# Used only when Gemma leaves a section out or nothing in it can be kept.
FALLBACK: dict[str, dict[str, str]] = {
    "en": {
        "assumed": "- I am assuming you would start small and sell directly to buyers. Tell me if you plan something else.",
        "customers": "- People who already buy and use this kind of product for themselves or their family.",
        "demand": "Talk to a few possible buyers, show a sample and ask for honest feedback. Then offer a small paid pilot. "
                  "Kind words show interest; a paid order is stronger evidence.",
        "different": "Ask buyers what they would change about what they buy today, and test one improvement at a time.",
        "materials": "List what the product needs, then mark what you already have, can borrow or would have to buy.",
        "packaging": "Choose clean, sturdy packaging that suits the product, and write only correct information on the label.",
        "operations": "Work in small batches and write down the quantities used, the time taken and the units made.",
        "risks": "- Spending before buyers are sure: wait for feedback and quotes first.\n"
                 "- Uneven quality: follow the same written steps each time.",
        "unknown": "- Whether people will pay for it, and how much.\n- Real costs and how many units one batch gives.",
        "questions": "What equipment, workspace and experience of making this do you already have?",
    },
    "hi": {
        "assumed": "- मैं मान रही हूँ कि आप छोटे स्तर से शुरू करेंगी और सीधे ग्राहकों को बेचेंगी। योजना अलग हो तो बताएँ।",
        "customers": "- वे लोग जो ऐसा उत्पाद अपने या परिवार के लिए पहले से खरीदते और इस्तेमाल करते हैं।",
        "demand": "कुछ संभावित खरीदारों से बात करें, नमूना दें और सच्ची राय पूछें। फिर थोड़ी मात्रा पैसे लेकर बेचकर देखें। तारीफ़ से रुचि पता "
                  "चलती है, पैसे देकर किया गया ऑर्डर ज़्यादा पक्का संकेत है।",
        "different": "खरीदारों से पूछें कि आज जो मिलता है उसमें वे क्या बदलना चाहेंगे, और एक-एक सुधार जाँचें।",
        "materials": "ज़रूरी चीज़ों की सूची बनाएँ और लिखें कि क्या आपके पास है, क्या उधार मिल सकता है और क्या खरीदना होगा।",
        "packaging": "उत्पाद के हिसाब से साफ़ और मज़बूत पैकेजिंग चुनें और लेबल पर केवल सही जानकारी लिखें।",
        "operations": "छोटे बैच में काम करें और लिखें कि कितनी सामग्री लगी, कितना समय लगा और कितनी इकाइयाँ बनीं।",
        "risks": "- ग्राहकों की रुचि जाने बिना खर्च: पहले राय और कोटेशन लें।\n- हर बार अलग गुणवत्ता: हर बार वही लिखे हुए कदम अपनाएँ।",
        "unknown": "- लोग इसके लिए पैसे देंगे या नहीं, और कितने।\n- असली लागत और एक बैच में कितनी इकाइयाँ बनती हैं।",
        "questions": "आपके पास अभी कौन-से उपकरण, काम की जगह और इसे बनाने का कितना अनुभव है?",
    },
}
SAFE_WORK = {
    ("en", True): "Keep hands, tools and surfaces clean, use food-grade containers, and do not print a shelf life until it has been tested.",
    ("hi", True): "हाथ, बर्तन और जगह साफ़ रखें, फ़ूड-ग्रेड डिब्बे इस्तेमाल करें, और जाँचे बिना यह न लिखें कि उत्पाद कितने दिन चलेगा।",
    ("en", False): "Work safely and check the quality of each piece before it reaches a buyer.",
    ("hi", False): "सुरक्षित तरीके से काम करें और ग्राहक को देने से पहले हर चीज़ की गुणवत्ता जाँचें।",
}


def _weeks(hindi: bool, food: bool) -> dict[int, str]:
    if hindi:
        return {
            1: "कुछ संभावित खरीदारों से उनकी पसंद पूछें। सामग्री, पैकेजिंग और परिवहन के कोटेशन लें।",
            2: f"लिखें कि आपके पास क्या है और क्या नहीं। एक छोटा {'परीक्षण बैच' if food else 'नमूना'} बनाएँ और हर मात्रा और खर्च लिखें।",
            3: "कुछ लोगों को नमूना देकर सच्ची राय लें। जो ठीक न लगे उसे सुधारें।",
            4: "नियमों और गुणवत्ता की जाँच ठीक रहे तो थोड़ी मात्रा बेचकर देखें। फिर असली लागत और राय देखकर अगला कदम तय करें।",
        }
    return {
        1: "Ask a few possible buyers what they buy now and what they would change. Collect quotes for materials, packaging and transport.",
        2: f"List what you have and what is missing. Make one small {'test batch' if food else 'sample'} and write down every quantity and cost.",
        3: "Share samples with a few people and ask for honest feedback. Improve what did not work.",
        4: "If your quality and compliance checks are done, offer a small paid pilot. Then compare the real costs and feedback before deciding what to do next.",
    }


# ---------- claims that need support ----------

LOCAL_CLAIM_RE = re.compile(
    r"\b(?:is|are|being|been|it['’]s)\s+(?:\w+\s+)?(?:known|famous|renowned|celebrated|popular|well[- ]known)\b"
    r"|\b(?:known|famous|renowned)\s+for\b|\bis\s+(?:home to|a hub)\b"
    r"|\b(?:strong|high|huge|growing|rising|steady|significant|proven|existing|ready|good|large)\s+(?:\w+\s+){0,2}?(?:demand|market|appetite|customer base|interest)\b"
    r"|\bthere(?:['’]s| is| are| will be)\s+(?:\w+\s+){0,2}?(?:demand|market|appetite|competition|competitors)\b|\bdemand\s+(?:exists|is\s+(?:there|strong|high|growing))\b"
    r"|\b(?:people|residents|families|households|customers|consumers|locals|buyers|tourists)\b(?:\s+\w+){0,4}\s+(?:love|prefer|enjoy|appreciate|value|are looking for|are open to|are willing)\b"
    r"|(?:के लिए|से)\s+(?:मशहूर|प्रसिद्ध|जाना जाता)|(?:मशहूर|प्रसिद्ध|लोकप्रिय)\s+(?:है|हैं)|(?:अच्छी|ज़्यादा|बहुत|भारी|बढ़ती)\s+(?:माँग|मांग)",
    re.I,
)
# A question, a check or a stated unknown is not a claim.
HEDGE_RE = re.compile(
    r"\?|\b(?:whether|if|check|ask|find out|not (?:yet )?known|unknown|unclear|don['’]t know|do not know|who|assuming|assume|test)\b"
    r"|क्या|पता नहीं|पूछ|जाँच|मान रही|अगर|यदि",
    re.I,
)
_RESOURCE = (
    r"(?:kitchen|workspace|equipment|utensils|tools|recipes?|suppliers?|ingredients|knowledge|hygiene|food[- ]safety|skills?|"
    r"रसोई|उपकरण|बर्तन|रेसिपी|सप्लायर|जानकारी|अनुभव)"
)
FOUNDER_RESOURCE_RE = re.compile(
    r"\byou\s+(?:already\s+|will\s+|likely\s+|probably\s+|currently\s+)*(?:have|own|possess|know|understand|are familiar with|can access)\b"
    rf"[^.?!]{{0,70}}\b{_RESOURCE}|\byour\s+(?:existing|own|current|family|traditional|home)\s+(?:\w+\s+)?{_RESOURCE}"
    rf"|(?:आपके पास|आपको)[^।?]{{0,50}}{_RESOURCE}[^।?]{{0,20}}(?:है|हैं|पता)",
    re.I,
)
# "A basic kitchen setup should suffice" decides something only the founder can tell us.
READY_KITCHEN_RE = re.compile(
    r"\b(?:kitchen|equipment|setup|set-up|utensils)\b[^.?!]{0,30}\b(?:should|will|would|is|are)\s+(?:be\s+)?(?:suffice|sufficient|enough|adequate)\b", re.I
)
# "regional Rajasthani spices" ties an ordinary ingredient to a place without evidence.
REGIONAL_RE = re.compile(r"\b(?:regional|local)\s+(?:[A-Z]\w+i\s+)(?=\w)|\bregional\s+(?=(?:spice|flavou?r|ingredient|recipe)s?\b)")
LEGAL_RE = re.compile(
    r"\b(?:FSSAI|FoSCoS|GST|Udyam|licen[cs]\w*|registration|register(?:ed|ing)?|permits?|permissions?|inspect\w*|legal\w*|mandatory)\b"
    r"|पंजीकर|लाइसेंस|रजिस्ट|निरीक्षण|अनुमति|कानूनी",
    re.I,
)
SPLIT_BUDGET_RE = re.compile(
    r"\b(?:allocat\w+|set aside|earmark|divide|split|portion|percentage|most|half|part)\b[^.?!]{0,60}\b(?:budget|money|funds)\b"
    r"|\bbudget\b[^.?!]{0,40}\b(?:allocat\w+|split|divided)\b|बजट[^।]{0,40}(?:हिस्सा|बाँट|बांट)",
    re.I,
)
SHELF_LIFE_RE = re.compile(
    r"(?:shelf[- ]life|best[- ]before|lasts?|keeps?|stay\w*|expir\w+|चलेगा|चलता|टिक)[^.?!।]{0,50}\d+\s*(?:[-–]\s*\d+\s*)?(?:days?|weeks?|months?|years?|दिन|हफ़्ते|महीने)"
    r"|\d+\s*(?:[-–]\s*\d+\s*)?(?:days?|weeks?|months?|years?|दिन|महीने)[^.?!।]{0,25}(?:shelf[- ]life|चलेगा|टिक)",
    re.I,
)
PROMISE_RE = re.compile(r"\bguarante\w+\b(?<!not guaranteed)|\bwill (?:definitely|surely|certainly)\b|पक्की (?:बिक्री|कमाई)", re.I)

_NUMBER_WORD = r"(?:two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|forty|fifty|hundred|a dozen|dozens?)"
_NUMBER = rf"(?:\d[\d,]*(?:\.\d+)?|\b{_NUMBER_WORD})"
COUNT_RE = re.compile(
    r"(?P<lead>\b(?:at least|at most|up to|around|about|approximately|roughly|maybe|only|minimum of)\s+|कम से कम\s+|लगभग\s+)?"
    rf"(?P<number>{_NUMBER}(?:\s*(?:-|–|—|to|or|से)\s*{_NUMBER})?)\s*\+?\s*"
    r"(?P<middle>(?:(?!(?:to|for|of|and|or|in|per|with)\b)[\w-]+\s+){0,3}?)"
    r"(?P<unit>jars?|bottles?|packets?|pouches|packs?|units?|pieces?|batch(?:es)?|orders?|sales|samples?|kgs?|kilograms?|kilos?|grams?|gm|ml|"
    r"lit(?:re|er)s?|customers?|buyers?|people|persons?|households?|families|friends|neighbou?rs|individuals|shops?|stores?|suppliers?|"
    r"जार|बोतल(?:ें|ों)?|पैकेट|बैच|किलो(?:ग्राम)?|ग्राम|लीटर|ऑर्डर|ग्राहक(?:ों)?|लोग(?:ों)?|परिवार(?:ों)?|इकाइयाँ|इकाइयों)(?![\w\u0900-\u097f])",
    re.I,
)
_PEOPLE_RE = re.compile(r"customer|buyer|people|person|household|famil|friend|neighbo|individual|ग्राहक|लोग|परिवार", re.I)
_MASS_RE = re.compile(r"kg|kilo|gram|gm|ml|lit|किलो|ग्राम|लीटर", re.I)
_TALK_RE = re.compile(r"\b(?:talk|speak|ask|interview\w*|conversation\w*|chat|feedback|survey)\b|बात|पूछ|राय", re.I)


class _Cleaner:
    """Checks one answer. It remembers what was already said so that nothing is repeated."""

    def __init__(self, founder_text: str, founder_resources: str, hindi: bool, food: bool):
        self.founder_text = founder_text
        self.resources = founder_resources.casefold()
        self.hindi, self.food = hindi, food
        self.language = "hi" if hindi else "en"
        self.numbers = set(re.findall(r"\d+(?:\.\d+)?", founder_text.replace(",", "")))
        self.people_suggested = False
        self.rules_in_plan = False

    def _count(self, match: re.Match[str], sentence: str) -> str:
        number, unit, middle = match.group("number"), match.group("unit"), match.group("middle") or ""
        digits = re.findall(r"\d+(?:\.\d+)?", number.replace(",", ""))
        stated = re.search(
            rf"(?<![\d,.]){re.escape(number)}\s*{re.escape(middle + unit)}", self.founder_text, re.I
        )
        if stated or digits == ["1"]:
            return match.group(0)
        if _PEOPLE_RE.search(unit) and _TALK_RE.search(sentence):
            if digits and max(map(float, digits)) <= 10 and not self.people_suggested:
                self.people_suggested = True
                kept = f"{number} {middle}{unit}"
                return f"{kept} (सिर्फ़ एक सुझाव)" if self.hindi else f"{kept} (only a suggestion)"
        if self.hindi:
            return f"{'थोड़ी मात्रा' if _MASS_RE.search(unit) else 'कुछ ' + middle + unit}"
        if _MASS_RE.search(unit):
            return "a small amount"
        plural = unit if re.search(r"(?:s|people)$", unit, re.I) else unit + ("es" if unit.lower() == "batch" else "s")
        return f"a few {middle}{plural}"

    def _resource_known(self, sentence: str) -> bool:
        found = FOUNDER_RESOURCE_RE.search(sentence)
        named = re.findall(_RESOURCE, found.group(0), re.I) if found else []
        return bool(named) and all(word.casefold().rstrip("s") in self.resources for word in named)

    def sentence(self, sentence: str, key: str) -> str:
        text = sentence.strip()
        if not text:
            return ""
        if LEGAL_RE.search(text):
            # Registration advice always uses the same careful wording.
            if key == "plan" and not self.rules_in_plan:
                self.rules_in_plan = True
                return CHECK_RULES[self.language, self.food]
            return ""
        asks = bool(HEDGE_RE.search(text))
        if re.search(r"\b(?:known|famous|renowned)\s+for\b|मशहूर|प्रसिद्ध", text, re.I) or (
            LOCAL_CLAIM_RE.search(text) and not asks
        ):
            return ""
        if (
            FOUNDER_RESOURCE_RE.search(text) and not self._resource_known(text)
            # "I am assuming you have a kitchen" is still an assumption about the founder.
            and not re.search(r"\?|\b(?:if|whether|check|list|what|which|needs?)\b|अगर|यदि|क्या|सूची|जाँच", text, re.I)
        ):
            return ""
        if READY_KITCHEN_RE.search(text):
            return ""
        text = REGIONAL_RE.sub("", text)
        if SPLIT_BUDGET_RE.search(text) or SHELF_LIFE_RE.search(text) or PROMISE_RE.search(text):
            return ""
        if any(number not in self.numbers for number in re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent|प्रतिशत)", text)):
            return ""
        text = re.sub(
            r"\b(finali[sz]e|perfect|use|follow|prepare)\s+your\s+((?:\w+\s+){0,3}?recipes?)\b",
            lambda m: f"{'Choose' if m.group(1)[0].isupper() else 'choose'} and test a {m.group(2).rstrip('s')}"
            if "recipe" not in self.resources else m.group(0),
            text, flags=re.I,
        )
        return COUNT_RE.sub(lambda match: self._count(match, text), text)

    def line(self, line: str, key: str) -> str:
        parts = re.match(r"(\s*(?:[*•-]\s+|\d{1,2}[.)]\s+)?)((?:\*\*[^*\n]+\*\*:?\s*)?)(.*)$", line)
        lead, label, rest = parts.groups()
        # "Confirmed" and "Assumption" belong in their own sections, not on advice.
        if re.match(r"\*\*\s*(?:confirmed|assumptions?|fact|action|पुष्ट|मान्यता|धारणा)\b", label, re.I):
            label = ""
        sentences = re.split(r"(?<=[.!?।])\s+", rest)
        body = " ".join(part for part in (self.sentence(item, key) for item in sentences) if part)
        if label and (LEGAL_RE.search(label) or LOCAL_CLAIM_RE.search(label)):
            label = ""
        if not re.sub(r"[\W_]+", "", body):
            # "**Storage**" without text says nothing; a label with its text below it is kept.
            return lead + label.strip() if label and not rest.strip() else ""
        return f"{lead}{label}{body}".rstrip()

    def block(self, text: str, key: str) -> str:
        kept = []
        for raw in text.split("\n"):
            line = self.line(raw, key) if raw.strip() else ""
            if line or (kept and kept[-1]):
                kept.append(line)
        # A label whose own lines were all removed goes too.
        lines = [line for index, line in enumerate(kept) if not (
            re.fullmatch(r"\s*(?:[*•-]\s+)?\*\*[^*]+\*\*:?\s*", line)
            and not next((item for item in kept[index + 1:] if item.strip()), "")
        )]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _sections_in(reply: str) -> dict[str, str]:
    """Split Gemma's answer at the headings it was asked to use."""
    found: dict[str, list[str]] = {}
    current = None
    for line in reply.split("\n"):
        heading = re.match(
            r"\s*(?=[#*\d])(?:#+\s*)?(?:\*\*)?\s*(?:\d{1,2}[.)]\s*)?(?:\*\*)?\s*(?P<title>[^*:\n]{3,60}?)\s*(?P<end>:\*\*|\*\*:?|:|$)\s*(?P<rest>.*)$",
            line,
        )
        key = None
        if heading and not re.match(r"\s*[*•-]\s", line):
            title = heading.group("title").strip()
            key = next((
                name for name, pattern in _HEADING.items()
                if name not in found and pattern.match(title)
            ), None)
        if key:
            current = key
            found[key] = [heading.group("rest")]
        elif current:
            found[current].append(line)
    return {key: "\n".join(lines).strip() for key, lines in found.items()}


WEEK_RE = re.compile(
    r"^\s*(?:[*•-]\s+|#+\s*)?(?:\*\*)?(?:\d{1,2}[.)]\s*)?(?:\*\*)?\s*(?:Week|सप्ताह|हफ़्ता|हफ्ता)\s*(?P<first>\d)"
    r"(?P<range>\s*(?:-|–|to|and|&|से)\s*\d)?[^:\n*]{0,40}(?:\*\*)?:?(?:\*\*)?\s*(?P<rest>.*)$",
    re.I,
)


def _four_weeks(text: str, hindi: bool, food: bool) -> str:
    """Always Week 1, 2, 3 and 4, each on its own line."""
    weeks: dict[int, list[str]] = {}
    current = None
    for line in text.split("\n"):
        start = WEEK_RE.match(line)
        if start:
            # "Week 1-2" does not say what to do in each week.
            current = None if start.group("range") else int(start.group("first"))
            if current:
                weeks[current] = [start.group("rest")]
        elif current:
            weeks[current].append(re.sub(r"^\s*(?:[*•-]|\d{1,2}[.)])\s+", "", line))
    defaults = _weeks(hindi, food)
    label = "सप्ताह" if hindi else "Week"
    lines = []
    for number, default in defaults.items():
        parts = [part.strip() for part in weeks.get(number, []) if part.strip()]
        parts = [part if re.search(r"[.!?।:]$", part) else part + ("।" if hindi else ".") for part in parts]
        lines.append(f"**{label} {number}:** {' '.join(parts) or default}")
    check = CHECK_RULES["hi" if hindi else "en", food]
    if not any(check in line for line in lines):
        # The rules are checked at the start, well before anything is sold.
        lines[0] += f" {check}"
    return "\n\n".join(lines)


def finish_assessment(
    reply: str,
    founder_text: str,
    profile: dict[str, Any] | None,
    language: str | None,
    food: bool,
) -> str:
    """Check Gemma's assessment and return it as numbered sections with a four-week plan."""
    hindi = language == "hi"
    code = "hi" if hindi else "en"
    profile = profile or {}
    resources = " ".join([
        *(str(profile.get(key) or "") for key in ("skills", "equipment", "experience")),
        *re.findall(r"\b(?:I|we)\s+(?:already\s+)?(?:have|own|know)\b[^.?!\n]*|मेरे पास[^।?\n]*", founder_text, re.I),
    ])
    cleaner = _Cleaner(founder_text, resources, hindi, food)
    sections = _sections_in(reply)
    if len(sections) < 5:
        # Gemma ignored the headings: keep its checked text and add what must not be missing.
        text = cleaner.block(reply, "")
        return "\n\n".join(part for part in (text, COST_NOTE[code], COMPLIANCE[code, food]) if part)
    parts = []
    number = 0
    for key, *_ in SECTIONS:
        body = cleaner.block(sections.get(key, ""), key)
        if key == "told":
            if not body:
                continue
        elif key == "plan":
            body = _four_weeks(body, hindi, food)
        elif key == "rules":
            body = f"{body or SAFE_WORK[code, food]}\n\n{COMPLIANCE[code, food]}"
        else:
            body = body or FALLBACK[code].get(key, "")
            if key == "customers":
                body = f"{CUSTOMER_NOTE[code]}\n\n{body}"
            elif key == "costs":
                body = f"{body}\n\n{COST_NOTE[code]}".strip()
            elif key == "questions":
                asked = re.findall(r"[^.?!।\n]+\?", re.sub(r"(?m)^\s*(?:[*•-]|\d+[.)])\s+", "", body))
                body = "\n".join(item.strip() for item in asked[:2]) or FALLBACK[code][key]
        title = _heading(key, hindi, food)
        if key == "customers":
            parts.append(ADVICE_NOTE[code])
        if key in NUMBERED:
            number += 1
            title = f"{number}. {title}"
        parts.append(f"**{title}**\n\n{body}")
    return "\n\n".join(parts)
