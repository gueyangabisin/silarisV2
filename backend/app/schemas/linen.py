"""
Pydantic schemas for Linen endpoints.
Field names match 03_api_data_contract.md §2.1 exactly.
"""

from pydantic import BaseModel, Field, model_validator
from typing import Optional
from datetime import datetime


class LinenCreate(BaseModel):
    epc: str = Field(..., min_length=1, description="24-char hex EPC tag identifier")
    kategori_id: int
    nama_id: Optional[int] = None
    nama_linen_id: Optional[int] = None

    @model_validator(mode="before")
    @classmethod
    def check_nama_id(cls, data):
        if isinstance(data, dict):
            nid = data.get("nama_id") or data.get("nama_linen_id")
            if not nid:
                raise ValueError("Field 'nama_id': Field required")
            data["nama_id"] = int(nid)
            data["nama_linen_id"] = int(nid)
        return data


class LinenUpdate(BaseModel):
    kategori_id: Optional[int] = None
    nama_id: Optional[int] = None
    nama_linen_id: Optional[int] = None
    status: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def check_nama_id(cls, data):
        if isinstance(data, dict):
            nid = data.get("nama_id") or data.get("nama_linen_id")
            if nid is not None:
                data["nama_id"] = int(nid)
                data["nama_linen_id"] = int(nid)
        return data


class LinenResponse(BaseModel):
    """Full linen object for list endpoints."""
    linen_id: int
    epc: str
    kategori_id: int
    kategori: str  # Derived: kategori_linen.nama
    nama_id: int
    nama_linen: str  # Derived: nama_linen.nama_linen
    status: str
    timestamp: datetime

    model_config = {"from_attributes": True}


class LinenDetailResponse(BaseModel):
    """Linen detail for GET /api/linen/{epc} (Cek Info page)."""
    epc: str
    nama_linen: str
    kategori: str
    status: str
    nama_rs: Optional[str] = None  # Only present when status == "dikirim"

    model_config = {"from_attributes": True}
