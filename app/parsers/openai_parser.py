# app/parsers/openai_parser.py
import os
import json
from typing import Dict, Any
from openai import OpenAI
from .base_parser import BaseParser

_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

PROMPT_TMPL = """Extract invoice fields and any useful extras from the text.
Return ONLY valid JSON with this shape:
{
  "invoice_id": string|null,
  "vendor_name": string|null,
  "amount": string|null,
  "currency": string|null,
  "issue_date": string|null,
  "due_date": string|null,
  "status": "paid"|"unpaid"|"pending"|null,
  "extra": {
     "account_number": string|null,
     "delivery_date": string|null,
     "notes": string|null
  }
}
Text:
\"\"\"{text}\"\"\""""

class OpenAIParser(BaseParser):
    def parse(self, content: str, metadata: dict = None) -> Dict[str, Any]:
        try:
            prompt = PROMPT_TMPL.format(text=content)
            # Don't send temperature; some models only support defaults
            resp = _client.chat.completions.create(
                model="gpt-5",  # keep your current target
                messages=[{"role": "user", "content": prompt}],
            )
            raw = (resp.choices[0].message.content or "").strip()
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {}

        extra = data.get("extra") or {}
        data.pop("extra", None)
        data["ai_extra"] = extra
        return data
