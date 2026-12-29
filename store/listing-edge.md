# Microsoft Edge Add-ons listing

What to fill in at [Partner Center](https://partner.microsoft.com/dashboard/microsoftedge/public/login), in its own order. Registering is free, and you can sign in with a GitHub account.

Edge's store doesn't allow a listing to mention other browsers, so don't copy the text from `listing.md`.

## Your account

Choose **Individual** as the account type. The type and your country can't be changed later. The publisher name is shown in the store.

## Package

Click **Create new extension** and upload `cashback-check.zip`. It's the same file as for the Chrome Web Store.

## Availability

Public, in all markets or only in India.

## Properties

| Field | Value |
| --- | --- |
| Category | Shopping |
| Website | https://projects.sonitmehrotra.com/credit-card-rewards/extension |
| Support contact | https://github.com/sonitmehr/credit-card-rewards/issues |
| Mature content | No |

## Privacy

**Single purpose**

```
Shows how much cashback a merchant will fetch with the CASHBACK SBI Card, on the bank page that asks for the payment's OTP.
```

**Why it needs `storage`**

```
Remembers which card the user said is their CASHBACK SBI Card, as its last four digits, so that the extension stays quiet for other cards. This is stored on the user's computer and never sent anywhere.
```

**Why it needs access to pages, if the form asks**

```
The content script only runs on wibmo.com, the company that hosts SBI Card's OTP pages, and on in.3ds.websdk.amazon.dev, the OTP window that amazon.in shows. It reads the visible text to find the merchant's name and the card's last four digits, and shows a bar with the cashback rate. It never reads the page's form fields, and makes no network requests.
```

**Remote code:** No, I am not using remote code.

**Data usage:** tick what matches financial or payment information and website content, then certify the disclosures. They have to match the privacy policy.

**Privacy policy URL:** https://projects.sonitmehrotra.com/credit-card-rewards/extension/privacy

## Store listing (English)

The name and the short description come from the package.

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
• It works in your browser on a computer, not in shopping apps.

This is a free, independent tool. It isn't made by or connected to SBI Card, Amazon or any merchant it names.
```

| Field | Value |
| --- | --- |
| Extension logo | `logo-300.png` |
| Small promotional tile | `small-tile.png` |
| Large promotional tile | `marquee.png` |
| Screenshots | `screenshot-1.png` to `screenshot-4.png` |
| Search terms | `cashback`, `credit card`, `SBI Cashback card`, `card rewards`, `OTP`, `India`, `MCC` |

## Notes for certification

```
No account needed.

1. Click the icon and type "Swiggy" to see its cashback rate.

2. The bar only shows up on a bank's OTP page. To see it without paying, open https://secure-acs2ui-b4-indmum-munmdc.wibmo.com/ ("Sorry, you have been blocked" is expected there) and run this in the console:

document.body.innerText = 'Merchant Name\nSWIGGY\nCard Number\n0000 XXXX XXXX 1234\nEnter OTP'

A bar asks if the card ending 1234 is yours. Click "Yes" to see the rate.
```

## After it's approved

Copy the extension's address in the store into `EDGE_EXTENSION_URL` in `web/main.py`, and deploy the site. The page then has an "Add to Edge" button.
