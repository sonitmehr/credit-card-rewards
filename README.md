# Cashback Tracker

[![Did you get all your cashback? Check your CASHBACK SBI Card statement or look up any merchant.](web/static/preview.png)](https://projects.sonitmehrotra.com/credit-card-rewards)

The CASHBACK SBI Card pays 5% online and 1% offline, but not everywhere, and the statement only shows a total. This site works out what each purchase should have earned.

**[Open the site](https://projects.sonitmehrotra.com/credit-card-rewards)** (the first visit can take a few seconds while the server wakes up)

No card? Try it with this [made-up statement](tests/sample-statement.pdf). Its password is `demo1234`.

## What it does

**Checks a statement.** Upload the PDF to compare the cashback you should have earned with what was paid. You can split the bill between people who share the card, and download everything as an Excel file.

![A checked statement: ₹82 less cashback than expected, with the rate for each purchase](docs/results.png)

**Tells you whether a purchase will earn cashback, before you pay.** Search for a merchant, a kind of shop or a merchant category code (MCC), the four-digit code that decides whether a purchase counts.

![Searching for petrol: all three matching codes earn 0%](docs/lookup.png)

**Gets better as people use it.** Anyone can add a merchant, correct a rate or report an MCC. Suggestions appear once they're approved.

Support for more cards and banks is next.

## How it works

1. **Read:** the PDF is read in memory with [pdfplumber](https://github.com/jsvine/pdfplumber). It's never saved or logged.
2. **Match:** each purchase is matched to the most specific name on a shared list of over 700 merchants.
3. **Calculate:** the card's own rules are applied. That covers the two rates, the ₹100 minimum, rounding on every purchase, the limits of ₹2,000 online and ₹2,000 offline per statement, and 44 excluded MCCs.

The app is written in Python with Flask and MongoDB, and runs on Firebase. The pages are plain HTML, CSS and JavaScript, with no framework or build step. The big numbers are drawn live: fine parallel lines rise and thicken to form them, the way banknotes hide a value in their line pattern.

## Run it yourself

```bash
git clone https://github.com/sonitmehr/credit-card-rewards.git
cd credit-card-rewards
pip install -r requirements.txt
python web/app.py
```

Then open http://localhost:5000. It works without a database, using the short list in `merchants.csv`. For settings, tests and deployment, see [web/README.md](web/README.md).

## What's in this repo

| Path | What it is |
|---|---|
| `web/` | The website |
| `tests/` | Automated tests, and the made-up statement |
| `sync_excel_merchants.py` | Weekly job that proposes new merchants from the live spreadsheet for approval |
| `cleanup_db.py` | Monthly job that clears out rejected suggestions |
| `sbi-tracking.py`, `read_pdf.py`, `helper.py` | The scripts this project started as |

## Sources

- **Card rules:** SBI Card's [terms](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/ekit-tncs/cashback-tnc-ekit.pdf) and [April 2026 changes](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/cashback-revised.pdf)
- **Merchant rates:** the [TechnoFino community's spreadsheet](https://technofino.in/community/threads/sbi-cashback-card-phonepe-purple-black-for-all-merchant-wise-data-collection.27562/), which cardholders fill in together. The copy here leaves out their names and comments.
- **MCC descriptions:** [greggles/mcc-codes](https://github.com/greggles/mcc-codes) (public domain), checked against [Visa's manual](https://usa.visa.com/dam/VCOM/download/merchants/visa-merchant-data-standards-manual.pdf)
- **Font:** [Anek Latin](https://github.com/EkType/Anek), under the SIL Open Font License

This is an independent project, not affiliated with SBI Card. Merchant details come from cardholders, so treat them as a guide.
