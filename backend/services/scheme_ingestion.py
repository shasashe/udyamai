"""Page-aware ingestion and local hybrid retrieval for central scheme PDFs."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf as fitz
import requests


ROOT = Path(__file__).resolve().parents[2]
SCHEME_ROOT = ROOT / "data" / "Schemes" / "Central"
RAW_DIR = SCHEME_ROOT / "raw"
CHROMA_DIR = SCHEME_ROOT / "ChromaDB"
MANIFEST_PATH = SCHEME_ROOT / "schemes.sqlite3"
REPORT_PATH = SCHEME_ROOT / "ingestion_report.json"
COLLECTION_NAME = "central_government_schemes_v2"
COLLECTION_VERSION = "2"
DOCUMENT_EXTRACTOR_VERSION = "6"
EMBEDDING_MODEL = "bge-m3:latest"
OLLAMA_EMBED_URL = "http://127.0.0.1:11434/api/embed"
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
CHUNK_CHARS = 3200
CHUNK_OVERLAP = 400
EMBED_BATCH_SIZE = 24

SCHEME_TERMS = (
    "Credit Guarantee Scheme for Micro and Small Enterprises",
    "Credit Guarantee Fund Scheme for Micro and Small Enterprises",
    "Pradhan Mantri Formalisation of Micro Food Processing Enterprises (PMFME) Scheme",
    "PM Formalisation of Micro Food Processing Enterprises Scheme",
    "Startup India Seed Fund Scheme (SISFS)",
    "Startup India Seed Fund Scheme",
    "Prime Minister Employment Generation Programme",
    "Pradhan Mantri Mudra Yojana (PMMY)",
    "Pradhan Mantri MUDRA Yojana",
    "Credit Guarantee Scheme for Startups (CGSS)",
    "Stand-Up India Scheme",
    "Scheme of Fund for Regeneration of Traditional Industries",
    "Interest Subsidy Scheme",
    "Schemes for MSMEs",
    "Playbook of Government Schemes and Initiatives for Startups",
)

DATE_RE = re.compile(
    r"\b(?:published|publication date|last updated|updated on|as on|dated)"
    r"\s*[:\-]?\s*((?:\d{1,2}[/-])?\d{1,2}[/-]\d{2,4}|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},?\s+\d{4}|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{4}|\d{4}-\d{2})\b",
    re.IGNORECASE,
)
SCHEME_HEADING_RE = re.compile(
    r"\b(?:scheme|yojana|programme|program|mission|fund)\b", re.IGNORECASE
)
HEADING_STOPWORDS = {
    "a", "an", "and", "any", "by", "for", "from", "in", "of", "on", "or",
    "shall", "such", "the", "this", "under", "with", "which", "who",
}
BILINGUAL_TERMS = (
    ("पात्रता", "eligibility"),
    ("योग्यता", "eligibility"),
    ("खाद्य प्रसंस्करण", "food processing"),
    ("सूक्ष्म उद्यम", "micro enterprise"),
    ("सूक्ष्म उद्यमों", "micro enterprises"),
    ("अनुदान", "grant"),
    ("सब्सिडी", "subsidy"),
    ("ऋण", "loan"),
    ("क्रेडिट गारंटी", "credit guarantee"),
    ("योजना", "scheme"),
    ("लाभ", "benefit"),
    ("दस्तावेज", "documents"),
    ("दस्तावेज़", "documents"),
    ("आवेदन", "application"),
    ("महिला उद्यमी", "women entrepreneur"),
    ("पीएमएफएमई", "PMFME"),
    ("सीजीटीएमएसई", "CGTMSE"),
)


def _connect() -> sqlite3.Connection:
    SCHEME_ROOT.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(MANIFEST_PATH)
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS scheme_documents (
            source_document TEXT PRIMARY KEY,
            sha256 TEXT NOT NULL,
            page_count INTEGER NOT NULL,
            chunk_count INTEGER NOT NULL,
            indexed_at TEXT NOT NULL,
            metadata_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS scheme_chunks (
            chunk_id TEXT PRIMARY KEY,
            source_document TEXT NOT NULL,
            document_sha256 TEXT NOT NULL,
            page_number INTEGER NOT NULL,
            scheme_id TEXT,
            scheme_name TEXT NOT NULL,
            section_heading TEXT,
            content TEXT NOT NULL,
            metadata_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_scheme_chunks_source
            ON scheme_chunks(source_document, document_sha256);
        CREATE TABLE IF NOT EXISTS scheme_metadata (
            scheme_id TEXT PRIMARY KEY,
            scheme_name TEXT NOT NULL,
            ministry TEXT,
            implementing_agency TEXT,
            target_beneficiaries TEXT,
            applicable_industries TEXT,
            target_business_stage TEXT,
            eligibility_conditions TEXT,
            exclusions TEXT,
            assistance_type TEXT,
            benefit_details TEXT,
            required_documents TEXT,
            application_process TEXT,
            application_url TEXT,
            official_source_url TEXT,
            document_publication_date TEXT,
            validity_start TEXT,
            validity_end TEXT,
            application_status TEXT NOT NULL,
            last_verified_date TEXT,
            source_document TEXT NOT NULL,
            source_page_numbers TEXT NOT NULL
        );
        """
    )
    return connection


def _ollama_model_info(model_name: str = EMBEDDING_MODEL) -> dict[str, str] | None:
    response = requests.get(OLLAMA_TAGS_URL, timeout=10)
    response.raise_for_status()
    for model in response.json().get("models", []):
        if not isinstance(model, dict):
            continue
        if model.get("name") == model_name:
            return {
                "name": str(model["name"]),
                "digest": str(model.get("digest") or ""),
            }
    return None


def _ollama_model_available(model_name: str = EMBEDDING_MODEL) -> bool:
    return _ollama_model_info(model_name) is not None


def embed_texts(
    texts: list[str],
    model_name: str = EMBEDDING_MODEL,
    expected_digest: str | None = None,
) -> list[list[float]]:
    if not texts:
        return []
    model_info = _ollama_model_info(model_name)
    if not model_info:
        raise RuntimeError(
            f"Ollama embedding model {model_name!r} is not installed."
        )
    if expected_digest and model_info["digest"] != expected_digest:
        raise RuntimeError(
            "The Ollama embedding model digest changed. Re-index into a new "
            "Chroma collection instead of mixing vectors."
        )
    try:
        response = requests.post(
            OLLAMA_EMBED_URL,
            json={"model": model_name, "input": texts},
            timeout=180,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        raise RuntimeError(f"Ollama embedding request failed: {error}") from error

    vectors = response.json().get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise RuntimeError("Ollama returned an invalid embedding batch.")

    dimensions: set[int] = set()
    result: list[list[float]] = []
    for vector in vectors:
        if not isinstance(vector, list) or not vector:
            raise RuntimeError("Ollama returned an empty embedding.")
        values = [float(value) for value in vector]
        if not all(math.isfinite(value) for value in values):
            raise RuntimeError("Ollama returned non-finite embedding values.")
        dimensions.add(len(values))
        result.append(values)
    if len(dimensions) != 1:
        raise RuntimeError("Ollama returned embeddings with inconsistent dimensions.")
    if dimensions != {1024}:
        raise RuntimeError(
            f"Expected 1024-dimensional BGE-M3 vectors, received {next(iter(dimensions))}."
        )
    return result


class OllamaEmbeddingFunction:
    """Chroma embedding function that delegates consistently to local Ollama."""

    def __init__(
        self,
        model_name: str = EMBEDDING_MODEL,
        expected_digest: str | None = None,
    ):
        self.model_name = model_name
        self.expected_digest = expected_digest

    def __call__(self, input: list[str]) -> list[list[float]]:
        return embed_texts(input, self.model_name, self.expected_digest)

    @staticmethod
    def name() -> str:
        return "udyamai-ollama-bge-m3"

    def get_config(self) -> dict[str, str]:
        return {
            "model_name": self.model_name,
            "expected_digest": self.expected_digest or "",
        }

    @staticmethod
    def build_from_config(config: dict[str, str]) -> "OllamaEmbeddingFunction":
        return OllamaEmbeddingFunction(
            config["model_name"],
            config.get("expected_digest") or None,
        )


def _get_collection():
    try:
        import chromadb
    except ImportError as error:
        raise RuntimeError(
            "ChromaDB is not installed. Install backend/requirements.txt with a "
            "Python runtime supported by its onnxruntime dependency."
        ) from error

    model_info = _ollama_model_info()
    if not model_info or not model_info["digest"]:
        raise RuntimeError(
            f"Ollama embedding model {EMBEDDING_MODEL!r} is unavailable or has no digest."
        )
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    expected_metadata = {
        "collection_version": COLLECTION_VERSION,
        "embedding_model": EMBEDDING_MODEL,
        "embedding_model_digest": model_info["digest"],
        "embedding_dimension": 1024,
        "hnsw:space": "cosine",
    }
    existing = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata=expected_metadata,
        embedding_function=OllamaEmbeddingFunction(
            EMBEDDING_MODEL,
            model_info["digest"],
        ),
    )
    actual = existing.metadata or {}
    for key in (
        "collection_version", "embedding_model", "embedding_model_digest",
        "embedding_dimension", "hnsw:space",
    ):
        if actual.get(key) != expected_metadata[key]:
            raise RuntimeError(
                f"Chroma collection configuration mismatch for {key}; "
                "re-index into a new version instead of mixing embeddings."
            )
    return existing


def _normalize_heading(line: str) -> str | None:
    candidate = line.strip()
    if not candidate or len(candidate) > 140 or len(candidate) < 4:
        return None
    if candidate.isupper() or SCHEME_HEADING_RE.search(candidate):
        return candidate
    if re.match(r"^\d+(?:\.\d+)*[\).]?\s", candidate):
        return candidate
    return None


def _split_page(text: str, page_number: int) -> list[tuple[str, str | None]]:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if not paragraphs:
        paragraphs = [line.strip() for line in text.splitlines() if line.strip()]

    result: list[tuple[str, str | None]] = []
    current: list[str] = []
    current_chars = 0
    heading: str | None = None

    def emit() -> None:
        nonlocal current, current_chars
        if not current:
            return
        body = "\n\n".join(current).strip()
        prefix = f"Section: {heading}\n" if heading else ""
        result.append((f"{prefix}Page {page_number}\n{body}", heading))
        tail = body[-CHUNK_OVERLAP:]
        current = [tail] if tail else []
        current_chars = len(tail)

    for paragraph in paragraphs:
        next_heading = _normalize_heading(paragraph) if "\n" not in paragraph else None
        if next_heading:
            if current:
                emit()
                current = []
                current_chars = 0
            heading = next_heading
        if len(paragraph) > CHUNK_CHARS:
            emit()
            start = 0
            while start < len(paragraph):
                end = min(start + CHUNK_CHARS, len(paragraph))
                part = paragraph[start:end]
                prefix = f"Section: {heading}\n" if heading else ""
                result.append((f"{prefix}Page {page_number}\n{part}", heading))
                if end >= len(paragraph):
                    break
                start = max(start + 1, end - CHUNK_OVERLAP)
            current = []
            current_chars = 0
            continue
        if current and current_chars + len(paragraph) > CHUNK_CHARS:
            emit()
        current.append(paragraph)
        current_chars += len(paragraph)

    if current:
        body = "\n\n".join(current).strip()
        if body:
            prefix = f"Section: {heading}\n" if heading else ""
            result.append((f"{prefix}Page {page_number}\n{body}", heading))
    return result


def _date_from_text(text: str) -> str | None:
    match = DATE_RE.search(text[:16000])
    if match:
        value = match.group(1).strip()
        numeric_parts = re.split(r"[/-]", value)
        if len(numeric_parts) == 3 and all(part.isdigit() for part in numeric_parts):
            day, month, _year = (int(part) for part in numeric_parts)
            if not (1 <= day <= 31 and 1 <= month <= 12):
                return None
        return value
    month_year = re.search(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+\d{4}\b",
        text[:16000],
        re.IGNORECASE,
    )
    return month_year.group(0) if month_year else None


def _extract_ministries(text: str) -> list[str]:
    ministries = []
    acronyms = {"CGTMSE", "DPIIT", "KVIC", "MSME", "SIDBI"}
    for line in text.splitlines():
        match = re.search(
            r"\bMinistry of\s+([A-Za-z][A-Za-z&,\- ]{1,90})",
            line,
            re.IGNORECASE,
        )
        if match:
            words = match.group(1).split(" (", 1)[0].strip(" .").split()
            normalized = []
            for index, word in enumerate(words):
                clean = word.strip(",")
                if clean.casefold() == "mofpi":
                    clean = "MoFPI"
                elif clean.upper() in acronyms:
                    clean = clean.upper()
                elif index and clean.casefold() in {"and", "of", "for", "the"}:
                    clean = clean.casefold()
                else:
                    clean = clean.capitalize()
                normalized.append(clean + ("," if word.endswith(",") else ""))
            ministry = "Ministry of " + " ".join(normalized)
            if ministry not in ministries:
                ministries.append(ministry)
    return ministries


def _canonical_scheme_name(name: str) -> str:
    normalized = re.sub(r"\s+", " ", name).casefold()
    if "pmfme" in normalized or (
        "micro food processing" in normalized and "scheme" in normalized
    ):
        return "Pradhan Mantri Formalisation of Micro Food Processing Enterprises (PMFME) Scheme"
    if "sisfs" in normalized or "startup india seed fund" in normalized:
        return "Startup India Seed Fund Scheme (SISFS)"
    if "pmmy" in normalized or ("mudra" in normalized and "yojana" in normalized):
        return "Pradhan Mantri Mudra Yojana (PMMY)"
    if "cgss" in normalized or (
        "credit guarantee scheme" in normalized and "startup" in normalized
    ):
        return "Credit Guarantee Scheme for Startups (CGSS)"
    if "cgtmse" in normalized or (
        "credit guarantee" in normalized
        and "micro" in normalized
        and "small" in normalized
    ):
        return "Credit Guarantee Fund Scheme for Micro and Small Enterprises"
    return name


def _scheme_name_matches(
    name: str,
    page_text: str,
    source_document: str = "",
) -> bool:
    normalized_page = re.sub(r"\s+", " ", page_text).casefold()
    canonical = _canonical_scheme_name(name)
    if canonical.startswith("Pradhan Mantri Formalisation"):
        variants = (
            "Pradhan Mantri Formalisation of Micro Food Processing Enterprises (PMFME) Scheme",
            "Pradhan Mantri Formalisation of Micro Food Processing Enterprises Scheme",
            "PM Formalisation of Micro Food Processing Enterprises Scheme",
            "PM FME Scheme",
            "PMFME Scheme",
            "PMFME",
        )
    elif canonical.startswith("Startup India Seed Fund"):
        variants = ("Startup India Seed Fund Scheme (SISFS)", "Startup India Seed Fund Scheme")
    elif canonical.startswith("Pradhan Mantri Mudra"):
        variants = ("Pradhan Mantri Mudra Yojana (PMMY)", "Pradhan Mantri Mudra Yojana")
    elif canonical.startswith("Credit Guarantee Scheme for Startups"):
        variants = ("Credit Guarantee Scheme for Startups (CGSS)", "Credit Guarantee Scheme for Startups")
    elif canonical.startswith("Credit Guarantee Fund Scheme for Micro and Small"):
        variants = (
            "Credit Guarantee Fund Scheme for Micro and Small Enterprises",
            "Credit Guarantee Scheme for Micro and Small Enterprises",
            "Credit Guarantee Scheme for Micro & Small Enterprises",
            "Credit Guarantee Scheme of CGTMSE",
            "CGTMSE",
        )
    elif canonical == "Interest Subsidy Scheme":
        variants = ("Interest Subsidy Scheme", "Interest Sutrsidy Scheme", "interest subsicly scheme")
    else:
        variants = (name,)
    found = any(
        re.sub(r"\s+", " ", variant).casefold() in normalized_page
        for variant in variants
    )
    if (
        not found
        and canonical == "Interest Subsidy Scheme"
        and "khadi_village" in source_document.casefold()
    ):
        return "interest" in normalized_page and "scheme" in normalized_page
    return found


def _document_metadata(filename: str, pages: list[str]) -> dict[str, Any]:
    first_text = "\n".join(pages[:5])
    combined = "\n".join(pages)
    normalize_space = lambda text: re.sub(r"\s+", " ", text).casefold()
    lower = normalize_space(combined)

    matching_terms = [
        term for term in SCHEME_TERMS
        if normalize_space(term) in lower
    ]
    if "pmfme" in filename.casefold():
        matching_terms.append(
            "Pradhan Mantri Formalisation of Micro Food Processing Enterprises (PMFME) Scheme"
        )
    if "cgtmse" in lower:
        matching_terms.append(
            "Credit Guarantee Fund Scheme for Micro and Small Enterprises"
        )
    if "khadi_village" in filename.casefold():
        matching_terms.append("Interest Subsidy Scheme")
    title_match = re.search(
        r"(?im)^\s*(?:title\s*:\s*)?(.{8,140}\b(?:scheme|playbook|schemes|programme|program)\b.{0,60})\s*$",
        first_text,
    )
    extracted_title = title_match.group(1).strip() if title_match else ""
    if extracted_title and (
        re.search(r"\b(?:this|shall|would|is a|are|should)\b", extracted_title, re.I)
        or extracted_title.endswith((".", ",", ";", ":"))
    ):
        extracted_title = ""
    if "playbook of government schemes and initiatives for startups" in lower:
        extracted_title = "Playbook of Government Schemes and Initiatives for Startups"
    elif "schemes for msmes" in lower:
        extracted_title = "Schemes for MSMEs"
    title = extracted_title or Path(filename).stem.replace("_", " ")
    ministries = _extract_ministries(first_text)
    ministry = ministries[0] if len(ministries) == 1 else None
    publication_date = _date_from_text(first_text)

    candidates: list[str] = []
    for line in combined.splitlines():
        normalized = re.sub(r"\s+", " ", line).strip(" \t:.-")
        words = re.findall(r"[A-Za-z][A-Za-z'-]*", normalized)
        lower_words = [word.casefold() for word in words]
        title_case_words = [
            word for word in words if word.casefold() not in HEADING_STOPWORDS
        ]
        title_case_ratio = (
            sum(word[0].isupper() for word in title_case_words) / len(title_case_words)
            if title_case_words else 0
        )
        if (
            7 <= len(normalized) <= 105
            and 3 <= len(words) <= 13
            and SCHEME_HEADING_RE.search(normalized)
            and title_case_ratio >= 0.75
            and not normalized.endswith((".", ",", ";", ":"))
            and words
            and words[0].casefold() not in HEADING_STOPWORDS
            and not any(token in lower_words for token in (
                "means", "shall", "would", "should", "eligible", "eligibility",
                "trust", "procedure", "scope", "extent", "contents", "invests",
                "establishing", "provides", "helps", "proposed", "undertaking",
            ))
            and not lower_words[-1] in {"of", "for", "and", "from", "to", "by", "or", "with"}
            and "decision tree" not in normalized.casefold()
            and "find your scheme" not in normalized.casefold()
            and not normalized.lower().startswith(("source:", "note:", "for more"))
        ):
            candidates.append(normalized)
    scheme_names = []
    seen_names = set()
    for candidate in [_canonical_scheme_name(item) for item in [*matching_terms, *candidates]]:
        key = candidate.casefold()
        if key not in seen_names:
            seen_names.add(key)
            scheme_names.append(candidate)
    if not scheme_names:
        scheme_names = [title]

    records: list[dict[str, Any]] = []
    for name in scheme_names:
        lower_name = name.casefold()
        pages_for_scheme = [
            index + 1
            for index, content in enumerate(pages)
            if _scheme_name_matches(name, content, filename)
        ]
        if (
            "cgtmse" in filename.casefold()
            and name.startswith("Credit Guarantee Fund Scheme for Micro and Small")
        ) or (
            "pmfme" in filename.casefold()
            and name.startswith("Pradhan Mantri Formalisation")
        ) or (
            "khadi_village" in filename.casefold()
            and name == "Interest Subsidy Scheme"
        ):
            pages_for_scheme = list(range(1, len(pages) + 1))
        if not pages_for_scheme and name == title:
            pages_for_scheme = [1]
        scheme_id = hashlib.sha256(
            f"{filename}\0{name}".encode("utf-8")
        ).hexdigest()[:20]

        local_ministries = []
        for page_number in pages_for_scheme:
            page = pages[page_number - 1]
            local_ministries.extend(_extract_ministries(page))
        local_ministries = list(dict.fromkeys(local_ministries))
        record_ministry = (
            local_ministries[0] if len(local_ministries) == 1 else ministry
        )
        is_historical_reference = (
            (
                "khadi_village" in filename.casefold()
                and "1977" in combined
            )
        ) or (
            "pmfme" in filename.casefold()
            and ("2020-21" in combined or "2024-25" in combined)
        ) or (
            "cgfsi" in lower_name
        )
        records.append({
            "scheme_id": scheme_id,
            "scheme_name": name,
            "ministry": record_ministry,
            "implementing_agency": None,
            "target_beneficiaries": None,
            "applicable_industries": None,
            "target_business_stage": None,
            "eligibility_conditions": None,
            "exclusions": None,
            "assistance_type": None,
            "benefit_details": None,
            "required_documents": None,
            "application_process": None,
            "application_url": None,
            "official_source_url": None,
            "document_publication_date": publication_date,
            "validity_start": None,
            "validity_end": None,
            "application_status": (
                "historical_reference" if is_historical_reference else "status_under_review"
            ),
            "last_verified_date": None,
            "source_document": filename,
            "source_page_numbers": sorted(set(pages_for_scheme)),
        })

    return {
        "document_title": title,
        "ministry": ministry,
        "document_publication_date": publication_date,
        "extractor_version": DOCUMENT_EXTRACTOR_VERSION,
        "scheme_records": records,
    }


def _available_ocr_languages() -> list[str]:
    try:
        result = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except FileNotFoundError:
        return []
    if result.returncode != 0:
        return []
    return sorted({
        line.strip()
        for line in result.stdout.splitlines()[1:]
        if line.strip()
    })


def _page_text(
    document: fitz.Document,
    page_index: int,
    report: dict[str, Any],
    ocr_language: str,
) -> str:
    page = document.load_page(page_index)
    text = page.get_text("text").strip()
    if text:
        return text

    page_number = page_index + 1
    report["ocr_required_pages"].append(page_number)
    ocr_error: Exception
    try:
        text_page = page.get_textpage_ocr(language=ocr_language, dpi=180, full=True)
        text = text_page.extractText().strip()
        if text:
            report["ocr_processed_pages"].append(page_number)
            return text
        ocr_error = RuntimeError(f"OCR with {ocr_language} returned no text.")
    except (RuntimeError, ValueError, OSError) as error:
        ocr_error = error
    if ocr_language != "eng":
        try:
            text = page.get_textpage_ocr(language="eng", dpi=180, full=True).extractText().strip()
            if text:
                report.setdefault("ocr_fallback_pages", []).append({
                    "page": page_number,
                    "language": "eng",
                    "reason": str(ocr_error),
                })
                report["ocr_processed_pages"].append(page_number)
                return text
            report["ocr_failed_pages"].append({
                "page": page_number,
                "reason": f"{ocr_language} OCR: {ocr_error}; English OCR returned no text.",
            })
        except (RuntimeError, ValueError, OSError) as english_error:
            report["ocr_failed_pages"].append({
                "page": page_number,
                "reason": f"{ocr_language} OCR: {ocr_error}; English OCR: {english_error}",
            })
        return ""
    report["ocr_failed_pages"].append({
        "page": page_number,
        "reason": str(ocr_error),
    })
    return ""


def _upsert_scheme_records(
    connection: sqlite3.Connection,
    records: list[dict[str, Any]],
) -> None:
    columns = [
        "scheme_id", "scheme_name", "ministry", "implementing_agency",
        "target_beneficiaries", "applicable_industries", "target_business_stage",
        "eligibility_conditions", "exclusions", "assistance_type", "benefit_details",
        "required_documents", "application_process", "application_url",
        "official_source_url", "document_publication_date", "validity_start",
        "validity_end", "application_status", "last_verified_date",
        "source_document", "source_page_numbers",
    ]
    for record in records:
        values = dict(record)
        values["source_page_numbers"] = json.dumps(values["source_page_numbers"])
        for key in columns:
            if key in {
                "target_beneficiaries", "applicable_industries", "target_business_stage",
                "eligibility_conditions", "exclusions", "assistance_type",
                "benefit_details", "required_documents", "application_process",
            } and values[key] is not None:
                values[key] = json.dumps(values[key], ensure_ascii=False)
        placeholders = ",".join("?" for _ in columns)
        updates = ",".join(
            f"{column}=excluded.{column}" for column in columns if column != "scheme_id"
        )
        connection.execute(
            f"INSERT INTO scheme_metadata ({','.join(columns)}) "
            f"VALUES ({placeholders}) ON CONFLICT(scheme_id) DO UPDATE SET {updates}",
            [values[column] for column in columns],
        )


def ingest_documents() -> dict[str, Any]:
    """Extract, audit, chunk, and safely index all PDFs in the central raw folder."""
    if not RAW_DIR.is_dir():
        raise FileNotFoundError(f"Scheme PDF folder not found: {RAW_DIR}")
    if not _ollama_model_available():
        raise RuntimeError(
            f"Ollama embedding model {EMBEDDING_MODEL!r} is not installed. "
            "Run `ollama pull bge-m3` before indexing."
        )
    collection = _get_collection()
    connection = _connect()
    ocr_languages = _available_ocr_languages()
    ocr_language = (
        "eng+hin" if {"eng", "hin"}.issubset(ocr_languages) else "eng"
    )

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "collection": COLLECTION_NAME,
        "collection_version": COLLECTION_VERSION,
        "embedding_model": EMBEDDING_MODEL,
        "embedding_model_digest": collection.metadata["embedding_model_digest"],
        "embedding_dimension": 1024,
        "document_extractor_version": DOCUMENT_EXTRACTOR_VERSION,
        "ocr_languages_available": ocr_languages,
        "ocr_language_selected": ocr_language,
        "chunk_target_tokens": "approximately 800 (3200 characters)",
        "chunk_overlap_characters": CHUNK_OVERLAP,
        "processed_documents": [],
        "failed_documents": [],
        "empty_documents": [],
        "duplicate_documents": [],
        "ocr_required_documents": [],
        "ocr_required_pages": [],
        "ocr_processed_pages": [],
        "ocr_fallback_pages": [],
        "ocr_failed_pages": [],
        "missing_pages": [],
        "scheme_information_extracted": [],
    }
    seen_hashes: dict[str, str] = {}
    pdf_paths = sorted(RAW_DIR.glob("*.pdf"), key=lambda path: path.name.casefold())

    try:
        for pdf_path in pdf_paths:
            filename = pdf_path.name
            file_hash = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
            if file_hash in seen_hashes:
                report["duplicate_documents"].append({
                    "document": filename,
                    "duplicate_of": seen_hashes[file_hash],
                    "sha256": file_hash,
                })
                continue
            seen_hashes[file_hash] = filename

            existing = connection.execute(
                "SELECT sha256, metadata_json FROM scheme_documents WHERE source_document = ?",
                (filename,),
            ).fetchone()
            existing_metadata = (
                json.loads(existing["metadata_json"]) if existing else {}
            )
            if (
                existing
                and existing["sha256"] == file_hash
                and existing_metadata.get("extractor_version") == DOCUMENT_EXTRACTOR_VERSION
            ):
                report["processed_documents"].append({
                    "document": filename,
                    "status": "unchanged",
                    "sha256": file_hash,
                })
                continue

            try:
                document = fitz.open(pdf_path)
            except (fitz.FileDataError, RuntimeError, OSError) as error:
                report["failed_documents"].append({
                    "document": filename,
                    "reason": str(error),
                })
                continue

            page_texts: list[str] = []
            document_report_start = len(report["ocr_required_pages"])
            try:
                for page_index in range(document.page_count):
                    page_texts.append(_page_text(
                        document, page_index, report, ocr_language
                    ))
            finally:
                document.close()

            if len(report["ocr_required_pages"]) > document_report_start:
                report["ocr_required_documents"].append(filename)
            if not any(page_texts):
                report["empty_documents"].append({
                    "document": filename,
                    "page_count": len(page_texts),
                })
                report["missing_pages"].append({
                    "document": filename,
                    "pages": list(range(1, len(page_texts) + 1)),
                })
                continue

            empty_pages = [index + 1 for index, text in enumerate(page_texts) if not text]
            if empty_pages:
                report["missing_pages"].append({
                    "document": filename,
                    "pages": empty_pages,
                })

            facts = _document_metadata(filename, page_texts)
            facts["embedding_model_digest"] = collection.metadata["embedding_model_digest"]
            primary_scheme = facts["scheme_records"][0]
            chunks: list[dict[str, Any]] = []
            for page_number, text in enumerate(page_texts, start=1):
                page_matches = [
                    record
                    for record in facts["scheme_records"]
                    if page_number in record["source_page_numbers"]
                    and _scheme_name_matches(record["scheme_name"], text, filename)
                ]
                page_scheme = (
                    max(page_matches, key=lambda record: len(record["scheme_name"]))
                    if page_matches else primary_scheme
                )
                for chunk_index, (content, heading) in enumerate(_split_page(text, page_number)):
                    chunk_id = hashlib.sha256(
                        f"{file_hash}\0{page_number}\0{chunk_index}\0{content}".encode("utf-8")
                    ).hexdigest()
                    chunks.append({
                        "id": chunk_id,
                        "content": content,
                        "metadata": {
                            "source_document": filename,
                            "document_sha256": file_hash,
                            "page_number": page_number,
                            "scheme_id": page_scheme["scheme_id"],
                            "scheme_name": page_scheme["scheme_name"],
                            "ministry": page_scheme["ministry"] or "",
                            "section_heading": heading or "",
                        },
                    })

            if not chunks:
                report["empty_documents"].append({
                    "document": filename,
                    "page_count": len(page_texts),
                })
                continue

            try:
                for start in range(0, len(chunks), EMBED_BATCH_SIZE):
                    batch = chunks[start:start + EMBED_BATCH_SIZE]
                    embeddings = embed_texts(
                        [item["content"] for item in batch],
                        expected_digest=collection.metadata["embedding_model_digest"],
                    )
                    if any(len(vector) != 1024 for vector in embeddings):
                        raise RuntimeError(
                            "BGE-M3 embedding dimension changed; refusing to mix vectors."
                        )
                    collection.upsert(
                        ids=[item["id"] for item in batch],
                        documents=[item["content"] for item in batch],
                        metadatas=[item["metadata"] for item in batch],
                        embeddings=embeddings,
                    )
            except (RuntimeError, requests.RequestException, ValueError) as error:
                report["failed_documents"].append({
                    "document": filename,
                    "reason": str(error),
                })
                continue

            try:
                connection.execute("BEGIN")
                connection.execute(
                    "DELETE FROM scheme_chunks WHERE source_document = ?",
                    (filename,),
                )
                connection.execute(
                    "DELETE FROM scheme_metadata WHERE source_document = ?",
                    (filename,),
                )
                connection.executemany(
                    """
                    INSERT INTO scheme_chunks (
                        chunk_id, source_document, document_sha256, page_number,
                        scheme_id, scheme_name, section_heading, content, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            item["id"], filename, file_hash, item["metadata"]["page_number"],
                            item["metadata"]["scheme_id"], item["metadata"]["scheme_name"],
                            item["metadata"]["section_heading"], item["content"],
                            json.dumps(item["metadata"], ensure_ascii=False),
                        )
                        for item in chunks
                    ],
                )
                _upsert_scheme_records(connection, facts["scheme_records"])
                connection.execute(
                    """
                    INSERT INTO scheme_documents (
                        source_document, sha256, page_count, chunk_count, indexed_at, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_document) DO UPDATE SET
                        sha256=excluded.sha256, page_count=excluded.page_count,
                        chunk_count=excluded.chunk_count, indexed_at=excluded.indexed_at,
                        metadata_json=excluded.metadata_json
                    """,
                    (
                        filename, file_hash, len(page_texts), len(chunks),
                        datetime.now(timezone.utc).isoformat(),
                        json.dumps(facts, ensure_ascii=False),
                    ),
                )
                connection.commit()
            except sqlite3.Error:
                connection.rollback()
                raise

            prior = collection.get(
                where={"source_document": filename},
                include=["metadatas"],
            )
            old_ids = [
                chunk_id
                for chunk_id, metadata in zip(prior.get("ids", []), prior.get("metadatas", []))
                if metadata and metadata.get("document_sha256") != file_hash
            ]
            if old_ids:
                collection.delete(ids=old_ids)

            report["processed_documents"].append({
                "document": filename,
                "status": "indexed",
                "sha256": file_hash,
                "page_count": len(page_texts),
                "chunk_count": len(chunks),
                "empty_pages": empty_pages,
                "scheme_names": [record["scheme_name"] for record in facts["scheme_records"]],
                "ministry": facts["ministry"],
                "publication_date": facts["document_publication_date"],
            })
            report["scheme_information_extracted"].extend([
                {
                    "scheme_id": record["scheme_id"],
                    "scheme_name": record["scheme_name"],
                    "ministry": record["ministry"],
                    "status": record["application_status"],
                    "source_document": filename,
                    "source_page_numbers": record["source_page_numbers"],
                }
                for record in facts["scheme_records"]
            ])

        report["summary"] = {
            "pdf_count": len(pdf_paths),
            "indexed_or_unchanged": len(report["processed_documents"]),
            "failed": len(report["failed_documents"]),
            "empty": len(report["empty_documents"]),
            "duplicates": len(report["duplicate_documents"]),
            "ocr_documents": len(report["ocr_required_documents"]),
            "ocr_pages_processed": len(report["ocr_processed_pages"]),
            "ocr_pages_failed": len(report["ocr_failed_pages"]),
            "scheme_records": len(report["scheme_information_extracted"]),
        }
        REPORT_PATH.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return report
    finally:
        connection.close()


def _tokens(text: str) -> set[str]:
    return {
        token.casefold()
        for token in re.findall(r"[\w\u0900-\u097f]+", text, flags=re.UNICODE)
        if len(token) > 1
    }


def _expanded_query(query: str) -> str:
    expanded = query
    for hindi, english in BILINGUAL_TERMS:
        if hindi.casefold() in query.casefold():
            expanded += f" {english}"
        if english.casefold() in query.casefold():
            expanded += f" {hindi}"
    return expanded


def search_scheme_evidence(
    query: str,
    limit: int = 8,
    metadata_filter: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Rank scheme evidence using cosine similarity and exact keyword overlap."""
    query = query.strip()
    if not query:
        return []

    connection = _connect()
    try:
        active_hashes = {
            row["source_document"]: row["sha256"]
            for row in connection.execute(
                "SELECT source_document, sha256 FROM scheme_documents"
            ).fetchall()
        }
        chunks = connection.execute(
            "SELECT * FROM scheme_chunks"
        ).fetchall()
    finally:
        connection.close()
    if not chunks:
        return []

    collection = _get_collection()
    query_variants = list(dict.fromkeys((query, _expanded_query(query))))
    query_vectors = embed_texts(
        query_variants,
        expected_digest=collection.metadata["embedding_model_digest"],
    )
    query_args: dict[str, Any] = {
        "query_embeddings": query_vectors,
        "n_results": min(max(limit * 4, 20), 100),
        "include": ["documents", "metadatas", "distances"],
    }
    if metadata_filter:
        query_args["where"] = metadata_filter
    semantic = collection.query(**query_args)

    ranked: dict[str, dict[str, Any]] = {}
    for ids, docs, metadatas, distances in zip(
        semantic.get("ids", []),
        semantic.get("documents", []),
        semantic.get("metadatas", []),
        semantic.get("distances", []),
    ):
        for chunk_id, content, metadata, distance in zip(ids, docs, metadatas, distances):
            if not metadata or active_hashes.get(metadata.get("source_document")) != metadata.get("document_sha256"):
                continue
            score = max(0.0, min(1.0, 1.0 - float(distance)))
            item = ranked.setdefault(chunk_id, {
                "chunk_id": chunk_id,
                "passage": content,
                "metadata": metadata,
                "semantic_score": 0.0,
                "keyword_score": 0.0,
            })
            item["semantic_score"] = max(item["semantic_score"], score)

    query_tokens = _tokens(_expanded_query(query))
    for row in chunks:
        if active_hashes.get(row["source_document"]) != row["document_sha256"]:
            continue
        metadata = json.loads(row["metadata_json"])
        if metadata_filter and any(metadata.get(key) != value for key, value in metadata_filter.items()):
            continue
        content_tokens = _tokens(row["content"])
        overlap = query_tokens.intersection(content_tokens)
        keyword_score = len(overlap) / max(len(query_tokens), 1)
        if any(character.isdigit() for character in query) and any(
            amount in row["content"] for amount in re.findall(r"\d[\d,]*(?:\.\d+)?", query)
        ):
            keyword_score = min(1.0, keyword_score + 0.25)
        if row["chunk_id"] not in ranked and keyword_score == 0:
            continue
        item = ranked.setdefault(row["chunk_id"], {
            "chunk_id": row["chunk_id"],
            "passage": row["content"],
            "metadata": metadata,
            "semantic_score": 0.0,
            "keyword_score": 0.0,
        })
        item["keyword_score"] = keyword_score

    results = []
    for item in ranked.values():
        item["relevance_score"] = round(
            0.65 * item["semantic_score"] + 0.35 * item["keyword_score"], 4
        )
        results.append(item)
    results.sort(
        key=lambda item: (
            item["relevance_score"],
            item["keyword_score"],
            item["semantic_score"],
        ),
        reverse=True,
    )
    return results[:max(1, min(limit, 20))]


def list_scheme_chunks() -> list[dict[str, Any]]:
    """Indexed page text in document order, for reading a scheme's own pages."""
    connection = _connect()
    try:
        return [dict(row) for row in connection.execute(
            "SELECT source_document, document_sha256, page_number, content "
            "FROM scheme_chunks ORDER BY source_document, page_number, rowid"
        )]
    finally:
        connection.close()


def list_scheme_metadata(query: str = "", limit: int = 20) -> list[dict[str, Any]]:
    connection = _connect()
    try:
        bounded_limit = max(1, min(limit, 1000))
        if query.strip():
            like = f"%{query.strip()}%"
            rows = connection.execute(
                """
                SELECT * FROM scheme_metadata
                WHERE scheme_name LIKE ? OR ministry LIKE ? OR source_document LIKE ?
                ORDER BY scheme_name LIMIT ?
                """,
                (like, like, like, bounded_limit),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM scheme_metadata ORDER BY scheme_name LIMIT ?",
                (bounded_limit,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            for key in (
                "target_beneficiaries", "applicable_industries", "target_business_stage",
                "eligibility_conditions", "exclusions", "assistance_type",
                "benefit_details", "required_documents", "application_process",
                "source_page_numbers",
            ):
                if item[key] is not None:
                    item[key] = json.loads(item[key])
            result.append(item)
        return result
    finally:
        connection.close()


def get_index_status() -> dict[str, Any]:
    connection = _connect()
    try:
        rows = connection.execute(
            """
            SELECT source_document, sha256, page_count, chunk_count, indexed_at, metadata_json
            FROM scheme_documents ORDER BY source_document
            """
        ).fetchall()
        indexed_digests = {
            json.loads(row["metadata_json"]).get("embedding_model_digest")
            for row in rows
        }
        return {
            "collection": COLLECTION_NAME,
            "collection_version": COLLECTION_VERSION,
            "embedding_model": EMBEDDING_MODEL,
            "embedding_model_digest": (
                next(iter(indexed_digests)) if len(indexed_digests) == 1 else None
            ),
            "embedding_dimension": 1024,
            "indexed_documents": len(rows),
            "documents": [
                {
                    key: row[key]
                    for key in ("source_document", "sha256", "page_count", "chunk_count", "indexed_at")
                }
                for row in rows
            ],
        }
    finally:
        connection.close()


def verify_embedding_model() -> dict[str, Any]:
    """Check local model availability, vector shape, and cross-language similarity."""
    model_info = _ollama_model_info()
    if not model_info:
        return {
            "available": False,
            "model": EMBEDDING_MODEL,
            "reason": "Model is not installed in Ollama.",
        }
    english, hindi, unrelated = embed_texts([
        "PMFME provides support for micro food processing enterprises.",
        "पीएमएफएमई सूक्ष्म खाद्य प्रसंस्करण उद्यमों को सहायता देता है।",
        "A tailoring business needs fabric and sewing equipment.",
    ], expected_digest=model_info["digest"])
    def cosine(left: list[float], right: list[float]) -> float:
        denominator = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
        return sum(x * y for x, y in zip(left, right)) / denominator if denominator else 0

    cross_language = cosine(english, hindi)
    unrelated_score = cosine(english, unrelated)
    return {
        "available": True,
        "model": EMBEDDING_MODEL,
        "digest": model_info["digest"],
        "dimension": len(english),
        "hindi_english_cosine_similarity": round(cross_language, 4),
        "unrelated_english_cosine_similarity": round(unrelated_score, 4),
        "cross_language_rank_check_passed": cross_language > unrelated_score,
    }


if __name__ == "__main__":
    print(json.dumps(ingest_documents(), ensure_ascii=False, indent=2))
