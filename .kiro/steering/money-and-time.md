---

inclusion: fileMatch

fileMatchPattern: "**/rules.py"

---

# Money and time in rules

- Money is Decimal only, never float. Serialize as strings.

- Quantize to the currency's minor unit before comparing (IDR: whole rupiah). Use ROUND_HALF_UP. Tolerance is explicit and defaults to zero.

- Time is timezone-aware, UTC in storage. Never use naive datetimes.

- Get the current time from ctx.now. Never call datetime.now() in a rule.

- Every rule returns Findings that include the evidence values that triggered it.
