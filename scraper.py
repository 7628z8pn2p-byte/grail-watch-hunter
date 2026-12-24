#!/usr/bin/env python3
"""Daily watch listing scraper. Reads config.json + watchlist.json, writes deals.json."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import smtplib
import ssl
import subprocess
import sys
import time
import urllib.robotparser
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

ROOT = Path(__file__).resolve().parent
TIMEOUT = 30
CONDITION_RANK = {"unknown": 0, "fair": 1, "good": 2, "excellent": 3, "new": 4}


# ---------------------------------------------------------------- helpers
def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def has_reference(reference: str, text: str) -> bool:
    """Match '3570.50' against '3570.50', '3570-50' or '357050', but not '13570500'."""
    parts = re.findall(r"[a-z0-9]+", reference.lower())
    if not parts:
        return False
    pattern = r"(?<![a-z0-9])" + r"[\s.\-/]*".join(map(re.escape, parts)) + r"(?![a-z0-9])"
    return re.search(pattern, (text or "").lower()) is not None


def has_words(phrase: str, text: str) -> bool:
    low = (text or "").lower()
    words = re.findall(r"[a-z0-9]+", phrase.lower())
    return bool(words) and all(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", low) for w in words)


# ---------------------------------------------------------------- attribute extraction
def first_match(table, text):
    for label, pattern in table:
        if re.search(pattern, text):
            return label
    return None


DIALS = "black|white|silver|blue|green|champagne|salmon|grey|gray|brown|cream|ivory|red|orange|yellow|pink"
BRACELETS = [
    ("jubilee", r"\bjubilee\b"), ("oyster", r"\boyster bracelet\b"), ("beads of rice", r"beads[ -]of[ -]rice"),
    ("mesh", r"\b(mesh|milanese)\b"), ("steel bracelet", r"\bbracelet\b"),
    ("leather strap", r"\b(leather|alligator|calf\w*|suede|crocodile|lizard)\b"),
    ("rubber strap", r"\b(rubber|tropic) (strap|band)\b"), ("nato", r"\bnato\b"),
]
COMPLICATIONS = [
    ("chronograph", r"\b(chronograph|speedmaster|daytona|carrera|navitimer)\b"),
    ("gmt", r"\b(gmt|world ?time|dual time)\b"), ("moonphase", r"\bmoon ?phase\b"),
    ("perpetual calendar", r"\bperpetual calendar\b"), ("alarm", r"\b(alarm|cricket|memovox)\b"),
    ("day-date", r"\bday[- ]date\b"), ("date", r"\b(date|datejust)\b"),
]
AESTHETICS = [
    ("dive", r"\b(diver?|diving|submariner|seamaster|black bay|fifty fathoms|sea-dweller)\b"),
    ("pilot", r"\b(pilot|flieger|aviator|navitimer)\b"),
    ("field", r"\b(field|military|mil-spec|explorer)\b"),
    ("racing", r"\b(racing|chronograph|daytona|carrera|speedmaster)\b"),
    ("integrated sport", r"\b(royal oak|nautilus|aquanaut|integrated bracelet|prx|laureato)\b"),
    ("dress", r"\b(dress|calatrava|tank|de ?ville|dress watch|cellini|reverso)\b"),
    ("classic", r"\b(datejust|oyster perpetual|aqua terra)\b"),
]


def extract_attributes(title: str, body: str) -> dict:
    t, full = title.lower(), f"{title} {body}".lower()
    size = None
    m = re.search(r"(?<![\d.])(2[4-9]|3\d|4\d|5[0-2])(\.\d)?\s?mm\b(?!\s*(?:lug|strap|band|thick))", full)
    if m:
        size = float(m.group(1) + (m.group(2) or ""))
    d = re.search(rf"\b({DIALS})\b[^,.;|]{{0,25}}?\bdial\b", t) or re.search(rf"\b({DIALS})\b(?:\s\w+)?\sdial\b", full)
    dial = d.group(1).replace("gray", "grey") if d else None
    return {
        "case_mm": size,
        "dial": dial,
        "bracelet": first_match(BRACELETS, full),
        "complication": first_match(COMPLICATIONS, t),
        "aesthetic": first_match(AESTHETICS, t),
    }


def detect_condition(text: str) -> str:
    low = text.lower()
    for label, pattern in [
        ("new", r"\b(brand new|unworn|bnib|new with tags)\b"),
        ("excellent", r"\b(mint|excellent|near mint|like new)\b"),
        ("good", r"\b(very good|good condition|pre-?owned)\b"),
        ("fair", r"\b(fair condition|for parts|needs service|not working)\b"),
    ]:
        if re.search(pattern, low):
            return label
    return "unknown"


def detect_box_papers(text: str) -> str:
    low = text.lower()
    if re.search(r"\b(no box|no papers|watch only|without (box|papers))\b", low):
        return "incomplete"
    if re.search(r"\b(full set|box (and|&|\+) ?papers|complete set)\b", low):
        return "full set"
    if re.search(r"\b(with|includes?|w/)[^.]{0,60}\b(papers|warranty card|guarantee)\b", low):
        return "papers"
    return "unknown"


def detect_year(title: str, body: str):
    """Production year, or None. Body years count only with context ('circa 2019')."""
    m = re.search(r"(?<![\d$.\-])(19[4-9]\d|20[0-3]\d)(?![\d\-]|\s?m\b)", title) or re.search(
        r"\b(?:circa|dated|year:?|from|produced in|purchased in|warranty card (?:from|dated))\s+(19[4-9]\d|20[0-3]\d)\b",
        body, re.I)
    return int(m.group(1)) if m else None


def detect_box(text: str) -> str:
    low = text.lower()
    if re.search(r"\b(no box|watch only|without (the )?box)\b", low):
        return "no"
    if re.search(r"\b(full set|complete set|(with|includes?|w/|and|&)[^.]{0,40}\bbox|box (and|&|\+))\b", low):
        return "yes"
    return "unknown"


# ---------------------------------------------------------------- sources
class Fetcher:
    def __init__(self, user_agent: str):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = user_agent
        self.user_agent = user_agent
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            r = self.session.get(urljoin(base, "/robots.txt"), timeout=TIMEOUT)
            if r.status_code == 404:
                rp.parse([])
            else:
                r.raise_for_status()
                rp.parse(r.text.splitlines())
            self._robots[base] = rp
        return self._robots[base].can_fetch(self.user_agent, url)

    def get_json(self, url: str, **kwargs):
        for attempt in range(3):
            r = self.session.get(url, timeout=TIMEOUT, **kwargs)
            if r.status_code not in (429, 500, 502, 503) or attempt == 2:
                break
            retry = r.headers.get("Retry-After", "")
            time.sleep(min(int(retry) if retry.isdigit() else 5 * (attempt + 1), 60))
        r.raise_for_status()
        return r.json()


def make_listing(*, source, key, title, brand, price, currency, url, image, posted_at,
                 body="", available=True, condition=None) -> dict:
    text = f"{title} {body}"
    return {
        "id": hashlib.sha1(f"{source}:{key}".encode()).hexdigest()[:16],
        "source": source, "title": title, "brand": brand, "price": price, "currency": currency,
        "url": url, "image": image, "posted_at": posted_at, "available": available,
        "condition": condition or detect_condition(text),
        "box_papers": detect_box_papers(text), "box": detect_box(text), "year": detect_year(title, body),
        "attributes": extract_attributes(title, body),
        "_body": body,  # used for matching only, removed before saving
    }


def parse_shopify(payload: dict, src: dict) -> list[dict]:
    parts = urlsplit(src["url"])
    base = f"{parts.scheme}://{parts.netloc}"
    out = []
    for p in payload.get("products", []):
        kind = (p.get("product_type") or "").lower()
        if kind not in ("watch", "watches", "timepiece", "timepieces"):
            continue
        tags = p.get("tags") or []
        if isinstance(tags, str):
            tags = tags.split(",")
        if any(t.strip().lower() in ("hold", "on hold", "sold") for t in tags):
            continue
        variants = [v for v in p.get("variants", []) if v.get("available")]
        if not variants:
            continue
        price = min(float(v["price"]) for v in variants)
        if price <= 0:
            continue
        images = p.get("images") or []
        skus = " ".join(v.get("sku") or "" for v in variants)
        out.append(make_listing(
            source=src["name"], key=p["id"], title=p["title"].strip(), brand=(p.get("vendor") or "").strip(),
            price=price, currency=src.get("currency", "USD"), url=f"{base}/products/{p['handle']}",
            image=images[0]["src"] if images else None, posted_at=p.get("published_at"),
            body=f"{strip_html(p.get('body_html'))} {skus}",
        ))
    return out


def fetch_shopify(fetcher: Fetcher, src: dict, targets: list[dict]) -> list[dict]:
    if not fetcher.allowed(src["url"]):
        raise RuntimeError("robots.txt disallows this URL")
    out = []
    for page in range(1, int(src.get("pages", 1)) + 1):
        payload = fetcher.get_json(src["url"], params={"limit": 250, "page": page})
        out += parse_shopify(payload, src)
        if len(payload.get("products", [])) < 250:
            break
        time.sleep(2)
    return out


def parse_ebay(payload: dict, src: dict) -> list[dict]:
    junk = re.compile(r"\b(for parts|parts only|box only|strap only|bezel only|dial only|links? only|replica|homage|style of|empty box)\b", re.I)
    out = []
    for it in payload.get("itemSummaries", []):
        price = it.get("price") or {}
        title = it.get("title", "")
        if junk.search(title) or not price.get("value"):
            continue
        cond = (it.get("condition") or "").lower()
        condition = "new" if cond.startswith("new") else "fair" if "parts" in cond else None
        image = (it.get("image") or {}).get("imageUrl")
        out.append(make_listing(
            source=src["name"], key=it["itemId"], title=title, brand="", price=float(price["value"]),
            currency=price.get("currency", "USD"), url=it.get("itemWebUrl"), image=image,
            posted_at=it.get("itemCreationDate"), condition=condition,
        ))
    return out


def fetch_ebay(fetcher: Fetcher, src: dict, targets: list[dict]) -> list[dict]:
    client_id, secret = os.getenv("EBAY_CLIENT_ID"), os.getenv("EBAY_CLIENT_SECRET")
    if not (client_id and secret):
        raise LookupError("not configured (optional)")
    token = fetcher.session.post(
        "https://api.ebay.com/identity/v1/oauth2/token", auth=(client_id, secret), timeout=TIMEOUT,
        data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"},
    )
    token.raise_for_status()
    headers = {"Authorization": f"Bearer {token.json()['access_token']}",
               "X-EBAY-C-MARKETPLACE-ID": src.get("marketplace", "EBAY_US")}
    out = []
    for t in targets:
        floor = int(t["target_price"] * 0.4)  # screens out parts and accessories
        payload = fetcher.get_json(
            "https://api.ebay.com/buy/browse/v1/item_summary/search", headers=headers,
            params={"q": f"{t['brand']} {t.get('reference') or t['model']}", "category_ids": "31387",
                    "filter": f"buyingOptions:{{FIXED_PRICE}},price:[{floor}..],priceCurrency:{src.get('currency', 'USD')}",
                    "sort": "newlyListed", "limit": 50},
        )
        out += parse_ebay(payload, src)
    return out


FETCHERS = {"shopify": fetch_shopify, "ebay": fetch_ebay}


# ---------------------------------------------------------------- matching
def match_target(listing: dict, target: dict) -> dict | None:
    """Return a match record, or None. 'high' confidence means the title itself identifies the watch."""
    title, body = listing["title"], listing.get("_body", "")
    brand_field = f"{listing.get('brand', '')} {title}"
    if squash(target["brand"]) not in squash(brand_field):
        return None
    ref = (target.get("reference") or "").strip()
    model_in_title = has_words(target.get("model", ""), title)
    if ref:
        if has_reference(ref, title):
            confidence = "high"
        elif has_reference(ref, body):
            confidence = "high" if model_in_title else "check"
        else:
            return None
    elif model_in_title or not target.get("model", "").strip():
        confidence = "high"
    else:
        return None

    warnings = []
    if confidence == "check":
        warnings.append("Reference appears only in the description")
    want = target.get("condition", "any")
    if want in CONDITION_RANK:
        if listing["condition"] == "unknown":
            warnings.append("Condition not stated")
        elif CONDITION_RANK[listing["condition"]] < CONDITION_RANK[want]:
            return None
    if target.get("max_price") and listing["price"] > float(target["max_price"]):
        return None
    if target.get("min_year"):
        if listing.get("year") is None:
            warnings.append("Age not stated")
        elif listing["year"] < int(target["min_year"]):
            return None
    papers = target.get("box_papers", "any")
    if papers == "box":
        if listing.get("box") == "no":
            return None
        if listing.get("box") != "yes":
            warnings.append("Confirm box is included")
    elif papers != "any":
        have = listing["box_papers"]
        if have == "incomplete":
            return None
        if have == "unknown" or (papers == "full set" and have != "full set"):
            warnings.append(f"Confirm {'box and papers' if papers == 'full set' else 'papers'}")

    price, goal = listing["price"], float(target["target_price"])
    same_currency = listing["currency"] == target.get("currency", "USD")
    specific = bool(ref or target.get("model", "").strip())
    too_cheap = specific and same_currency and price < goal * 0.4
    if too_cheap:
        warnings.append("Price is far below target: check for parts or a scam")
    return {"target_id": target["id"], "confidence": confidence, "warnings": warnings,
            "deal": same_currency and confidence == "high" and price <= goal and not too_cheap}


def build_results(listings: list[dict], targets: list[dict], previous: dict, max_notable: int, now: str, notable_cap=None):
    seen = {x["id"]: x.get("first_seen") for x in previous.get("matches", []) + previous.get("notable", [])}
    matches, others, ids = [], [], set()
    for item in listings:
        if item["id"] in ids:
            continue
        ids.add(item["id"])
        found = [m for t in targets if (m := match_target(item, t))]
        clean = {k: v for k, v in item.items() if not k.startswith("_")}
        clean["first_seen"] = seen.get(item["id"]) or now
        clean["is_new"] = item["id"] not in seen
        if found:
            clean["matches"] = found
            clean["deal_alert"] = any(m["deal"] for m in found)
            matches.append(clean)
        elif item["source"] != "eBay" and (notable_cap is None or item["price"] <= notable_cap):  # eBay results are search hits, not a browse feed
            others.append(clean)
    matches.sort(key=lambda x: (not x["deal_alert"], x["price"]))
    # Interleave sources so one large dealer cannot crowd out the rest.
    by_source: dict[str, list] = {}
    for x in sorted(others, key=lambda x: x.get("posted_at") or "", reverse=True):
        by_source.setdefault(x["source"], []).append(x)
    notable = []
    while by_source and len(notable) < max_notable:
        for name in list(by_source):
            notable.append(by_source[name].pop(0))
            if not by_source[name]:
                del by_source[name]
    return matches, notable[:max_notable]


# ---------------------------------------------------------------- notifications
def pending_alerts(matches: list[dict], notified: dict) -> list[dict]:
    """Deals not yet announced, or announced at a higher price."""
    return [m for m in matches if m["deal_alert"] and (m["id"] not in notified or m["price"] < notified[m["id"]])]


def alert_text(m: dict) -> str:
    notes = sorted({w for x in m["matches"] for w in x["warnings"]})
    tail = f" (check: {'; '.join(notes)})" if notes else ""
    return f"DEAL ALERT: {m['title'][:150]} | {m['currency']} {m['price']:,.0f} | {m['source']}{tail}\n{m['url']}"


def send_discord(alerts: list[dict]) -> bool:
    hook = os.getenv("DISCORD_WEBHOOK_URL")
    if not hook:
        return False
    for m in alerts:
        r = requests.post(hook, timeout=TIMEOUT, json={"content": alert_text(m)[:1900], "allowed_mentions": {"parse": []}})
        r.raise_for_status()
        time.sleep(1)
    return True


def send_email(alerts: list[dict]) -> bool:
    user, password, to = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"), os.getenv("ALERT_EMAIL_TO")
    if not (user and password and to):
        return False
    msg = EmailMessage()
    msg["Subject"] = f"Grail Watch Hunter: {len(alerts)} deal(s)"
    msg["From"], msg["To"] = user, to
    msg.set_content("\n\n".join(map(alert_text, alerts)))
    deliver(msg, user, password)
    return True


def deliver(msg: EmailMessage, user: str, password: str) -> None:
    """Try SSL on port 465, then STARTTLS on 587 (some networks or security tools block one)."""
    host = os.getenv("SMTP_HOST") or "smtp.gmail.com"
    context = ssl.create_default_context()
    try:
        with smtplib.SMTP_SSL(host, 465, timeout=TIMEOUT, context=context) as s:
            s.login(user, password)
            s.send_message(msg)
    except (smtplib.SMTPServerDisconnected, ConnectionError, TimeoutError):
        with smtplib.SMTP(host, 587, timeout=TIMEOUT) as s:
            s.starttls(context=context)
            s.login(user, password)
            s.send_message(msg)


def send_mac(alerts: list[dict]) -> bool:
    if sys.platform != "darwin":
        return False
    text = f"{len(alerts)} deal(s). Cheapest: {min(alerts, key=lambda a: a['price'])['title'][:100]}"
    # Listing text is passed as an argument, never pasted into the script.
    subprocess.run(["osascript", "-e", "on run argv", "-e",
                    'display notification (item 1 of argv) with title "Grail Watch Hunter"',
                    "-e", "end run", text], check=True, timeout=TIMEOUT)
    return True


def notify(alerts: list[dict]) -> bool:
    """True if at least one channel delivered. Failures are logged and retried next run."""
    delivered = False
    for send in (send_discord, send_email, send_mac):
        try:
            delivered = send(alerts) or delivered
        except Exception as exc:  # never print the webhook URL or password
            print(f"{send.__name__} failed: {type(exc).__name__}", file=sys.stderr)
    return delivered


# ---------------------------------------------------------------- main
def run(root: Path = ROOT, dry_run: bool = False) -> int:
    config = load_json(root / "config.json", None)
    targets = load_json(root / "watchlist.json", {"targets": []})["targets"]
    previous = load_json(root / "deals.json", {})
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fetcher = Fetcher(config["user_agent"])

    listings, statuses, failed = [], [], set()
    for src in config["sources"]:
        if not src.get("enabled", True):
            continue
        try:
            got = FETCHERS[src["type"]](fetcher, src, targets)
            listings += got
            statuses.append({"name": src["name"], "ok": True, "count": len(got)})
        except LookupError as exc:
            statuses.append({"name": src["name"], "ok": None, "count": 0, "note": str(exc)})
        except Exception as exc:
            failed.add(src["name"])
            note = f"HTTP {exc.response.status_code}" if getattr(exc, "response", None) is not None else type(exc).__name__
            statuses.append({"name": src["name"], "ok": False, "count": 0, "note": note})
        print(statuses[-1])

    if not any(s["ok"] and s["count"] for s in statuses):
        print("No source returned listings; keeping the previous deals.json.", file=sys.stderr)
        return 1

    matches, notable = build_results(listings, targets, previous, config.get("max_notable", 150), now, config.get("max_price"))
    # Keep yesterday's results for a source that failed today, marked stale.
    for bucket, key in ((matches, "matches"), (notable, "notable")):
        bucket += [{**x, "stale": True, "is_new": False, **({"deal_alert": False} if key == "matches" else {})}
                   for x in previous.get(key, []) if x["source"] in failed]

    notified = dict(previous.get("notified", {}))
    alerts = pending_alerts(matches, notified)
    print(f"{len(matches)} matches, {len(notable)} notable, {len(alerts)} new alerts")
    if dry_run:
        for m in alerts:
            print(alert_text(m))
        return 0
    if alerts and notify(alerts):
        notified.update({m["id"]: m["price"] for m in alerts})
    save_json(root / "deals.json", {"generated_at": now, "sources": statuses, "matches": matches,
                                    "notable": notable, "notified": notified})
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="fetch and match, but write and send nothing")
    sys.exit(run(dry_run=parser.parse_args().dry_run))
