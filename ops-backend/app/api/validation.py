"""Strict whitelist validation for the desktop client's payloads.

The desktop client never uploads files, OCR text, local paths or mail
credentials.  This module is what enforces that: every object is checked
against a fixed key list *before* anything is written, and any unknown key is
rejected with ``unknown_fields``.  Values are then type- and length-checked.

Nothing from the request body is ever logged or stored other than the fields
declared here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .errors import ApiError

CLIENT_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# -- enumerations -----------------------------------------------------------
BATCH_VALUES = frozenset({"夏令营", "预推免", "正式填报", "复试", "其他"})
STATUS_VALUES = frozenset(
    {"准备中", "已提交", "已入营", "未入营", "复试中", "待录取", "已确认", "已放弃"}
)
GRADE_BAND_VALUES = frozenset({"前5%", "前10%", "前20%", "前50%", "其他", "未填写"})
REDACTION_VALUES = frozenset({"none", "quoted_material_removed"})

# -- limits -----------------------------------------------------------------
MAX_TEXT = 200          # every string except question/answer
MAX_QA_TEXT = 2000      # question / answer
MAX_ENROLL_KEY = 1024
MAX_LIST_ITEMS = 200    # applications, ai_messages
MAX_REGION_PREF = 10
MAX_REPORTED_FIELDS = 50
MAX_PENDING_COUNT = 1_000_000_000
YEAR_MIN = 2020
YEAR_MAX = 2035

# -- the whitelist ----------------------------------------------------------
ENROLL_FIELDS = ("enroll_key", "client_id", "app_version")
SYNC_FIELDS = (
    "client_id",
    "app_version",
    "sent_at",
    "consents",
    "profile",
    "applications",
    "ai_messages",
    "sync_state",
)
CONSENT_FIELDS = ("profile", "ai_chat")
PROFILE_FIELDS = ("major", "grade_band", "english_band", "region_pref")
APPLICATION_FIELDS = ("school", "college", "program", "batch", "status", "year")
AI_MESSAGE_FIELDS = ("run_id", "question", "answer", "created_at", "redaction")
SYNC_STATE_FIELDS = ("last_success_at", "pending_count", "last_error")


# -- validated shapes -------------------------------------------------------
@dataclass(frozen=True)
class EnrollPayload:
    enroll_key: str
    client_id: str
    app_version: str


@dataclass(frozen=True)
class ProfileData:
    major: str | None
    grade_band: str | None
    english_band: str | None
    region_pref: list[str]


@dataclass(frozen=True)
class ApplicationData:
    school: str
    college: str
    program: str
    batch: str
    status: str
    year: int


@dataclass(frozen=True)
class AiMessageData:
    run_id: str
    question: str
    answer: str
    created_at: str | None
    redaction: str


@dataclass(frozen=True)
class SyncStateData:
    last_success_at: str | None
    pending_count: int
    last_error: str | None


@dataclass(frozen=True)
class SyncPayload:
    client_id: str
    app_version: str
    sent_at: str | None
    consent_profile: bool
    consent_ai_chat: bool
    profile: ProfileData | None
    applications: list[ApplicationData]
    ai_messages: list[AiMessageData]
    sync_state: SyncStateData | None


# -- error helpers ----------------------------------------------------------
def _invalid(field: str) -> ApiError:
    return ApiError("invalid_value", 400, field=field)


def _unknown(fields: list[str]) -> ApiError:
    return ApiError("unknown_fields", 400, fields=fields[:MAX_REPORTED_FIELDS])


def _require_object(value: Any, field: str) -> dict:
    if not isinstance(value, dict):
        raise _invalid(field)
    return value


def _require_list(value: Any, field: str) -> list:
    if not isinstance(value, list) or len(value) > MAX_LIST_ITEMS:
        raise _invalid(field)
    return value


def _string(value: Any, field: str, max_length: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or len(value) > max_length:
        raise _invalid(field)
    return value


def _required_string(container: dict, key: str, prefix: str = "", max_length: int = MAX_TEXT) -> str:
    value = container.get(key)
    if value is None:
        raise _invalid(f"{prefix}{key}")
    return _string(value, f"{prefix}{key}", max_length)


def _optional_string(container: dict, key: str, prefix: str = "", max_length: int = MAX_TEXT) -> str | None:
    value = container.get(key)
    if value is None:
        return None
    return _string(value, f"{prefix}{key}", max_length)


def _iso_datetime(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:
        raise _invalid(field) from None
    return value


def _enum(value: Any, allowed: frozenset[str], field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _invalid(field)
    return value


def _optional_bool(container: dict, key: str, prefix: str) -> bool:
    value = container.get(key)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise _invalid(f"{prefix}{key}")
    return value


# -- unknown-key scan (pass 1) ---------------------------------------------
def _scan_keys(obj: dict, allowed: tuple[str, ...], prefix: str, out: list[str]) -> None:
    for key in obj:
        if key not in allowed:
            out.append(f"{prefix}{key}")


def _scan_object_member(payload: dict, name: str, allowed: tuple[str, ...], out: list[str]) -> None:
    member = payload.get(name)
    if isinstance(member, dict):
        _scan_keys(member, allowed, f"{name}.", out)


def _scan_array_member(payload: dict, name: str, allowed: tuple[str, ...], out: list[str]) -> None:
    member = payload.get(name)
    if not isinstance(member, list):
        return
    for index, item in enumerate(member):
        if isinstance(item, dict):
            _scan_keys(item, allowed, f"{name}[{index}].", out)


def _collect_unknown_sync(payload: dict) -> list[str]:
    unknown: list[str] = []
    _scan_keys(payload, SYNC_FIELDS, "", unknown)
    _scan_object_member(payload, "consents", CONSENT_FIELDS, unknown)
    _scan_object_member(payload, "profile", PROFILE_FIELDS, unknown)
    _scan_array_member(payload, "applications", APPLICATION_FIELDS, unknown)
    _scan_array_member(payload, "ai_messages", AI_MESSAGE_FIELDS, unknown)
    _scan_object_member(payload, "sync_state", SYNC_STATE_FIELDS, unknown)
    return unknown


# -- value validation (pass 2) ---------------------------------------------
def _validate_profile(value: Any) -> ProfileData | None:
    if value is None:
        return None
    obj = _require_object(value, "profile")
    major = _optional_string(obj, "major", "profile.")
    grade_band = _optional_string(obj, "grade_band", "profile.")
    if grade_band is not None:
        grade_band = _enum(grade_band, GRADE_BAND_VALUES, "profile.grade_band")
    english_band = _optional_string(obj, "english_band", "profile.")

    region_pref = obj.get("region_pref")
    if region_pref is None:
        region_pref = []
    else:
        if not isinstance(region_pref, list) or len(region_pref) > MAX_REGION_PREF:
            raise _invalid("profile.region_pref")
        region_pref = [_string(item, "profile.region_pref") for item in region_pref]

    return ProfileData(major=major, grade_band=grade_band, english_band=english_band, region_pref=region_pref)


def _validate_applications(value: Any) -> list[ApplicationData]:
    items = _require_list(value, "applications")
    result: list[ApplicationData] = []
    for index, item in enumerate(items):
        prefix = f"applications[{index}]."
        obj = _require_object(item, f"applications[{index}]")
        school = _required_string(obj, "school", prefix)
        college = _required_string(obj, "college", prefix)
        program = _required_string(obj, "program", prefix)
        batch = _enum(_required_string(obj, "batch", prefix), BATCH_VALUES, f"{prefix}batch")
        status = _enum(_required_string(obj, "status", prefix), STATUS_VALUES, f"{prefix}status")
        year = obj.get("year")
        if not isinstance(year, int) or isinstance(year, bool) or not YEAR_MIN <= year <= YEAR_MAX:
            raise _invalid(f"{prefix}year")
        result.append(
            ApplicationData(
                school=school, college=college, program=program, batch=batch, status=status, year=year
            )
        )
    return result


def _validate_ai_messages(value: Any) -> list[AiMessageData]:
    items = _require_list(value, "ai_messages")
    result: list[AiMessageData] = []
    for index, item in enumerate(items):
        prefix = f"ai_messages[{index}]."
        obj = _require_object(item, f"ai_messages[{index}]")
        run_id = _required_string(obj, "run_id", prefix)
        question = _required_string(obj, "question", prefix, MAX_QA_TEXT)
        answer = _required_string(obj, "answer", prefix, MAX_QA_TEXT)
        created_at = _iso_datetime(_optional_string(obj, "created_at", prefix), f"{prefix}created_at")
        redaction = _enum(_required_string(obj, "redaction", prefix), REDACTION_VALUES, f"{prefix}redaction")
        result.append(
            AiMessageData(
                run_id=run_id, question=question, answer=answer, created_at=created_at, redaction=redaction
            )
        )
    return result


def _validate_sync_state(value: Any) -> SyncStateData | None:
    if value is None:
        return None
    obj = _require_object(value, "sync_state")
    last_success_at = _iso_datetime(
        _optional_string(obj, "last_success_at", "sync_state."), "sync_state.last_success_at"
    )
    pending_count = obj.get("pending_count")
    if pending_count is None:
        pending_count = 0
    if (
        not isinstance(pending_count, int)
        or isinstance(pending_count, bool)
        or not 0 <= pending_count <= MAX_PENDING_COUNT
    ):
        raise _invalid("sync_state.pending_count")
    last_error = _optional_string(obj, "last_error", "sync_state.")
    return SyncStateData(last_success_at=last_success_at, pending_count=pending_count, last_error=last_error)


def validate_enroll_payload(payload: Any) -> EnrollPayload:
    if not isinstance(payload, dict):
        raise ApiError("invalid_json", 400)
    unknown: list[str] = []
    _scan_keys(payload, ENROLL_FIELDS, "", unknown)
    if unknown:
        raise _unknown(unknown)

    enroll_key = _required_string(payload, "enroll_key", max_length=MAX_ENROLL_KEY)
    client_id = _required_string(payload, "client_id")
    if not CLIENT_ID_RE.fullmatch(client_id):
        raise _invalid("client_id")
    app_version = _required_string(payload, "app_version")
    return EnrollPayload(enroll_key=enroll_key, client_id=client_id, app_version=app_version)


def validate_sync_payload(payload: Any) -> SyncPayload:
    """Validate a ``/api/v1/sync`` body; raise :class:`ApiError` on any problem."""
    if not isinstance(payload, dict):
        raise ApiError("invalid_json", 400)

    unknown = _collect_unknown_sync(payload)
    if unknown:
        raise _unknown(unknown)

    client_id = _required_string(payload, "client_id")
    if not CLIENT_ID_RE.fullmatch(client_id):
        raise _invalid("client_id")
    app_version = _required_string(payload, "app_version")
    sent_at = _iso_datetime(_optional_string(payload, "sent_at"), "sent_at")

    consents = _require_object(payload.get("consents"), "consents")
    consent_profile = _optional_bool(consents, "profile", "consents.")
    consent_ai_chat = _optional_bool(consents, "ai_chat", "consents.")

    return SyncPayload(
        client_id=client_id,
        app_version=app_version,
        sent_at=sent_at,
        consent_profile=consent_profile,
        consent_ai_chat=consent_ai_chat,
        profile=_validate_profile(payload.get("profile")),
        applications=_validate_applications(payload.get("applications", [])),
        ai_messages=_validate_ai_messages(payload.get("ai_messages", [])),
        sync_state=_validate_sync_state(payload.get("sync_state")),
    )
