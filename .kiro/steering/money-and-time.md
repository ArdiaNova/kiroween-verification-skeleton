---

inclusion: fileMatch

fileMatchPattern: "**/rules.py"

---

# Money and time in rules

- Money is Decimal only, never float. Serialize as strings.

- Quantize to the currency's minor unit before comparing. The minor unit comes from the receipt's currency (USD: 2 decimals, IDR: 0 decimals). The default currency is USD. Use ROUND_HALF_UP. Tolerance is explicit and defaults to zero.

- Time is timezone-aware, UTC in storage. Never use naive datetimes.

- Get the current time from ctx.now. Never call datetime.now() in a rule.

- Every rule returns Findings that include the evidence values that triggered it.
