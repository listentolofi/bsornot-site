import datetime
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

OUTPUT_PATH = Path(os.environ.get("FEED_OUTPUT_PATH", "daily_feed.json"))
MAX_ITEMS = int(os.environ.get("MAX_FEED_ITEMS", "15"))

# Public job RSS feeds (PH/remote focus) — non-blocking if any endpoint is slow or unreachable
RSS_FEEDS = [
    "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
    "https://weworkremotely.com/categories/remote-back-office-support-jobs.rss",
    "https://weworkremotely.com/remote-jobs.rss",
]

# Strictly excluded spam/promo terms so fintech/loan/scam pitches never pollute the job feed
BLOCKED_TERMS = [
    "payday loan",
    "instant loan",
    "credit card promo",
    "vip task",
    "pay a fee",
    "upfront fee",
    "crypto signal",
    "mlm",
    "pyramid",
]

FALLBACK_ITEMS: list[dict[str, Any]] = [
    {
        "id": "bpo-wfm-real-time-analyst",
        "addedOrder": 101,
        "addedToday": True,
        "workType": "Full-Time Roles",
        "workSetup": "100% Remote",
        "category": "Operations & Leadership",
        "skill": "Skilled / Portfolio",
        "score": 86,
        "rate": "₱48,000–₱72,000/mo",
        "hourlyEquiv": 345,
        "title": "Real-Time Workforce Management (RTM / WFM) Analyst — Remote",
        "wallets": ["Wise", "Local Bank"],
        "plainEnglish": "Monitor live call, chat, and back-office queues, adjust staffing intervals, and flag SLA dips before they snowball.",
        "pitch": "Structured WFM rhythm with clear daily metrics, remote setup, and strong pay for analysts who read interval data fast.",
        "catchText": "Requires shifting schedules to cover peak client hours, fast decision-making during queue spikes, and strict adherence to reporting cutoffs.",
        "applyUrl": "https://www.linkedin.com/jobs",
    },
    {
        "id": "executive-assistant-founder-ops",
        "addedOrder": 102,
        "addedToday": True,
        "workType": "Full-Time Roles",
        "workSetup": "100% Remote",
        "category": "Remote VA & Operations",
        "skill": "Supervisor / Manager / Exec",
        "score": 85,
        "rate": "₱65,000–₱95,000/mo",
        "hourlyEquiv": 460,
        "title": "Senior Executive Assistant & Process Documentation Lead (Remote)",
        "wallets": ["Wise", "Local Bank"],
        "plainEnglish": "Turn founder notes and recurring workflows into clean SOPs, manage travel/calendars, and track weekly deliverables.",
        "pitch": "High-trust remote role with direct executive visibility and solid monthly compensation.",
        "catchText": "Priorities shift quickly when client goals change, and after-hours escalations can pop up around launches or travel.",
        "applyUrl": "https://www.onlinejobs.ph",
    },
    {
        "id": "qa-audit-specialist-support",
        "addedOrder": 103,
        "addedToday": True,
        "workType": "Part-Time & Freelance",
        "workSetup": "100% Remote",
        "category": "Customer Support & Chat",
        "skill": "Skilled / Portfolio",
        "score": 83,
        "rate": "₱420–₱700/hr",
        "hourlyEquiv": 560,
        "title": "Customer Support Quality Assurance (QA) & Calibration Reviewer",
        "wallets": ["Wise", "PayPal"],
        "plainEnglish": "Score support tickets and chat transcripts against quality rubrics and write short coaching notes for agents.",
        "pitch": "No live customer calls and flexible hours once weekly calibration and audit quotas are understood.",
        "catchText": "Calibration debates with team leads happen often, and audit volume can dip if client ticket counts slow down.",
        "applyUrl": "https://www.upwork.com",
    },
    {
        "id": "ai-red-teaming-taglish-safety",
        "addedOrder": 104,
        "addedToday": True,
        "workType": "Part-Time & Freelance",
        "workSetup": "100% Remote",
        "category": "AI Training & Micro-Tasks",
        "skill": "No Experience",
        "score": 81,
        "rate": "₱650–₱1,050/hr ($11–$18)",
        "hourlyEquiv": 850,
        "title": "AI Safety & Edge-Case Prompt Tester (English / Taglish)",
        "wallets": ["PayPal", "Wise"],
        "plainEnglish": "Test how AI models handle tricky edge cases, ambiguous instructions, and policy boundaries, then log clear ratings.",
        "pitch": "Competitive hourly pay when active projects are open, with zero commute.",
        "catchText": "Project batches come and go without warning, strict guideline updates require re-testing, and cashout fees vary by wallet.",
        "applyUrl": "https://outlier.ai",
    },
    {
        "id": "short-form-hook-scriptwriter",
        "addedOrder": 105,
        "addedToday": True,
        "workType": "Quick Gigs & Bounties",
        "workSetup": "100% Remote",
        "category": "Content & UGC Gigs",
        "skill": "Skilled / Portfolio",
        "score": 78,
        "rate": "₱1,500–₱4,000 per 5-script pack",
        "hourlyEquiv": 550,
        "title": "Short-Form Video Hook & Script Writer (TikTok / YouTube Shorts)",
        "wallets": ["GCash", "Maya", "Wise"],
        "plainEnglish": "Write punchy 30-to-60-second video scripts with clear opening hooks and callouts for creators or small brands.",
        "pitch": "Fast turnaround per batch and easy to stack alongside a primary job.",
        "catchText": "Clients sometimes ask for rewrites to match their personal voice, and per-pack pay is only worth it if you draft quickly.",
        "applyUrl": "https://www.upwork.com",
    },
]


def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", no_tags).strip()


def is_blocked(text: str) -> bool:
    low = text.lower()
    return any(term in low for term in BLOCKED_TERMS)


def classify_item(title: str, summary: str) -> dict[str, Any]:
    blob = f"{title} {summary}".lower()

    if any(k in blob for k in ["ai", "rlhf", "prompt", "annotation", "data label", "llm"]):
        category = "AI Training & Micro-Tasks"
        work_type = "Part-Time & Freelance"
        rate = "₱550–₱1,000/hr ($9–$17)"
        hourly_equiv = 775
        score = 81
    elif any(k in blob for k in ["manager", "director", "lead", "head of", "operations", "wfm", "compliance"]):
        category = "Operations & Leadership"
        work_type = "Full-Time Roles"
        rate = "₱65,000–₱120,000/mo"
        hourly_equiv = 530
        score = 84
    elif any(k in blob for k in ["virtual assistant", "va", "executive assistant", "admin", "bookkeep", "back office"]):
        category = "Remote VA & Operations"
        work_type = "Full-Time Roles"
        rate = "₱45,000–₱80,000/mo"
        hourly_equiv = 360
        score = 82
    elif any(k in blob for k in ["video", "ugc", "tiktok", "content", "copywriter", "script", "design", "social media"]):
        category = "Content & UGC Gigs"
        work_type = "Quick Gigs & Bounties"
        rate = "₱1,500–₱5,000 per deliverable"
        hourly_equiv = 500
        score = 76
    else:
        category = "Customer Support & Chat"
        work_type = "Full-Time Roles"
        rate = "₱28,000–₱48,000/mo"
        hourly_equiv = 220
        score = 80

    if any(k in blob for k in ["director", "manager", "head of", "lead", "senior"]):
        skill = "Supervisor / Manager / Exec"
    elif any(k in blob for k in ["entry", "junior", "no experience", "trainee", "assistant"]):
        skill = "No Experience"
    else:
        skill = "Skilled / Portfolio"

    return {
        "category": category,
        "workType": work_type,
        "rate": rate,
        "hourlyEquiv": hourly_equiv,
        "skill": skill,
        "score": score,
    }


def fetch_rss_items(url: str, timeout: int = 12) -> list[dict[str, Any]]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BSorNotFeedBot/1.0 (+https://bsornot.com)",
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    entries: list[dict[str, Any]] = []

    # Handle standard RSS <item> elements
    for idx, item in enumerate(root.findall(".//item")):
        title = clean_text(item.findtext("title"))
        link = clean_text(item.findtext("link"))
        desc = clean_text(item.findtext("description"))

        if not title or not link or not link.startswith("http"):
            continue
        if is_blocked(f"{title} {desc}"):
            continue

        meta = classify_item(title, desc)
        slug_hash = hashlib.sha256(f"{title}|{link}".encode("utf-8")).hexdigest()[:10]
        short_desc = desc[:210] + ("..." if len(desc) > 210 else "")

        entries.append(
            {
                "id": f"rss-{slug_hash}",
                "addedOrder": idx + 1,
                "addedToday": True,
                "workType": meta["workType"],
                "workSetup": "100% Remote",
                "category": meta["category"],
                "skill": meta["skill"],
                "score": meta["score"],
                "rate": meta["rate"],
                "hourlyEquiv": meta["hourlyEquiv"],
                "title": title[:140],
                "wallets": ["Wise", "PayPal", "Local Bank"],
                "plainEnglish": short_desc or f"Remote role listed via feed: {title[:120]}.",
                "pitch": "Direct listing from a public remote job feed with clear role scope and remote work setup.",
                "catchText": "Confirm exact compensation, time-zone overlap, contract vs. employee status, and payout terms directly in the job posting before applying.",
                "applyUrl": link,
            }
        )

    return entries


def build_feed() -> dict[str, Any]:
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for feed_url in RSS_FEEDS:
        try:
            fetched = fetch_rss_items(feed_url)
            for item in fetched:
                if item["id"] not in seen_ids:
                    seen_ids.add(item["id"])
                    collected.append(item)
                if len(collected) >= MAX_ITEMS:
                    break
        except (urllib.error.URLError, urllib.error.HTTPError, ET.ParseError, TimeoutError, OSError):
            continue
        if len(collected) >= MAX_ITEMS:
            break

    # Always guarantee at least the curated fallback items so daily_feed.json is never sparse or empty
    for fb in FALLBACK_ITEMS:
        if len(collected) >= MAX_ITEMS:
            break
        if fb["id"] not in seen_ids:
            seen_ids.add(fb["id"])
            collected.append(fb)

    for order_idx, entry in enumerate(collected, start=1):
        entry["addedOrder"] = order_idx

    now_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return {
        "updatedAt": now_utc,
        "items": collected[:MAX_ITEMS],
    }


def main() -> None:
    payload = build_feed()
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(payload['items'])} items to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
