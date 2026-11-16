---

inclusion: fileMatch

fileMatchPattern: "**/schema.py"

---

# Claims schemas

- Pydantic v2 models with extra="forbid".

- Every field has a type and a description. Optional fields are explicit.

- Money fields are Decimal. Dates are timezone-aware datetime.

- The JSON schema sent to the LLM is generated from the model, never hand-written.

- If model output fails validation, never repair it silently. Use the retry path, then StageError("extract").
