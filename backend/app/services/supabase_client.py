"""
Supabase REST API client using httpx.

Provides direct access to Supabase PostgREST endpoints and Supabase Auth Admin API
with explicit timeout control and automatic schema mapping for Silaris multi-hospital cloud.
"""

import asyncio
import hashlib
import json
import logging
from typing import Optional, List, Dict, Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()


class SupabaseClient:
    """httpx-based client for Supabase REST and Auth API."""

    def __init__(self):
        self._base_url = f"{settings.SUPABASE_URL}/rest/v1"
        self._auth_admin_url = f"{settings.SUPABASE_URL}/auth/v1/admin/users"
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
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    async def _get_client(self) -> httpx.AsyncClient:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if (
            self._client is None
            or self._client.is_closed
            or self._loop is not loop
            or (self._loop is not None and self._loop.is_closed())
        ):
            self._loop = loop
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

    # ────────────────────── Auth & Membership Helper ──────────────────────

    async def get_hospital_emails_map(self) -> Dict[int, str]:
        """Fetch mapping of hospital_id -> email from Supabase Auth and memberships."""
        result: Dict[int, str] = {}
        try:
            client = await self._get_client()
            # 1. Get users from Auth admin API
            users_resp = await client.get(self._auth_admin_url, params={"per_page": 100})
            user_email_map: Dict[str, str] = {}
            if users_resp.status_code == 200:
                for u in users_resp.json().get("users", []):
                    uid = u.get("id")
                    email = u.get("email")
                    if uid and email:
                        user_email_map[uid] = email

            # 2. Get memberships
            mems_resp = await client.get(
                "/hospital_memberships",
                params={"select": "hospital_id,user_id,is_active", "is_active": "eq.true"},
            )
            if mems_resp.status_code == 200:
                for m in mems_resp.json():
                    hid = m.get("hospital_id")
                    uid = m.get("user_id")
                    if hid and uid in user_email_map:
                        result[hid] = user_email_map[uid]
        except Exception as e:
            logger.debug(f"Failed to fetch hospital emails map: {e}")
        return result

    async def create_or_link_hospital_user(
        self,
        email: str,
        password: str,
        hospital_id: int,
        role: str = "admin",
    ) -> Optional[str]:
        """
        Create a new user in Supabase Auth (or update existing) and link to hospital_memberships.
        """
        email_clean = email.strip().lower()
        client = await self._get_client()
        user_id = None

        # 1. Create or Find User in Supabase Auth via Admin API
        try:
            create_resp = await client.post(
                self._auth_admin_url,
                json={
                    "email": email_clean,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {
                        "hospital_id": hospital_id,
                        "role": role,
                    },
                },
            )
            if create_resp.status_code in (200, 201):
                user_data = create_resp.json()
                user_id = user_data.get("id")
                logger.info(f"Supabase Auth user created successfully: {email_clean} (ID: {user_id})")
            elif create_resp.status_code in (400, 422):
                # User might already exist, find user ID from list
                logger.info(f"User {email_clean} already registered in auth, looking up user ID...")
                list_resp = await client.get(self._auth_admin_url, params={"per_page": 100})
                if list_resp.status_code == 200:
                    for u in list_resp.json().get("users", []):
                        if (u.get("email") or "").strip().lower() == email_clean:
                            user_id = u.get("id")
                            break
                if user_id:
                    # Update password for existing user
                    await client.put(
                        f"{self._auth_admin_url}/{user_id}",
                        json={"password": password, "email_confirm": True},
                    )
                    logger.info(f"Updated password for existing auth user {email_clean}")
            else:
                create_resp.raise_for_status()
        except Exception as e:
            logger.error(f"Error handling Supabase Auth user {email_clean}: {e}")

        # 2. Register membership in hospital_memberships via RPC
        try:
            rpc_resp = await client.post(
                "/rpc/register_hospital_admin_membership",
                json={
                    "p_email": email_clean,
                    "p_hospital_id": hospital_id,
                    "p_role": role,
                },
            )
            if rpc_resp.status_code == 200:
                logger.info(f"Successfully linked {email_clean} to hospital {hospital_id} via RPC")
                return user_id
        except Exception as e:
            logger.warning(f"RPC register_hospital_admin_membership failed: {e}")

        # 3. Fallback: direct insert to hospital_memberships if RPC failed
        if user_id:
            try:
                mem_payload = {
                    "user_id": user_id,
                    "hospital_id": hospital_id,
                    "role": role,
                    "is_active": True,
                }
                await client.post(
                    "/hospital_memberships",
                    json=mem_payload,
                )
                logger.info(f"Directly inserted membership for {user_id} -> {hospital_id}")
            except Exception as e:
                logger.error(f"Failed direct insert to hospital_memberships: {e}")

        return user_id

    async def update_hospital_user_password(
        self,
        email: str,
        new_password: str,
    ) -> bool:
        """Update password for an existing hospital user in Supabase Auth."""
        email_clean = email.strip().lower()
        try:
            client = await self._get_client()
            list_resp = await client.get(self._auth_admin_url, params={"per_page": 100})
            if list_resp.status_code == 200:
                for u in list_resp.json().get("users", []):
                    if (u.get("email") or "").strip().lower() == email_clean:
                        user_id = u.get("id")
                        await client.put(
                            f"{self._auth_admin_url}/{user_id}",
                            json={"password": new_password, "email_confirm": True},
                        )
                        logger.info(f"Updated password for {email_clean}")
                        return True
        except Exception as e:
            logger.error(f"Failed to update password for {email_clean}: {e}")
        return False

    # ────────────────────── Rumah Sakit ──────────────────────

    async def get_rumah_sakit(self) -> Optional[List[Dict[str, Any]]]:
        """Fetch all rumah_sakit rows from Supabase, enriched with email from Auth memberships."""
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

            # Enrich with email mapping
            email_map = await self.get_hospital_emails_map()

            return [
                {
                    "rs_id": str(r["id"]),
                    "kode_rs": r.get("kode_rs") or "",
                    "nama_rs": r.get("nama_rs") or "",
                    "alamat": r.get("alamat") or "",
                    "kontak": "",
                    "email": email_map.get(r["id"]) or "",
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

            # Enrich with email mapping
            email_map = await self.get_hospital_emails_map()

            return [
                {
                    "rs_id": str(r["id"]),
                    "kode_rs": r.get("kode_rs") or "",
                    "nama_rs": r.get("nama_rs") or "",
                    "alamat": r.get("alamat") or "",
                    "kontak": "",
                    "email": email_map.get(r["id"]) or "",
                }
                for r in rows
            ]
        except Exception as e:
            logger.error(f"Failed to sync rumah_sakit from Supabase: {e}")
            return None

    async def create_rumah_sakit(self, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Insert a new rumah_sakit row into Supabase.
        Automatically provisions user in Supabase Auth & hospital_memberships if email provided.
        """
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
            hospital_id = int(row["id"])

            # 1. Auto-create user in Supabase Auth & link in hospital_memberships
            email = (data.get("email") or "").strip()
            password = data.get("raw_password") or data.get("password")
            if email and password:
                try:
                    await self.create_or_link_hospital_user(
                        email=email,
                        password=password,
                        hospital_id=hospital_id,
                        role="admin",
                    )
                except Exception as auth_err:
                    logger.error(f"Failed to auto-create auth user for hospital {hospital_id}: {auth_err}")

            # 2. Auto-create active contract in supplier_hospital_contracts so shipments can be ingested
            try:
                from datetime import datetime, timezone, timedelta
                import uuid
                contract_payload = {
                    "contract_id": str(uuid.uuid4()),
                    "contract_number": f"KTR-2026-LPN-{hospital_id}",
                    "supplier_id": "a0000000-0000-0000-0000-000000000001",
                    "hospital_id": hospital_id,
                    "valid_from": datetime.now(timezone.utc).isoformat(),
                    "valid_until": (datetime.now(timezone.utc) + timedelta(days=365 * 5)).isoformat(),
                    "is_active": True,
                }
                contract_resp = await client.post(
                    "/supplier_hospital_contracts",
                    json=contract_payload,
                )
                if contract_resp.is_success:
                    logger.info(f"Auto-created active contract for new RS ID {hospital_id}")
                else:
                    logger.warning(f"Could not auto-create contract for RS {hospital_id}: {contract_resp.text}")
            except Exception as ce:
                logger.warning(f"Failed to auto-create contract for RS {hospital_id}: {ce}")

            return {
                "rs_id": str(row["id"]),
                "kode_rs": row.get("kode_rs") or "",
                "nama_rs": row.get("nama_rs") or "",
                "alamat": row.get("alamat") or "",
                "kontak": data.get("kontak") or "",
                "email": email,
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
        """Update a rumah_sakit row in Supabase by id, and update user password if provided."""
        try:
            client = await self._get_client()
            payload = {}
            if "kode_rs" in data and data["kode_rs"] is not None:
                payload["kode_rs"] = data["kode_rs"]
            if "nama_rs" in data and data["nama_rs"] is not None:
                payload["nama_rs"] = data["nama_rs"]
            if "alamat" in data and data["alamat"] is not None:
                payload["alamat"] = data["alamat"]

            if payload:
                resp = await client.patch(
                    "/rumah_sakit",
                    params={"id": f"eq.{rs_id}"},
                    json=payload,
                )
                resp.raise_for_status()

            # Handle password change in Supabase Auth
            raw_password = data.get("raw_password")
            email = (data.get("email") or "").strip()
            if raw_password:
                if not email:
                    # Lookup email for this hospital
                    email_map = await self.get_hospital_emails_map()
                    if rs_id.isdigit():
                        email = email_map.get(int(rs_id), "")
                if email:
                    await self.update_hospital_user_password(email, raw_password)

            return {
                "rs_id": str(rs_id),
                "kode_rs": data.get("kode_rs") or "",
                "nama_rs": data.get("nama_rs") or "",
                "alamat": data.get("alamat") or "",
                "kontak": data.get("kontak") or "",
                "email": email,
            }
        except httpx.HTTPStatusError as e:
            logger.error(f"Supabase update rumah_sakit error {e.response.status_code}: {e.response.text}")
            raise
        except Exception as e:
            logger.error(f"Failed to update rumah_sakit in Supabase: {e}")
            raise

    async def delete_rumah_sakit(self, rs_id: str) -> bool:
        """
        Delete a rumah_sakit row and its auto-provisioned configuration (contracts, memberships, and auth users).
        """
        try:
            client = await self._get_client()

            # 1. Collect user IDs from hospital_memberships before deleting them
            user_ids: List[str] = []
            try:
                mem_resp = await client.get(
                    "/hospital_memberships",
                    params={"select": "id,user_id", "hospital_id": f"eq.{rs_id}"},
                )
                if mem_resp.is_success:
                    for m in mem_resp.json():
                        uid = m.get("user_id")
                        if uid and uid not in user_ids:
                            user_ids.append(uid)
            except Exception as me:
                logger.warning(f"Could not fetch hospital_memberships for RS {rs_id}: {me}")

            # 2. Delete auto-created contract(s) from supplier_hospital_contracts
            try:
                c_resp = await client.delete(
                    "/supplier_hospital_contracts",
                    params={"hospital_id": f"eq.{rs_id}"},
                )
                if c_resp.is_success:
                    logger.info(f"Deleted contracts for RS {rs_id}")
                else:
                    logger.warning(f"Failed deleting contracts for RS {rs_id}: {c_resp.status_code} {c_resp.text}")
            except Exception as ce:
                logger.warning(f"Exception deleting contracts for RS {rs_id}: {ce}")

            # 3. Delete memberships from hospital_memberships
            try:
                m_del_resp = await client.delete(
                    "/hospital_memberships",
                    params={"hospital_id": f"eq.{rs_id}"},
                )
                if m_del_resp.is_success:
                    logger.info(f"Deleted memberships for RS {rs_id}")
                else:
                    logger.warning(f"Failed deleting memberships for RS {rs_id}: {m_del_resp.status_code} {m_del_resp.text}")
            except Exception as me:
                logger.warning(f"Exception deleting memberships for RS {rs_id}: {me}")

            # 4. Clean up orphan Auth user(s) if they have no other memberships
            for uid in user_ids:
                try:
                    other_mems = await client.get(
                        "/hospital_memberships",
                        params={"select": "id", "user_id": f"eq.{uid}"},
                    )
                    has_other = len(other_mems.json()) > 0 if other_mems.is_success else False
                    if not has_other:
                        auth_del = await client.delete(f"{self._auth_admin_url}/{uid}")
                        if auth_del.is_success:
                            logger.info(f"Deleted orphan auth user {uid} for RS {rs_id}")
                except Exception as ue:
                    logger.warning(f"Could not delete auth user {uid}: {ue}")

            # 5. Delete the rumah_sakit row
            resp = await client.delete(
                "/rumah_sakit",
                params={"id": f"eq.{rs_id}"},
            )
            resp.raise_for_status()
            logger.info(f"Successfully deleted rumah_sakit ID {rs_id} from Supabase")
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
                    "kode_pengiriman": r.get("kode_pengiriman") or "",
                    "verification_code": r.get("verification_code") or "",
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

            items = [
                {
                    "epc": d.get("epc"),
                    "nama_linen": d.get("nama_linen") or d.get("nama") or "-",
                    "kategori": d.get("kategori") or d.get("nama_kategori") or "-",
                }
                for d in detail_items
            ]

            return {
                "id": str(row.get("id")),
                "pengiriman_id": str(row.get("id")),
                "kode_pengiriman": row.get("kode_pengiriman") or "",
                "verification_code": row.get("verification_code") or "",
                "kode_verifikasi": row.get("verification_code") or row.get("kode_pengiriman") or "",
                "nama_rs": rs_info.get("nama_rs") or "",
                "rs_id": str(row.get("hospital_id") or ""),
                "status": row.get("status") or "pending",
                "status_upload": "sukses",
                "created_at": row.get("created_at"),
                "timestamp": row.get("created_at"),
                "items": items,
                "daftar_epc": items,
                "total_linen": len(items),
                "jumlah_linen": len(items),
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

    async def check_rs_has_linen(self, rs_id: str) -> bool:
        """Check if a rumah_sakit has related linen records in linen_master."""
        try:
            client = await self._get_client()
            resp = await client.get(
                "/linen_master",
                params={
                    "select": "id",
                    "hospital_id": f"eq.{rs_id}",
                    "limit": "1",
                },
            )
            resp.raise_for_status()
            return len(resp.json()) > 0
        except Exception as e:
            logger.warning(f"Failed to check linen for RS {rs_id}: {e}")
            return False


# Global singleton instance
supabase_client = SupabaseClient()
