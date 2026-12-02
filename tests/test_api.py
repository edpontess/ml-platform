import json
import logging
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from ml_platform.api import app
from ml_platform.logging_config import JSONFormatter


@pytest.fixture
def client():
    model = MagicMock()
    model.predict.return_value = [5]

    with (
        patch(
            "ml_platform.api.mlflow.pyfunc.load_model",
            return_value=model,
        ),
        TestClient(app) as test_client,
    ):
        yield test_client, model

    app.state.model = None


@pytest.fixture
def app_logs(caplog):
    logger = logging.getLogger("ml_platform")
    logger.addHandler(caplog.handler)

    caplog.set_level(logging.INFO, logger="ml_platform")

    try:
        yield caplog
    finally:
        logger.removeHandler(caplog.handler)


def test_health(client):
    test_client, _ = client

    response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "model_loaded": True,
    }


def test_predict(client):
    test_client, model = client

    response = test_client.post(
        "/predict",
        json={"features": [0.5] * 561},
    )

    assert response.status_code == 200
    assert response.json() == {
        "prediction": 5,
        "activity": "STANDING",
    }

    model.predict.assert_called_once()


def test_rejects_wrong_feature_count(client):
    test_client, model = client

    response = test_client.post(
        "/predict",
        json={"features": [0.5] * 10},
    )

    assert response.status_code == 422
    model.predict.assert_not_called()


def test_rejects_missing_features(client):
    test_client, model = client

    response = test_client.post("/predict", json={})

    assert response.status_code == 422
    model.predict.assert_not_called()


def test_rejects_invalid_feature_values(client):
    test_client, model = client

    response = test_client.post(
        "/predict",
        json={"features": ["invalid"] * 561},
    )

    assert response.status_code == 422
    model.predict.assert_not_called()


def test_unknown_prediction_class(client, app_logs):
    test_client, model = client
    model.predict.return_value = [99]

    response = test_client.post(
        "/predict",
        json={"features": [0.5] * 561},
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "Model inference failed"

    events = [getattr(record, "event", None) for record in app_logs.records]

    assert events.count("model_inference_failed") == 1
    assert "model_inference" not in events


def test_model_unavailable(client):
    test_client, _ = client

    app.state.model = None

    response = test_client.post(
        "/predict",
        json={"features": [0.5] * 561},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Model is not available"


def test_successful_inference_logging(client, app_logs):
    test_client, _ = client

    response = test_client.post(
        "/predict",
        json={"features": [0.5] * 561},
    )

    assert response.status_code == 200

    inference_logs = [
        record
        for record in app_logs.records
        if getattr(record, "event", None) == "model_inference"
    ]

    assert len(inference_logs) == 1

    record = inference_logs[0]

    assert record.levelno == logging.INFO
    assert record.duration_ms >= 0
    assert record.getMessage() == "Model inference completed"


def test_failed_inference_logging(client, app_logs):
    test_client, model = client

    model.predict.side_effect = RuntimeError("Simulated inference failure")

    response = test_client.post(
        "/predict",
        json={"features": [0.5] * 561},
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "Model inference failed"

    failure_logs = [
        record
        for record in app_logs.records
        if getattr(record, "event", None) == "model_inference_failed"
    ]

    assert len(failure_logs) == 1

    record = failure_logs[0]

    assert record.levelno == logging.ERROR
    assert record.duration_ms >= 0
    assert record.exc_info is not None

    assert not any(
        getattr(record, "event", None) == "model_inference"
        for record in app_logs.records
    )


@pytest.mark.parametrize(
    "feature_count, expected_status",
    [
        (561, 200),
        (10, 422),
    ],
)
def test_http_request_logging(
    client,
    app_logs,
    feature_count,
    expected_status,
):
    test_client, _ = client

    response = test_client.post(
        "/predict",
        json={"features": [0.5] * feature_count},
    )

    assert response.status_code == expected_status

    request_logs = [
        record
        for record in app_logs.records
        if getattr(record, "event", None) == "http_request"
    ]

    assert len(request_logs) == 1

    record = request_logs[0]

    assert record.method == "POST"
    assert record.path == "/predict"
    assert record.status_code == expected_status
    assert record.duration_ms >= 0


def test_structured_logging(client, app_logs):
    test_client, _ = client
    features = [0.123456789] * 561

    response = test_client.post(
        "/predict",
        json={"features": features},
    )

    assert response.status_code == 200

    formatter = JSONFormatter()

    assert len(app_logs.records) > 0

    for record in app_logs.records:
        formatted_log = formatter.format(record)
        log = json.loads(formatted_log)

        assert "timestamp" in log
        assert "level" in log
        assert "logger" in log
        assert "message" in log
        assert "event" in log

        assert "features" not in log
        assert "0.123456789" not in formatted_log
