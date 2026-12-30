"""Read a website and write its brand guidelines as JSON.

    python -m src.publisher.brand https://www.example.com --output brand.json

Only what the site shows is recorded. Anything it doesn't show is ``null`` or an empty list, and
``notes`` says so. No language model is used, so nothing can be made up. The website is untrusted:
only public addresses are read, sizes are capped, and every value is checked before use.
"""

from __future__ import annotations

import argparse
import colorsys
import html
import ipaddress
import json
import re
import socket
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from pydantic import BaseModel, Field

from src.publisher import image_prompts
from src.publisher.items import config

ROOT = Path(__file__).resolve().parents[2]
AGENT = "BrandProfileReader/1.0"
MAX_BYTES = 3_000_000
MAX_SECONDS = 30  # for one page
MAX_SHEETS = 12
MAX_EXTRA_PAGES = 2  # contact and about pages
Fetch = Callable[[str], tuple[str, str]]  # address -> final address, text


class BrandError(ValueError):
    """The website can't be read, with a reason a person can act on."""


# --- the result ---------------------------------------------------------------------------

_HEX = r"^#[0-9A-F]{6}$"
_FAMILY = r"^[A-Za-z0-9][A-Za-z0-9 +&.-]{0,59}$"


class Source(BaseModel):
    url: str
    pages_read: list[str]
    retrieved_at: str


class Phone(BaseModel):
    number: str
    use: str | None = None  # the site's own label, such as "customer service"


class Contact(BaseModel):
    emails: list[str] = Field(default_factory=list)
    phones: list[Phone] = Field(default_factory=list)
    address: str | None = None
    social_links: list[str] = Field(default_factory=list)


class Logo(BaseModel):
    url: str | None = None
    icon_url: str | None = None


class Swatch(BaseModel):
    hex: str = Field(pattern=_HEX)
    uses: int  # times it appears in the site's styles


class Colors(BaseModel):
    primary: str | None = Field(default=None, pattern=_HEX)
    secondary: str | None = Field(default=None, pattern=_HEX)
    background: str | None = Field(default=None, pattern=_HEX)
    text: str | None = Field(default=None, pattern=_HEX)
    palette: list[Swatch] = Field(default_factory=list)


class Font(BaseModel):
    family: str = Field(pattern=_FAMILY)
    google_font_equivalent: str = Field(pattern=_FAMILY)
    is_substitute: bool


class Typography(BaseModel):
    heading: Font | None = None
    body: Font | None = None


class SiteProduct(BaseModel):
    name: str
    url: str | None = None
    price: str | None = None


class BrandProfile(BaseModel):
    brand_name: str | None = Field(default=None, max_length=80)
    tagline: str | None = None
    description: str | None = None
    logo: Logo = Field(default_factory=Logo)
    colors: Colors = Field(default_factory=Colors)
    typography: Typography = Field(default_factory=Typography)
    sample_phrases: list[str] = Field(default_factory=list)  # the site's own headings, unchanged
    image_generation_template: image_prompts.ImageTemplate
    products: list[SiteProduct] = Field(default_factory=list)
    contact: Contact = Field(default_factory=Contact)
    notes: list[str] = Field(default_factory=list)
    source: Source


# --- reading the site safely --------------------------------------------------------------


def _public_ip(host: str, port: int) -> str:
    try:
        found = {row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as e:
        raise BrandError(f"The address {host} was not found.") from e
    if not found or not all(ipaddress.ip_address(ip).is_global for ip in found):
        raise BrandError(f"{host} is not a public website.")
    return sorted(found, key=lambda ip: ":" in ip)[0]


def fetch(url: str) -> tuple[str, str]:
    """Read one public page. Each redirect is checked again, and the checked address is the one
    used, so a name can't point somewhere private between the check and the read."""
    import httpx

    stop = time.monotonic() + MAX_SECONDS
    with httpx.Client(timeout=15, trust_env=False, follow_redirects=False) as client:
        for _ in range(6):
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
                raise BrandError("Give a web address that starts with https://.")
            port = parts.port or (443 if parts.scheme == "https" else 80)
            if port not in (80, 443):
                raise BrandError("Only ordinary web ports are read.")
            ip = _public_ip(parts.hostname, port)
            target = httpx.URL(url).copy_with(host=ip, fragment=None)
            request = client.build_request(
                "GET", target,
                headers={"Host": parts.hostname, "User-Agent": AGENT, "Accept": "text/*"},
                extensions={"sni_hostname": parts.hostname},
            )  # fmt: skip
            try:
                answer = client.send(request, stream=True)
                try:
                    if answer.is_redirect:
                        url = urljoin(url, answer.headers.get("location", ""))
                        continue
                    if answer.status_code != 200:
                        raise BrandError(f"{parts.hostname} answered {answer.status_code}.")
                    kind = answer.headers.get("content-type", "text/html")
                    if not kind.startswith(("text/", "application/xhtml")):
                        raise BrandError(f"{parts.hostname} did not send a web page.")
                    body = bytearray()
                    for chunk in answer.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise BrandError(f"A page on {parts.hostname} is too large to read.")
                        if time.monotonic() > stop:
                            raise BrandError(f"{parts.hostname} is too slow to read.")
                    return url, bytes(body).decode(answer.charset_encoding or "utf-8", "replace")
                finally:
                    answer.close()
            except (httpx.HTTPError, httpx.InvalidURL, LookupError) as e:
                raise BrandError(f"{parts.hostname} could not be read.") from e
    raise BrandError("The site redirects too many times.")


_SOCIAL = ("facebook.com", "instagram.com", "linkedin.com", "youtube.com", "tiktok.com", "x.com",
           "twitter.com", "pinterest.com", "threads.net")  # fmt: skip
_SOCIAL_LINK = re.compile(
    r"https?://(?:www\.)?(?:" + "|".join(map(re.escape, _SOCIAL)) + r")/[^\s\"'<>\\)]{1,200}"
)


class _Page(HTMLParser):
    """The parts of a page that describe the brand."""

    def __init__(self, url: str, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.url, self.title = url, ""
        self.meta: dict[str, str] = {}
        self.links: list[tuple[str, str]] = []  # rel, address
        self.anchors: list[str] = []
        self.logos: list[str] = []
        self.headings: list[tuple[str, str]] = []
        self.styles: list[str] = []
        self.data: list[Any] = []
        self._open: str | None = None
        self._buffer: list[str] = []
        self._brand_area = 0
        self.feed(text)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        for value in a.values():  # page components keep their links in attributes
            self.anchors += _SOCIAL_LINK.findall(value)
        if tag == "meta":
            name = (a.get("property") or a.get("name", "")).lower()
            if name and a.get("content"):
                self.meta.setdefault(name, _clean(a["content"]))
        elif tag == "link" and a.get("href"):
            self.links.append((a.get("rel", "").lower(), self._full(a["href"])))
        elif tag == "a" and a.get("href"):
            self.anchors.append(self._full(a["href"]))
        elif tag == "img":
            about = " ".join(a.get(k, "") for k in ("class", "id", "alt", "src")).lower()
            picture = a.get("src") or a.get("data-src", "")
            if "logo" in about and picture and not picture.startswith("data:"):
                self.logos.append(self._full(picture))
        if style := a.get("style"):
            self.styles.append(f"inline{{{style}}}")
        ld = tag == "script" and a.get("type", "").lower() == "application/ld+json"
        if tag in ("title", "h1", "h2", "style") or ld:
            self._open, self._buffer = "ld" if ld else tag, []

    def handle_data(self, data: str) -> None:
        if self._open:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._open is None or tag != ("script" if self._open == "ld" else self._open):
            return
        text, kind, self._open = "".join(self._buffer), self._open, None
        if kind == "style":
            self.styles.append(text)
        elif kind == "ld":
            try:
                self.data.append(json.loads(text))
            except ValueError:
                pass  # a broken block is no evidence
        elif kind == "title":
            self.title = self.title or _clean(text)
        elif _clean(text):
            self.headings.append((kind, _clean(text)[:160]))

    def _full(self, link: str) -> str:
        try:
            return urljoin(self.url, link.strip())
        except ValueError:
            return ""


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _nodes(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from _nodes(v)
    elif isinstance(value, list):
        for v in value:
            yield from _nodes(v)


def _organizations(page: _Page) -> list[dict[str, Any]]:
    """The site's facts about itself. Many kinds of business exist, so contact details count too."""
    typed = _typed(page, *_ORGANIZATIONS)
    others = [
        n for n in _nodes(page.data) if n.get("name") and ("contactPoint" in n or "sameAs" in n)
    ]
    return typed + [n for n in others if n not in typed]


def _typed(page: _Page, *names: str) -> list[dict[str, Any]]:
    out = []
    for node in _nodes(page.data):
        kind = node.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        if any(isinstance(k, str) and k.rsplit("/", 1)[-1] in names for k in kinds):
            out.append(node)
    return out


def _text(value: Any, limit: int = 300) -> str | None:
    return _clean(value)[:limit] or None if isinstance(value, str) else None


# --- colors -------------------------------------------------------------------------------

_COLOR = re.compile(
    r"#[0-9a-f]{8}\b|#[0-9a-f]{6}\b|#[0-9a-f]{3,4}\b|rgba?\([^()]{5,60}\)|hsla?\([^()]{5,60}\)|"
    r"(?<![\w-])(?:white|black)(?![\w-])", re.I,
)  # fmt: skip
_NOT_BRAND = re.compile(r"--(?:wp--preset|bs-|tw-|swiper|fa-|e-global-color-text)")


def _hex(value: str) -> str | None:
    """A color as #RRGGBB, or None if it can't be read or is mostly see-through."""
    v = value.strip().lower()
    if v in ("white", "black"):
        return "#FFFFFF" if v == "white" else "#000000"
    if v.startswith("#"):
        digits = v[1:]
        if len(digits) in (3, 4):
            digits = "".join(c * 2 for c in digits)
        if not re.fullmatch(r"[0-9a-f]{6}(?:[0-9a-f]{2})?", digits):
            return None
        return None if len(digits) == 8 and int(digits[6:], 16) < 230 else f"#{digits[:6].upper()}"
    m = re.fullmatch(r"(rgb|hsl)a?\((.+)\)", v)
    parts = [p for p in re.split(r"[\s,/]+", m[2].strip()) if p] if m else []
    try:
        numbers = [float(p.rstrip("%").removesuffix("deg")) for p in parts]
        if len(numbers) not in (3, 4):
            return None
        if len(numbers) == 4 and numbers[3] / (100 if parts[3].endswith("%") else 1) < 0.9:
            return None
        if m[1] == "hsl":
            hue, light, full = numbers[0] % 360 / 360, numbers[2] / 100, numbers[1] / 100
            rgb = [c * 255 for c in colorsys.hls_to_rgb(hue, light, full)]
        else:
            rgb = [n * 2.55 if p.endswith("%") else n
                   for n, p in zip(numbers[:3], parts, strict=False)]  # fmt: skip
        return "#" + "".join(f"{max(0, min(255, round(c))):02X}" for c in rgb)
    except (ValueError, OverflowError):
        return None


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _colorful(color: str) -> bool:
    red, green, blue = _rgb(color)
    top, low = max(red, green, blue), min(red, green, blue)
    return top - low > 45 and top > 60


def contrast(one: str, two: str) -> float:
    """The WCAG contrast ratio of two colors."""

    def light(color: str) -> float:
        parts = [c / 255 for c in _rgb(color)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(one), light(two)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class _Styles:
    """Style rules as (selector, property, value). Split by hand, so odd input stays fast."""

    def __init__(self, css: str) -> None:
        first, *rest = css.split("/*")
        css = first + " ".join(part.partition("*/")[2] for part in rest)
        self.variables: dict[str, str] = {}
        self.rules: list[tuple[str, str, str]] = []
        for block in css.split("}"):
            selector, _, body = block.rpartition("{")
            selector = selector.rpartition("{")[2].strip().lower()
            for declaration in body.split(";"):
                name, colon, value = declaration.partition(":")
                name, value = name.strip(), value.strip()[:2000]
                if colon and name.startswith("--"):
                    self.variables.setdefault(name, value)
                elif colon and selector:
                    self.rules.append((selector, name.lower(), value))

    def value(self, text: str) -> str:
        """The text with its variables filled in."""
        for _ in range(5):
            filled = re.sub(
                r"var\(\s*(--[\w-]+)\s*(?:,([^()]*))?\)",
                lambda m: self.variables.get(m[1], m[2] or ""), text,
            )  # fmt: skip
            if filled == text or len(filled) > 2000:
                break
            text = filled
        return text[:2000]

    def color(self, text: str) -> str | None:
        found = _COLOR.search(self.value(text))
        return _hex(found[0]) if found else None

    def declared(self, selectors: str, *names: str) -> str | None:
        """The last value a plain selector such as ``body`` gives a property."""
        found, wanted = None, set(selectors.split())
        for selector, name, value in self.rules:
            if name in names and wanted & {s.strip() for s in selector.split(",")}:
                if self.value(value).strip().lower() not in ("inherit", "initial", "unset", ""):
                    found = value
        return found

    def rounded(self) -> bool:
        """Whether most of the site's corners are clearly rounded."""
        sizes = [self.value(v) for _, name, v in self.rules if name == "border-radius"]
        found = [
            float(m[1]) * (16 if m[2] else 1)
            for s in sizes
            if (m := re.match(r"(\d{1,4}(?:\.\d{1,3})?)(?:px|(r?em))", s))
        ]
        return len(found) >= 3 and sum(f >= 8 for f in found) * 2 > len(found)


def _colors(styles: _Styles, page: _Page, notes: list[str]) -> Colors:
    uses: Counter[str] = Counter()
    for _, _, value in styles.rules:
        if "var(--wp--preset" not in value:
            uses.update(c for f in _COLOR.findall(styles.value(value)) if (c := _hex(f)))

    def named(word: str) -> list[str]:
        """Colors the site itself gives this name, most used first."""
        found = [
            c
            for name, value in styles.variables.items()
            if re.search(rf"(?:^|-)(?:{word})(?:-|$)", name)
            and not _NOT_BRAND.match(name)
            and (c := styles.color(value))
            and _colorful(c)
        ]
        return sorted(dict.fromkeys(found), key=lambda c: -uses[c])

    common = [c for c, _ in uses.most_common() if _colorful(c)]
    theme = _hex(page.meta.get("theme-color", ""))
    primary = next(iter(named("primary|brand")), None)
    if primary is None and theme and _colorful(theme):
        primary = theme
    if primary is None and common:
        primary = common[0]
        notes.append("Primary color: the site names none, so its most used color was taken.")
    others = [*named("primary|brand|secondary|accent"), *common]
    others.sort(key=lambda c: -uses[c])
    second = next((c for c in others if c != primary), None)
    background = styles.declared("body html", "background", "background-color")
    text = styles.declared("body html", "color")
    ink = styles.color(text) if text else None
    if ink is None:
        written = Counter(
            c for _, name, v in styles.rules if name == "color" and (c := styles.color(v))
        )
        ink = next((c for c, _ in written.most_common() if contrast(c, "#FFFFFF") >= 7), None)
        if ink:
            notes.append("Text color: the page sets none, so its most used dark text was taken.")
    result = Colors(
        primary=primary,
        secondary=second,
        background=styles.color(background) if background else None,
        text=ink,
        palette=[Swatch(hex=c, uses=n) for c, n in uses.most_common(10)],
    )
    for name in ("primary", "background", "text"):
        if getattr(result, name) is None:
            notes.append(f"Colors: no {name} color was found in the site's styles.")
    return result


# --- fonts --------------------------------------------------------------------------------

# The nearest free Google Font for faces that must be licensed or come with a computer.
_NEAREST = {
    "helvetica neue": "Inter", "helvetica": "Arimo", "arial": "Arimo", "segoe ui": "Open Sans",
    "sf pro text": "Inter", "sf pro display": "Inter", "-apple-system": "Inter",
    "blinkmacsystemfont": "Inter", "system-ui": "Inter", "verdana": "Noto Sans",
    "tahoma": "Noto Sans", "trebuchet ms": "Fira Sans", "calibri": "Carlito",
    "proxima nova": "Montserrat", "gotham": "Montserrat", "avenir": "Nunito Sans",
    "avenir next": "Nunito Sans", "futura": "Jost", "futura pt": "Jost", "circular": "DM Sans",
    "gill sans": "Lato", "frutiger": "Open Sans", "myriad pro": "Open Sans", "univers": "Inter",
    "akzidenz-grotesk": "Inter", "neue haas grotesk": "Inter", "graphik": "Inter",
    "brandon grotesque": "Josefin Sans", "century gothic": "Questrial", "georgia": "Gelasio",
    "times new roman": "Tinos", "times": "Tinos", "cambria": "Caladea",
    "garamond": "EB Garamond", "adobe garamond pro": "EB Garamond",
    "baskerville": "Libre Baskerville", "didot": "Playfair Display", "bodoni": "Bodoni Moda",
    "halyard": "Libre Franklin", "caslon": "Libre Caslon Text",
    "courier new": "Cousine", "consolas": "Inconsolata",
}  # fmt: skip
_GOOGLE = {
    f.lower(): f
    for f in [
        "Inter", "Roboto", "Open Sans", "Lato", "Montserrat", "Poppins", "Source Sans 3",
        "Source Sans Pro", "Raleway", "Nunito", "Nunito Sans", "Oswald", "Merriweather",
        "Playfair Display", "PT Sans", "PT Serif", "Noto Sans", "Noto Serif", "Rubik", "Work Sans",
        "DM Sans", "DM Serif Display", "Karla", "Manrope", "Mulish", "Barlow", "Quicksand",
        "IBM Plex Sans", "Libre Franklin", "Libre Baskerville", "Lora", "Figtree", "Outfit",
        "Plus Jakarta Sans", "Space Grotesk", "Public Sans", "Fira Sans", "Josefin Sans", "Jost",
        "Cabin", "Hind", "Assistant", "Heebo", "Titillium Web", "Ubuntu", "Bitter", "Arimo",
        "Roboto Condensed", "Roboto Slab", "EB Garamond", "Cormorant Garamond", "Crimson Text",
        "Instrument Sans", "Instrument Serif", "Urbanist", "Lexend", "Red Hat Display", "Sora",
    ]
}  # fmt: skip
_GENERIC = {"serif": "Source Serif 4", "monospace": "Roboto Mono"}
_NO_NAME = {"sans-serif", "serif", "monospace", "inherit", "initial", "unset", "cursive", "fantasy",
            "ui-sans-serif", "ui-serif", "ui-monospace"}  # fmt: skip


def _font(role: str, stack: str | None, loaded: set[str], notes: list[str]) -> Font | None:
    families = [f.strip().strip("\"'").strip() for f in (stack or "").split(",")]
    named = [f for f in families if f.lower() not in _NO_NAME and re.match(_FAMILY, f.lstrip("-"))]
    if not named:
        notes.append(f"{role} font: none was found in the site's styles.")
        return None
    # Build tools rename fonts: "__Inter_a1b2c3" is Inter.
    family = re.sub(r"^_+|_[0-9a-f]{6}$", "", named[0]).replace("_", " ").strip(" -") or named[0]
    key = re.sub(r"\s*(?:variable|var|vf|web|regular|bold)$", "", family.lower())
    if match := next((g for g in loaded if g.lower() == key), None) or _GOOGLE.get(key):
        return Font(family=family, google_font_equivalent=match, is_substitute=False)
    if near := _NEAREST.get(named[0].lower()) or _NEAREST.get(key):
        reason = "our pick for the closest free Google Font"
    else:
        near = next((g for k, g in _GENERIC.items() if k in [f.lower() for f in families]), "Inter")
        reason = "a general match by style only, so compare them by eye"
    notes.append(f"{role} font: {family} was not found on Google Fonts. {near} is {reason}.")
    return Font(family=family, google_font_equivalent=near, is_substitute=True)


def _stack(styles: _Styles, selectors: str) -> str | None:
    found = styles.declared(selectors, "font-family")
    if found is None and (short := styles.declared(selectors, "font")):
        size = re.search(r"\d(?:px|rem|em|%|pt)(?:\s*/\s*[\d.]+\w*)?\s+(.+)", short)
        found = size[1] if size else None
    return styles.value(found).replace("!important", "") if found else None


def _token(styles: _Styles, *words: str) -> str | None:
    """The font a design system names for a role, such as ``--type-body-font-family``."""
    for word in words:
        found = Counter(
            styles.value(v)
            for name, v in styles.variables.items()
            if name.endswith("font-family") and re.search(rf"-(?:{word})-", name)
        )
        if found:
            return found.most_common(1)[0][0]
    return None


_SERIF = re.compile(r"serif|slab|garamond|playfair|merriweather|lora|tinos|gelasio|caladea|bodoni|"
                    r"baskerville|caslon|crimson|bitter", re.I)  # fmt: skip


def _typography(styles: _Styles, page: _Page, notes: list[str]) -> Typography:
    loaded: set[str] = set()
    for _, link in page.links:
        if urlsplit(link).hostname == "fonts.googleapis.com":
            for family in re.findall(r"family=([^&:]+)", link):
                names = unquote(family.replace("+", " ")).split("|")
                loaded |= {n.strip() for n in names if re.match(_FAMILY, n.strip())}

    body = _stack(styles, "body html :root") or _token(styles, "body|paragraph|text")
    heading = _stack(styles, "h1 h2 .h1") or _token(styles, "headline|heading|display", "title")
    heading = heading or body
    return Typography(
        heading=_font("Heading", heading, loaded, notes), body=_font("Body", body, loaded, notes)
    )


# --- words and contacts -------------------------------------------------------------------

_ORGANIZATIONS = ("Organization", "Corporation", "LocalBusiness", "Store", "OnlineStore", "Brand",
                  "MedicalOrganization", "Pharmacy", "WebSite")  # fmt: skip


def _site(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _name(home: _Page, organizations: list[dict[str, Any]]) -> str | None:
    for node in organizations:
        if name := _text(node.get("name"), 80):
            return name
    if name := home.meta.get("og:site_name"):
        return name[:80]
    parts = [p.strip() for p in re.split(r"\s[|–—·:-]\s", home.title) if p.strip()]
    plain = re.sub(r"[^a-z0-9]", "", _site(home.url).split(".")[0])
    for part in parts:  # the piece of the title that matches the address
        if plain and re.sub(r"[^a-z0-9]", "", part.lower()) == plain:
            return part[:80]
    return parts[0][:80] if len(parts) == 1 else None


def _contact(pages: list[_Page], organizations: list[dict[str, Any]]) -> Contact:
    emails: list[str] = []
    phones: dict[str, Phone] = {}
    social: list[str] = []

    def add_phone(value: Any, use: Any = None) -> None:
        number = _text(value, 40) or ""
        if re.fullmatch(r"[\d\s()+.x-]{5,25}", number):
            key = re.sub(r"\D", "", number).removeprefix("1")
            known = phones.setdefault(key, Phone(number=number))
            known.use = known.use or _text(use, 60)

    def add_email(value: Any) -> None:
        address = (_text(value, 120) or "").removeprefix("mailto:")
        if re.fullmatch(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", address):
            emails.append(address.lower())

    def add_social(link: Any) -> None:
        if isinstance(link, str) and link.startswith("http") and _site(link) in _SOCIAL:
            path = urlsplit(link).path
            if len(path) > 1 and not re.search(r"/(?:shar(?:e|er)|intent)\b", path):
                social.append(link)

    address = None
    for node in organizations:
        add_phone(node.get("telephone"))
        add_email(node.get("email"))
        points = node.get("contactPoint")
        for point in points if isinstance(points, list) else [points]:
            if isinstance(point, dict):
                add_phone(point.get("telephone"), point.get("contactType"))
                add_email(point.get("email"))
        same = node.get("sameAs")
        for link in same if isinstance(same, list) else [same]:
            add_social(link)
        where = node.get("address")
        where = where[0] if isinstance(where, list) and where else where
        if isinstance(where, dict):
            keys = ("streetAddress", "addressLocality", "addressRegion", "postalCode")
            address = address or ", ".join(v for k in keys if (v := _text(where.get(k)))) or None
        address = address or _text(where)
    for link in dict.fromkeys(a for p in pages for a in p.anchors):
        kind, _, value = link.partition(":")
        if kind.lower() == "mailto":
            add_email(unquote(value).split("?")[0])
        elif kind.lower() == "tel":
            add_phone(unquote(value))
        else:
            add_social(link)
    return Contact(
        emails=list(dict.fromkeys(emails))[:5],
        phones=list(phones.values())[:10],
        address=address,
        social_links=list(dict.fromkeys(social))[:10],
    )


def _products(pages: list[_Page]) -> list[SiteProduct]:
    found: dict[str, SiteProduct] = {}
    for page in pages:
        for node in _typed(page, "Product"):
            offers = node.get("offers")
            offer = offers[0] if isinstance(offers, list) and offers else offers
            price = None
            if isinstance(offer, dict) and isinstance(offer.get("price"), str | int | float):
                currency = _text(offer.get("priceCurrency"), 3) or ""
                price = f"{offer['price']} {currency}".strip()[:30]
            if name := _text(node.get("name"), 200):
                link = _text(node.get("url"), 500)
                found.setdefault(
                    name,
                    SiteProduct(name=name, url=page._full(link) if link else None,
                                price=price),
                )  # fmt: skip
    return list(found.values())[:50]


def _allowed(home: str, read: Fetch) -> Callable[[str], bool]:
    """The site's own rules for automated readers."""
    rules = RobotFileParser()
    try:
        rules.parse(read(urljoin(home, "/robots.txt"))[1].splitlines())
    except BrandError:
        return lambda _: True  # no rules file
    return lambda url: rules.can_fetch(AGENT, url)


def extract(url: str, read: Fetch = fetch) -> BrandProfile:
    url = url.strip()
    url = url if "://" in url else f"https://{url}"
    allowed = _allowed(url, read)
    if not allowed(url):
        raise BrandError("This site asks automated tools not to read it.")
    final, text = read(url)
    home, notes = _Page(final, text), []
    pages = [home]

    wanted = [
        a for a in dict.fromkeys(a.split("#")[0] for a in home.anchors)
        if a.startswith("http") and _site(a) == _site(final) and a.rstrip("/") != final.rstrip("/")
        and re.search(r"/(?:contact|about)[\w-]*/?$", urlsplit(a).path.lower())
    ]  # fmt: skip
    for link in sorted(wanted, key=lambda a: "contact" not in a.lower())[:MAX_EXTRA_PAGES]:
        try:
            if allowed(link):
                pages.append(_Page(*read(link)))
        except ValueError as e:
            notes.append(f"Skipped {link}: {e}")

    css, skipped = [], 0
    sheets = [link for rel, link in home.links
              if "stylesheet" in rel and _site(link) != "fonts.googleapis.com"]  # fmt: skip
    for link in list(dict.fromkeys(sheets))[:MAX_SHEETS]:
        try:
            css.append(read(link)[1])
        except ValueError:
            skipped += 1
    if skipped or len(sheets) > MAX_SHEETS:
        notes.append("Some style files could not be read, so colors or fonts may be missing.")
    styles = _Styles("\n".join([*css, *home.styles]))

    organizations = [n for p in pages for n in _organizations(p)]
    name = _name(home, organizations)
    tagline = next((t for n in organizations if (t := _text(n.get("slogan"), 160))), None)
    if name is None:
        notes.append("Brand name: the site doesn't state one clearly.")
    first = next((t for kind, t in home.headings if kind == "h1"), None)
    if tagline is None:
        notes.append("Tagline: the site doesn't label one." + (
            f' Its main heading is "{first}".' if first else ""))  # fmt: skip
    icons = [link for rel, link in home.links if "icon" in rel and link.startswith("http")]
    logos = [_text(n["logo"].get("url") if isinstance(n["logo"], dict) else n["logo"], 500)
             for n in organizations if n.get("logo")]  # fmt: skip
    logo = next((full for x in [*logos, *home.logos] if x and (full := home._full(x))), None)
    products = _products(pages)
    contact = _contact(pages, organizations)
    for label, missing in (
        ("Logo", logo is None),
        ("Products", not products),
        ("Contact", not (contact.emails or contact.phones or contact.address)),
    ):
        if missing:
            notes.append(f"{label}: none found in the pages read.")
    colors = _colors(styles, home, notes)
    typography = _typography(styles, home, notes)
    lettering = "clean sans-serif, bold headings in sentence case"
    if typography.heading is None:
        lettering = "plain letterforms, because the site's font was not found"
    elif _SERIF.search(typography.heading.google_font_equivalent):
        lettering = "classic serif headings in sentence case, with a clean body face"
    look_for_images = image_prompts.template(
        colors.primary,
        colors.secondary,
        colors.background,
        white_on_primary=bool(colors.primary) and contrast(colors.primary, "#FFFFFF") >= 4.5,
        rounded=styles.rounded(),
        lettering=lettering,
    )
    notes.append(
        "Image template: colors, corners and lettering come from the site. Subjects, light, "
        "framing, sizes and what to avoid are this program's defaults."
    )
    if not styles.rules and not home.headings:
        notes.append("This site builds its pages with scripts, so little could be read.")
    return BrandProfile(
        brand_name=name,
        tagline=tagline,
        description=(home.meta.get("description") or home.meta.get("og:description") or "")[:500]
        or None,
        logo=Logo(url=logo, icon_url=icons[0] if icons else None),
        colors=colors,
        typography=typography,
        image_generation_template=look_for_images,
        sample_phrases=list(dict.fromkeys(t for _, t in home.headings))[:8],
        products=products,
        contact=contact,
        notes=notes,
        source=Source(
            url=final,
            pages_read=[p.url for p in pages],
            retrieved_at=datetime.now(UTC).isoformat(timespec="seconds"),
        ),
    )


# --- using a profile ----------------------------------------------------------------------


def tint(color: str) -> str:
    """The color as a very light background."""
    return "#" + "".join(f"{round(255 - (255 - c) * 0.07):02X}" for c in _rgb(color))


def look(profile: BrandProfile, palette: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """The page colors and fonts for a brand. A color too pale to read is replaced by the usual."""
    out, c = dict(palette), profile.colors
    known = [x for x in (c.text, c.primary, c.secondary) if x]
    out["dark"] = next((x for x in known if contrast(x, "#FFFFFF") >= 7), out["dark"])
    # Links and headings stand out only in a color that differs from the text.
    accents = [x for x in (c.primary, c.secondary) if x and contrast(x, tint(x)) >= 4.5]
    if accents:
        accent = next((x for x in accents if x != out["dark"]), accents[0])
        out |= {"primary": accent, "tint": tint(accent)}
    fonts = {
        role: f.google_font_equivalent
        for role in ("heading", "body")
        if (f := getattr(profile.typography, role))
    }
    return out, fonts


def load(path: Path | None = None) -> BrandProfile | None:
    """A saved profile. With no path, the one named in ``publisher.yaml``, if any."""
    if path is None and (named := config().get("brand_profile")):
        path = ROOT / named
    return BrandProfile.model_validate_json(path.read_bytes()) if path else None


def main(argv: list[str] | None = None, read: Fetch = fetch) -> int:
    cli = argparse.ArgumentParser(prog="python -m src.publisher.brand", description=__doc__)
    cli.add_argument("url", help="the website, such as https://www.example.com")
    cli.add_argument("--output", type=Path, help="write the JSON to this file")
    a = cli.parse_args(argv)
    try:
        profile = extract(a.url, read)
    except ValueError as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2
    if a.output:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(
            profile.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"Saved {a.output}", file=sys.stderr)
        return 0
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(profile.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
