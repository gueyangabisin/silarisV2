"""
Rumah Sakit router — CRUD at /api/rumah-sakit

All operations go DIRECTLY to Supabase. On success, also sync-down to
local SQLite cache. Password is hashed before storage and NEVER returned.
"""

import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session
from typing import List
import bcrypt
import httpx

from app.database.session import get_db
from app.database.models import RumahSakitLocal, PengirimanTemp
from app.schemas.rumah_sakit import RumahSakitCreate, RumahSakitUpdate, RumahSakitResponse
from app.services.supabase_client import supabase_client
from app.services.sync_service import sync_service

router = APIRouter(prefix="/api/rumah-sakit", tags=["Rumah Sakit"])


def _hash_password(password: str) -> str:
    """Hash a password using bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


@router.get("", response_model=List[RumahSakitResponse])
async def list_rumah_sakit(db: Session = Depends(get_db)):
    """
    List all rumah sakit from Supabase (no password field).
    Falls back to local cache if cloud is offline.
    """
    # Try Supabase first
    if sync_service.cloud_online:
        data = await supabase_client.get_rumah_sakit()
        if data is not None:
            # Enrich with local cache kontak/email if missing
            local_cache = {r.rs_id: r for r in db.query(RumahSakitLocal).all()}
            for item in data:
                loc = local_cache.get(item["rs_id"])
                if loc:
                    if loc.kontak and not item.get("kontak"):
                        item["kontak"] = loc.kontak
                    if loc.email and not item.get("email"):
                        item["email"] = loc.email
            return data

    # Fallback: local cache
    rows = db.query(RumahSakitLocal).order_by(RumahSakitLocal.nama_rs).all()
    return [
        {
            "rs_id": r.rs_id,
            "kode_rs": r.kode_rs,
            "nama_rs": r.nama_rs,
            "alamat": r.alamat,
            "kontak": r.kontak,
            "email": r.email,
        }
        for r in rows
    ]


@router.post("", response_model=RumahSakitResponse, status_code=201)
async def create_rumah_sakit(
    payload: RumahSakitCreate, db: Session = Depends(get_db)
):
    """Create a new rumah sakit in Supabase. Password is hashed."""
    if not sync_service.cloud_online:
        raise HTTPException(
            status_code=503,
            detail="Cloud database tidak dapat dijangkau. Silakan coba lagi nanti.",
        )

    rs_id = str(uuid.uuid4())
    data = {
        "rs_id": rs_id,
        "kode_rs": payload.kode_rs,
        "nama_rs": payload.nama_rs,
        "alamat": payload.alamat,
        "kontak": payload.kontak,
        "email": payload.email,
        "password": _hash_password(payload.password),
        "raw_password": payload.password,
    }

    try:
        result = await supabase_client.create_rumah_sakit(data)
        if result and "rs_id" in result:
            rs_id = result["rs_id"]
    except (httpx.TimeoutException, httpx.ConnectError, httpx.RequestError) as e:
        raise HTTPException(
            status_code=503,
            detail="Cloud database tidak dapat dijangkau.",
        )
    except httpx.HTTPStatusError as e:
        error_msg = "Gagal menyimpan data ke cloud."
        try:
            body = e.response.json()
            if isinstance(body, dict) and "message" in body:
                error_msg = body["message"]
                if "duplicate key" in error_msg.lower() or "unique constraint" in error_msg.lower():
                    error_msg = "Kode RS atau Data Unik ini sudah terdaftar di Supabase Cloud."
        except Exception:
            pass
        status_code = e.response.status_code if e.response.status_code in (400, 409, 422) else 502
        raise HTTPException(
            status_code=status_code,
            detail=error_msg,
        )

    # Sync to local cache
    local_rs = RumahSakitLocal(
        rs_id=rs_id,
        kode_rs=payload.kode_rs,
        nama_rs=payload.nama_rs,
        alamat=payload.alamat,
        kontak=payload.kontak,
        email=payload.email,
    )
    db.add(local_rs)
    db.commit()

    return {
        "rs_id": rs_id,
        "kode_rs": payload.kode_rs,
        "nama_rs": payload.nama_rs,
        "alamat": payload.alamat,
        "kontak": payload.kontak,
        "email": payload.email,
    }


@router.put("/{rs_id}", response_model=RumahSakitResponse)
async def update_rumah_sakit(
    rs_id: str, payload: RumahSakitUpdate, db: Session = Depends(get_db)
):
    """Update a rumah sakit in Supabase. Empty password = don't change."""
    if not sync_service.cloud_online:
        raise HTTPException(
            status_code=503,
            detail="Cloud database tidak dapat dijangkau. Silakan coba lagi nanti.",
        )

    update_data = {}
    if payload.kode_rs is not None:
        update_data["kode_rs"] = payload.kode_rs
    if payload.nama_rs is not None:
        update_data["nama_rs"] = payload.nama_rs
    if payload.alamat is not None:
        update_data["alamat"] = payload.alamat
    if payload.kontak is not None:
        update_data["kontak"] = payload.kontak
    if payload.email is not None:
        update_data["email"] = payload.email
    if payload.password and payload.password.strip():
        update_data["password"] = _hash_password(payload.password)
        update_data["raw_password"] = payload.password.strip()

    if not update_data:
        raise HTTPException(status_code=400, detail="Tidak ada data yang diubah.")

    try:
        await supabase_client.update_rumah_sakit(rs_id, update_data)
    except (httpx.TimeoutException, httpx.ConnectError, httpx.RequestError) as e:
        raise HTTPException(
            status_code=503,
            detail="Cloud database tidak dapat dijangkau.",
        )
    except httpx.HTTPStatusError as e:
        error_msg = "Gagal memperbarui data di cloud."
        try:
            body = e.response.json()
            if isinstance(body, dict) and "message" in body:
                error_msg = body["message"]
        except Exception:
            pass
        raise HTTPException(
            status_code=e.response.status_code if e.response.status_code in (400, 409, 422) else 502,
            detail=error_msg,
        )

    # Sync to local cache
    local_rs = db.query(RumahSakitLocal).filter(
        RumahSakitLocal.rs_id == rs_id
    ).first()
    if local_rs:
        for key, value in update_data.items():
            if key != "password" and hasattr(local_rs, key):
                setattr(local_rs, key, value)
        db.commit()

    # Return fresh data
    rs = db.query(RumahSakitLocal).filter(RumahSakitLocal.rs_id == rs_id).first()
    if not rs:
        raise HTTPException(status_code=404, detail="Rumah Sakit tidak ditemukan.")

    return {
        "rs_id": rs.rs_id,
        "kode_rs": rs.kode_rs,
        "nama_rs": rs.nama_rs,
        "alamat": rs.alamat,
        "kontak": rs.kontak,
        "email": rs.email,
    }


@router.delete("/{rs_id}")
async def delete_rumah_sakit(rs_id: str, db: Session = Depends(get_db)):
    """Delete a rumah sakit. 409 if it has related pengiriman, linen, or pending local shipments."""
    if not sync_service.cloud_online:
        raise HTTPException(
            status_code=503,
            detail="Cloud database tidak dapat dijangkau. Silakan coba lagi nanti.",
        )

    # 1. Resolve target rs_id (in case kode_rs is passed instead of numeric id)
    target_rs_id = rs_id
    local_rs = db.query(RumahSakitLocal).filter(
        (RumahSakitLocal.rs_id == rs_id) | (RumahSakitLocal.kode_rs == rs_id)
    ).first()
    if not target_rs_id.isdigit() and local_rs and local_rs.rs_id and local_rs.rs_id.isdigit():
        target_rs_id = local_rs.rs_id

    # 2. Check for related pengiriman in cloud
    has_pengiriman = await supabase_client.check_rs_has_pengiriman(target_rs_id)
    if has_pengiriman:
        raise HTTPException(
            status_code=409,
            detail="Rumah Sakit tidak dapat dihapus karena masih memiliki riwayat pengiriman terkait.",
        )

    # 3. Check for related linen records in cloud
    has_linen = await supabase_client.check_rs_has_linen(target_rs_id)
    if has_linen:
        raise HTTPException(
            status_code=409,
            detail="Rumah Sakit tidak dapat dihapus karena masih memiliki data linen terdaftar.",
        )

    # 4. Check for local pending shipments
    query_conds = [PengirimanTemp.rs_id == target_rs_id]
    if local_rs and local_rs.kode_rs:
        query_conds.append(PengirimanTemp.rs_id == local_rs.kode_rs)
    has_local_pengiriman = db.query(PengirimanTemp).filter(or_(*query_conds)).first()
    if has_local_pengiriman:
        raise HTTPException(
            status_code=409,
            detail="Rumah Sakit tidak dapat dihapus karena masih memiliki antrean pengiriman lokal yang belum tersinkronisasi.",
        )

    try:
        await supabase_client.delete_rumah_sakit(target_rs_id)
    except (httpx.TimeoutException, httpx.ConnectError, httpx.RequestError) as e:
        raise HTTPException(
            status_code=503,
            detail="Cloud database tidak dapat dijangkau.",
        )
    except httpx.HTTPStatusError as e:
        error_msg = "Gagal menghapus data dari cloud."
        try:
            body = e.response.json()
            if isinstance(body, dict):
                raw_msg = body.get("message", "")
                if "violates foreign key constraint" in raw_msg.lower():
                    error_msg = "Rumah Sakit tidak dapat dihapus karena masih terhubung dengan data lain di sistem."
                elif raw_msg:
                    error_msg = raw_msg
        except Exception:
            pass
        raise HTTPException(
            status_code=e.response.status_code if e.response.status_code in (400, 409, 422) else 502,
            detail=error_msg,
        )

    # Remove from local cache
    if local_rs:
        db.delete(local_rs)
        db.commit()
    else:
        rem = db.query(RumahSakitLocal).filter(
            (RumahSakitLocal.rs_id == target_rs_id) | (RumahSakitLocal.kode_rs == rs_id)
        ).first()
        if rem:
            db.delete(rem)
            db.commit()

    return {"detail": "Rumah Sakit berhasil dihapus."}
