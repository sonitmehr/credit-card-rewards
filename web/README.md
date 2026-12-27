# Cashback Tracker - Web Application

Checks the cashback on credit card statements, and looks up what a merchant earns. It covers the CASHBACK SBI Card and HDFC Bank's two Swiggy cards.

## Features

- Each card has its own page. The main card is at the site's root, the others at addresses such as `/hdfc-swiggy`.
- Upload a statement PDF (password-protected ones work too) and compare the cashback you should have earned with what the bank paid. A statement for another card opens on that card's page.
- Each merchant's rate is filled in from the card's shared list. On HDFC Bank statements, merchants that aren't listed yet get the rate the bank paid.
- Export to Excel, including what each person who shares the card owes
- Look up a merchant, and link to any search with `#lookup/flipkart`. Merchants are listed under the names that statements print, grouped by brand for the HDFC Bank cards. For cards with a list of merchant category codes (MCCs), it also finds codes and kinds of shop ("petrol").
- Anyone can suggest a merchant, a correction or an MCC, for the card they're looking at
- Admin page at `/admin` to approve or reject suggestions

Statements are parsed in memory. They are never written to disk or to the logs.

To try it without a real statement, use `tests/sample-statement.pdf`. It's made up, and its password is `demo1234`.

## Run it locally

From the project root:

```bash
pip install -r requirements.txt
cp .env.example .env   # then fill it in
python web/app.py
```

Open http://localhost:5000. Without `MONGODB_URI`, the app uses the merchants in `merchants.csv` and `web/data/`, and can't save changes.

## Data

| File | What it holds | Source |
|---|---|---|
| `static/data/mcc-codes.json` | 670 MCCs, what each one covers, and extra search words | [greggles/mcc-codes](https://github.com/greggles/mcc-codes) (public domain), corrected against [Visa's manual](https://usa.visa.com/dam/VCOM/download/merchants/visa-merchant-data-standards-manual.pdf) and reworded |
| `cards/sbi-cashback.json` | The card's rates, limits and excluded MCCs | SBI Card's [terms](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/ekit-tncs/cashback-tnc-ekit.pdf) and [April 2026 changes](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/cashback-revised.pdf) |
| `cards/hdfc-swiggy.json`, `cards/hdfc-swiggy-ornge.json` | The cards' rates and limits, and the MCCs for Ornge | HDFC Bank's [terms for Ornge](https://www.hdfc.bank.in/content/dam/hdfcbankpws/in/en/pdfs/Combined_TnCs_Ornge_and_BLCK.pdf), [Swiggy's page about the cards](https://www.swiggy.com/swiggy-hdfc-bank-credit-card) and a [summary of the 2026 changes](https://creditcardbasket.in/blog/hdfc-swiggy-credit-card-changes-2026/), checked against real statements |
| `data/names-hdfc.csv` | The names that statements print for well-known brands, and which bank's statements each one is from | Real HDFC Bank statements, and the shared spreadsheet for SBI Card's |
| `data/merchant_mccs.csv` | MCCs reported for specific merchants | Comments cardholders left in the shared spreadsheet |

Approved merchants, and the MCCs approved with them, are in MongoDB. Those with a `list` field belong to the card with that `list`, and those without one to the SBI card.

When a bank changes a card's rules, edit the card's file. The page and the Excel file both follow it. To keep older statements right, give each value the day it starts, such as `{ "2023-07-01": 100, "2026-04-21": 249 }`. If the file has a `checked` date, change that too.

## Add a card

1. Copy one of the files in `cards/` and change it:
   - `name`: the card's full name. For HDFC Bank cards, it has to match the heading on the statement, because that's how a PDF finds its card.
   - `rates`: what each kind of purchase earns, and the smallest purchase (`minimum`) that counts
   - `limits`: the most cashback per statement, for one rate or for several together
   - `whole_rupees`: `true` if the bank drops the paise from each purchase's cashback
   - `reader`: `sbi` or `hdfc`, the function that reads the bank's statements
   - `list`: any name for the card's list of approved merchants. Give each card its own, because the same shop can earn different rates.
   - `brands`: what each brand in the bank's names file (step 3) earns. If the bank has paid more than one rate, give them all, such as `["ON", "OFF"]`. Brands you leave out aren't listed.
   - `about_names`: what people should know about the names on the list, shown above it
   - `color`: one colour, dark enough for white text. The page's other shades are made from it. Don't use the bank's logo or artwork.
   - `excluded`, `also_excluded`, `checked` and `sources`: the MCCs that earn nothing, what else doesn't, and where that comes from. If there is no such list, leave all four out, and the page won't have an MCC search.
   - `selected` and `always`: only if the `ON` rate depends on the MCC. The codes that can earn it, with any sites the bank names for them, and the sites that earn it with any code.
2. Add the file's name, without `.json`, to `CARD_IDS` in `app.py`. That gives the card its page and its place in the chooser.
3. Add the names of well-known brands to `data/names-<reader>.csv`, exactly as statements print them. In `Seen on`, put the `bank` whose statements they are from. The page marks names from another bank.

   Also add the parts that give a brand away, such as `INSTAMART`, with nothing in `Seen on`. New names with such a part earn the brand's rate too, so make sure no other shop's name contains it.
4. For a new bank, write a function that returns the same fields as `parse_hdfc_statement` in `helpers/hdfc.py`. Add it to `READERS` in `app.py`, and teach `read_statement` to recognise the bank's statements.
5. Test it with a made-up statement, like `tests/hdfc-statement.txt`. Never commit a real one.

## Settings

Set these in `.env` locally, or in the hosting provider's settings. Never commit them.

| Name | Purpose |
|---|---|
| `MONGODB_URI` | MongoDB Atlas connection string |
| `DATABASE_NAME` | Database name (default `sbi_cashback_tracking`) |
| `ADMIN_PASSWORD` | Password for `/admin`. Admin login stays off until this is set. |
| `SECRET_KEY` | Signs the admin session. Without it, admins are logged out on every restart. |
| `URL_PREFIX` | Path the app is served under, such as `/credit-card-rewards`. Leave empty for the site root. |
| `SITE_URL` | The site's public address. Link previews use it, and Firebase's free addresses forward to it. Leave empty locally. |
| `PORT` | Local port (default 5000) |

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use an in-memory database, so they never touch the real one.

## Deploy to Firebase

`firebase.json` serves the app at `/credit-card-rewards` on Firebase Hosting, with the Python code running as a Cloud Function (`web/main.py`). Only the `web/` folder is uploaded, so the deployed app relies on MongoDB and has no `merchants.csv` to fall back on.

1. Create a Firebase project on the Blaze plan. Under Usage and billing, set a monthly spend cap for both Cloud Run functions and Cloud Run, and a budget alert for everything else.
2. In MongoDB Atlas, under Network Access, allow connections from anywhere (`0.0.0.0/0`), because Cloud Functions have no fixed address. The database password is then the only protection, so make it long and random.
3. Install the Firebase tools and choose the project:
   ```bash
   npm install -g firebase-tools
   firebase login
   firebase use --add
   ```
4. Create the Python environment that the Firebase tools need (on macOS and Linux, use `web/venv/bin/python`):
   ```bash
   python -m venv web/venv
   web/venv/Scripts/python -m pip install -r web/requirements.txt
   ```
5. Store the secrets. Each command asks for the value:
   ```bash
   firebase functions:secrets:set MONGODB_URI
   firebase functions:secrets:set ADMIN_PASSWORD
   firebase functions:secrets:set SECRET_KEY
   ```
6. In `web/main.py`, change `SITE_URL` to your own site's address. Otherwise your visitors are sent to this one.
7. Run `firebase deploy`.
8. To use your own domain, add it in the Firebase console under Hosting, then create the DNS records it shows you.
