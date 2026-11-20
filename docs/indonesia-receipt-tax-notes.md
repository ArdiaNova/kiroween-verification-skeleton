# Tax on Indonesian café and restaurant receipts

> Informational note provided by the project author. It is not legal or tax advice and has not been independently verified. Rates and thresholds depend on the regional regulation (Perda) of each city or regency.

## 1. Why does a receipt sometimes show tax and sometimes not?

The difference comes from the split between regional tax (PB1) and national tax (PPN), and from business turnover limits. The legal basis is Law No. 1 of 2022 on Financial Relations between the Central and Regional Governments (UU HKPD).

Food and beverages served in cafés and restaurants are an object of regional tax, so national VAT (PPN) is not charged on them. The regional tax is the Specific Goods and Services Tax on food and/or beverages (PBJT). In everyday use it is still often called PB1.

**Cafés that charge tax (PB1/PBJT).** In most regions (for example DKI Jakarta and West Java), food and beverage businesses charge this tax once their turnover passes the minimum set by the local government. In many regions the threshold is turnover above about Rp10-15 million per month, or Rp300-500 million per year, depending on each city or regency regulation.

**Cafés that show no tax on the receipt.**

- Turnover below the threshold: a very small café or coffee stall that has not reached the regional taxpayer threshold may not charge PBJT/PB1 to customers.

- Tax included in the price: the café still pays the tax, but it is built into the menu price, so it does not appear as an extra line on the receipt.

## 2. Is the tax always 10%?

No, although 10% is the most common rate. Under Law No. 1 of 2022, the PBJT rate on food and beverages is at most 10%. Regencies and cities may set any rate up to that maximum, and almost all regions use the maximum.

The extra amount on a receipt can still differ, for two reasons:

1. **Regional policy.** Some regions or business categories get a lower rate (for example 5% or 8%). This is rare in big cities.

2. **Service charge.** Many mid-range and upscale cafés add a service charge (usually 5% to 7%). In Indonesia the 10% tax is then calculated on the food and beverage price plus the service charge. The total extra on the receipt therefore comes to about 15.5% to 17.7% of the original menu price.

## 3. What this means for Receipt Checker

This section describes the current behavior of the app, not tax rules.

- The receipt schema has `subtotal`, `tax` and `total`. It has no separate field for a service charge.

- The rule `subtotal_plus_tax_equals_total` checks that subtotal plus tax equals the total.

- If a receipt prints no tax line, or the tax is included in the price, the extracted `tax` is null and that rule is skipped.

- Known limitation: on a receipt with a service charge, subtotal plus tax does not equal the total, so the rule reports an error even though the receipt is correct.
