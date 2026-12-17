def _break_database(db_session, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("база недоступна")

    monkeypatch.setattr(db_session, "execute", broken)


def test_health_is_503_when_database_is_down(client, db_session, monkeypatch):
    _break_database(db_session, monkeypatch)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_health_error_does_not_leak_details(client, db_session, monkeypatch):
    _break_database(db_session, monkeypatch)
    assert "RuntimeError" not in client.get("/health").text
    assert "база недоступна" not in client.get("/health").text


def test_health_is_ok_when_database_works(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_version_does_not_depend_on_database(client, db_session, monkeypatch):
    _break_database(db_session, monkeypatch)
    assert client.get("/version").status_code == 200
