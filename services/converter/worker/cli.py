"""Command line utility: convert a PDF locally without the HTTP layer."""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

from config import settings
from logging_setup import configure_logging
from models.db import init_db
from repositories.conversion_repository import ConversionRepository
from storage import get_storage
from worker.tasks import execute_run


def _cmd_models_install_layout(from_dir: Path | None) -> int:
    """P1-T4/D7: copia artefatos do PP-DocLayoutV3 para o diretório padrão."""
    import json
    import shutil

    from models.layout_manifest import verify

    source = from_dir or settings.layout_model_dir_resolved
    target = settings.layout_model_dir_resolved
    if source.resolve() != target.resolve():
        source_status = verify(source)
        if not source_status.ok:
            print(
                f"modelo de origem inválido em {source}: "
                f"{source_status.missing or source_status.reason}",
                file=sys.stderr,
            )
            return 2
        manifest = json.loads((source / "MANIFEST.json").read_text(encoding="utf-8"))
        present = sorted((manifest.get("files") or {}).keys())
        target.mkdir(parents=True, exist_ok=True)
        for name in present + ["MANIFEST.json"]:
            item = source / name
            if not item.is_file() or item.resolve().parent != source.resolve():
                print(f"arquivo de modelo inválido no manifesto: {name}", file=sys.stderr)
                return 2
            shutil.copy2(item, target / name)
    status = verify(target)
    if not status.ok:
        print(f"modelo inválido: {status.missing or status.reason}", file=sys.stderr)
        return 1
    print(f"ok: modelo de layout instalado em {target}")
    return 0


def _cmd_roots_list() -> int:
    from models.db import get_session_factory
    from sources.repository import SourceRepository

    session = get_session_factory()()
    try:
        rows = SourceRepository().list_roots(session, owner_id="*")
        for root in rows:
            print(f"{root.id}\t{root.runtime_id}\t{root.canonical_path}")
    finally:
        session.close()
    return 0


def _cmd_roots_grant(path: Path, device: str | None, write: bool) -> int:
    from models.db import get_session_factory
    from sources.service import SourceService

    canonical = str(path.resolve())
    is_file = Path(canonical).is_file()
    if write and is_file:
        print("uma raiz de escrita precisa ser uma pasta", file=sys.stderr)
        return 2
    session = get_session_factory()()
    try:
        root = SourceService().grant_root(
            session,
            owner_id=device or "local",
            canonical_path=canonical,
            granted_by="cli",
            grant_channel="cli",
            access="write" if write else "read",
            scope="file" if is_file else "directory",
        )
        session.commit()
        permission = "escrita" if write else "leitura"
        print(f"ok: raiz de {permission} concedida {root['id']} -> {canonical}")
    finally:
        session.close()
    return 0


def _cmd_roots_revoke(root_id: str) -> int:
    from models.db import get_session_factory
    from sources.repository import SourceRepository

    session = get_session_factory()()
    try:
        ok = SourceRepository().revoke_root(session, root_id=root_id, owner_id="*")
        session.commit()
    finally:
        session.close()
    if not ok:
        print(f"raiz não encontrada: {root_id}", file=sys.stderr)
        return 1
    print(f"ok: raiz revogada {root_id}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # Backward compatibility: `pdf2x arquivo.pdf` still means `convert`.
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in {"convert", "models", "roots", "-h", "--help"}:
        argv.insert(0, "convert")
    parser = argparse.ArgumentParser(prog="pdf2x", description="Converte um PDF em XLSX")
    subparsers = parser.add_subparsers(dest="command")

    convert = subparsers.add_parser("convert", help="Converte um PDF em XLSX")
    convert.add_argument("pdf", type=Path)
    convert.add_argument("-o", "--output", type=Path, default=None)
    convert.add_argument("--no-ocr", action="store_true")

    models_parser = subparsers.add_parser("models", help="Gestão de modelos locais")
    models_sub = models_parser.add_subparsers(dest="models_command")
    install = models_sub.add_parser("install-layout", help="Instala o modelo de layout PP-DocLayoutV3")
    install.add_argument("--from-dir", type=Path, default=None)

    roots = subparsers.add_parser("roots", help="Raízes de pastas autorizadas")
    roots_sub = roots.add_subparsers(dest="roots_command")
    roots_sub.add_parser("list", help="Lista as raízes concedidas")
    roots_grant = roots_sub.add_parser("grant", help="Concede uma pasta como raiz")
    roots_grant.add_argument("path", type=Path)
    roots_grant.add_argument("--device", type=str, default=None)
    roots_grant.add_argument("--write", action="store_true")
    roots_revoke = roots_sub.add_parser("revoke", help="Revoga uma raiz")
    roots_revoke.add_argument("root_id", type=str)

    args = parser.parse_args(argv)
    if args.command == "models" and args.models_command == "install-layout":
        return _cmd_models_install_layout(args.from_dir)
    if args.command == "roots":
        if args.roots_command == "list":
            return _cmd_roots_list()
        if args.roots_command == "grant":
            return _cmd_roots_grant(args.path, args.device, args.write)
        if args.roots_command == "revoke":
            return _cmd_roots_revoke(args.root_id)
        parser.error("subcomando roots ausente")
    args.no_ocr = getattr(args, "no_ocr", False)
    args.output = getattr(args, "output", None)
    if args.command is None or not getattr(args, "pdf", None):
        parser.error("informe o PDF ou um subcomando")

    configure_logging(settings.log_level)
    init_db()
    if not args.pdf.exists():
        print(f"arquivo não encontrado: {args.pdf}", file=sys.stderr)
        return 2

    run_id = f"run_{uuid.uuid4().hex}"
    conversion_id = f"conv_{uuid.uuid4().hex}"
    storage = get_storage()
    key = f"documents/{run_id}.pdf"
    storage.put_bytes(key, args.pdf.read_bytes(), "application/pdf")

    execute_run(
        run_id=run_id,
        conversion_id=conversion_id,
        storage_key=key,
        filename=args.pdf.name,
        options={"ocr": not args.no_ocr},
    )

    repo = ConversionRepository()
    data = repo.xlsx_bytes(run_id)
    if data is None:
        print("conversão falhou; consulte a auditoria", file=sys.stderr)
        return 1
    target = args.output or args.pdf.with_suffix(".xlsx")
    target.write_bytes(data)
    print(f"ok: {target} ({len(data)} bytes) — run {run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
