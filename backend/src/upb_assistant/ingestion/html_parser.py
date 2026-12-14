import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from upb_assistant.ingestion.urls import normalize_url

NOISE_TAGS = (
    "script",
    "style",
    "noscript",
    "svg",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
)

INLINE_TAGS = (
    "a",
    "strong",
    "b",
    "em",
    "i",
    "span",
    "code",
    "small",
    "mark",
    "abbr",
    "sub",
    "sup",
    "u",
)

PT_STOPWORDS = {
    "para",
    "com",
    "uma",
    "não",
    "dos",
    "das",
    "que",
    "por",
    "mais",
    "como",
    "pelo",
    "pela",
    "são",
    "está",
    "aos",
}

EN_STOPWORDS = {
    "the",
    "and",
    "of",
    "to",
    "for",
    "with",
    "that",
    "this",
    "from",
    "are",
    "you",
    "your",
    "have",
    "not",
    "can",
}

WORD_RE = re.compile(r"[a-zà-ÿ]+")


@dataclass
class ParsedPage:
    url: str
    title: str
    text: str
    language: str
    content_hash: str
    links: list[str] = field(default_factory=list)


def compute_content_hash(text: str) -> str:
    """Return the SHA-256 hex digest of cleaned text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _collapse_whitespace(text: str) -> str:
    return " ".join(text.split())


def _extract_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    seen: set[str] = set()
    links: list[str] = []

    for anchor in soup.find_all("a", href=True):
        raw_href = anchor.get("href")
        if not isinstance(raw_href, str):
            continue
        normalized = normalize_url(raw_href, base_url=base_url)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        links.append(normalized)

    return links


def _find_content_root(soup: BeautifulSoup) -> Tag | BeautifulSoup:
    wiki_template = soup.find("template", attrs={"slot": "contents"})
    if wiki_template is not None:
        # Reparse inner HTML so BeautifulSoup treats template text as normal strings.
        return BeautifulSoup(wiki_template.decode_contents(), "html.parser")

    main = soup.find("main")
    if main is not None:
        return main

    if soup.body is not None:
        return soup.body

    return soup


def _extract_clean_text(content_root: Tag | BeautifulSoup) -> str:
    for tag in content_root.find_all(NOISE_TAGS):
        tag.decompose()

    for tag in content_root.find_all(INLINE_TAGS):
        tag.unwrap()
    content_root.smooth()

    raw_text = content_root.get_text(separator="\n")
    lines = [_collapse_whitespace(line) for line in raw_text.splitlines()]
    return "\n".join(line for line in lines if line)


def _extract_title(soup: BeautifulSoup, content_root: Tag | BeautifulSoup) -> str:
    if soup.title is not None:
        title = _collapse_whitespace(soup.title.get_text())
        if title:
            return title

    heading = content_root.find("h1")
    if heading is not None:
        return _collapse_whitespace(heading.get_text())

    return ""


def _normalize_lang_code(raw: str | None) -> str | None:
    if not raw:
        return None
    primary = raw.strip().lower().split("-")[0].split("_")[0]
    if primary in {"pt", "en"}:
        return primary
    return None


def _detect_language(soup: BeautifulSoup, url: str, text: str) -> str:
    path_parts = [part.lower() for part in urlsplit(url).path.split("/") if part]
    if path_parts and path_parts[0] in {"pt", "en"}:
        return path_parts[0]

    words = WORD_RE.findall(text.lower())
    pt_hits = sum(1 for word in words if word in PT_STOPWORDS)
    en_hits = sum(1 for word in words if word in EN_STOPWORDS)
    if pt_hits >= 2 and pt_hits > en_hits:
        return "pt"
    if en_hits >= 2 and en_hits > pt_hits:
        return "en"

    page_tag = soup.find("page")
    if page_tag is not None:
        raw_locale = page_tag.get("locale")
        locale = _normalize_lang_code(raw_locale if isinstance(raw_locale, str) else None)
        if locale is not None:
            return locale

    if soup.html is not None:
        raw_lang = soup.html.get("lang")
        lang = _normalize_lang_code(raw_lang if isinstance(raw_lang, str) else None)
        if lang is not None:
            return lang

    return "pt"


def parse_html(html: bytes | str, url: str) -> ParsedPage:
    """Parse raw HTML into clean text, metadata, content hash, and normalized links."""
    canonical_url = normalize_url(url) or url
    soup = BeautifulSoup(html, "html.parser")

    # Collect links before decomposing nav/header/footer so the crawler discovers subpages.
    links = _extract_links(soup, base_url=canonical_url)

    content_root = _find_content_root(soup)
    text = _extract_clean_text(content_root)
    title = _extract_title(soup, content_root)
    language = _detect_language(soup, canonical_url, text)
    content_hash = compute_content_hash(text)

    return ParsedPage(
        url=canonical_url,
        title=title,
        text=text,
        language=language,
        content_hash=content_hash,
        links=links,
    )
