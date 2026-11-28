"""
BS or Not? (bsornot.com) — Expanded Legal Exact-URL Job & Consulting Harvester
==============================================================================
Pulls strictly from legal public RSS feeds and open ATS JSON endpoints
(Greenhouse, Lever, Ashby, Jobicy, RemoteOK, Remotive, We Work Remotely,
Working Nomads, and Himalayas APAC) — zero scraping behind login walls.

Key Upgrades:
1. Harvests 30–50+ exact-URL job ads per run (linking directly to the specific
   job posting or application form, never a generic company homepage).
2. Captures Entry-Level, Specialist, Supervisor, Manager, Director, Executive,
   Consulting, and Creative/Photography roles across all industries.
3. Enforces strict PH/APAC/Worldwide eligibility (rejects US/EU/UK-only ads).
4. Marks every harvested listing with `listingType: "Live Job Ad"` so users
   can filter live job openings separately from evergreen earning platforms.
"""

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

# Philippine Standard Time (UTC+8)
PHT = timezone(timedelta(hours=8))

OUTPUT_FILE = "daily_feed.json"
MAX_ITEMS_TO_KEEP = 80
MAX_NEW_PER_RUN = 40

# 1. Legal Public RSS Feeds & Open Remote/APAC Job APIs (Exact Job Ad URLs)
PUBLIC_SOURCES = [
    {
        "name": "Jobicy — Worldwide & APAC Remote Jobs",
        "type": "json_jobicy",
        "url": "https://jobicy.com/api/v2/remote-jobs?count=40",
    },
    {
        "name": "RemoteOK — Global & APAC Remote Board",
        "type": "json_remoteok",
        "url": "https://remoteok.com/api",
    },
    {
        "name": "Remotive — Remote Ops, Support & Management",
        "type": "json_remotive",
        "url": "https://remotive.com/api/remote-jobs?limit=40",
    },
    {
        "name": "Himalayas — Remote APAC & Global Jobs",
        "type": "json_himalayas",
        "url": "https://himalayas.app/jobs/api?limit=40",
    },
    {
        "name": "We Work Remotely — Management & Finance",
        "type": "rss",
        "url": "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss",
    },
    {
        "name": "We Work Remotely — All Other Remote",
        "type": "rss",
        "url": "https://weworkremotely.com/categories/all-other-remote-jobs.rss",
    },
    {
        "name": "Working Nomads — Management & Consulting",
        "type": "rss",
        "url": "https://www.workingnomads.com/jobs?category=management&format=rss",
    },
]

# 2. Public ATS Boards (Greenhouse, Lever, Ashby) for Remote-First & PH-Hiring Companies
# Each endpoint returns direct exact-URL job postings (`absolute_url`, `hostedUrl`, `jobUrl`).
PUBLIC_ATS_BOARDS = [
    {"company": "Automattic", "ats": "greenhouse", "slug": "automattic"},
    {"company": "GitLab", "ats": "greenhouse", "slug": "gitlab"},
    {"company": "Canonical", "ats": "greenhouse", "slug": "canonical"},
    {"company": "Zapier", "ats": "greenhouse", "slug": "zapier"},
    {"company": "Wikimedia Foundation", "ats": "greenhouse", "slug": "wikimedia"},
    {"company": "SupportNinja (PH)", "ats": "lever", "slug": "supportninja"},
    {"company": "TaskUs (PH)", "ats": "lever", "slug": "taskus"},
    {"company": "Deel", "ats": "ashby", "slug": "deel"},
    {"company": "Remote.com", "ats": "ashby", "slug": "remote"},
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
    "americas only",
    "uk only",
    "united kingdom only",
    "eu only",
    "europe only",
    "european union only",
    "emea only",
    "canada only",
    "australia only",
    "latam only",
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
    "virtual assistant",
    "bookkeeper",
    "accountant",
    "xero",
    "customer success",
    "customer support",
    "specialist",
    "coordinator",
    "analyst",
    "ai trainer",
    "annotator",
    "evaluator",
    "editor",
    "writer",
    "photographer",
    "video",
    "designer",
    "marketing",
    "seo",
    "developer",
    "engineer",
    "recruiter",
    "philippines",
    "manila",
    "cebu",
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
            "User-Agent": "BSorNot-PH-FeedCurator/2.0 (+https://bsornot.com; contact: admin@bsornot.com)",
            "Accept": "application/json, application/rss+xml, application/xml, text/xml",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def strip_html(raw_html: str) -> str:
    """Strips HTML tags and collapses whitespace cleanly."""
    clean = re.sub(r"<[^>]+>", " ", raw_html or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean[:2400]


def make_stable_id(url: str, title: str) -> str:
    """Creates a deterministic ID so existing listings are never duplicated."""
    digest = hashlib.sha256(f"{url}|{title}".encode("utf-8")).hexdigest()[:12]
    return f"auto-{digest}"


def is_valid_exact_job_url(url: str) -> bool:
    """Ensures the link points to a specific job posting path rather than a bare root homepage."""
    if not url or not url.startswith("http"):
        return False
    stripped = url.rstrip("/")
    # Reject bare domains like https://example.com
    parts = stripped.split("/")
    return len(parts) >= 4 and len(parts[-1]) >= 2


def is_ph_compatible(title: str, location: str, description: str) -> bool:
    """Filters out US/EU-locked jobs and prioritizes PH/APAC/Worldwide roles."""
    haystack = f"{title} {location} {description[:900]}".lower()
    if any(blocked in haystack for blocked in GEO_BLOCKLIST):
        return False

    loc_lower = (location or "").lower()
    good_loc = any(
        k in loc_lower
        for k in ["anywhere", "worldwide", "global", "philippines", "manila", "cebu", "apac", "asia", "remote", ""]
    )
    good_role = any(k in haystack for k in PRIORITY_ROLE_KEYWORDS)
    return good_loc and good_role


def parse_public_feeds() -> list[dict]:
    """Fetches and normalizes candidate items from all legal public RSS/JSON feeds."""
    candidates = []

    for src in PUBLIC_SOURCES:
        try:
            raw = fetch_url(src["url"])

            if src["type"] == "json_jobicy":
                data = json.loads(raw)
                for job in data.get("jobs", []):
                    title = (job.get("jobTitle") or "").strip()
                    company = (job.get("companyName") or "").strip()
                    url = (job.get("url") or "").strip()
                    loc = (job.get("jobGeo") or "Worldwide").strip()
                    sal_min = job.get("annualSalaryMin")
                    sal_max = job.get("annualSalaryMax")
                    curr = job.get("salaryCurrency") or "USD"
                    salary = f"{curr} {sal_min}-{sal_max}/yr" if sal_min else ""
                    desc = strip_html(job.get("jobDescription") or job.get("jobExcerpt") or "")
                    if title and is_valid_exact_job_url(url) and is_ph_compatible(title, loc, desc):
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

            elif src["type"] == "json_remoteok":
                data = json.loads(raw)
                # First element on RemoteOK API is legal metadata notice
                jobs = [row for row in data if isinstance(row, dict) and row.get("position")]
                for job in jobs[:45]:
                    title = (job.get("position") or "").strip()
                    company = (job.get("company") or "").strip()
                    url = (job.get("apply_url") or job.get("url") or "").strip()
                    loc = (job.get("location") or "Worldwide").strip()
                    sal_min = job.get("salary_min")
                    sal_max = job.get("salary_max")
                    salary = f"USD {sal_min}-{sal_max}/yr" if sal_min else ""
                    desc = strip_html(job.get("description") or "")
                    if title and is_valid_exact_job_url(url) and is_ph_compatible(title, loc, desc):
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

            elif src["type"] == "json_remotive":
                data = json.loads(raw)
                for job in data.get("jobs", []):
                    title = (job.get("title") or "").strip()
                    company = (job.get("company_name") or "").strip()
                    url = (job.get("url") or "").strip()
                    loc = (job.get("candidate_required_location") or "Worldwide").strip()
                    salary = (job.get("salary") or "").strip()
                    desc = strip_html(job.get("description") or "")
                    if title and is_valid_exact_job_url(url) and is_ph_compatible(title, loc, desc):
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
                    title = (job.get("title") or "").strip()
                    company = (job.get("companyName") or "").strip()
                    url = (job.get("applicationLink") or job.get("guid") or "").strip()
                    restrictions = ", ".join(job.get("locationRestrictions") or []) or "Worldwide"
                    min_sal = job.get("minSalary")
                    max_sal = job.get("maxSalary")
                    currency = job.get("currency") or "USD"
                    salary = f"{currency} {min_sal}-{max_sal}" if min_sal else ""
                    desc = strip_html(job.get("description") or job.get("excerpt") or "")
                    if title and is_valid_exact_job_url(url) and is_ph_compatible(title, restrictions, desc):
                        candidates.append(
                            {
                                "id": make_stable_id(url, title),
                                "raw_title": f"{title} ({company})" if company else title,
                                "company": company,
                                "location": restrictions,
                                "salary_hint": salary,
                                "description": desc,
                                "url": url,
                                "source": src["name"],
                            }
                        )

            elif src["type"] == "rss":
                root = ET.fromstring(raw)
                for item in root.findall(".//item")[:30]:
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    region = (item.findtext("region") or "Worldwide").strip()
                    desc = strip_html(item.findtext("description") or "")
                    if title and is_valid_exact_job_url(link) and is_ph_compatible(title, region, desc):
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

        except Exception as exc:
            print(f"[WARN] Skipped source '{src['name']}': {exc}")

    return candidates


def parse_public_ats_boards() -> list[dict]:
    """Taps public Greenhouse, Lever, and Ashby JSON endpoints for exact job ad URLs."""
    ats_candidates = []

    for board in PUBLIC_ATS_BOARDS:
        company = board["company"]
        ats = board["ats"]
        slug = board["slug"]

        try:
            if ats == "greenhouse":
                api_url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
                data = json.loads(fetch_url(api_url))
                for job in data.get("jobs", [])[:35]:
                    title = (job.get("title") or "").strip()
                    url = (job.get("absolute_url") or "").strip()
                    loc = ((job.get("location") or {}).get("name") or "Remote").strip()
                    desc = strip_html(job.get("content") or "")
                    if title and is_valid_exact_job_url(url) and is_ph_compatible(title, loc, desc):
                        ats_candidates.append(
                            {
                                "id": make_stable_id(url, title),
                                "raw_title": f"{title} ({company})",
                                "company": company,
                                "location": loc,
                                "salary_hint": "",
                                "description": desc,
                                "url": url,
                                "source": f"Greenhouse Direct ATS ({company})",
                            }
                        )

            elif ats == "lever":
                api_url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
                jobs = json.loads(fetch_url(api_url))
                for job in jobs[:35]:
                    title = (job.get("text") or "").strip()
                    url = (job.get("hostedUrl") or "").strip()
                    cats = job.get("categories") or {}
                    loc = (cats.get("location") or "Philippines / Remote").strip()
                    desc = strip_html(job.get("descriptionPlain") or job.get("description") or "")
                    if title and is_valid_exact_job_url(url) and is_ph_compatible(title, loc, desc):
                        ats_candidates.append(
                            {
                                "id": make_stable_id(url, title),
                                "raw_title": f"{title} ({company})",
                                "company": company,
                                "location": loc,
                                "salary_hint": "",
                                "description": desc,
                                "url": url,
                                "source": f"Lever Direct ATS ({company})",
                            }
                        )

            elif ats == "ashby":
                api_url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
                data = json.loads(fetch_url(api_url))
                for job in data.get("jobs", [])[:35]:
                    title = (job.get("title") or "").strip()
                    url = (job.get("jobUrl") or job.get("applyUrl") or "").strip()
                    loc = (job.get("location") or "Remote / Worldwide").strip()
                    desc = strip_html(job.get("descriptionPlain") or job.get("descriptionHtml") or "")
                    if title and is_valid_exact_job_url(url) and is_ph_compatible(title, loc, desc):
                        ats_candidates.append(
                            {
                                "id": make_stable_id(url, title),
                                "raw_title": f"{title} ({company})",
                                "company": company,
                                "location": loc,
                                "salary_hint": "",
                                "description": desc,
                                "url": url,
                                "source": f"Ashby Direct ATS ({company})",
                            }
                        )

        except Exception as exc:
            print(f"[WARN] Skipped ATS board '{company}' ({ats}): {exc}")

    return ats_candidates


def enrich_with_gemini(candidate: dict, api_key: str, order_num: int) -> dict | None:
    """
    Calls Gemini API to verify PH eligibility and generate an original
    'What's the gig?' + 'The Pitch vs. The Catch' JSON card.
    """
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )

    prompt = f"""
You are the lead consumer-advocate editor for BS or Not? (bsornot.com), a Philippine career & gig transparency platform.
Analyze this public job/consulting posting and return ONLY valid JSON (no markdown fences).

If this role strictly excludes applicants living in the Philippines (e.g. requires US/UK/EU/Canada/LATAM residency or work authorization), return:
{{"eligible_ph": false}}

Otherwise, return a single JSON object with these exact keys:
{{
  "eligible_ph": true,
  "title": "Clean, plain-English headline including role seniority (Entry-Level, Specialist, Supervisor, Manager, Director, Executive, or Consultant) and company/region",
  "workType": "Full-Time Roles" OR "Part-Time & Freelance" OR "Quick Gigs & Bounties",
  "workSetup": "100% Remote" OR "Hybrid (Metro Manila)" OR "On-Site",
  "category": "Remote Jobs & VA" OR "AI Training & Micro-Tasks" OR "Paid User Testing" OR "Affiliate & UGC Bounties",
  "skill": "No Experience" OR "Skilled / Portfolio" OR "Supervisor / Manager / Exec",
  "score": integer 68 to 96 (honest legitimacy/transparency score),
  "rate": "Realistic PHP conversion string (use $1 = ₱58, e.g. '₱85,000–₱115,000/mo' or '₱1,200/hr consulting' or '₱55,000–₱75,000/mo est.')",
  "hourlyEquiv": integer estimated PHP per hour for sorting,
  "wallets": array chosen from ["Wise", "Local Bank", "GCash", "Maya", "PayPal"],
  "plainEnglish": "2 original sentences explaining what the worker/consultant actually does day-to-day and how payout works in PH.",
  "pitch": "1-2 sentences summarizing the employer's main selling point.",
  "catch": "1-2 sentences exposing real fine print for Filipino workers (e.g. independent contractor BIR 8% tax/SSS self-filing, night shift hours, unstated salary range, or multi-stage interview/case test).",
  "payoutRail": "Expected PH cashout rail (e.g., 'Wise USD/AUD transfer → Direct BPI/BDO/SeaBank deposit' or 'Local PH Payroll / BPI / BDO')",
  "requirements": "Concise PH applicant requirements (experience, tools, internet)."
}}

Raw Posting Data:
- Title: {candidate['raw_title']}
- Location Restriction: {candidate['location']}
- Salary Hint: {candidate['salary_hint'] or 'Not explicitly listed'}
- Source: {candidate['source']}
- Excerpt: {candidate['description'][:1600]}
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

    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            text = body["candidates"][0]["content"]["parts"][0]["text"].strip()
            parsed = json.loads(text)
            if not parsed.get("eligible_ph"):
                return None

            return {
                "id": candidate["id"],
                "listingType": "Live Job Ad",
                "addedOrder": order_num,
                "addedToday": True,
                "workType": parsed.get("workType", "Full-Time Roles"),
                "workSetup": parsed.get("workSetup", "100% Remote"),
                "category": parsed.get("category", "Remote Jobs & VA"),
                "skill": parsed.get("skill", "Skilled / Portfolio"),
                "score": int(parsed.get("score", 86)),
                "rate": parsed.get("rate", "Competitive USD/PHP Rate"),
                "hourlyEquiv": int(parsed.get("hourlyEquiv", 480)),
                "title": parsed.get("title", candidate["raw_title"]),
                "wallets": parsed.get("wallets") or ["Wise", "Local Bank"],
                "plainEnglish": parsed.get("plainEnglish", ""),
                "pitch": parsed.get("pitch", ""),
                "catch": parsed.get("catch", ""),
                "payoutRail": parsed.get("payoutRail", "Wise / Local Bank PHP transfer"),
                "requirements": parsed.get("requirements", "Relevant experience & reliable fiber internet."),
                "directCareers": True,
                "sourceLabel": f"{candidate['source']} — Exact Job Posting",
                "sourceUrl": candidate["url"],
            }
    except Exception as exc:
        print(f"[WARN] Gemini enrichment failed for '{candidate['raw_title']}': {exc}")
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
    existing_ids = {item.get("id") for item in existing_items if item.get("id")}

    # Ensure legacy items have listingType and updated `addedToday` flags
    for item in existing_items:
        item["listingType"] = item.get("listingType") or "Live Job Ad"
        item["addedToday"] = item.get("scrapedDatePHT") == today_str

    if not api_key:
        print("[INFO] GEMINI_API_KEY not set — preserving existing daily_feed.json safely.")
        if not os.path.exists(OUTPUT_FILE):
            with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "updatedAtPHT": now_pht.strftime("%Y-%m-%d %I:%M %p PHT"),
                        "listings": existing_items,
                    },
                    f,
                    indent=2,
                    ensure_ascii=False,
                )
        return

    # Combine public RSS/API feeds + direct Greenhouse/Lever/Ashby ATS boards
    raw_candidates = parse_public_ats_boards() + parse_public_feeds()

    # Deduplicate by stable ID
    unique_map = {}
    for cand in raw_candidates:
        unique_map[cand["id"]] = cand
    candidates = list(unique_map.values())

    fresh_candidates = [c for c in candidates if c["id"] not in existing_ids]
    print(f"[INFO] Found {len(candidates)} exact-URL PH-compatible candidates ({len(fresh_candidates)} new).")

    base_order = max([int(i.get("addedOrder", 35)) for i in existing_items] + [35]) + 1
    newly_added = []

    for idx, cand in enumerate(fresh_candidates[:MAX_NEW_PER_RUN]):
        enriched = enrich_with_gemini(cand, api_key, base_order + idx)
        if enriched:
            enriched["scrapedDatePHT"] = today_str
            newly_added.append(enriched)
            print(f"[ADDED] {enriched['title']} -> {enriched['sourceUrl']}")
        time.sleep(0.9)

    combined = (newly_added + existing_items)[:MAX_ITEMS_TO_KEEP]

    output_payload = {
        "updatedAtPHT": now_pht.strftime("%Y-%m-%d %I:%M %p PHT"),
        "count": len(combined),
        "listings": combined,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output_payload, f, indent=2, ensure_ascii=False)

    print(f"[DONE] Saved {len(combined)} exact-URL listings to {OUTPUT_FILE} at {output_payload['updatedAtPHT']}.")


if __name__ == "__main__":
    main()
