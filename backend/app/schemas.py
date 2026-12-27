from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SetupOptions(Input):
    token: str = Field(min_length=1, max_length=256)
    label: str = Field(default="Windows Hello", min_length=1, max_length=80)


class KeyLabel(Input):
    label: str = Field(min_length=1, max_length=80)


class CredentialResponse(Input):
    challenge_id: str = Field(min_length=36, max_length=36)
    credential: dict


class LoginOptions(Input):
    purpose: Literal["login", "reauth"] = "login"


class Contact(Input):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]{1,64}@[^@\s.]+(?:\.[^@\s.]+)+$")


class LeadInput(Contact):
    message: str = Field(min_length=10, max_length=2000)


class LineInput(Input):
    code: str = Field(min_length=1, max_length=32, pattern=r"^[a-z][a-z0-9-]*$")
    quantity: Annotated[StrictInt, Field(ge=1, le=100)]
    version: Annotated[StrictInt, Field(ge=1)]


class QuoteInput(Input):
    items: list[LineInput] = Field(max_length=4)

    @field_validator("items")
    @classmethod
    def validate_items(cls, values):
        if len({item.code for item in values}) != len(values) or sum(item.quantity for item in values) > 200:
            raise ValueError("Invalid item set")
        return values


class OrderInput(Contact, QuoteInput):
    pass


class PriceInput(Input):
    price_minor: Annotated[StrictInt, Field(ge=1, le=1000000)]
    version: Annotated[StrictInt, Field(ge=1)]
    active: bool


class SettingInput(Input):
    value: str = Field(max_length=500)
    version: Annotated[StrictInt, Field(ge=1)]


class LeadStatus(Input):
    status: Literal["new", "in_progress", "closed"]


class OrderStatus(Input):
    status: Literal["new", "confirmed", "ready", "completed", "cancelled"]

class AutomationInput(Input):
    enabled: bool
    gigachat_enabled: bool
    interval_minutes: Annotated[StrictInt, Field(ge=1, le=1440)]
    daily_limit: Annotated[StrictInt, Field(ge=0, le=1000)]
    version: Annotated[StrictInt, Field(ge=1)]


class AutomationCommand(Input):
    version: Annotated[StrictInt, Field(ge=1)]
