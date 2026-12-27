# Cashback Tracker

[![Did you get all your cashback? Check your CASHBACK SBI Card statement or look up any merchant.](web/static/preview.png)](https://projects.sonitmehrotra.com/credit-card-rewards)

Cashback cards pay different rates in different places, and their statements don't say what each purchase earned. This site works it out.

| Card | Cashback |
|---|---|
| CASHBACK SBI Card | 5% online, 1% offline |
| Swiggy HDFC Bank Credit Card | 10% on Swiggy, 5% on selected sites, 1% on everything else |
| Swiggy Ornge HDFC Bank Credit Card | 5% on Swiggy and selected sites, 1% on everything else |

**[Open the site](https://projects.sonitmehrotra.com/credit-card-rewards)** (the first visit can take a few seconds while the server wakes up)

No card? Try it with this [made-up SBI Card statement](tests/sample-statement.pdf). Its password is `demo1234`.

## What it does

**Checks a statement.** Upload the PDF to compare the cashback you should have earned with what was paid. The site recognises which card it's for. You can split the bill between people who share the card, and download everything as an Excel file.

![A checked statement: ₹82 less cashback than expected, with the rate for each purchase](docs/results.png)

**Tells you whether a purchase will earn cashback, before you pay.** Search for a merchant. For the SBI and Swiggy Ornge cards, you can also search for a kind of shop or a merchant category code (MCC), the four-digit code that decides whether a purchase counts.

![Searching for petrol: all three matching codes earn 0%](docs/lookup.png)

**Gets better as people use it.** Anyone can add a merchant, correct a rate or report an MCC. Suggestions appear once they're approved.

More cards can be added, each with [a small file of rules](web/README.md#add-a-card).

## How it works

1. **Read:** the PDF is read in memory with [pdfplumber](https://github.com/jsvine/pdfplumber). It's never saved or logged.
2. **Match:** each purchase is matched to the most specific name on the card's shared merchant list. The SBI card's list has over 700 merchants. The HDFC cards' lists start with the names that statements print for a few big brands. Swiggy alone has 29.
3. **Calculate:** the card's own rules are applied: its rates, minimum purchase, rounding and limits.
4. **Compare:** the result is checked against what the bank paid. HDFC Bank pays a few days after each purchase without saying which one it's for, so the site works that out from the dates and amounts.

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
| `tests/` | Automated tests, and made-up statements |
| `sync_excel_merchants.py` | Weekly job that proposes new merchants from the live spreadsheet for approval |
| `cleanup_db.py` | Monthly job that clears out rejected suggestions |
| `sbi-tracking.py`, `read_pdf.py`, `helper.py` | The scripts this project started as |

## Sources

- **SBI Card's rules:** its [terms](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/ekit-tncs/cashback-tnc-ekit.pdf) and [April 2026 changes](https://www.sbicard.com/sbi-card-en/assets/docs/pdf/cashback-revised.pdf)
- **HDFC Bank's rules:** its [terms for the Swiggy Ornge](https://www.hdfc.bank.in/content/dam/hdfcbankpws/in/en/pdfs/Combined_TnCs_Ornge_and_BLCK.pdf), [Swiggy's page about the cards](https://www.swiggy.com/swiggy-hdfc-bank-credit-card) and a [summary of the 2026 changes](https://creditcardbasket.in/blog/hdfc-swiggy-credit-card-changes-2026/), checked against real statements
- **Merchant rates for the SBI card:** the [TechnoFino community's spreadsheet](https://technofino.in/community/threads/sbi-cashback-card-phonepe-purple-black-for-all-merchant-wise-data-collection.27562/), which cardholders fill in together. The copy here leaves out their names and comments.
- **Merchant names for the HDFC cards:** real HDFC Bank statements, and SBI Card's names from the same spreadsheet
- **MCC descriptions:** [greggles/mcc-codes](https://github.com/greggles/mcc-codes) (public domain), checked against [Visa's manual](https://usa.visa.com/dam/VCOM/download/merchants/visa-merchant-data-standards-manual.pdf)
- **Font:** [Anek Latin](https://github.com/EkType/Anek), under the SIL Open Font License

This is an independent project, not affiliated with SBI Card, HDFC Bank or Swiggy. Merchant details come from cardholders, so treat them as a guide.
