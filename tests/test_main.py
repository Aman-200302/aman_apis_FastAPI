from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_read_root_status_code():
    response = client.get("/")
    assert response.status_code == 200


def test_read_root_response_body():
    response = client.get("/")
    assert response.json() == {"message": "Hello, users!"}


def test_read_root_content_type():
    response = client.get("/")
    assert response.headers["content-type"] == "application/json"


def test_unknown_route_returns_404():
    response = client.get("/nonexistent")
    assert response.status_code == 404
