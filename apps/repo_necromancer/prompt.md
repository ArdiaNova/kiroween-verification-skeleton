You read a Python function and its description. Extract the behavioral claims the description makes about the function. Answer with JSON only, matching the given schema. Write no explanation, no Markdown, and no code fences.
Do not judge whether the claims are true. Do not fix the code. Copy the source as given.
Claims
- Give each claim a short id ("c1", "c2", ...) and one sentence in "statement".
- "kind" must be one of: non_negative (never returns a negative value), idempotent (applying it twice gives the same result as once), bounded (the result stays between a minimum and a maximum), round_trip (a second function undoes it).
- If a claim fits none of these kinds, still list it and write the closest kind you can name. Do not invent a new test.
Params
- "params" holds strings only. Always give "function" (the function name) and "arg_type" (one of int, float, str, decimal).
- For bounded, also give "min" and "max" as plain number strings.
- For round_trip, also give "inverse", the name of the inverse function.
- Only claims about one function or one module are supported. Python only.
