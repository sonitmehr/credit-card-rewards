# Cashback Tracker - Web Application

Checks the cashback on CASHBACK SBI Card statements, and looks up what any merchant or merchant category code (MCC) earns.

## Features

- Upload a statement PDF (password-protected ones work too) and compare the cashback you should have earned with what SBI Card paid
- Each merchant's rate is filled in from the shared list: 5% online, 1% offline or nothing
- Export to Excel, including what each person who shares the card owes
- Look up a merchant, a kind of shop ("petrol") or an MCC, and link to any search with `#lookup/petrol`
- Anyone can suggest a merchant, a correction or an MCC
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

Open http://localhost:5000. Without `MONGODB_URI`, the app uses the merchants in `merchants.csv` and can't save changes.

## Data

| File | What it holds | Source |
|---|---|---|
| `static/data/mcc-codes.json` | 669 MCCs, what each one covers, and extra search words | [greggles/mcc-codes](https://github.com/greggles/mcc-codes) (public domain), corrected against [Visa's manual](https://usa.visa.com/dam/VCOM/download/merchants/visa-merchant-data-standards-manual.pdf) and reworded |
| `static/data/sbi-cashback.json` | The card's rates, limits and excluded MCCs | SBI Card's [terms](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/ekit-tncs/cashback-tnc-ekit.pdf) and [April 2026 changes](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/cashback-revised.pdf) |
| `data/merchant_mccs.csv` | MCCs reported for specific merchants | Comments cardholders left in the shared spreadsheet |

Approved merchants, and the MCCs approved with them, are in MongoDB.

When SBI Card changes its rules, edit `sbi-cashback.json`, including its `checked` date. The page and the Excel file both follow it.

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
