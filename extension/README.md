# Cashback check, an extension for Chrome and Edge

On a bank's OTP page, this shows how much cashback the merchant will fetch with the CASHBACK SBI Card. That's the last moment when you can still cancel and pay with another card. It goes by what other cardholders reported, using the list on [the website](https://projects.sonitmehrotra.com/credit-card-rewards).

It isn't made by SBI Card. The website has [a page about it](https://projects.sonitmehrotra.com/credit-card-rewards/extension) and its [privacy policy](https://projects.sonitmehrotra.com/credit-card-rewards/extension/privacy).

## Try it without the store

1. Open `chrome://extensions`, or `edge://extensions` in Edge, and switch on **Developer mode**.
2. Click **Load unpacked** and choose this `extension` folder.
3. Shop as usual. Where your bank asks for the OTP, say whether it's for your CASHBACK SBI Card. The answer then shows up at the top of the page.

To see the bar without paying, open any page at `secure-acs2ui-b4-indmum-munmdc.wibmo.com`, even an error message, and run this in the console:

```js
document.body.innerText = 'Merchant Name\nSWIGGY\nCard Number\n0000 XXXX XXXX 1234\nTotal Amount\n₹ 649.00\nEnter OTP'
```

## Which card it works for

The rates only hold for the CASHBACK SBI Card. The bank's page shows the card's last four digits, so the bar asks about them once: "Is the card ending 1234 your CASHBACK SBI Card?" It then remembers the digits and stays quiet for every other card. "Forget it", in the window behind the icon, starts over.

Amazon's own OTP window doesn't show any digits, so there the bar has to ask each time.

## What the bar says

| Bar | Meaning |
| --- | --- |
| **will fetch 5% cashback**, **1% cashback** or **no cashback** | What the newest report says, with its date below. The bar mentions it if others got something else. |
| **may fetch 5% cashback or nothing** | People got different rates, and the dates don't settle it. |
| **hasn't been tested yet** | Nobody has reported this name yet. |
| **There's no merchant name on this page** | Type the name from your OTP message, and pick it from the matches. |

Some shops ask for the OTP in a window of their own instead of on the bank's page, and Amazon's doesn't say who gets paid. The bar doesn't guess from the site, because one shop can charge under several names with different rates. Type the name, or finish paying on the bank's website if the shop offers that. Amazon calls it "Complete Payment on Bank's Website".

It doesn't know how much you've spent. The 5% stops once you've earned ₹2,000 on a statement, and purchases under ₹100 earn nothing.

## Privacy

- It reads the text you can see on the page, to find the merchant's name and the card's last four digits. It doesn't read what you type into the page, such as the OTP.
- It remembers which card is yours, by its last four digits, in this browser only.
- It sends nothing to any website. The merchant list is inside the extension.

It only runs at `wibmo.com`, the company that runs SBI Card's OTP pages, and in Amazon's window at `in.3ds.websdk.amazon.dev`. If a bank page has no bar, it may be at another address. Add that to `matches` in `manifest.json`, and to the privacy policy. The browser then asks everyone who has the extension to agree before it runs again.

## Files

| File | What it does |
| --- | --- |
| `reader.js` | Finds the merchant's name and the card's last digits in a page's text |
| `lookup.js` | Finds the rate for that name, and matches for one that you type |
| `page.js` | Shows the bar |
| `parts.js` | What both the bar and the window behind the icon use: the answer, the field to type a name, and which card is yours |
| `popup.html`, `popup.js`, `popup.css` | The window behind the icon |
| `background.js` | Holds the merchant list and answers the others |
| `list.js`, `merchants.js` | The website's merchants, and its code for comparing names. Written by `update_extension.py`, so don't edit them here |

## Publish an update

Merchants you approve on the website only reach the extension with an update:

1. In the project's main folder, run `python update_extension.py` to refresh the list.
2. Raise `version` in `manifest.json`, and run `pytest`.
3. Zip what's inside this folder, without this file. `manifest.json` has to be at the top of the zip. Both stores take the same zip.
4. Upload it to the [Chrome Web Store](https://chrome.google.com/webstore/devconsole) and to [Microsoft Edge Add-ons](https://partner.microsoft.com/dashboard/microsoftedge/public/login). [`store/listing.md`](../store/listing.md) and [`store/listing-edge.md`](../store/listing-edge.md) have the texts.

Edge's store doesn't allow extensions to mention other browsers, so say "your browser" in the extension.
