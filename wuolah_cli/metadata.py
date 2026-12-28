"""Extracción de metadatos del documento desde el HTML (__NEXT_DATA__)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests

from .config import AD_UNITS, USER_AGENT


@dataclass
class DocumentContext:
    """Datos del documento y su contexto académico necesarios para la descarga."""

    file_id: int
    center_id: int | None
    community_id: int | None
    course: int | None
    study_id: int | None
    subject_id: int | None
    subject_slug: str
    subject_name: str
    updated_at: str | None = None

    def to_ad_params(self) -> dict[str, str]:
        """Construye los query params esperados por /v2/a-d-s."""
        params = {
            f"filter[adUnits][{idx}]": unit
            for idx, unit in enumerate(AD_UNITS)
        }
        optional_filters = {
            "filter[centerId]": self.center_id,
            "filter[communityId]": self.community_id,
            "filter[course]": self.course,
            "filter[studyId]": self.study_id,
            "filter[subjectId]": self.subject_id,
        }
        for key, value in optional_filters.items():
            if value is not None:
                params[key] = str(value)
        return params

    def to_qr_data(self) -> dict[str, str]:
        """Construye el bloque qrData esperado por /v2/download."""
        query_parts = []
        if self.community_id is not None:
            query_parts.append(f"communityId={self.community_id}")
        if self.course is not None:
            query_parts.append(f"f_course={self.course}")
        if self.community_id is not None:
            query_parts.append(f"f_community={self.community_id}")
        qs = f"?{'&'.join(query_parts)}" if query_parts else ""
        qr_url = (
            f"https://wuolah.com/apuntes/{self.subject_slug}{qs}"
            if self.subject_slug
            else "https://wuolah.com/"
        )
        return {
            "qrUrl": qr_url,
            "qrTitle": self.subject_name,
            "qrDescription": "Banco de apuntes de la",
        }


def _find_query_data(
    queries: list[dict[str, Any]], query_id: str, entity: str
) -> dict[str, Any] | None:
    for query in queries:
        qkey = query.get("queryKey")
        if not isinstance(qkey, list) or not qkey:
            continue
        meta = qkey[0]
        if (
            isinstance(meta, dict)
            and meta.get("id") == query_id
            and meta.get("entity") == entity
        ):
            data = (query.get("state") or {}).get("data")
            if isinstance(data, dict):
                return data
    return None


def _int_or_none(value: Any) -> int | None:
    return int(value) if value is not None else None


def _build_context(
    file_id: int, source: dict[str, Any], include_updated_at: bool = False
) -> DocumentContext:
    subject = source.get("subject") or {}
    return DocumentContext(
        file_id=file_id,
        center_id=_int_or_none(source.get("centerId")),
        community_id=_int_or_none(source.get("communityId")),
        course=_int_or_none(source.get("course")),
        study_id=_int_or_none(source.get("studyId")),
        subject_id=_int_or_none(source.get("subjectId")),
        subject_slug=str(subject.get("slug") or ""),
        subject_name=str(subject.get("name") or ""),
        updated_at=str(source["updatedAt"])
        if include_updated_at and source.get("updatedAt")
        else None,
    )


def fetch_context_from_url(
    session: requests.Session, page_url: str, timeout: int, verbose: bool
) -> DocumentContext:
    """Obtiene fileId, IDs académicos y datos de asignatura desde __NEXT_DATA__."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
    }
    resp = session.get(page_url, headers=headers, timeout=timeout)
    resp.raise_for_status()

    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        resp.text,
    )
    if not match:
        raise ValueError(
            "No se encontró __NEXT_DATA__ en la página; comprueba que sea una URL de apunte de Wuolah."
        )

    next_data = json.loads(match.group(1))
    queries = (
        next_data.get("props", {})
        .get("pageProps", {})
        .get("dehydratedState", {})
        .get("queries", [])
    )

    doc = _find_query_data(queries, "document", "detail")
    if doc and doc.get("id") is not None:
        ctx = _build_context(int(doc["id"]), doc, include_updated_at=True)
        if verbose:
            print(
                f"[0/4] Metadatos desde URL -> fileId={ctx.file_id}, "
                f"subjectId={ctx.subject_id} ({ctx.subject_name})"
            )
        return ctx

    query_params = parse_qs(urlparse(page_url).query)
    preview_ids = query_params.get("previewDocumentId")
    cs = _find_query_data(queries, "community-subject", "detail")
    if preview_ids and cs:
        ctx = _build_context(int(preview_ids[0]), cs)
        if verbose:
            print(
                f"[0/4] Metadatos desde preview URL -> fileId={ctx.file_id}, "
                f"subjectId={ctx.subject_id} ({ctx.subject_name})"
            )
        return ctx

    raise ValueError(
        "No se pudieron extraer los metadatos del documento desde la URL proporcionada."
    )
