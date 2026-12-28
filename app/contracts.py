from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.settings import QUESTIONS

Name = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000, pattern=r"^[^<>]+$")]
Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=5, max_length=400, pattern=r"^[^<>]+$")
]
Brand = Literal["NORVASC", "LIPITOR", "COZAAR", "ZOCOR", "PLAVIX"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Block(Strict):
    id: Name
    text: Text
    style: Literal["heading", "body", "note"] = "body"
    depends_on: list[Name] = Field(default_factory=list, max_length=100)


class Document(Strict):
    product: Brand
    blocks: list[Block] = Field(min_length=1, max_length=200)
    market: Literal["US", "GB", "CA", "IN"] = "US"
    audience: Literal["HCP", "PUBLIC"] = "HCP"
    purpose: Literal["PROMO", "INQUIRY"] = "PROMO"
    language: Literal["en", "es"] = "en"
    synthetic: Literal[True]
    snapshot: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def questions(self):
        if self.purpose == "INQUIRY" and (
            len(self.blocks) != 1 or self.blocks[0].text not in QUESTIONS
        ):
            raise ValueError("Choose a synthetic question")
        return self


class Run(Strict):
    document_id: Name
    revision: int = Field(gt=0)
    blocks: list[Name] = Field(min_length=1, max_length=10)
    kind: Literal["PROMO", "INQUIRY"]


class Decision(Strict):
    decision: Literal["CHECKED", "ESCALATED", "RETURNED"]
    reason: Reason


class Patch(Strict):
    run_id: Name
    target: Name
    revision: int = Field(gt=0)
    new_text: Text | None = None
    undo_revision: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def one_change(self):
        if (self.new_text is None) == (self.undo_revision is None):
            raise ValueError("Provide a replacement or an earlier revision")
        return self


class Apply(Strict):
    old_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: Literal[True]


class Refresh(Strict):
    product: Brand
    reason: Reason


class Role(Strict):
    role: Literal["author", "reviewer", "curator", "auditor", "medical", "safety"]
