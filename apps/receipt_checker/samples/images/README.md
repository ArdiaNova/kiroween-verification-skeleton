# Sample receipt pictures

PNG pictures of the synthetic sample receipts, so a tester can upload them as photos (live reading) the way a visitor would. The shops are invented. Each picture shows exactly the text of the matching `.txt` sample one folder up.

Make them again with `python3 -m apps.receipt_checker.samples.render_images` (USD), `--currency IDR` or `--currency EUR`. The tool needs Pillow, which is not a project dependency.

## USD pictures (`usd/`)

Upload with the currency choice on "USD" (the default). Read each one with "Read receipt", then check the findings.

| Picture | Expected findings |
|---|---|
| `clean_usd.png` | None. Total 33.89 |
| `clean_usd_discount.png` | None. Other charges -4.75 (the member discount), total 48.87 |
| `planted_line_sum_matches_subtotal_usd.png` | Error: line totals add up to 19.99 but the subtotal says 21.99 |
| `planted_subtotal_plus_tax_equals_total_usd.png` | Error: 30.75 + 2.46 is 33.21, the printed total is 35.21 |
| `planted_qty_times_price_equals_line_usd.png` | Error: 2 x 6.50 is 13.00, the printed line total is 14.00 |
| `planted_implausible_date_future_usd.png` | Warning: the date (15 Jan 2099) is in the future |
| `planted_unusual_price_usd.png` | Warning: Cold brew costs 12.00, usually 4.50. **Only after the four history pictures below were approved** |
| `planted_unusual_price_usd_history_1.png` to `_4.png` | None each. Read each one and press Approve, oldest (1) first. They are earlier Cold brew purchases at 4.50, 4.50, 4.75, 4.50 |

Without the history, `planted_unusual_price_usd.png` has no finding. The rule needs at least three earlier prices of the same item, in the same currency, for the same visitor.

Possible duplicate: read `clean_usd.png`, press Approve, then read the same picture again. The second review shows a "possible duplicate" warning.

Each case was run through the real Gemini reading and the rules before these pictures were committed. The results above are what came back.

## IDR pictures (`idr/`)

Switch the currency choice to "IDR" before uploading.

| Picture | Expected result |
|---|---|
| `clean_idr.png` | No findings. Subtotal 92000, tax 9200, total 101200 |
| `null_tax_idr.png` | No findings. No tax line, so Tax is empty and the total is 38000 |
| `clean_idr_service_charge.png` | No findings. Service 5%: other charges 5000, tax 10500 (PB1), total 115500 |
| `no_date_idr.png` | No findings. The picture has no date, so Date is empty |
| `included_tax_idr.png` | No findings. The "PPN 4.202 (termasuk)" line below the total is information, so Tax is empty. Subtotal 51600, other charges -9200, total 42400 |
| `planted_subtotal_plus_tax_equals_total_idr.png` | Error: 75000 + 8250 is 83250, the printed total is 85250 |
| `planted_implausible_date_past_idr.png` | Warning: the date (17 Aug 2019) is more than five years in the past |
| `planted_possible_duplicate_idr_history_1.png` | None. Read it and press Approve first |
| `planted_possible_duplicate_idr.png` | Warning: possible duplicate, only after the history picture was approved (same shop, total and day, two minutes later) |

## Unsupported currency (`eur/`)

| Picture | Expected result |
|---|---|
| `unsupported_currency_eur.png` | A red notice at the extract stage: the output did not match. No review is created, nothing is saved. The amounts are not relabeled as USD or IDR, whatever the currency choice on the page says |

Each case was run through the real Gemini reading and the rules before these pictures were committed.
