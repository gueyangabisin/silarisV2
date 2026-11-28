"""
Pydantic schemas for Nama Linen endpoints.
"""

from pydantic import BaseModel, model_validator
from typing import Optional


class NamaLinenCreate(BaseModel):
    kategori_id: int
    nama_linen: Optional[str] = None
    nama: Optional[str] = None
    keterangan: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def check_nama(cls, data):
        if isinstance(data, dict):
            nama_val = data.get("nama_linen") or data.get("nama")
            if not nama_val:
                raise ValueError("Field 'nama_linen': Field required")
            data["nama_linen"] = str(nama_val).strip()
            data["nama"] = str(nama_val).strip()
        return data


class NamaLinenUpdate(BaseModel):
    kategori_id: Optional[int] = None
    nama_linen: Optional[str] = None
    nama: Optional[str] = None
    keterangan: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def check_nama(cls, data):
        if isinstance(data, dict):
            nama_val = data.get("nama_linen") or data.get("nama")
            if nama_val is not None:
                data["nama_linen"] = str(nama_val).strip()
                data["nama"] = str(nama_val).strip()
        return data


class NamaLinenResponse(BaseModel):
    nama_id: int
    nama_linen_id: Optional[int] = None
    kategori_id: int
    nama_linen: str
    nama: Optional[str] = None
    keterangan: Optional[str] = None
    jumlah_linen: int = 0  # Computed: COUNT of linen with this nama_id

    model_config = {"from_attributes": True}
