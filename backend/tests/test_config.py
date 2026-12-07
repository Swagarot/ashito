"""Settings read from the environment (config.py)."""


def test_secret_key_from_the_data_folder(tmp_path, monkeypatch):
    """Commands run with docker compose exec (docker/ashito) skip the entrypoint, which
    is what hands the generated key to the server."""
    from ashito.config import secret_key
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("DATA_DIR", raising=False)
    assert secret_key() is None
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert secret_key() is None  # no file yet
    (tmp_path / "secret_key").write_text("generated-key\n")
    assert secret_key() == "generated-key"
    monkeypatch.setenv("JWT_SECRET_KEY", "from-env")
    assert secret_key() == "from-env"
