# Grail Watch Hunter & Style Analyzer

## File tree
```
grail-watch-hunter/
├── index.html, styles.css, app.js    dashboard (no build step)
├── scraper.py                        daily fetch, match, alert
├── serve.py                          local dashboard server
├── config.json                       listing sources
├── watchlist.json                    your target watches
├── likes.json                        Interested / Pass choices
├── deals.json                        written by the scraper
├── catalog.json                      40 watches used for recommendations
├── requirements.txt
├── tests/test_scraper.py
└── .github/workflows/daily-scrape.yml
```

## 1. Run it on your computer
Needs Python 3.10+. On Windows use `py` in place of `python3`.
```bash
cd grail-watch-hunter
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scraper.py --dry-run        # checks the sources, writes and sends nothing
python scraper.py                  # writes deals.json
python serve.py                    # open http://127.0.0.1:8000
```
Running locally, your choices are saved to `watchlist.json`, `likes.json` and
`data/profile.json` (your fund, never committed).
The sample watchlist prices are placeholders. Replace them with your own.

## 2. Put it on GitHub for daily runs
1. Create an empty repository on github.com.
2. In the project folder:
   ```bash
   git init -b main
   git add .
   git commit -m "Grail Watch Hunter"
   git remote add origin https://github.com/YOUR_NAME/grail-watch-hunter.git
   git push -u origin main
   ```
3. Repository **Settings → Pages → Source: GitHub Actions**.
4. **Actions → Daily watch scrape → Run workflow**.
5. Open `https://YOUR_NAME.github.io/grail-watch-hunter/`.

On a free account, Pages needs a **public** repository. Your watchlist, target prices,
`likes.json` and `deals.json` are then visible to anyone. Your fund stays in your browser.
If that is not acceptable, use a private repository without Pages, and `git pull`
before running `serve.py`.

The bot commits `deals.json` daily, so run `git pull` before you push your own changes.
GitHub disables schedules in public repositories after 60 days without activity; if that
happens, re-enable the workflow on the Actions tab. Runs can start late.

## 3. Edit your watchlist from the hosted page
GitHub → Settings → Developer settings → Fine-grained personal access tokens.
Grant access to **this repository only**, permission **Contents: Read and write**, with an
expiry date. Paste it into the dashboard's Settings tab. Saving a watch then commits
`watchlist.json` and starts a scrape.

Fund and likes are stored per browser. Use Export / Import to move them.

## 4. Alerts (optional)
Add under **Settings → Secrets and variables → Actions**.

| Channel | Secrets |
|---|---|
| Discord (easiest) | `DISCORD_WEBHOOK_URL` (channel → Edit → Integrations → Webhooks) |
| Email | `SMTP_USER`, `SMTP_PASSWORD` (Gmail: an app password), `ALERT_EMAIL_TO`, optional `SMTP_HOST` (SSL, port 465) |

A deal is announced once, and again only if its price drops.

## 5. eBay (optional, may not be granted)
1. Join developer.ebay.com and create a Production keyset.
2. Complete the Marketplace Account Deletion step on the Alerts & Notifications page,
   choosing whichever option truthfully describes your use. This app keeps listing data,
   not eBay user data.
3. Add secrets `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET`.

eBay says production use of its Buy APIs is intended for eBay Partner Network members,
and approval is not guaranteed. Without keys the source is skipped. Read eBay's API license
before publishing its listing data on a public page.

## How matching works
- Brand must match, plus the reference (or all model words if you give no reference).
- DEAL ALERT: USD price at or below target, identified by the title (or model in title and
  reference in description), and not under 40% of target (likely parts or a scam).
- Condition and box/papers are read from listing text. "Not stated" shows a Check note
  rather than hiding the listing.
- Sold and on-hold dealer listings are skipped.

## Sources
Reddit is not included: it shut down anonymous JSON and RSS access in 2026.
The defaults are three dealers' public Shopify product feeds. To add a dealer, add its
`/products.json` URL to `config.json` (USD stores; product type must be Watch or Timepiece).
Check the dealer's terms first and keep the once-a-day schedule. Three dealers is a narrow
net, so specific references may go a long time without a match.

## Recommendations
My Watch DNA counts the attributes of watches you liked (less a smaller penalty for passed
ones) and scores `catalog.json`. No AI service or key is involved. It suggests five watches,
one per brand, at least two of them value picks. Attributes come from listing text and can be
wrong or missing. Catalog references and prices are approximate and hand-written: verify
before buying. Add your own rows to widen the suggestions.

## Tests
```bash
pip install pytest
python -m pytest -q
```

## Extending with Claude Code (optional)
Needs a paid Claude plan or Console account.
```bash
curl -fsSL https://claude.ai/install.sh | bash     # macOS, Linux, WSL
irm https://claude.ai/install.ps1 | iex            # Windows PowerShell
cd grail-watch-hunter && claude
```
First prompt to paste:
> Read the README. Run the tests and `python scraper.py --dry-run`. Fix any source that
> fails from my machine without working around blocks, then show me what matched.
