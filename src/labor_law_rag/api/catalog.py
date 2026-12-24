"""Đọc corpus expand đã khóa để tra cứu; không xác lập hiệu lực pháp lý."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote

from labor_law_rag.api.service import _source_url


def _fold(value: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
        if unicodedata.category(char) != "Mn"
    )


def _public(row: dict, keys: tuple[str, ...]) -> dict:
    return {key: row.get(key) for key in keys}


class CorpusBrowser:
    """Chiếu dữ liệu public theo ID, giữ riêng từng layer xác minh."""

    _root: Path
    _sources: dict[str, dict[str, dict]]
    snapshot_cutoff: str
    input_hashes: dict[str, str]
    _documents: dict[str, dict]
    _provisions: dict[str, dict]
    _versions: dict[str, dict]
    _document_provisions: dict[str, list[dict]]
    _provision_versions: dict[str, list[dict]]
    _intervals: dict[str, list[dict]]
    _relations: dict[str, list[dict]]
    _urls: dict[str, set[str]]
    _search: dict[str, str]
    _relation_count: int

    def __init__(self) -> None:
        """Khởi tạo các kho chiếu dữ liệu rỗng cho một thực thể trình duyệt corpus."""
        self._root = Path.cwd()
        self._sources = defaultdict(dict)
        self.snapshot_cutoff = ""
        self.input_hashes = {}
        self._documents = {}
        self._provisions = {}
        self._versions = {}
        self._document_provisions = defaultdict(list)
        self._provision_versions = defaultdict(list)
        self._intervals = defaultdict(list)
        self._relations = defaultdict(list)
        self._urls = defaultdict(set)
        self._search = defaultdict(str)
        self._relation_count = 0

    @classmethod
    def from_pointer(cls, pointer_path: str | Path) -> CorpusBrowser:
        pointer_path = Path(pointer_path).resolve()
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
        if pointer.get("namespace") != "expand":
            raise ValueError("Chỉ hỗ trợ namespace expand")
        root = next(
            (parent for parent in pointer_path.parents if (parent / "pyproject.toml").is_file()),
            Path.cwd(),
        )
        corpus = Path(pointer["corpus_dir"])
        if not corpus.is_absolute():
            corpus = root / corpus
        manifest_bytes = (corpus / "manifest.json").read_bytes()
        if hashlib.sha256(manifest_bytes).hexdigest() != pointer["corpus_manifest_sha256"]:
            raise ValueError("Corpus manifest checksum không khớp")
        manifest = json.loads(manifest_bytes)
        if manifest.get("namespace") != "expand":
            raise ValueError("Corpus phải thuộc expand")
        if (
            pointer.get("snapshot_cutoff", manifest["snapshot_cutoff"])
            != manifest["snapshot_cutoff"]
        ):
            raise ValueError("Snapshot pointer và corpus không khớp")

        def rows(name: str):
            digest = hashlib.sha256()
            records = []
            with (corpus / name).open("rb") as stream:
                for line in stream:
                    digest.update(line)
                    if line.strip():
                        record = json.loads(line)
                        if not isinstance(record, dict):
                            raise ValueError("Corpus record phải là object")
                        records.append(record)
            if digest.hexdigest() != manifest["files"][name]["sha256"]:
                raise ValueError(f"Corpus checksum không khớp: {name}")
            return records

        value = cls()
        value._root = root
        value._sources = defaultdict(dict)
        source_readers = {}
        value.snapshot_cutoff = manifest["snapshot_cutoff"]
        value.input_hashes = {name: record["sha256"] for name, record in manifest["files"].items()}
        value._documents = {}
        value._provisions = {}
        value._versions = {}
        value._document_provisions = defaultdict(list)
        value._provision_versions = defaultdict(list)
        value._intervals = defaultdict(list)
        value._relations = defaultdict(list)
        value._urls = defaultdict(set)
        artifact_urls = defaultdict(set)
        value._search = defaultdict(str)
        value._relation_count = 0

        for row in rows("identity/documents.jsonl"):
            document_id = row["document_id"]
            if row.get("has_embedded_fulltext"):
                for source in (row.get("content_identity_proof") or {}).get("source_records", []):
                    if source.get("raw_artifact_verified") is True and source.get(
                        "artifact_id"
                    ) == row.get("artifact_id"):
                        value._sources[document_id][source["artifact_id"]] = source
                        source_readers[source["artifact_id"]] = (
                            f"/documents/{quote(document_id, safe='')}/source?artifact="
                            + quote(source["artifact_id"], safe="")
                        )
            alias = _public(
                row, ("artifact_id", "title", "identity_status", "content_identity_status")
            )
            alias["document_number"] = row.get("number_normalized") or row.get("number_raw") or ""
            aliases = value._documents.get(document_id, {}).get("aliases", [])
            aliases.append(alias)
            if document_id not in value._documents or row.get("is_canonical") is True:
                value._documents[document_id] = {
                    "document_id": document_id,
                    "document_number": alias["document_number"],
                    "title": row.get("title") or "Chưa có tiêu đề",
                    "kind": row.get("type_raw"),
                    "issuer": row.get("issuer_name_raw"),
                    "issue_date": row.get("issue_date"),
                    "effective_from": row.get("effective_from"),
                    "effective_to": row.get("effective_to"),
                    "source_status": row.get("effectivity_status_raw"),
                    "identity_status": row.get("identity_status"),
                    "aliases": aliases,
                }
        for row in rows("reconstruction/provision_identities.jsonl"):
            if row["document_id"] not in value._documents:
                raise ValueError("Provision trỏ tới document ngoài corpus")
            public = _public(
                row,
                (
                    "provision_id",
                    "document_id",
                    "parent_id",
                    "node_type",
                    "heading_text",
                    "label_raw",
                    "display_order",
                    "path_raw",
                    "identity_status",
                ),
            )
            value._provisions[row["provision_id"]] = public
            value._document_provisions[row["document_id"]].append(public)

        for layer, name in (
            ("RECONSTRUCTION", "reconstruction/provision_versions.jsonl"),
            ("DOMAIN_BOUNDARY", "domain_boundary/domain_temporal_provision_versions.jsonl"),
        ):
            for row in rows(name):
                if row["provision_id"] not in value._provisions:
                    document_id = row.get("target_document_id")
                    if (
                        row.get("version_kind") != "ADDING_SOURCE_NEW_PROVISION"
                        or document_id not in value._documents
                    ):
                        raise ValueError("Version trỏ tới provision ngoài corpus")
                    # Chỉ chiếu record ADD; parent cần binding riêng, không suy từ path.
                    key = row.get("structure_key") or []
                    node_type, _, label = (key[-1] if key else "").partition(":")
                    public = {
                        "provision_id": row["provision_id"],
                        "document_id": document_id,
                        "parent_id": None,
                        "node_type": node_type,
                        "label_raw": label,
                        "heading_text": "Quy định bổ sung · " + " > ".join(key),
                        "display_order": None,
                        "path_raw": key,
                        "identity_status": "ADDITION_RECORD",
                    }
                    value._provisions[row["provision_id"]] = public
                    value._document_provisions[document_id].append(public)
                version_id = row["version_id"]
                if version_id in value._versions:
                    if value._versions[version_id]["provision_id"] != row["provision_id"]:
                        raise ValueError("Version/provision không khớp giữa các layer")
                    value._versions[version_id]["domain_verification_status"] = row.get(
                        "verification_status"
                    )
                    continue
                version = _public(
                    row,
                    (
                        "version_id",
                        "provision_id",
                        "version_kind",
                        "verification_status",
                        "content_hash",
                        "artifact_id",
                        "source_content_sha256",
                    ),
                )
                evidence = row.get("evidence") or []
                source = evidence[0] if evidence else {}
                version["artifact_id"] = version["artifact_id"] or source.get("artifact_id")
                version["source_content_sha256"] = version["source_content_sha256"] or source.get(
                    "source_content_sha256"
                )
                version.update(
                    text=row.get("text_raw") or row.get("text_normalized") or "",
                    source_locator=row.get("artifact_locator") or source.get("artifact_locator"),
                    source_url=None,
                    content_verification_status=None,
                    layer=layer,
                )
                value._versions[version_id] = version
                value._provision_versions[row["provision_id"]].append(version)
        for row in rows("logical_units/logical_retrieval_units.jsonl"):
            version = value._versions.get(row.get("source_entity_id"))
            if not version:
                continue
            provenance = row.get("provenance") or {}
            if version["artifact_id"] and provenance.get("artifact_id") != version["artifact_id"]:
                raise ValueError("Logical unit và version không khớp artifact")
            source_url = _source_url(provenance.get("official_source_url"))
            if source_url and version["artifact_id"]:
                version["source_url"] = source_url
                artifact_urls[version["artifact_id"]].add(source_url)
                document_id = value._provisions[version["provision_id"]]["document_id"]
                value._urls[document_id].add(source_url)
            version["source_locator"] = (
                provenance.get("source_locator") or version["source_locator"]
            )
            version["content_verification_status"] = (
                row.get("source_content_verification") or {}
            ).get("status")

        for layer, name in (
            ("RECONSTRUCTION", "reconstruction/effectivity_intervals.jsonl"),
            ("DOMAIN_BOUNDARY", "domain_boundary/domain_temporal_effectivity_intervals.jsonl"),
        ):
            for row in rows(name):
                interval = _public(
                    row,
                    (
                        "interval_id",
                        "valid_from",
                        "valid_to",
                        "start_bound_state",
                        "end_bound_state",
                        "verification_status",
                        "end_bound_source",
                        "domain_temporal_status",
                        "legal_basis_start_action_id",
                        "legal_basis_end_action_id",
                    ),
                )
                interval["layer"] = layer
                value._intervals[row["version_id"]].append(interval)

        for layer, name in (
            ("RECONSTRUCTION", "reconstruction/relations.jsonl"),
            ("DOMAIN_RELATIONS", "relation_intervals/normative_domain_relations.jsonl"),
        ):
            for row in rows(name):
                relation = _public(
                    row,
                    (
                        "relation_id",
                        "relation_type",
                        "source_entity_id",
                        "target_entity_id",
                        "verification_status",
                        "source_span_text",
                        "valid_from",
                        "valid_to",
                        "start_bound_state",
                        "end_bound_state",
                        "artifact_locator",
                        "artifact_id",
                        "legal_basis_provision_id",
                    ),
                )
                relation["layer"] = layer
                urls = artifact_urls[row.get("artifact_id")]
                relation["source_url"] = min(urls) if urls else None
                relation["source_reader_url"] = source_readers.get(row.get("artifact_id"))
                target = row.get("target_entity_id")
                provision = value._provisions.get(target)
                document_id = provision["document_id"] if provision else target
                doc = value._documents.get(document_id, {})
                relation.update(
                    target_label=doc.get("document_number") or doc.get("title") or target,
                    target_document_id=document_id if document_id in value._documents else None,
                    target_provision_id=target if provision else None,
                )
                source = row.get("source_entity_id")
                source_provision = value._provisions.get(source)
                source_document_id = source_provision["document_id"] if source_provision else source
                source_doc = value._documents.get(source_document_id, {})
                relation.update(
                    source_label=source_doc.get("document_number")
                    or source_doc.get("title")
                    or source,
                    source_document_id=(
                        source_document_id if source_document_id in value._documents else None
                    ),
                )
                for key in {
                    row.get("source_entity_id"),
                    row.get("target_entity_id"),
                    row.get("legal_basis_provision_id"),
                } - {None}:
                    value._relations[key].append(relation)
                value._relation_count += 1

        for document_id, doc in value._documents.items():
            doc["source_urls"] = sorted(value._urls[document_id])
            doc["provision_count"] = len(value._document_provisions[document_id])
            value._search[document_id] = _fold(
                " ".join(
                    str(item or "")
                    for item in [
                        doc["document_number"],
                        doc["title"],
                        doc["issuer"],
                        *[alias["title"] for alias in doc["aliases"]],
                    ]
                )
            )
        for version in value._versions.values():
            document_id = value._provisions[version["provision_id"]]["document_id"]
            if version["artifact_id"] in source_readers:
                version["source_reader_url"] = source_readers[version["artifact_id"]]
            if not version["source_url"] and artifact_urls[version["artifact_id"]]:
                version["source_url"] = min(artifact_urls[version["artifact_id"]])
                value._urls[document_id].add(version["source_url"])
                value._documents[document_id]["source_urls"] = sorted(value._urls[document_id])
            value._search[document_id] += " " + _fold(version["text"])
        for provision in value._provisions.values():
            provision["version_count"] = len(value._provision_versions[provision["provision_id"]])
        for document_id, sources in value._sources.items():
            if sources:
                value._documents[document_id]["source_reader_url"] = (
                    f"/documents/{quote(document_id, safe='')}/source?artifact="
                    + quote(next(iter(sources)), safe="")
                )
        return value

    def source_document(self, document_id: str, artifact: str = "") -> tuple[dict, str]:
        """Trả bản đọc từ nguồn của đúng văn bản, không suy nội dung phiên bản."""
        from labor_law_rag.api.source_document import read_source

        document = self._documents[document_id]
        sources = self._sources[document_id]
        selected = artifact or next(iter(sources), "")
        if selected not in sources:
            raise KeyError("Văn bản chưa có bản nguồn để đọc")
        return document, read_source(self._root, sources[selected])

    def citation_target(
        self,
        version_id: str | None = None,
        *,
        document_number: str | None = None,
    ) -> dict | None:
        """Ánh xạ version_id (hoặc số hiệu) sang đường dẫn trang văn bản nội bộ /documents/{id}."""
        if isinstance(version_id, str) and version_id in self._versions:
            version = self._versions[version_id]
            provision_id = version["provision_id"]
            provision = self._provisions.get(provision_id)
            if provision and provision["document_id"] in self._documents:
                document_id = provision["document_id"]
                params = (
                    f"provision={quote(provision_id, safe='')}&version={quote(version_id, safe='')}"
                )
                return {
                    "document_id": document_id,
                    "provision_id": provision_id,
                    "version_id": version_id,
                    "document_url": f"/documents/{quote(document_id, safe='')}?{params}",
                }
        if isinstance(document_number, str) and document_number.strip():
            target = _fold(document_number.strip())
            for document_id, doc in self._documents.items():
                if _fold(doc.get("document_number") or "") == target:
                    return {
                        "document_id": document_id,
                        "provision_id": None,
                        "version_id": None,
                        "document_url": f"/documents/{quote(document_id, safe='')}",
                    }
        return None

    def catalog(
        self,
        q="",
        kind="",
        issuer="",
        year="",
        status="",
        major="",
        field="",
        as_of="",
        page=1,
        page_size=20,
    ) -> dict:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        terms = _fold(q).split()
        status_clean = (status or "").strip().casefold()
        major_clean = (major or "").strip().casefold()
        field_clean = (field or "").strip().casefold()
        as_of_clean = (as_of or "").strip()
        documents = sorted(
            self._documents.values(),
            key=lambda row: (
                bool(q.strip()) and _fold(row["document_number"]) == _fold(q.strip()),
                row["issue_date"] or "",
                row["document_number"],
                row["document_id"],
            ),
            reverse=True,
        )

        def _matches_extra(doc: dict) -> bool:
            if status_clean:
                doc_eff = str(doc.get("eff_status") or "").strip().casefold()
                doc_st = str(doc.get("source_status") or "").strip().casefold()
                if status_clean == "active":
                    if doc_eff not in {"chl", "hhl1p"} and "còn hiệu lực" not in doc_st:
                        return False
                elif doc_eff != status_clean and doc_st != status_clean:
                    return False
            if major_clean and major_clean not in [
                str(x).casefold() for x in (doc.get("majors") or [])
            ]:
                return False
            if field_clean and field_clean not in [
                str(x).casefold() for x in (doc.get("fields") or [])
            ]:
                return False
            if as_of_clean:
                eff_from = doc.get("effective_from") or doc.get("issue_date") or ""
                eff_to = doc.get("effective_to") or ""
                if eff_from and eff_from > as_of_clean:
                    return False
                if eff_to and eff_to < as_of_clean:
                    return False
            return True

        selected = [
            doc
            for doc in documents
            if all(term in self._search[doc["document_id"]] for term in terms)
            and (not kind or doc["kind"] == kind)
            and (not issuer or doc["issuer"] == issuer)
            and (not year or (doc["issue_date"] or "").startswith(year + "-"))
            and _matches_extra(doc)
        ]
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "total": len(selected),
            "documents": [
                {key: item for key, item in row.items() if key != "aliases"}
                for row in selected[(page - 1) * page_size : page * page_size]
            ],
            "page": page,
            "page_size": page_size,
            "facets": {
                "kinds": sorted({doc["kind"] for doc in documents if doc["kind"]}),
                "issuers": sorted({doc["issuer"] for doc in documents if doc["issuer"]}),
                "years": sorted(
                    {doc["issue_date"][:4] for doc in documents if doc["issue_date"]}, reverse=True
                ),
                "statuses": [],
                "majors": [],
                "fields": [],
            },
        }

    def search_provisions_catalog(
        self,
        *,
        q: str = "",
        kind: str = "",
        issuer: str = "",
        year: str = "",
        status: str = "",
        major: str = "",
        field: str = "",
        as_of: str = "",
        dedup: bool = True,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        terms = _fold(q).split()
        if not terms:
            return {
                "snapshot_cutoff": self.snapshot_cutoff,
                "query": "",
                "total": 0,
                "page": page,
                "page_size": page_size,
                "items": [],
                "facets": self.catalog(page=1, page_size=1)["facets"],
            }
        allowed_docs = {
            doc["document_id"]: doc
            for doc in self.catalog(
                kind=kind,
                issuer=issuer,
                year=year,
                status=status,
                major=major,
                field=field,
                as_of=as_of,
                page=1,
                page_size=100,
            )["documents"]
        }
        hits: list[dict] = []
        for doc_id, doc in allowed_docs.items():
            for prov in self._document_provisions.get(doc_id, []):
                pid = prov["provision_id"]
                vers = self._provision_versions.get(pid, [])
                body = vers[0].get("text", "") if vers else ""
                hay = _fold(f"{prov.get('heading_text', '')} {body}")
                if not all(term in hay for term in terms):
                    continue
                snip = " ".join(body.split())[:240]
                hits.append(
                    {
                        "provision_id": pid,
                        "document_id": doc_id,
                        "document_number": doc["document_number"],
                        "doc_title": doc["title"],
                        "kind": doc.get("kind"),
                        "issuer": doc.get("issuer"),
                        "issue_date": doc.get("issue_date"),
                        "effective_from": doc.get("effective_from"),
                        "effective_to": doc.get("effective_to"),
                        "eff_status": doc.get("eff_status"),
                        "source_status": doc.get("source_status"),
                        "label_raw": prov.get("label_raw"),
                        "heading_text": prov.get("heading_text"),
                        "path_raw": prov.get("path_raw") or [],
                        "expiry_state": prov.get("expiry_state"),
                        "expiry_label": prov.get("expiry_label"),
                        "expiry_note": prov.get("expiry_note"),
                        "snippet": snip,
                        "document_url": (
                            f"/documents/{quote(doc_id, safe='')}?provision={quote(pid, safe='')}"
                        ),
                        "source_url": (doc.get("source_urls") or [None])[0],
                    }
                )
        start, end = (page - 1) * page_size, page * page_size
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "query": (q or "").strip(),
            "total": len(hits),
            "page": page,
            "page_size": page_size,
            "items": hits[start:end],
            "facets": self.catalog(page=1, page_size=1)["facets"],
        }

    def describe_documents(
        self,
        *,
        q: str = "",
        kind: str = "",
        issuer: str = "",
        year: str = "",
        status: str = "",
        major: str = "",
        field: str = "",
        as_of: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        terms = [t for t in _fold(q).split() if len(t) >= 2]
        if not terms:
            return {
                "snapshot_cutoff": self.snapshot_cutoff,
                "query": "",
                "extracted_keywords": [],
                "total": 0,
                "page": page,
                "page_size": page_size,
                "documents": [],
                "facets": self.catalog(page=1, page_size=1)["facets"],
            }
        pool = self.catalog(
            kind=kind,
            issuer=issuer,
            year=year,
            status=status,
            major=major,
            field=field,
            as_of=as_of,
            page=1,
            page_size=100,
        )["documents"]
        ranked: list[tuple[int, dict]] = []
        for doc in pool:
            did = doc["document_id"]
            title_hits = sum(1 for t in terms if t in self._search.get(did, ""))
            matched_provs: list[dict] = []
            for prov in self._document_provisions.get(did, []):
                pid = prov["provision_id"]
                vers = self._provision_versions.get(pid, [])
                body = vers[0].get("text", "") if vers else ""
                hay = _fold(f"{prov.get('heading_text', '')} {body}")
                phits = sum(1 for t in terms if t in hay)
                if phits > 0:
                    matched_provs.append(
                        {
                            "provision_id": pid,
                            "label_raw": prov.get("label_raw"),
                            "heading_text": prov.get("heading_text"),
                            "snippet": " ".join(body.split())[:220],
                            "expiry_state": prov.get("expiry_state"),
                            "expiry_label": prov.get("expiry_label"),
                            "document_url": (
                                f"/documents/{quote(did, safe='')}?provision={quote(pid, safe='')}"
                            ),
                            "_score": phits,
                        }
                    )
            matched_provs.sort(key=lambda x: x["_score"], reverse=True)
            total_sc = title_hits * 2 + (matched_provs[0]["_score"] if matched_provs else 0)
            if total_sc > 0:
                clean_provs = [
                    {k: v for k, v in p.items() if k != "_score"} for p in matched_provs[:2]
                ]
                ranked.append(
                    (
                        total_sc,
                        {
                            **doc,
                            "matched_provision_count": len(matched_provs),
                            "matched_provisions": clean_provs,
                            "match_score": float(total_sc),
                        },
                    )
                )
        ranked.sort(key=lambda x: x[0], reverse=True)
        start, end = (page - 1) * page_size, page * page_size
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "query": (q or "").strip(),
            "extracted_keywords": terms[:6],
            "total": len(ranked),
            "page": page,
            "page_size": page_size,
            "documents": [item for _, item in ranked[start:end]],
            "facets": self.catalog(page=1, page_size=1)["facets"],
        }

    def document(self, document_id: str) -> dict:
        relations = self._document_relations(document_id)
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "document": self._documents[document_id],
            "provisions": sorted(
                self._document_provisions[document_id], key=lambda row: row["display_order"] or 0
            ),
            "coverage_note": "Nội dung và cấu trúc trong corpus; không bảo đảm toàn văn hoặc hiệu lực áp dụng.",
            "relations": relations[:40],
            "relations_total": len(relations),
            "version_count": sum(
                row["version_count"] for row in self._document_provisions[document_id]
            ),
        }

    def _document_relations(self, document_id: str) -> list[dict]:
        self._documents[document_id]
        ids = {document_id}
        for provision in self._document_provisions[document_id]:
            ids.add(provision["provision_id"])
            ids.update(
                row["version_id"] for row in self._provision_versions[provision["provision_id"]]
            )
        records = {}
        for entity_id in sorted(ids):
            for row in self._relations[entity_id]:
                records[(row["layer"], row["relation_id"])] = row
        return [records[key] for key in sorted(records)]

    def _version_payload(self, version_id: str) -> dict:
        return {**self._versions[version_id], "intervals": self._intervals[version_id]}

    def compare(self, provision_id: str, left_version: str, right_version: str) -> dict:
        """Đối chiếu nguyên văn, không suy từ khác biệt sang sửa đổi pháp lý."""
        self._provisions[provision_id]
        left, right = self._version_payload(left_version), self._version_payload(right_version)
        if left["provision_id"] != provision_id or right["provision_id"] != provision_id:
            raise ValueError("Hai phiên bản phải cùng provision identity")
        if max(len(left["text"]), len(right["text"])) > 80_000:
            raise ValueError("Đối chiếu hỗ trợ tối đa 80.000 ký tự mỗi phiên bản")
        tokens = [re.findall(r"\s+|[^\s]+", version["text"]) for version in (left, right)]
        prefix = 0
        while prefix < min(map(len, tokens)) and tokens[0][prefix] == tokens[1][prefix]:
            prefix += 1
        suffix = 0
        while (
            suffix < min(map(len, tokens)) - prefix
            and tokens[0][-1 - suffix] == tokens[1][-1 - suffix]
        ):
            suffix += 1
        middle = [values[prefix : len(values) - suffix] for values in tokens]
        counts = [Counter(values) for values in middle]
        match_work = sum(amount * counts[1][word] for word, amount in counts[0].items())
        if match_work > 2_000_000:
            raise ValueError(
                "Phần đối chiếu có quá nhiều câu chữ lặp để xử lý an toàn; chọn quy định ngắn hơn"
            )
        segments = []
        if prefix:
            unchanged = "".join(tokens[0][:prefix])
            segments.append({"kind": "equal", "left_text": unchanged, "right_text": unchanged})
        segments.extend(
            [
                {
                    "kind": kind,
                    "left_text": "".join(middle[0][a:b]),
                    "right_text": "".join(middle[1][c:d]),
                }
                for kind, a, b, c, d in SequenceMatcher(None, *middle, autojunk=False).get_opcodes()
            ]
        )
        if suffix:
            unchanged = "".join(tokens[0][-suffix:])
            segments.append({"kind": "equal", "left_text": unchanged, "right_text": unchanged})
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "provision_id": provision_id,
            "scope": "TEXTUAL_COMPARISON",
            "legal_change_verification": "NOT_EVALUATED",
            "left_version": left,
            "right_version": right,
            "segments": segments,
            "changed": left["text"] != right["text"],
            "notice": "So sánh câu chữ; không xác nhận lịch sử sửa đổi hoặc hiệu lực áp dụng.",
        }

    def graph(self, document_id: str, *, provision_id="", page=1, page_size=40) -> dict:
        """Chiếu neighborhood đã có; không build graph hoặc nâng trạng thái xác minh."""
        self._documents[document_id]
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        if provision_id and self._provisions[provision_id]["document_id"] != document_id:
            raise ValueError("Điều khoản không thuộc văn bản đang xem")
        records = self._document_relations(document_id)
        selected = records[(page - 1) * page_size : page * page_size]
        nodes, edges = {}, []

        def node(entity_id: str):
            if entity_id in nodes:
                return
            if entity_id in self._documents:
                doc = self._documents[entity_id]
                item = {
                    "entity_type": "DOCUMENT",
                    "label": doc["document_number"] or doc["title"],
                    "document_id": entity_id,
                    "provision_id": None,
                    "node_type": None,
                    "verification_status": doc["identity_status"],
                }
            elif entity_id in self._provisions:
                provision = self._provisions[entity_id]
                item = {
                    "entity_type": "PROVISION_IDENTITY",
                    "label": provision["heading_text"]
                    or " > ".join(provision["path_raw"] or [])
                    or entity_id,
                    "document_id": provision["document_id"],
                    "provision_id": entity_id,
                    "node_type": provision["node_type"],
                    "verification_status": provision["identity_status"],
                }
            elif entity_id in self._versions:
                version = self._versions[entity_id]
                provision = self._provisions[version["provision_id"]]
                item = {
                    "entity_type": "PROVISION_VERSION",
                    "label": "Phiên bản "
                    + str(
                        next(
                            (
                                i
                                for i, row in enumerate(
                                    self._provision_versions[version["provision_id"]], 1
                                )
                                if row["version_id"] == entity_id
                            ),
                            1,
                        )
                    ),
                    "document_id": provision["document_id"],
                    "provision_id": version["provision_id"],
                    "node_type": None,
                    "verification_status": version["verification_status"],
                }
            else:
                item = {
                    "entity_type": "UNRESOLVED",
                    "label": "Vị trí chưa xác định",
                    "document_id": None,
                    "provision_id": None,
                    "node_type": None,
                    "verification_status": "UNKNOWN",
                }
            nodes[entity_id] = {"id": entity_id, **item}

        def structural(provision):
            parent = provision["parent_id"] or provision["document_id"]
            node(parent)
            node(provision["provision_id"])
            edges.append(
                {
                    "id": "structure:" + provision["provision_id"],
                    "source": parent,
                    "target": provision["provision_id"],
                    "type": "CONTAINS",
                    "kind": "structure",
                    "verification_status": provision["identity_status"] or "UNKNOWN",
                    "layer": "SOURCE_STRUCTURE",
                }
            )

        node(document_id)
        structure = {}
        if provision_id:
            current = self._provisions[provision_id]
            while current and current["provision_id"] not in structure and len(structure) < 32:
                structure[current["provision_id"]] = current
                current = self._provisions.get(current["parent_id"])
                if current and current["document_id"] != document_id:
                    break
            children = [
                p for p in self._document_provisions[document_id] if p["parent_id"] == provision_id
            ]
            for child in children[:40]:
                structure[child["provision_id"]] = child
        else:
            children = [p for p in self._document_provisions[document_id] if not p["parent_id"]]
            for child in children[:40]:
                structure[child["provision_id"]] = child
        for provision in sorted(structure.values(), key=lambda row: len(row["path_raw"] or [])):
            structural(provision)
        if provision_id:
            for version in self._provision_versions[provision_id][:10]:
                node(version["version_id"])
                edges.append(
                    {
                        "id": "version:" + version["version_id"],
                        "source": provision_id,
                        "target": version["version_id"],
                        "type": "HAS_VERSION",
                        "kind": "structure",
                        "verification_status": version["verification_status"],
                        "layer": version["layer"],
                    }
                )
        for row in selected:
            source, target = row["source_entity_id"], row["target_entity_id"]
            node(source)
            node(target)
            basis = row.get("legal_basis_provision_id")
            if basis:
                node(basis)
            edges.append(
                {
                    "id": row["layer"] + ":" + row["relation_id"],
                    "source": source,
                    "target": target,
                    "type": row["relation_type"],
                    "kind": "relation",
                    **_public(
                        row,
                        (
                            "verification_status",
                            "layer",
                            "source_span_text",
                            "valid_from",
                            "valid_to",
                            "legal_basis_provision_id",
                            "start_bound_state",
                            "end_bound_state",
                            "artifact_id",
                            "source_url",
                            "source_reader_url",
                        ),
                    ),
                    "source_locator": row.get("artifact_locator"),
                }
            )
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "focus_id": provision_id or document_id,
            "nodes": list(nodes.values()),
            "edges": edges,
            "total_relations": len(records),
            "page": page,
            "page_size": page_size,
            "scope": "SOURCE_CORPUS_EXPLORATION",
            "omitted_structure_children": max(0, len(children) - 40),
            "notice": "Sơ đồ cấu trúc và quan hệ nguồn; trạng thái từng cạnh không xác nhận hiệu lực áp dụng.",
        }

    def provision(self, provision_id: str, page=1, page_size=20) -> dict:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        provision = self._provisions[provision_id]
        versions = self._provision_versions[provision_id]
        relations = []
        seen = set()
        for relation in [
            *self._relations[provision_id],
            *self._relations[provision["document_id"]],
        ]:
            key = (relation["layer"], relation["relation_id"])
            if key not in seen:
                seen.add(key)
                direction = (
                    "OUTGOING"
                    if relation["source_document_id"] == provision["document_id"]
                    else "INCOMING"
                )
                relations.append({**relation, "direction": direction})
        start, end = (page - 1) * page_size, page * page_size
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "provision": provision,
            "document": self._documents[provision["document_id"]],
            "versions": [self._version_payload(row["version_id"]) for row in versions[start:end]],
            "relations": relations[start:end],
            "relations_total": len(relations),
            "total": len(versions),
            "page": page,
            "page_size": page_size,
        }

    def summary(self) -> dict:
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "scope": "SOURCE_CORPUS_EXPLORATION",
            "documents": len(self._documents),
            "provisions": len(self._provisions),
            "versions": len(self._versions),
            "relations": self._relation_count,
            "version_statuses": dict(
                Counter(row["verification_status"] for row in self._versions.values())
            ),
            "qa_available": False,
        }

    def health(self) -> dict:
        return {
            "status": "catalog_ready",
            "snapshot_cutoff": self.snapshot_cutoff,
            "qa_available": False,
            "scope": "SOURCE_CORPUS_EXPLORATION",
        }

    def documents(self) -> dict:
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "documents": [
                {
                    "document_number": doc["document_number"],
                    "title": doc["title"],
                    "source_url": doc["source_urls"][0],
                }
                for doc in self._documents.values()
                if doc["source_urls"]
            ],
        }
