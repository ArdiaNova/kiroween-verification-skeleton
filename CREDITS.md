# Credits

## CORD: A Consolidated Receipt Dataset for Post-OCR Parsing

Receipt Checker can use sample photos from the CORD dataset.

- Authors: Seunghyun Park, Seung Shin, Bado Lee, Junyeop Lee, Jaeheung Surh, Minjoon Seo, Hwalsuk Lee (Clova AI, NAVER).
- Paper: "CORD: A Consolidated Receipt Dataset for Post-OCR Parsing", Document Intelligence Workshop at NeurIPS 2019. https://openreview.net/pdf?id=SJl3z659UH
- Source: https://github.com/clovaai/cord
- License: Creative Commons Attribution 4.0 International (CC BY 4.0). https://creativecommons.org/licenses/by/4.0/

Photos from CORD go in `apps/receipt_checker/samples/cord/`. The repository author adds them by hand and keeps their original file names. Statement of changes: no CORD photo is included at the time of writing. If one is added and cropped or resized, it is listed here with what was changed. CORD does not endorse this project.

## The author's own receipts

The photos in `apps/receipt_checker/samples/own/` are the author's own receipts. Private details were hidden and the photo metadata (location, device, time) was removed.

## Software

This project depends on open source packages, each under its own license: Pydantic, SQLAlchemy, FastAPI, Uvicorn, python-telegram-bot, httpx, pytest and Hypothesis.

## Models

Live extraction can call Google Gemini, with DeepSeek as a backup. The bundled samples need no model.

## Mascot

The mascot SVGs in `adapters/web/static/mascot/` are original drawings made for this project.
