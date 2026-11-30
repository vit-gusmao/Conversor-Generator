"""Owner-scoped repositories for document collections and conversation selection."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from models.db import (CollectionDocumentRow, ConversationDocumentRow,
    KnowledgeCollectionRow, PublicConversionRow, get_session_factory)
from sources.models import SourceImportItemRow, SourceImportRow, SourceKnowledgeHeadRow
from sources.repository import SourceRepository


def _now():
    return datetime.now(UTC)


class CollectionsRepository:
    def create_collection(self, *, owner_id: str, name: str, description: str | None = None,
                          scope: str = "documents") -> dict[str, Any]:
        row = KnowledgeCollectionRow(id=f"col_{uuid.uuid4().hex}", owner_id=owner_id,
            name=name.strip()[:200], description=description, scope=scope)
        with get_session_factory()() as session:
            session.add(row); session.commit()
            return self._collection(row, 0)

    def list_collections(self, owner_id: str) -> list[dict[str, Any]]:
        with get_session_factory()() as session:
            rows = session.execute(select(KnowledgeCollectionRow).where(
                KnowledgeCollectionRow.owner_id == owner_id,
                KnowledgeCollectionRow.deleted_at.is_(None)).order_by(KnowledgeCollectionRow.created_at)).scalars()
            return [self._collection(r, self._count(session, owner_id, r.id)) for r in rows]

    def get_collection(self, owner_id: str, collection_id: str) -> dict[str, Any] | None:
        with get_session_factory()() as session:
            row = session.execute(select(KnowledgeCollectionRow).where(
                KnowledgeCollectionRow.id == collection_id,
                KnowledgeCollectionRow.owner_id == owner_id,
                KnowledgeCollectionRow.deleted_at.is_(None))).scalar_one_or_none()
            return self._collection(row, self._count(session, owner_id, collection_id)) if row else None

    def ensure_collection(self, *, owner_id: str, collection_id: str | None, name: str | None,
                          scope: str = "documents") -> dict[str, Any]:
        if collection_id:
            existing = self.get_collection(owner_id, collection_id)
            if existing is None: raise LookupError("Coleção não encontrada.")
            return existing
        resolved = (name or "").strip()[:200] or ("Documentos" if scope == "documents" else "Estudos")
        with get_session_factory()() as session:
            row = session.execute(select(KnowledgeCollectionRow).where(
                KnowledgeCollectionRow.owner_id == owner_id, KnowledgeCollectionRow.name == resolved,
                KnowledgeCollectionRow.deleted_at.is_(None))).scalar_one_or_none()
            if row: return self._collection(row, self._count(session, owner_id, row.id))
        return self.create_collection(owner_id=owner_id, name=resolved, scope=scope)

    def delete_collection(self, owner_id: str, collection_id: str) -> bool:
        with get_session_factory()() as session:
            row = session.execute(select(KnowledgeCollectionRow).where(
                KnowledgeCollectionRow.id == collection_id, KnowledgeCollectionRow.owner_id == owner_id,
                KnowledgeCollectionRow.deleted_at.is_(None))).scalar_one_or_none()
            if not row: return False
            row.deleted_at = _now()
            session.execute(update(CollectionDocumentRow).where(
                CollectionDocumentRow.owner_id == owner_id,
                CollectionDocumentRow.collection_id == collection_id,
                CollectionDocumentRow.removed_at.is_(None)).values(removed_at=_now()))
            session.commit(); return True

    def list_documents(self, owner_id: str, collection_id: str) -> list[dict[str, Any]]:
        if self.get_collection(owner_id, collection_id) is None: raise LookupError("Coleção não encontrada.")
        with get_session_factory()() as session:
            rows = session.execute(select(CollectionDocumentRow, PublicConversionRow).join(
                PublicConversionRow, PublicConversionRow.id == CollectionDocumentRow.conversion_id).where(
                CollectionDocumentRow.owner_id == owner_id,
                CollectionDocumentRow.collection_id == collection_id,
                CollectionDocumentRow.removed_at.is_(None))).all()
            return [{"conversion_id": r.id, "run_id": d.run_id, "document_id": d.document_id,
                     "filename": self._filename(session, r.document_id), "generation": d.generation,
                     "source_id": d.source_id, "relative_path": d.relative_path} for d, r in rows]

    def set_conversation_documents(self, *, owner_id: str, conversation_id: str,
            conversion_ids: list[str], collection_ids: list[str],
            expected_runs: dict[str, str] | None = None) -> list[dict[str, Any]]:
        with get_session_factory()() as session:
            # Validate explicit gateway run links before changing selections.
            for conversion_id in dict.fromkeys(conversion_ids):
                row = session.execute(select(PublicConversionRow).where(
                    PublicConversionRow.id == conversion_id, PublicConversionRow.owner_id == owner_id,
                    PublicConversionRow.deleted_at.is_(None))).scalar_one_or_none()
                if (row is None or row.active_run_id is None
                        or (expected_runs is not None and expected_runs.get(conversion_id) != row.active_run_id)):
                    raise LookupError("Conversão/run não encontrado ou incompatível.")
            # Keep attachments; replace only user selections.
            session.execute(update(ConversationDocumentRow).where(
                ConversationDocumentRow.owner_id == owner_id,
                ConversationDocumentRow.conversation_id == conversation_id,
                ConversationDocumentRow.source.in_(["selected", "collection"]),
                ConversationDocumentRow.removed_at.is_(None)).values(removed_at=_now()))
            for conversion_id in dict.fromkeys(conversion_ids):
                row = session.execute(select(PublicConversionRow).where(
                    PublicConversionRow.id == conversion_id, PublicConversionRow.owner_id == owner_id,
                    PublicConversionRow.deleted_at.is_(None))).scalar_one_or_none()
                if row is None or row.active_run_id is None: raise LookupError("Conversão não encontrada ou ainda não concluída.")
                filename = self._filename(session, row.document_id)
                session.add(ConversationDocumentRow(id=f"cd_{uuid.uuid4().hex}", conversation_id=conversation_id,
                    owner_id=owner_id, conversion_id=row.id, run_id=row.active_run_id, document_id=row.document_id,
                    source="selected", label=filename))
            for collection_id in dict.fromkeys(collection_ids):
                if self.get_collection(owner_id, collection_id) is None: raise LookupError("Coleção não encontrada.")
                members = session.execute(select(CollectionDocumentRow, PublicConversionRow).join(
                    PublicConversionRow, PublicConversionRow.id == CollectionDocumentRow.conversion_id).where(
                    CollectionDocumentRow.owner_id == owner_id, CollectionDocumentRow.collection_id == collection_id,
                    CollectionDocumentRow.removed_at.is_(None), PublicConversionRow.deleted_at.is_(None))).all()
                for member, conversion in members:
                    session.add(ConversationDocumentRow(id=f"cd_{uuid.uuid4().hex}", conversation_id=conversation_id,
                        owner_id=owner_id, conversion_id=conversion.id, run_id=member.run_id,
                        document_id=member.document_id, source="collection", collection_id=collection_id,
                        label=self._filename(session, conversion.document_id)))
            session.commit()
        return self.conversation_documents(owner_id, conversation_id)

    def conversation_documents(self, owner_id: str, conversation_id: str) -> list[dict[str, Any]]:
        with get_session_factory()() as session:
            rows = session.execute(select(ConversationDocumentRow).where(
                ConversationDocumentRow.owner_id == owner_id, ConversationDocumentRow.conversation_id == conversation_id,
                ConversationDocumentRow.removed_at.is_(None))).scalars().all()
            return [{"id": r.id, "source": r.source, "label": r.label, "conversion_id": r.conversion_id,
                     "run_id": r.run_id, "document_id": r.document_id, "attachment_id": r.attachment_id,
                     "collection_id": r.collection_id} for r in rows]

    def add_member(self, *, owner_id: str, collection_id: str, conversion_id: str,
                   run_id: str | None = None) -> dict[str, Any]:
        with get_session_factory()() as session:
            collection = session.execute(select(KnowledgeCollectionRow).where(
                KnowledgeCollectionRow.id == collection_id, KnowledgeCollectionRow.owner_id == owner_id,
                KnowledgeCollectionRow.deleted_at.is_(None))).scalar_one_or_none()
            conversion = session.execute(select(PublicConversionRow).where(
                PublicConversionRow.id == conversion_id, PublicConversionRow.owner_id == owner_id,
                PublicConversionRow.deleted_at.is_(None))).scalar_one_or_none()
            if (collection is None or conversion is None or not conversion.active_run_id
                    or (run_id is not None and run_id != conversion.active_run_id)):
                raise LookupError("Coleção ou conversão não encontrada/concluída.")
            existing = session.execute(select(CollectionDocumentRow).where(
                CollectionDocumentRow.collection_id == collection_id,
                CollectionDocumentRow.conversion_id == conversion_id,
                CollectionDocumentRow.removed_at.is_(None))).scalar_one_or_none()
            effective_run_id = run_id or conversion.active_run_id
            if existing:
                if existing.run_id != effective_run_id or existing.document_id != conversion.document_id:
                    existing.run_id = effective_run_id
                    existing.document_id = conversion.document_id
                    existing.generation += 1
                    session.commit()
                return self._member_dict(existing)
            row = CollectionDocumentRow(id=f"cdoc_{uuid.uuid4().hex}", collection_id=collection_id,
                owner_id=owner_id, conversion_id=conversion.id, run_id=effective_run_id,
                document_id=conversion.document_id)
            session.add(row); session.commit(); return self._member_dict(row)

    def remove_member(self, owner_id: str, collection_id: str, conversion_id: str) -> bool:
        with get_session_factory()() as session:
            row = session.execute(select(CollectionDocumentRow).where(
                CollectionDocumentRow.owner_id == owner_id, CollectionDocumentRow.collection_id == collection_id,
                CollectionDocumentRow.conversion_id == conversion_id, CollectionDocumentRow.removed_at.is_(None))).scalar_one_or_none()
            if not row: return False
            row.removed_at = _now(); session.commit(); return True

    def source_origin(self, owner_id: str, conversion_id: str):
        with get_session_factory()() as session:
            row = session.execute(select(SourceImportItemRow.relative_path, SourceImportRow.source_id).join(
                SourceImportRow, SourceImportRow.id == SourceImportItemRow.import_id).where(
                SourceImportItemRow.conversion_id == conversion_id, SourceImportRow.owner_id == owner_id)
                .order_by(SourceImportItemRow.id.desc()).limit(1)).first()
            return {"source_id": row.source_id, "relative_path": row.relative_path} if row else None

    def head_generation(self, owner_id: str, collection_id: str, origin: dict[str, str]):
        with get_session_factory()() as session:
            return session.execute(select(SourceKnowledgeHeadRow.index_generation).where(
                SourceKnowledgeHeadRow.owner_id == owner_id, SourceKnowledgeHeadRow.collection_id == collection_id,
                SourceKnowledgeHeadRow.source_id == origin["source_id"],
                SourceKnowledgeHeadRow.relative_path == origin["relative_path"])).scalar_one_or_none()

    def collect_conversion(self, *, owner_id: str, collection_id: str, conversion_id: str,
                           source_id: str | None = None, relative_path: str | None = None,
                           expected_generation: int | None = None) -> bool:
        with get_session_factory()() as session:
            collection = session.execute(select(KnowledgeCollectionRow).where(
                KnowledgeCollectionRow.id == collection_id, KnowledgeCollectionRow.owner_id == owner_id,
                KnowledgeCollectionRow.deleted_at.is_(None))).scalar_one_or_none()
            conversion = session.execute(select(PublicConversionRow).where(
                PublicConversionRow.id == conversion_id, PublicConversionRow.owner_id == owner_id,
                PublicConversionRow.deleted_at.is_(None))).scalar_one_or_none()
            if collection is None or conversion is None or not conversion.active_run_id: return False
            generation = 1
            if source_id and relative_path:
                head = session.execute(select(SourceKnowledgeHeadRow).where(
                    SourceKnowledgeHeadRow.owner_id == owner_id, SourceKnowledgeHeadRow.collection_id == collection_id,
                    SourceKnowledgeHeadRow.source_id == source_id, SourceKnowledgeHeadRow.relative_path == relative_path)).scalar_one_or_none()
                if expected_generation is None and head is not None: return False
                if expected_generation is not None and (head is None or head.index_generation != expected_generation): return False
                generation = (head.index_generation + 1) if head else 1
                if head:
                    head.active_document_id = conversion.document_id; head.active_run_id = conversion.active_run_id
                    head.index_generation = generation; head.source_missing = False
                else:
                    SourceRepository().promote_knowledge_head(session, owner_id=owner_id, collection_id=collection_id,
                        source_id=source_id, relative_path=relative_path, document_id=conversion.document_id,
                        run_id=conversion.active_run_id, index_generation=generation)
            session.execute(update(CollectionDocumentRow).where(
                CollectionDocumentRow.owner_id == owner_id, CollectionDocumentRow.collection_id == collection_id,
                CollectionDocumentRow.conversion_id == conversion_id, CollectionDocumentRow.removed_at.is_(None)
            ).values(removed_at=_now()))
            session.add(CollectionDocumentRow(id=f"cdoc_{uuid.uuid4().hex}", collection_id=collection_id,
                owner_id=owner_id, conversion_id=conversion.id, run_id=conversion.active_run_id,
                document_id=conversion.document_id, source_id=source_id, relative_path=relative_path,
                generation=generation))
            try: session.commit(); return True
            except IntegrityError: session.rollback(); return False

    def promote_source_head(self, *, owner_id: str, collection_id: str, origin: dict[str, str],
                            document_id: str, run_id: str, expected_generation: int | None) -> bool:
        # Compatibility entry point used by the source importer during rollout.
        with get_session_factory()() as session:
            try:
                head = session.execute(select(SourceKnowledgeHeadRow).where(
                    SourceKnowledgeHeadRow.owner_id == owner_id, SourceKnowledgeHeadRow.collection_id == collection_id,
                    SourceKnowledgeHeadRow.source_id == origin["source_id"],
                    SourceKnowledgeHeadRow.relative_path == origin["relative_path"])).scalar_one_or_none()
                if expected_generation is None:
                    if head: return False
                    SourceRepository().promote_knowledge_head(session, owner_id=owner_id, collection_id=collection_id,
                        source_id=origin["source_id"], relative_path=origin["relative_path"],
                        document_id=document_id, run_id=run_id, index_generation=1)
                else:
                    result = session.execute(update(SourceKnowledgeHeadRow).where(
                        SourceKnowledgeHeadRow.owner_id == owner_id, SourceKnowledgeHeadRow.collection_id == collection_id,
                        SourceKnowledgeHeadRow.source_id == origin["source_id"], SourceKnowledgeHeadRow.relative_path == origin["relative_path"],
                        SourceKnowledgeHeadRow.index_generation == expected_generation).values(
                        active_document_id=document_id, active_run_id=run_id, index_generation=expected_generation + 1, source_missing=False))
                    if result.rowcount != 1: return False
                session.commit(); return True
            except IntegrityError: session.rollback(); return False

    def mark_source_missing(self, owner_id: str, source_id: str, relative_paths: list[str], *, session=None) -> int:
        stmt = update(SourceKnowledgeHeadRow).where(SourceKnowledgeHeadRow.owner_id == owner_id,
            SourceKnowledgeHeadRow.source_id == source_id, SourceKnowledgeHeadRow.relative_path.in_(relative_paths)).values(source_missing=True)
        if session is not None: return int(session.execute(stmt).rowcount or 0)
        with get_session_factory()() as own:
            count = int(own.execute(stmt).rowcount or 0); own.commit(); return count

    @staticmethod
    def _count(session, owner_id, collection_id):
        statement = select(func.count()).select_from(CollectionDocumentRow).where(
            CollectionDocumentRow.owner_id == owner_id,
            CollectionDocumentRow.collection_id == collection_id,
            CollectionDocumentRow.removed_at.is_(None),
        )
        return int(session.execute(statement).scalar() or 0)

    @staticmethod
    def _collection(row, count):
        return {"collection_id": row.id, "name": row.name, "description": row.description,
                "scope": row.scope, "document_count": count, "created_at": row.created_at.isoformat() if row.created_at else None}

    @staticmethod
    def _filename(session, document_id):
        from models.db import PublicDocumentRow
        row = session.get(PublicDocumentRow, document_id)
        return row.filename if row else "Documento"

    @staticmethod
    def _member_dict(row):
        return {"collection_id": row.collection_id, "conversion_id": row.conversion_id,
                "run_id": row.run_id, "document_id": row.document_id, "generation": row.generation}
