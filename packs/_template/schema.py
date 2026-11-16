"""Template claims schema. Copy this file and replace the fields.

Follow the schema rules: extra="forbid" (inherited from Claim), a description on
every field, Decimal for money, timezone-aware datetime for dates.
"""

from decimal import Decimal

from pydantic import Field

from core.models import Claim


class TemplateClaims(Claim):
    title: str = Field(description="Short title of the item. Replace with your own fields.")
    amount: Decimal = Field(description="Example money amount, as an exact decimal.")
