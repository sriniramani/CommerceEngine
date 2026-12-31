"""The outside services: Firecrawl, Google results, AI answer engines and language models.

Each class wraps one API. ``demo.py`` has simulated ones with the same methods.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError

from shared.config import Settings
from shared.net import CallError, Http, event
from shared.schemas import Answer, Competitor, Hit, ProductAttributes, ScrapedPage, SearchResult

T = TypeVar("T", bound=BaseModel)
VIDEO = re.compile(
    r"https?://(?:www\.)?(?:youtube\.com/(?:watch|embed|shorts)|youtu\.be/|vimeo\.com/\d)"
)


class Web(Protocol):
    async def search(
        self, query: str, limit: int, include_domains: list[str] | None = None
    ) -> SearchResult: ...

    async def scrape(self, url: str, attributes: bool = False) -> ScrapedPage: ...

    async def map(self, url: str, search: str, limit: int) -> list[Hit]: ...


class Serp(Protocol):
    async def search(self, query: str, limit: int) -> SearchResult: ...

    async def shopping(self, query: str, limit: int) -> list[Competitor]: ...


class Engine(Protocol):
    name: str

    async def ask(self, prompt: str) -> Answer: ...


class Model(Protocol):
    name: str

    async def write(self, system: str, user: str, shape: type[T], temperature: float) -> T: ...


@dataclass
class Services:
    web: Web
    serp: Serp
    engines: list[Engine]
    writer: Model
    judge: Model


# --- web ------------------------------------------------------------------------------


class Firecrawl:
    """Firecrawl's v2 API. Without a key it uses the small free allowance.

    No site is crawled: ``map`` lists a site's addresses and only the needed pages are scraped.
    """

    BASE = "https://api.firecrawl.dev/v2/"

    def __init__(self, http: Http, key: str = "") -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        try:
            reply = await self._http.post(self.BASE + path, body, self._headers)
        except CallError as e:
            if e.status in (401, 402, 429) and not self._headers:
                why = "Firecrawl's free allowance is used up or does not cover this call. "
                raise CallError(why + "Set FIRECRAWL_API_KEY.", e.status) from e
            raise
        if not reply.get("success"):
            raise CallError(f"Firecrawl could not finish {path}.")
        return reply.get("data", reply)

    async def search(
        self, query: str, limit: int, include_domains: list[str] | None = None
    ) -> SearchResult:
        body: dict[str, Any] = {"query": query, "limit": limit, "sources": ["web"], "country": "US"}
        if include_domains:
            body["includeDomains"] = include_domains
        rows = (await self._post("search", body)).get("web") or []
        hits = [
            Hit(url=r["url"], title=r.get("title") or "", snippet=r.get("description") or "",
                position=n)
            for n, r in enumerate(rows, 1) if r.get("url")
        ]  # fmt: skip
        return SearchResult(hits=hits, source="firecrawl")

    async def scrape(self, url: str, attributes: bool = False) -> ScrapedPage:
        # rawHtml keeps the JSON-LD that the cleaned formats drop. Video addresses come from the
        # page's links, because Firecrawl's "video" format downloads the film itself.
        formats: list[Any] = ["rawHtml", "images", "links"]
        if attributes:
            schema = ProductAttributes.model_json_schema()
            prompt = "Copy only what this page states about its main product. Leave the rest empty."
            formats.append({"type": "json", "schema": schema, "prompt": prompt})
        data = await self._post(
            "scrape", {"url": url, "formats": formats, "onlyMainContent": False}
        )
        found = None
        if attributes:
            try:
                found = ProductAttributes.model_validate(_no_nulls(data.get("json") or {}))
            except ValidationError:
                event("attributes_unreadable", host=urlsplit(url).netloc)
        html = data.get("rawHtml") or ""
        seen = [*(data.get("links") or []), *re.findall(r"""(?:src|href)=["']([^"']+)""", html)]
        return ScrapedPage(
            url=url,
            html=html,
            images=[i for i in data.get("images") or [] if i.startswith("https://")][:12],
            videos=list(dict.fromkeys(u for u in seen if VIDEO.match(u)))[:6],
            attributes=found,
        )

    async def map(self, url: str, search: str, limit: int) -> list[Hit]:
        data = await self._post("map", {"url": url, "search": search, "limit": limit})
        return [Hit(url=r["url"], title=r.get("title") or "") for r in data.get("links") or []]


def _no_nulls(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _no_nulls(v) for k, v in value.items() if v is not None}
    return [_no_nulls(v) for v in value if v is not None] if isinstance(value, list) else value


class Serper:
    """Google's results through serper.dev."""

    def __init__(self, http: Http, key: str) -> None:
        self._http, self._key = http, key

    async def search(self, query: str, limit: int) -> SearchResult:
        data = await self._http.post(
            "https://google.serper.dev/search",
            {"q": query, "num": limit, "gl": "us", "hl": "en"},
            {"X-API-KEY": self._key},
        )
        return SearchResult(
            hits=[
                Hit(url=r["link"], title=r.get("title", ""), snippet=r.get("snippet", ""),
                    position=r.get("position", n))
                for n, r in enumerate(data.get("organic", []), 1)
            ],
            questions=[q["question"] for q in data.get("peopleAlsoAsk", []) if q.get("question")],
            related=[q["query"] for q in data.get("relatedSearches", []) if q.get("query")],
            source="google",
        )  # fmt: skip

    async def shopping(self, query: str, limit: int) -> list[Competitor]:
        data = await self._http.post(
            "https://google.serper.dev/shopping", {"q": query, "gl": "us", "hl": "en"},
            {"X-API-KEY": self._key},
        )  # fmt: skip
        return [
            Competitor(name=r.get("source", ""), url=r.get("link", ""), title=r.get("title", ""),
                       price=str(r.get("price", "")), source="google shopping")
            for r in data.get("shopping", [])[:limit]
        ]  # fmt: skip


class FirecrawlSerp:
    """Used without a Google key. The order is Firecrawl's, so it is not stored as a Google rank."""

    def __init__(self, web: Web) -> None:
        self._web = web

    async def search(self, query: str, limit: int) -> SearchResult:
        return await self._web.search(query, limit)

    async def shopping(self, query: str, limit: int) -> list[Competitor]:
        return []  # Firecrawl has no shopping results


# --- AI answer engines ----------------------------------------------------------------


class OpenAISearch:
    name = "ChatGPT search"

    def __init__(self, http: Http, key: str, model: str = "gpt-4o") -> None:
        self._http, self._key, self._model = http, key, model

    async def ask(self, prompt: str) -> Answer:
        data = await self._http.post(
            "https://api.openai.com/v1/responses",
            {"model": self._model, "input": prompt, "store": False,
             "tools": [{"type": "web_search"}], "tool_choice": "required"},
            {"Authorization": f"Bearer {self._key}"},
        )  # fmt: skip
        parts = [
            c for o in data.get("output", []) if o.get("type") == "message"
            for c in o.get("content", []) if c.get("type") == "output_text"
        ]  # fmt: skip
        urls = [a["url"] for c in parts for a in c.get("annotations", []) if a.get("url")]
        return _answer(self.name, "\n".join(c["text"] for c in parts), urls)


class Perplexity:
    name = "Perplexity"

    def __init__(self, http: Http, key: str) -> None:
        self._http, self._key = http, key

    async def ask(self, prompt: str) -> Answer:
        data = await self._http.post(
            "https://api.perplexity.ai/chat/completions",
            {"model": "sonar", "messages": [{"role": "user", "content": prompt}]},
            {"Authorization": f"Bearer {self._key}"},
        )
        urls = [r["url"] for r in data.get("search_results") or [] if r.get("url")]
        text = data["choices"][0]["message"]["content"]
        return _answer(self.name, text, urls or data.get("citations") or [])


class GeminiSearch:
    name = "Gemini"

    def __init__(self, http: Http, key: str, model: str = "gemini-2.5-flash") -> None:
        self._http, self._key, self._model = http, key, model

    async def ask(self, prompt: str) -> Answer:
        data = await _gemini(
            self._http, self._key, self._model,
            {"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]},
        )  # fmt: skip
        first = (data.get("candidates") or [{}])[0]
        chunks = first.get("groundingMetadata", {}).get("groundingChunks", [])
        # Gemini returns redirect addresses. The title holds the site's own domain.
        urls = []
        for c in chunks:
            site = c.get("web", {}).get("title", "")
            urls.append(f"https://{site}" if re.fullmatch(r"[\w-]+(\.[\w-]+)+", site)
                        else c.get("web", {}).get("uri", ""))  # fmt: skip
        return _answer(self.name, _gemini_text(data), [u for u in urls if u])


def _answer(engine: str, text: str, urls: list[str]) -> Answer:
    # Tracking codes in an address can identify a person and split one page into many.
    clean = [u if "youtube.com/watch" in u else re.split(r"[?#]", u)[0] for u in urls]
    return Answer(engine=engine, text=text[:6000], urls=list(dict.fromkeys(clean)))


async def _gemini(http: Http, key: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    return await http.post(url, body, {"x-goog-api-key": key})  # the key stays out of the address


def _gemini_text(data: dict[str, Any]) -> str:
    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


# --- language models ------------------------------------------------------------------


class LanguageModel:
    """One provider and model, such as ``openai:gpt-4o``. Replies are checked against a type."""

    def __init__(self, http: Http, name: str, key: str) -> None:
        self.name = name
        self._provider, _, self._model = name.partition(":")
        self._http, self._key = http, key

    async def write(self, system: str, user: str, shape: type[T], temperature: float) -> T:
        schema = json.dumps(shape.model_json_schema())
        system += f"\n\nReply with one JSON object only, matching this JSON Schema:\n{schema}"
        problem = ""
        for _ in range(2):
            text = await self._ask(system, user + problem, temperature)
            try:
                return shape.model_validate_json(_json_part(text))
            except ValidationError as e:
                event("model_reply_unreadable", model=self.name, errors=e.error_count())
                fields = "; ".join(f"{x['loc']}: {x['msg']}" for x in e.errors()[:5])
                problem = f"\n\nYour last reply did not match the schema: {fields}"
        raise CallError(f"{self.name} did not return a readable reply.")

    async def _ask(self, system: str, user: str, temperature: float | None) -> str:
        try:
            return await self._call(system, user, temperature)
        except CallError as e:
            # Some newer models take no temperature.
            if e.status == 400 and "temperature" in e.body and temperature is not None:
                return await self._call(system, user, None)
            raise

    async def _call(self, system: str, user: str, temperature: float | None) -> str:
        heat = {} if temperature is None else {"temperature": temperature}
        if self._provider == "openai":
            data = await self._http.post(
                "https://api.openai.com/v1/chat/completions",
                {"model": self._model, "store": False, "response_format": {"type": "json_object"},
                 "messages": [{"role": "system", "content": system},
                              {"role": "user", "content": user}], **heat},
                {"Authorization": f"Bearer {self._key}"},
            )  # fmt: skip
            return str(data["choices"][0]["message"].get("content") or "")
        if self._provider == "anthropic":
            data = await self._http.post(
                "https://api.anthropic.com/v1/messages",
                {"model": self._model, "max_tokens": 16000, "system": system,
                 "messages": [{"role": "user", "content": user}], **heat},
                {"x-api-key": self._key, "anthropic-version": "2023-06-01"},
            )  # fmt: skip
            return "".join(b["text"] for b in data["content"] if b.get("type") == "text")
        config = {"responseMimeType": "application/json", **heat}
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": config,
        }
        return _gemini_text(await _gemini(self._http, self._key, self._model, body))


def _json_part(text: str) -> str:
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start >= 0 else text


def live(settings: Settings, http: Http) -> Services:
    k = settings.keys
    web = Firecrawl(http, k["firecrawl"])
    engines: list[Engine] = []
    if k["openai"]:
        engines.append(OpenAISearch(http, k["openai"]))
    if k["perplexity"]:
        engines.append(Perplexity(http, k["perplexity"]))
    if k["gemini"]:
        engines.append(GeminiSearch(http, k["gemini"]))
    return Services(
        web=web,
        serp=Serper(http, k["serper"]) if k["serper"] else FirecrawlSerp(web),
        engines=engines,
        writer=LanguageModel(http, settings.writer, k[settings.writer.partition(":")[0]]),
        judge=LanguageModel(http, settings.judge, k[settings.judge.partition(":")[0]]),
    )
