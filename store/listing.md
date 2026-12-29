# Chrome Web Store listing

What to fill in at the [developer dashboard](https://chrome.google.com/webstore/devconsole), in its own order.

## Your account

The first upload needs a developer account, with a one-time registration fee. On the dashboard's **Account** page, fill in the publisher name, which the store shows, and verify your contact email. The Google account itself needs [2-Step Verification](https://myaccount.google.com/signinoptions/twosv). Google asks for all three before you can publish.

It may also ask if you're a trader, meaning someone who acts for their business or profession. Only you can answer that.

## Package

Upload `cashback-check.zip`. The name and the summary come from `manifest.json` inside it.

## Store listing

**Description**

```
See how much cashback a purchase will fetch before you pay.

When your bank asks for the OTP, Cashback check shows what the merchant will fetch with the CASHBACK SBI Card: 5%, 1% or nothing, and when a cardholder last tested it. If it's nothing, you can still cancel and pay with another card.

HOW IT WORKS
• On your bank's OTP page, tell it once which card is your CASHBACK SBI Card. It stays quiet for your other cards.
• From then on, the answer shows up by itself at the top of the page.
• Some shops, such as Amazon, ask for the OTP in a window of their own that doesn't name the merchant. Type the name from your OTP message there, or finish paying on the bank's website.
• Click the icon to look up any merchant.

YOUR OTP STAYS YOURS
• It never reads what you type on your bank's page.
• It sends nothing. The merchant list is inside the extension.
• It only remembers the last four digits of your cards, in your browser, to know which one is yours.

GOOD TO KNOW
• The rates come from cardholders, so treat them as a guide. Banks and shops can change them.
• It doesn't know how much you've spent. The 5% stops once you've earned ₹2,000 on a statement, and purchases under ₹100 earn nothing.
• It works in Chrome on a computer, not in shopping apps.

This is a free, independent tool. It isn't made by or connected to SBI Card, Amazon or any merchant it names.
```

| Field | Value |
| --- | --- |
| Category | Shopping |
| Language | English |
| Store icon | `extension/icons/128.png` |
| Screenshots | `screenshot-1.png` to `screenshot-4.png` |
| Small promo tile | `small-tile.png` |
| Marquee promo tile (optional) | `marquee.png` |
| Homepage URL | https://projects.sonitmehrotra.com/credit-card-rewards/extension |
| Support URL | https://github.com/sonitmehr/credit-card-rewards/issues |
| Mature content | No |

## Privacy

**Single purpose**

```
Shows how much cashback a merchant will fetch with the CASHBACK SBI Card, on the bank page that asks for the payment's OTP.
```

**Why it needs `storage`**

```
Remembers which card the user said is their CASHBACK SBI Card, as its last four digits, so that the extension stays quiet for other cards. This is stored with chrome.storage.local on the user's computer and never sent anywhere.
```

**Why it needs host access**

```
The content script only runs on wibmo.com, the company that hosts SBI Card's OTP pages, and on in.3ds.websdk.amazon.dev, the OTP window that amazon.in shows. It reads the visible text to find the merchant's name and the card's last four digits, and shows a bar with the cashback rate. It never reads the page's form fields, and makes no network requests.
```

**Remote code:** No, I am not using remote code.

**Data usage:** tick **Financial and payment information** and **Website content**. The extension reads both, and the store wants to know even though nothing leaves the user's computer. Then tick all three certifications: it doesn't sell the data, use it for anything else, or use it to judge anyone's credit.

**Privacy policy URL:** https://projects.sonitmehrotra.com/credit-card-rewards/extension/privacy (deploy the site first, so that the reviewers can open it)

## Distribution

Free, public, in all regions or only in India.

## Test instructions

Reviewers can't reach a real OTP page without paying, so tell them how to see the bar:

```
No account needed.

1. Click the icon and type "Swiggy" to see its cashback rate.

2. The bar only shows up on a bank's OTP page. To see it without paying, open https://secure-acs2ui-b4-indmum-munmdc.wibmo.com/ ("Sorry, you have been blocked" is expected there) and run this in the console:

document.body.innerText = 'Merchant Name\nSWIGGY\nCard Number\n0000 XXXX XXXX 1234\nEnter OTP'

A bar asks if the card ending 1234 is yours. Click "Yes" to see the rate.
```

## After it's approved

Copy the extension's address in the store into `EXTENSION_URL` in `web/main.py`, and deploy the site. "Coming soon" then turns into an "Add to Chrome" button.
