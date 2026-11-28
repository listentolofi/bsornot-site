"""
BS or Not? (bsornot.com) — Automated Legal Opportunity & Consulting Harvester
=============================================================================
Pulls strictly from legal public RSS feeds and open ATS JSON endpoints
(Remotive, We Work Remotely, Himalayas APAC, Jobicy) — zero scraping
behind login walls or paywalled job boards.

Tuned to capture:
- Manager-level, Lead, Director, and Consulting / Fractional Advisory roles
- Remote & APAC/PH-eligible Full-Time Roles, Part-Time & Freelance retainers
- AI Training, User Testing, and Creator/Affiliate Bounties

Uses Google Gemini API (GEMINI_API_KEY) to:
1. Enforce strict Philippine/APAC residency eligibility (rejects US/EU-only roles).
2. Convert foreign currencies (USD/AUD/SGD/EUR) into realistic PHP rates.
3. Generate original "What's the gig?" + "The Pitch vs. The Catch" summaries.
4. Output clean JSON into `daily_feed.json` for automatic live updates.
"""

import hashlib
import json
import os
import random
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

# Philippine Standard Time (UTC+8)
PHT = timezone(timedelta(hours=8))

OUTPUT_FILE = "daily_feed.json"
MAX_ITEMS_TO_KEEP = 65
MAX_NEW_PER_RUN = 10

# Legal, public RSS feeds & open APIs (No login walls, no paywalls)
PUBLIC_SOURCES = [
    {
        "name": "Remotive All Remote Jobs",
        "type": "json_remotive",
        "url": "https://remotive.com/api/remote-jobs?limit=40",
    },
    {
        "name": "We Work Remotely — Management & Finance",
        "type": "rss",
        "url": "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss",
    },
    {
        "name": "We Work Remotely — Customer Support",
        "type": "rss",
        "url": "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
    },
    {
        "name": "We Work Remotely — All Other Remote",
        "type": "rss",
        "url": "https://weworkremotely.com/categories/all-other-remote-jobs.rss",
    },
    {
        "name": "Himalayas — Remote APAC & Global Jobs",
        "type": "json_himalayas",
        "url": "https://himalayas.app/jobs/api?limit=45",
    },
    {
        "name": "Jobicy — Worldwide & APAC Remote Jobs",
        "type": "json_jobicy",
        "url": "https://jobicy.com/api/v2/remote-jobs?count=40",
    },
]

# Strict geo-exclusions so US/EU/UK-locked roles never pollute the PH feed
GEO_BLOCKLIST = [
    "us only",
    "usa only",
    "united states only",
    "u.s. only",
    "us citizens only",
    "must reside in the us",
    "must be located in the us",
    "us residents only",
    "north america only",
    "uk only",
    "united kingdom only",
    "eu only",
    "europe only",
    "european union only",
    "canada only",
    "australia only",
    "must be authorized to work in the united states",
    "w2 only",
    "w-2 only",
]

# High-value role keywords across ALL industries: Entry-level, Specialist, Supervisor, Manager, Executive & Consulting
PRIORITY_ROLE_KEYWORDS = [
    "supervisor",
    "team lead",
    "team leader",
    "manager",
    "senior manager",
    "general manager",
    "country manager",
    "director",
    "associate director",
    "managing director",
    "head of",
    "vp",
    "vice president",
    "chief",
    "executive",
    "consultant",
    "consulting",
    "advisory",
    "fractional",
    "strategist",
    "operations",
    "project manager",
    "program manager",
    "product manager",
    "account manager",
    "sales manager",
    "hr manager",
    "finance manager",
    "supply chain",
    "logistics",
    "healthcare",
    "engineering",
    "construction",
    "hospitality",
    "retail",
    "real estate",
    "executive assistant",
    "bookkeeper",
    "xero",
    "customer success",
    "support",
    "ai trainer",
    "annotator",
    "evaluator",
    "editor",
    "marketing",
    "seo",
    "philippines",
    "apac",
    "asia",
    "worldwide",
    "anywhere",
]


def fetch_url(url: str, timeout: int = 20) -> str:
    """Fetches a public URL with a clear, honest User-Agent header."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BSorNot-PH-FeedCurator/1.0 (+https://bsornot.com; contact: admin@bsornot.com)",
            "Accept": "application/json, application/rss+xml, application/xml, text/xml",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def strip_html(raw_html: str) -> str:
    """Strips HTML tags and collapses whitespace cleanly."""
    clean = re.sub(r"<[^>]+>", " ", raw_html or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean[:2200]


def make_stable_id(url: str, title: str) -> str:
    """Creates a deterministic ID so existing listings are never duplicated."""
    digest = hashlib.sha256(f"{url}|{title}".encode("utf-8")).hexdigest()[:12]
    return f"auto-{digest}"


def is_ph_compatible(title: str, location: str, description: str) -> bool:
    """Filters out US/EU-locked jobs and prioritizes PH/APAC/Worldwide roles."""
    haystack = f"{title} {location} {description[:800]}".lower()
    if any(blocked in haystack for blocked in GEO_BLOCKLIST):
        return False

    loc_lower = (location or "").lower()
    good_loc = any(
        k in loc_lower
        for k in ["anywhere", "worldwide", "global", "philippines", "apac", "asia", "remote", ""]
    )
    good_role = any(k in haystack for k in PRIORITY_ROLE_KEYWORDS)
    return good_loc and good_role


def parse_sources() -> list[dict]:
    """Fetches and normalizes candidate items from all legal public feeds."""
    candidates = []

    for src in PUBLIC_SOURCES:
        try:
            raw = fetch_url(src["url"])
            if src["type"] == "json_remotive":
                data = json.loads(raw)
                for job in data.get("jobs", []):
                    title = job.get("title", "").strip()
                    company = job.get("company_name", "").strip()
                    url = job.get("url", "").strip()
                    loc = job.get("candidate_required_location", "Worldwide")
                    salary = job.get("salary", "")
                    desc = strip_html(job.get("description", ""))
                    if title and url and is_ph_compatible(title, loc, desc):
                        candidates.append(
                            {
                                "id": make_stable_id(url, title),
                                "raw_title": f"{title} ({company})" if company else title,
                                "company": company,
                                "location": loc,
                                "salary_hint": salary,
                                "description": desc,
                                "url": url,
                                "source": src["name"],
                            }
                        )

            elif src["type"] == "json_himalayas":
                data = json.loads(raw)
                for job in data.get("jobs", []):
                    title = job.get("title", "").strip()
                    company = job.get("companyName", "").strip()
                    url = job.get("applicationLink") or job.get("guid") or ""
                    restrictions = ", ".join(job.get("locationRestrictions") or []) or "Worldwide"
                    min_sal = job.get("minSalary")
                    max_sal = job.get("maxSalary")
                    currency = job.get("currency", "USD")
                    salary = f"{currency} {min_sal}-{max_sal}" if min_sal else ""
                    desc = strip_html(job.get("description", "") or job.get("excerpt", ""))
                    if title and url and is_ph_compatible(title, restrictions, desc):
                        candidates.append(
                            {
                                "id": make_stable_id(url, title),
                                "raw_title": f"{title} ({company})" if company else title,
                                "company": company,
                                "location": restrictions,
                                "salary_hint": salary,
                                "description": desc,
                                "url": url.strip(),
                                "source": src["name"],
                            }
                        )

            elif src["type"] == "rss":
                root = ET.fromstring(raw)
                for item in root.findall(".//item")[:25]:
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    region = (item.findtext("region") or "Worldwide").strip()
                    desc = strip_html(item.findtext("description") or "")
                    if title and link and is_ph_compatible(title, region, desc):
                        candidates.append(
                            {
                                "id": make_stable_id(link, title),
                                "raw_title": title,
                                "company": "",
                                "location": region,
                                "salary_hint": "",
                                "description": desc,
                                "url": link,
                                "source": src["name"],
                            }
                        )

            elif src["type"] == "json_jobicy":
                data = json.loads(raw)
                for job in data.get("jobs", []):
                    title = (job.get("jobTitle") or "").strip()
                    company = (job.get("companyName") or "").strip()
                    url = (job.get("url") or "").strip()
                    loc = (job.get("jobGeo") or "Anywhere").strip()
                    min_sal = job.get("annualSalaryMin")
                    max_sal = job.get("annualSalaryMax")
                    curr = job.get("salaryCurrency") or "USD"
                    salary = f"{curr} {min_sal}-{max_sal}/yr" if min_sal else ""
                    desc = strip_html(job.get("jobDescription") or job.get("jobExcerpt") or "")
                    if title and url and is_ph_compatible(title, loc, desc):
                        candidates.append(
                            {
                                "id": make_stable_id(url, title),
                                "raw_title": f"{title} ({company})" if company else title,
                                "company": company,
                                "location": loc,
                                "salary_hint": salary,
                                "description": desc,
                                "url": url,
                                "source": src["name"],
                            }
                        )

        except Exception as exc:
            print(f"[WARN] Skipped source '{src['name']}': {exc}")

    # Deduplicate candidates by ID
    unique = {}
    for c in candidates:
        unique[c["id"]] = c
    return list(unique.values())


def enrich_with_gemini(candidate: dict, api_key: str, order_num: int) -> dict | None:
    """
    Calls Gemini API with automatic retry and fallback model to verify PH eligibility
    and generate an original 'What's the gig?' + 'The Pitch vs. The Catch' JSON card.
    """
    models_to_try = ["gemini-flash-latest", "gemini-2.5-flash-lite"]

    prompt = f"""
You are the lead consumer-advocate editor for BS or Not? (bsornot.com), a Philippine career & gig transparency platform.
Analyze this public job/consulting posting and return ONLY valid JSON (no markdown fences).

If this role strictly excludes applicants living in the Philippines (e.g. requires US/UK/EU/Canada residency or work authorization), return:
{{"eligible_ph": false}}

Otherwise, return a single JSON object with these exact keys:
{{
  "eligible_ph": true,
  "title": "Clean, plain-English headline including seniority (e.g., Supervisor, Manager, Director, Executive, Consultant, or Entry-Level) and industry/region",
  "workType": "Full-Time Roles" OR "Part-Time & Freelance" OR "Quick Gigs & Bounties",
  "workSetup": "100% Remote" OR "Hybrid (Metro Manila)" OR "On-Site",
  "category": "Remote Jobs & VA" OR "AI Training & Micro-Tasks" OR "Paid User Testing" OR "Affiliate & UGC Bounties",
  "skill": "No Experience" OR "Skilled / Portfolio" OR "Supervisor / Manager / Exec",
  "score": integer 65 to 96 (honest legitimacy/value score),
  "rate": "Realistic PHP conversion string (use $1 = ₱58, e.g. '₱85,000–₱115,000/mo' or '₱1,200/hr consulting')",
  "hourlyEquiv": integer estimated PHP per hour for sorting,
  "wallets": array chosen from ["Wise", "Local Bank", "GCash", "Maya", "PayPal"],
  "plainEnglish": "2 original sentences explaining what the worker/consultant actually does day-to-day and how payout works in PH.",
  "pitch": "1-2 sentences summarizing the employer's main selling point.",
  "catch": "1-2 sentences exposing real fine print for Filipino workers (e.g. independent contractor BIR 8% tax/SSS self-filing, night shift hours, unstated salary range, or multi-stage consulting case test).",
  "payoutRail": "Expected PH cashout rail (e.g., 'Wise USD/AUD transfer → Direct BPI/BDO/SeaBank deposit')",
  "requirements": "Concise PH applicant requirements (experience, tools, internet)."
}}

Raw Posting Data:
- Title: {candidate['raw_title']}
- Location Restriction: {candidate['location']}
- Salary Hint: {candidate['salary_hint'] or 'Not explicitly listed'}
- Source: {candidate['source']}
- Excerpt: {candidate['description'][:1500]}
""".strip()

    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.25,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")

    for model_name in models_to_try:
        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={api_key}"
        )
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                text = body["candidates"][0]["content"]["parts"][0]["text"].strip()
                parsed = json.loads(text)
                if not parsed.get("eligible_ph"):
                    return None

                return {
                    "id": candidate["id"],
                    "addedOrder": order_num,
                    "addedToday": True,
                    "workType": parsed.get("workType", "Full-Time Roles"),
                    "workSetup": parsed.get("workSetup", "100% Remote"),
                    "category": parsed.get("category", "Remote Jobs & VA"),
                    "skill": parsed.get("skill", "Skilled / Portfolio"),
                    "score": int(parsed.get("score", 85)),
                    "rate": parsed.get("rate", "Competitive USD/PHP Rate"),
                    "hourlyEquiv": int(parsed.get("hourlyEquiv", 450)),
                    "title": parsed.get("title", candidate["raw_title"]),
                    "wallets": parsed.get("wallets") or ["Wise", "Local Bank"],
                    "plainEnglish": parsed.get("plainEnglish", ""),
                    "pitch": parsed.get("pitch", ""),
                    "catch": parsed.get("catch", ""),
                    "payoutRail": parsed.get("payoutRail", "Wise / Local Bank PHP transfer"),
                    "requirements": parsed.get("requirements", "Relevant experience & reliable fiber internet."),
                    "directCareers": True,
                    "sourceLabel": f"Public Feed ({candidate['source']} — Direct Link)",
                    "sourceUrl": candidate["url"],
                }
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 503):
                print(f"[INFO] {model_name} busy ({exc.code}), waiting 8s before fallback...")
                time.sleep(8)
                continue
            print(f"[WARN] Gemini enrichment failed for '{candidate['raw_title']}': {exc}")
            return None
        except Exception as exc:
            print(f"[INFO] {model_name} timeout/error ({exc}), trying fallback...")
            time.sleep(4)
            continue

    print(f"[WARN] All models busy for '{candidate['raw_title']}' — will retry next run.")
    return None


def load_existing_feed() -> list[dict]:
    """Loads existing listings from daily_feed.json if present."""
    if not os.path.exists(OUTPUT_FILE):
        return []
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and isinstance(data.get("listings"), list):
                return data["listings"]
    except Exception:
        pass
    return []


def main():
    now_pht = datetime.now(PHT)
    today_str = now_pht.strftime("%Y-%m-%d")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()

    existing_items = load_existing_feed()

    # Keep curated evergreen Insurance listings protected from the 65-job rolling trim
    curated_insurance = [item for item in existing_items if item.get("category") == "Insurance"]
    existing_jobs = [item for item in existing_items if item.get("category") != "Insurance"]
    existing_ids = {item.get("id") for item in existing_jobs if item.get("id")}

    for item in existing_jobs:
        item["addedToday"] = item.get("scrapedDatePHT") == today_str

    if not api_key:
        print("[INFO] GEMINI_API_KEY not set — preserving existing daily_feed.json safely.")
        if not os.path.exists(OUTPUT_FILE):
            with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "updatedAtPHT": now_pht.strftime("%Y-%m-%d %I:%M %p PHT"),
                        "listings": existing_jobs + curated_insurance,
                    },
                    f,
                    indent=2,
                    ensure_ascii=False,
                )
        return

    candidates = parse_sources()
    fresh_candidates = [c for c in candidates if c["id"] not in existing_ids]
    random.shuffle(fresh_candidates)
    print(f"[INFO] Found {len(candidates)} PH-compatible candidates ({len(fresh_candidates)} new).")

    base_order = max([int(i.get("addedOrder", 35)) for i in existing_jobs] + [35]) + 1
    newly_added = []

    for idx, cand in enumerate(fresh_candidates[:MAX_NEW_PER_RUN]):
        enriched = enrich_with_gemini(cand, api_key, base_order + idx)
        if enriched:
            enriched["scrapedDatePHT"] = today_str
            newly_added.append(enriched)
            print(f"[ADDED] {enriched['title']}")
        time.sleep(6.5)

    trimmed_jobs = (newly_added + existing_jobs)[:MAX_ITEMS_TO_KEEP]
    combined = trimmed_jobs + curated_insurance

    output_payload = {
        "updatedAtPHT": now_pht.strftime("%Y-%m-%d %I:%M %p PHT"),
        "count": len(combined),
        "listings": combined,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output_payload, f, indent=2, ensure_ascii=False)

    print(f"[DONE] Saved {len(combined)} total listings ({len(trimmed_jobs)} jobs + {len(curated_insurance)} insurance) to {OUTPUT_FILE} at {output_payload['updatedAtPHT']}.")


if __name__ == "__main__":
    main()
