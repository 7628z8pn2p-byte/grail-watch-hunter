import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scraper as s

SRC = {"name": "Shop", "url": "https://shop.example/products.json", "currency": "USD"}
TARGET = {"id": "t", "brand": "Rolex", "model": "Datejust", "reference": "1601", "target_price": 7000,
          "condition": "good", "box_papers": "any"}


def product(pid=1, title="1964 Rolex Datejust (Ref. 1601) Silver Dial", price="6750.00", tags=(), ptype="Timepiece",
            available=True, body="<p>A 36mm case on a jubilee bracelet. Excellent condition.</p>"):
    return {"id": pid, "handle": f"w{pid}", "title": title, "vendor": "Rolex", "product_type": ptype,
            "tags": list(tags), "body_html": body, "images": [{"src": "https://img.example/a.jpg"}],
            "published_at": "2026-12-20T00:00:00Z", "variants": [{"price": price, "available": available, "sku": "X"}]}


def parse(*products):
    return s.parse_shopify({"products": list(products)}, SRC)


def test_reference_boundaries():
    assert s.has_reference("3570.50", "Speedmaster 357050")
    assert s.has_reference("3570.50", "ref 3570-50")
    assert not s.has_reference("1601", "Ref. 16018")
    assert not s.has_reference("1601", "serial 31601")


def test_skips_accessories_holds_and_sold():
    assert parse(product(ptype="Accessory"), product(2, tags=["Hold"]), product(3, available=False)) == []


def test_attributes():
    a = parse(product())[0]["attributes"]
    assert (a["case_mm"], a["dial"], a["bracelet"], a["complication"]) == (36.0, "silver", "jubilee", "date")


def test_deal_alert_at_or_below_target():
    item = parse(product(price="7000.00"))[0]
    assert s.match_target(item, TARGET)["deal"]
    item["price"] = 7001
    assert not s.match_target(item, TARGET)["deal"]


def test_no_alert_for_description_only_reference_or_suspicious_price():
    item = parse(product(title="Rolex Oyster", body="Successor to the 1601."))[0]
    match = s.match_target(item, TARGET)
    assert match["confidence"] == "check" and not match["deal"]
    assert not s.match_target(parse(product(price="100"))[0], TARGET)["deal"]


def test_condition_and_papers_filters():
    item = parse(product(body="Good condition. Watch only."))[0]
    assert s.match_target(item, {**TARGET, "condition": "new"}) is None
    assert s.match_target(item, {**TARGET, "box_papers": "papers"}) is None


def test_realert_only_on_price_drop():
    matches, _ = s.build_results(parse(product()), [TARGET], {}, 10, "now")
    key = matches[0]["id"]
    assert s.pending_alerts(matches, {})
    assert not s.pending_alerts(matches, {key: 6750})
    assert s.pending_alerts(matches, {key: 6900})
    assert "_body" not in matches[0]


def test_run_writes_file_and_keeps_old_data_on_total_failure(tmp_path, monkeypatch):
    for name, data in {"config.json": {"user_agent": "t", "sources": [{**SRC, "type": "fake"}]},
                       "watchlist.json": {"targets": [TARGET]}}.items():
        (tmp_path / name).write_text(json.dumps(data))
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.setitem(s.FETCHERS, "fake", lambda *a: parse(product()))
    assert s.run(tmp_path) == 0
    saved = (tmp_path / "deals.json").read_text()
    assert json.loads(saved)["matches"][0]["deal_alert"]
    assert json.loads(saved)["notified"] == {}  # no channel configured, so nothing marked as sent

    def boom(*a):
        raise RuntimeError("down")

    monkeypatch.setitem(s.FETCHERS, "fake", boom)
    assert s.run(tmp_path) == 1
    assert (tmp_path / "deals.json").read_text() == saved
