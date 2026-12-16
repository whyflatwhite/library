from datetime import datetime, timedelta

import pytest
from prometheus_client import REGISTRY

from app import models
from tests.helpers import issue, make_copy


def _dt(value):
    return datetime.fromisoformat(value)


def _new_loan(client, **extra):
    copy_ = make_copy(client)
    return issue(client, copy_["id"], **extra).json()


def test_renew_extends_due_date_by_default_7_days(client):
    loan = _new_loan(client)
    response = client.post(f"/loans/{loan['id']}/renew")
    assert response.status_code == 200
    assert _dt(response.json()["due_at"]) - _dt(loan["due_at"]) == timedelta(days=7)
    assert response.json()["returned_at"] is None


def test_renew_accepts_custom_number_of_days(client):
    loan = _new_loan(client)
    response = client.post(f"/loans/{loan['id']}/renew", params={"days": 3})
    assert response.status_code == 200
    assert _dt(response.json()["due_at"]) - _dt(loan["due_at"]) == timedelta(days=3)


def test_renew_can_be_repeated_within_the_limit(client):
    loan = _new_loan(client)
    assert client.post(f"/loans/{loan['id']}/renew", params={"days": 30}).status_code == 200
    assert client.post(f"/loans/{loan['id']}/renew", params={"days": 30}).status_code == 200
    third = client.post(f"/loans/{loan['id']}/renew", params={"days": 30})
    assert third.status_code == 400
    assert str(models.LOAN_DAYS_MAX) in third.json()["detail"]


def test_renew_up_to_exact_maximum_is_allowed(client):
    loan = _new_loan(client, loan_days=80)
    response = client.post(f"/loans/{loan['id']}/renew", params={"days": 10})
    assert response.status_code == 200


def test_renew_over_maximum_is_rejected(client):
    loan = _new_loan(client, loan_days=85)
    response = client.post(f"/loans/{loan['id']}/renew", params={"days": 7})
    assert response.status_code == 400
    assert "не может быть больше" in response.json()["detail"]


def test_renew_does_not_change_due_date_when_rejected(client):
    loan = _new_loan(client, loan_days=85)
    client.post(f"/loans/{loan['id']}/renew", params={"days": 7})
    stored = [item for item in client.get("/loans").json() if item["id"] == loan["id"]][0]
    assert stored["due_at"] == loan["due_at"]


def test_renew_unknown_loan_is_rejected(client):
    response = client.post("/loans/999/renew")
    assert response.status_code == 400
    assert "не найдена" in response.json()["detail"]


def test_renew_returned_loan_is_rejected(client):
    loan = _new_loan(client)
    client.post(f"/loans/{loan['id']}/return")
    response = client.post(f"/loans/{loan['id']}/renew")
    assert response.status_code == 400
    assert "уже закрыта" in response.json()["detail"]


def test_renew_overdue_loan_is_rejected(client, db_session):
    loan = _new_loan(client)
    stored = db_session.get(models.Loan, loan["id"])
    stored.due_at = datetime.utcnow() - timedelta(days=1)
    db_session.commit()
    response = client.post(f"/loans/{loan['id']}/renew")
    assert response.status_code == 400
    assert "истек" in response.json()["detail"]


@pytest.mark.parametrize("days", [0, -1, 31, "abc"])
def test_renew_validates_days(client, days):
    loan = _new_loan(client)
    response = client.post(f"/loans/{loan['id']}/renew", params={"days": days})
    assert response.status_code == 422


def test_renew_keeps_copy_issued(client):
    loan = _new_loan(client)
    client.post(f"/loans/{loan['id']}/renew")
    assert client.get("/copies").json()[0]["status"] == "issued"


def test_renewed_loan_can_be_returned(client):
    loan = _new_loan(client)
    client.post(f"/loans/{loan['id']}/renew")
    response = client.post(f"/loans/{loan['id']}/return")
    assert response.status_code == 200
    assert response.json()["returned_at"] is not None


def _operations(operation):
    return REGISTRY.get_sample_value("library_loan_operations_total", {"operation": operation})


def test_loan_operations_are_counted(client):
    issued, returned, renewed = (_operations(name) for name in ("issued", "returned", "renewed"))
    loan = _new_loan(client)
    client.post(f"/loans/{loan['id']}/renew")
    client.post(f"/loans/{loan['id']}/return")
    assert _operations("issued") == issued + 1
    assert _operations("renewed") == renewed + 1
    assert _operations("returned") == returned + 1


def test_rejected_operations_are_not_counted(client):
    returned, renewed = _operations("returned"), _operations("renewed")
    client.post("/loans/9999/return")
    client.post("/loans/9999/renew")
    assert _operations("returned") == returned
    assert _operations("renewed") == renewed
