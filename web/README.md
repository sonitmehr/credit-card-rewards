# SBI Card Statement Parser - Web Application

Parses SBI Cashback credit card statements, works out the cashback each transaction should earn, and keeps a shared list of merchants and their cashback modes.

## Features

- Upload a statement PDF (password-protected ones work too) or a saved JSON file
- Prefills each merchant's mode: Online (5%), Offline (1%) or Not Eligible
- Exports an Excel file that compares expected and received cashback and shows what each person owes
- Searchable merchant directory where anyone can propose a change
- Admin page at `/admin` to approve or reject proposed changes

Statements are parsed in memory. They are never written to disk or to the logs.

## Run it locally

From the project root:

```bash
pip install -r requirements.txt
cp .env.example .env   # then fill it in
python web/app.py
```

Open http://localhost:5000. Without `MONGODB_URI`, the app uses the merchants in `merchants.csv` and can't save changes.

## Settings

Set these in `.env` locally, or in the hosting provider's settings. Never commit them.

| Name | Purpose |
|---|---|
| `MONGODB_URI` | MongoDB Atlas connection string |
| `DATABASE_NAME` | Database name (default `sbi_cashback_tracking`) |
| `ADMIN_PASSWORD` | Password for `/admin`. Admin login stays off until this is set. |
| `SECRET_KEY` | Signs the admin session. Without it, admins are logged out on every restart. |
| `URL_PREFIX` | Path the app is served under, such as `/credit-card-rewards`. Leave empty for the site root. |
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
6. Run `firebase deploy`.
7. To use your own domain, add it in the Firebase console under Hosting, then create the DNS records it shows you.
