from pathlib import Path


def test_cli_write_flag_grants_write_access(tmp_path: Path, monkeypatch, capsys):
    import models.db
    import sources.service
    import worker.cli

    class Session:
        def commit(self):
            pass

        def close(self):
            pass

    calls = {}
    monkeypatch.setattr(models.db, "get_session_factory", lambda: lambda: Session())

    def grant(_self, _session, **kwargs):
        calls.update(kwargs)
        return {"id": "root-write", "display_path": kwargs["canonical_path"]}

    monkeypatch.setattr(sources.service.SourceService, "grant_root", grant)

    assert worker.cli._cmd_roots_grant(tmp_path, "device-1", write=True) == 0
    assert calls["access"] == "write"
    assert calls["scope"] == "directory"
    output = capsys.readouterr().out.lower()
    assert "raiz de escrita concedida root-write ->" in output
    assert "none" not in output


def test_cli_read_flag_prints_actual_root_id_and_path(tmp_path: Path, monkeypatch, capsys):
    import models.db
    import sources.service
    import worker.cli

    class Session:
        def commit(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(models.db, "get_session_factory", lambda: lambda: Session())
    monkeypatch.setattr(
        sources.service.SourceService,
        "grant_root",
        lambda *_args, **kwargs: {"id": "root-read", "display_path": kwargs["canonical_path"]},
    )

    assert worker.cli._cmd_roots_grant(tmp_path, "device-1", write=False) == 0
    output = capsys.readouterr().out.lower()
    assert f"root-read -> {tmp_path.resolve()}".lower() in output
    assert "none" not in output


def test_cli_roots_list_uses_repository_root_fields(monkeypatch, capsys):
    import models.db
    import sources.repository
    import worker.cli

    class Session:
        def close(self):
            pass

    class Root:
        id = "root-read"
        runtime_id = "local"
        canonical_path = r"C:\temp\source"

    monkeypatch.setattr(models.db, "get_session_factory", lambda: lambda: Session())
    monkeypatch.setattr(sources.repository.SourceRepository, "list_roots", lambda *_args, **_kwargs: [Root()])

    assert worker.cli._cmd_roots_list() == 0
    output = capsys.readouterr().out.lower()
    assert "root-read\tlocal\tc:\\temp\\source" in output
    assert "none" not in output
