"""
Supabase REST API client using httpx.

Provides direct access to Supabase PostgREST endpoints with explicit
timeout control and automatic schema mapping for Silaris multi-hospital cloud.
"""

import hashlib
import json
import logging
from typing import Optional, List, Dict, Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()


class SupabaseClient:
    """httpx-based client for Supabase REST API."""

    def __init__(self):
        self._base_url = f"{settings.SUPABASE_URL}/rest/v1"
        # Prefer service role key if configured to bypass RLS for server-side operations
        auth_key = settings.SUPABASE_SERVICE_ROLE_KEY or settings.SUPABASE_ANON_KEY
        self._headers = {
            "apikey": auth_key,
            "Authorization": f"Bearer {auth_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }
        self._sync_timeout = httpx.Timeout(
            timeout=float(settings.HTTPX_TIMEOUT_SYNC_SECONDS)
        )
        self._admin_timeout = httpx.Timeout(
            timeout=float(settings.HTTPX_TIMEOUT_ADMIN_SECONDS)
        )
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers=self._headers,
                timeout=self._admin_timeout,
            )
        return self._client

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # ────────────────────── Health Check ──────────────────────

    async def health_check(self) -> bool:
        """Ping Supabase to check connectivity. Returns True if reachable."""
        try:
            client = await self._get_client()
            resp = await client.get(
                "/rumah_sakit",
                params={"select": "id", "limit": "1"},
                timeout=httpx.Timeout(5.0),
            )
            return resp.status_code in (200, 206)
        except Exception as e:
            logger.debug(f"Supabase health check failed: {e}")
            return False

    # ────────────────────── Rumah Sakit ──────────────────────

    async def get_rumah_sakit(self) -> Optional[List[Dict[str, Any]]]:
        """Fetch all rumah_sakit rows from Supabase."""
        try:
            client = await self._get_client()
            resp = await client.get(
                "/rumah_sakit",
                params={
                    "select": "id,kode_rs,nama_rs,alamat,is_active",
                    "order": "nama_rs.asc",
                },
            )
            resp.raise_for_status()
            rows = resp.json()
            return [
                {
                    "rs_id": str(r["id"]),
                    "kode_rs": r.get("kode_rs") or "",
                    "nama_rs": r.get("nama_rs") or "",
                    "alamat": r.get("alamat") or "",
                    "kontak": "",
                    "email": "",
                }
                for r in rows
            ]
        except Exception as e:
            logger.error(f"Failed to fetch rumah_sakit from Supabase: {e}")
            return None

    async def get_rumah_sakit_full(self) -> Optional[List[Dict[str, Any]]]:
        """Fetch all rumah_sakit rows for local sync."""
        try:
            client = await self._get_client()
            resp = await client.get(
                "/rumah_sakit",
                params={
                    "select": "id,kode_rs,nama_rs,alamat,is_active",
                    "order": "nama_rs.asc",
                },
                timeout=self._sync_timeout,
            )
            resp.raise_for_status()
            rows = resp.json()
            return [
                {
                    "rs_id": str(r["id"]),
                    "kode_rs": r.get("kode_rs") or "",
                    "nama_rs": r.get("nama_rs") or "",
                    "alamat": r.get("alamat") or "",
                    "kontak": "",
                    "email": "",
                }
                for r in rows
            ]
        except Exception as e:
            logger.error(f"Failed to sync rumah_sakit from Supabase: {e}")
            return None

    async def create_rumah_sakit(self, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Insert a new rumah_sakit row into Supabase."""
        try:
            client = await self._get_client()
            payload = {
                "kode_rs": data.get("kode_rs"),
                "nama_rs": data.get("nama_rs"),
                "alamat": data.get("alamat"),
                "is_active": True,
            }
            resp = await client.post("/rumah_sakit", json=payload)
            resp.raise_for_status()
            result = resp.json()
            row = result[0] if isinstance(result, list) else result
            return {
                "rs_id": str(row["id"]),
                "kode_rs": row.get("kode_rs") or "",
                "nama_rs": row.get("nama_rs") or "",
                "alamat": row.get("alamat") or "",
                "kontak": "",
                "email": "",
            }
        except httpx.HTTPStatusError as e:
            logger.error(f"Supabase create rumah_sakit error {e.response.status_code}: {e.response.text}")
            raise
        except Exception as e:
            logger.error(f"Failed to create rumah_sakit in Supabase: {e}")
            raise

    async def update_rumah_sakit(
        self, rs_id: str, data: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Update a rumah_sakit row in Supabase by id."""
        try:
            client = await self._get_client()
            payload = {}
            if "kode_rs" in data and data["kode_rs"] is not None:
                payload["kode_rs"] = data["kode_rs"]
            if "nama_rs" in data and data["nama_rs"] is not None:
                payload["nama_rs"] = data["nama_rs"]
            if "alamat" in data and data["alamat"] is not None:
                payload["alamat"] = data["alamat"]

            if not payload:
                return None

            resp = await client.patch(
                "/rumah_sakit",
                params={"id": f"eq.{rs_id}"},
                json=payload,
            )
            resp.raise_for_status()
            result = resp.json()
            if isinstance(result, list) and result:
                row = result[0]
                return {
                    "rs_id": str(row["id"]),
                    "kode_rs": row.get("kode_rs") or "",
                    "nama_rs": row.get("nama_rs") or "",
                    "alamat": row.get("alamat") or "",
                    "kontak": "",
                    "email": "",
                }
            return None
        except httpx.HTTPStatusError as e:
            logger.error(f"Supabase update rumah_sakit error {e.response.status_code}: {e.response.text}")
            raise
        except Exception as e:
            logger.error(f"Failed to update rumah_sakit in Supabase: {e}")
            raise

    async def delete_rumah_sakit(self, rs_id: str) -> bool:
        """Delete a rumah_sakit row from Supabase."""
        try:
            client = await self._get_client()
            resp = await client.delete(
                "/rumah_sakit",
                params={"id": f"eq.{rs_id}"},
            )
            resp.raise_for_status()
            return True
        except httpx.HTTPStatusError as e:
            logger.error(f"Supabase delete rumah_sakit error {e.response.status_code}: {e.response.text}")
            raise
        except Exception as e:
            logger.error(f"Failed to delete rumah_sakit from Supabase: {e}")
            raise

    # ────────────────────── Pengiriman (Cloud Sync) ──────────────────────

    async def upload_pengiriman(
        self,
        data: Dict[str, Any],
        daftar_epc: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """
        Upload a completed pengiriman to Supabase via ingest_supplier_package RPC.
        Atomic insert into pengiriman_linen and detail_pengiriman_linen with manifest hash.
        """
        try:
            client = await self._get_client()
            items = daftar_epc or []

            payload_str = json.dumps(items, sort_keys=True)
            payload_digest = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()

            device_id = getattr(settings, "CLIENT_SUPPLIER_DEVICE_ID", "SILARIS-SUPPLIER-DEVICE-01") or "SILARIS-SUPPLIER-DEVICE-01"
            package_code = data.get("kode_verifikasi", "")
            hospital_code = data.get("kode_rs", "")

            rpc_body = {
                "p_device_id": device_id,
                "p_package_code": package_code,
                "p_hospital_code": hospital_code,
                "p_idempotency_key": f"{device_id}:{package_code}",
                "p_payload_digest": payload_digest,
                "p_catatan": f"Pengiriman {package_code}",
                "p_items": items,
            }

            resp = await client.post(
                "/rpc/ingest_supplier_package",
                json=rpc_body,
                timeout=self._sync_timeout,
            )
            resp.raise_for_status()
            result = resp.json()
            if isinstance(result, dict) and result.get("success"):
                logger.info(f"Supabase ingest success: {result.get('message')}")
                return True
            else:
                logger.warning(f"Supabase ingest returned non-success: {result}")
                return False
        except Exception as e:
            logger.error(f"Failed to upload pengiriman to Supabase: {e}")
            return False

    async def get_histori_pengiriman(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        page: int = 1,
        limit: int = 50,
    ) -> Optional[Dict[str, Any]]:
        """Fetch paginated pengiriman history from Supabase."""
        try:
            client = await self._get_client()
            params: Dict[str, str] = {
                "select": "*,rumah_sakit!hospital_id(nama_rs),detail_pengiriman_linen(*)",
                "order": "created_at.desc",
                "offset": str((page - 1) * limit),
                "limit": str(limit),
            }
            if start_date:
                params["created_at"] = f"gte.{start_date}"
            if end_date:
                if start_date:
                    params["and"] = f"(created_at.gte.{start_date},created_at.lte.{end_date}T23:59:59)"
                    params.pop("created_at", None)
                else:
                    params["created_at"] = f"lte.{end_date}T23:59:59"

            # Get total count first
            count_headers = {**self._headers, "Prefer": "count=exact"}
            count_resp = await client.get(
                "/pengiriman_linen",
                params={**params, "limit": "0", "offset": "0"},
                headers=count_headers,
            )
            total = 0
            content_range = count_resp.headers.get("content-range", "")
            if "/" in content_range:
                total_str = content_range.split("/")[-1]
                if total_str != "*":
                    total = int(total_str)

            # Get data
            resp = await client.get("/pengiriman_linen", params=params)
            resp.raise_for_status()
            rows = resp.json()

            mapped_rows = []
            for r in rows:
                detail_items = r.get("detail_pengiriman_linen") or []
                rs_info = r.get("rumah_sakit") or {}
                mapped_rows.append({
                    "id": r.get("id"),
                    "pengiriman_id": str(r.get("id")),
                    "kode_verifikasi": r.get("verification_code") or r.get("kode_pengiriman") or "",
                    "rs_id": str(r.get("hospital_id") or ""),
                    "nama_rs": rs_info.get("nama_rs") or "",
                    "total_linen": len(detail_items),
                    "jumlah_linen": len(detail_items),
                    "status": r.get("status") or "",
                    "status_upload": "sukses",
                    "created_at": r.get("created_at"),
                    "timestamp": r.get("created_at"),
                })

            return {
                "data": mapped_rows,
                "total_data": total,
                "total_page": max(1, (total + limit - 1) // limit),
                "current_page": page,
            }
        except Exception as e:
            logger.error(f"Failed to fetch histori pengiriman: {e}")
            return None

    async def get_pengiriman_detail(self, pengiriman_id: str) -> Optional[Dict[str, Any]]:
        """Fetch detail of a single pengiriman from Supabase."""
        try:
            client = await self._get_client()
            or_conds = [f"verification_code.eq.{pengiriman_id}", f"kode_pengiriman.eq.{pengiriman_id}"]
            if pengiriman_id.isdigit():
                or_conds.append(f"id.eq.{pengiriman_id}")

            resp = await client.get(
                "/pengiriman_linen",
                params={
                    "select": "*,rumah_sakit!hospital_id(nama_rs),detail_pengiriman_linen(*)",
                    "or": f"({','.join(or_conds)})",
                },
            )
            resp.raise_for_status()
            rows = resp.json()
            if not rows:
                return None
            row = rows[0]
            rs_info = row.get("rumah_sakit") or {}
            detail_items = row.get("detail_pengiriman_linen") or []

            return {
                "kode_verifikasi": row.get("verification_code") or row.get("kode_pengiriman"),
                "nama_rs": rs_info.get("nama_rs"),
                "timestamp": row.get("created_at"),
                "daftar_epc": [
                    {
                        "epc": d.get("epc"),
                        "nama_linen": d.get("nama_linen"),
                        "kategori": d.get("kategori"),
                    }
                    for d in detail_items
                ],
            }
        except Exception as e:
            logger.error(f"Failed to fetch pengiriman detail: {e}")
            return None

    async def check_rs_has_pengiriman(self, rs_id: str) -> bool:
        """Check if a rumah_sakit has related pengiriman records."""
        try:
            client = await self._get_client()
            resp = await client.get(
                "/pengiriman_linen",
                params={
                    "select": "id",
                    "hospital_id": f"eq.{rs_id}",
                    "limit": "1",
                },
            )
            resp.raise_for_status()
            return len(resp.json()) > 0
        except Exception as e:
            logger.warning(f"Failed to check pengiriman for RS {rs_id}: {e}")
            return False


# Global singleton instance
supabase_client = SupabaseClient()
