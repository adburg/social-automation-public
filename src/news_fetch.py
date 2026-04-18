"""
news_fetch.py — RSS news fetch + Claude summarization for Mode C (automated).

Pulls recent articles from configured RSS feeds, filters by relevance keywords,
summarizes 3-5 items using the Claude API, and returns a brief string suitable
for use as a content generation prompt.
"""

import os
import time
from datetime import datetime, timezone, timedelta

import openai
import feedparser

MODEL = "gpt-4.1-mini"


def fetch_news_brief(config: dict) -> dict | str:
    """
    Fetch RSS feeds defined in config, filter by relevance keywords,
    summarize with OpenAI, and return a structured dict.

    Returns:
        A dict with keys "brief", "source_url", "key_stats", or "" if no relevant articles found.

    Raises:
        RuntimeError: if OPENAI_API_KEY is not set.
    """
    news_cfg = config.get("news_fetch", {})
    sources: list[str] = news_cfg.get("sources", [])
    keywords: list[str] = [kw.lower() for kw in news_cfg.get("relevance_keywords", [])]

    articles = _fetch_articles(sources, keywords, max_articles=5)
    if not articles:
        return ""

    return _summarize(articles, config)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fetch_articles(sources: list[str], keywords: list[str], max_articles: int) -> list[dict]:
    """Parse RSS feeds and return up to max_articles relevant entries."""
    collected = []
    for url in sources:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries:
                title = entry.get("title", "")
                summary = entry.get("summary", entry.get("description", ""))
                combined = (title + " " + summary).lower()
                published = entry.get("published_parsed")
                if published:
                    age = datetime.now(timezone.utc) - datetime.fromtimestamp(
                        time.mktime(published), tz=timezone.utc
                    )
                    if age > timedelta(days=30):
                        continue

                if not keywords or any(kw in combined for kw in keywords):
                    collected.append({
                        "title": title,
                        "summary": summary[:400],
                        "link": entry.get("link", ""),
                    })
                if len(collected) >= max_articles:
                    break
        except Exception as exc:
            print(f"[news_fetch] Warning: failed to parse feed {url}: {exc}")
        if len(collected) >= max_articles:
            break
    return collected[:max_articles]


def _summarize(articles: list[dict], config: dict) -> dict:
    """Use OpenAI to produce a structured news brief from the collected articles."""
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY environment variable is not set")

    industry = config["customer"]["industry"]
    language = config["customer"]["language"]

    # Use the most relevant article's URL as the source
    source_url = articles[0].get("link", "") if articles else ""

    articles_text = "\n\n".join(
        f"Title: {a['title']}\nURL: {a['link']}\nSummary: {a['summary']}" for a in articles
    )

    prompt = (
        f"You are summarizing Norwegian business news for a social media content writer "
        f"working in the {industry} industry. Language: {language}.\n\n"
        f"Here are {len(articles)} recent news articles:\n\n"
        f"{articles_text}\n\n"
        f"Produce a structured summary with three parts:\n"
        f"1. BRIEF: A 3-4 sentence summary (in Norwegian if language=no) of the most relevant "
        f"news angle for Norwegian SMB owners. Be specific about what happened and why it matters.\n"
        f"2. KEY_STATS: Extract 2-3 concrete numbers, percentages, or named entities from the "
        f"articles (e.g. '47% av norske SMB-er...', 'NOK 2,3 milliarder...'). If none exist, write 'Ingen konkrete tall funnet'.\n"
        f"3. SOURCE_URL: The URL of the single most relevant article.\n\n"
        f"Respond in exactly this format:\n"
        f"BRIEF: <text>\n"
        f"KEY_STATS: <text>\n"
        f"SOURCE_URL: <url>"
    )

    client = openai.OpenAI()
    response = client.chat.completions.create(
        model=MODEL,
        max_tokens=500,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = response.choices[0].message.content.strip()

    # Parse the structured response
    result = {"brief": "", "key_stats": "", "source_url": source_url}
    for line in raw.splitlines():
        if line.startswith("BRIEF:"):
            result["brief"] = line[len("BRIEF:"):].strip()
        elif line.startswith("KEY_STATS:"):
            result["key_stats"] = line[len("KEY_STATS:"):].strip()
        elif line.startswith("SOURCE_URL:"):
            result["source_url"] = line[len("SOURCE_URL:"):].strip()

    # Fallback: if parsing failed, use raw text as brief
    if not result["brief"]:
        result["brief"] = raw

    return result
