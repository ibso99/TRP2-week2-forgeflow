"""The fields exposed on the Factory v1 wire."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

Identifier = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S+$")]
Kind = Literal["new_product", "change"]


class World(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    mcp_url: str
    factory_token: SecretStr
    app_token: SecretStr
    expires_at: str


class Description(BaseModel):
    contract_version: Literal["1"] = "1"
    name: str = "ForgeFlow"
    version: str
    repo_url: str
    harnesses: list[str] = ["forgeflow-contract"]
    models: list[str] = []


class Receipt(BaseModel):
    accepted: bool
    product_id: str
    message: str


class Release(BaseModel):
    product_id: str
    version: str
    repo_url: str
    commit_sha: str
    notes: str = "Phase 1 diagnostic handler only. No business actions."


class Status(BaseModel):
    state: Literal["queued", "discovering", "building", "testing", "deploying", "live", "failed"]
    stage: str
    note: str
    release: Release | None = None


class Delivery(BaseModel):
    request_id: str
    status: Literal["handled", "deferred", "rejected"]
    served_by_version: str
    summary: str
