from copy import deepcopy

import pytest

from services.ai.app import (
    ProposalRequest,
    Proposal,
    validate_proposal,
)


TASK_ID = "10e62993-67e4-44d1-98d1-e1ec086ab82e"


@pytest.fixture
def data():
    return ProposalRequest.model_validate({
        "schemaVersion": 1,
        "trigger": "USER_REQUEST",
        "idempotencyKey": "test-1",
        "timezone": "Europe/Moscow",
        "windowFrom": "2026-12-01T09:00:00+03:00",
        "windowUntil": "2026-12-01T18:00:00+03:00",
        "tasks": [
            {
                "id": TASK_ID,
                "title": "Подготовка к экзамену",
                "status": "BACKLOG",
                "priority": "HIGH",
                "durationMinutes": 120,
                "deadline": "2026-12-01T16:00:00+03:00",
            }
        ],
        "busyIntervals": [
            {
                "startAt": "2026-12-01T09:00:00+03:00",
                "endAt": "2026-12-01T11:00:00+03:00",
            }
        ],
    })


@pytest.fixture
def result():
    return {
        "schemaVersion": 1,
        "items": [
            {
                "taskId": TASK_ID,
                "startAt": "2026-12-01T11:00:00+03:00",
                "endAt": "2026-12-01T13:00:00+03:00",
                "reason": "SCHEDULED",
            }
        ],
        "unscheduled": [],
    }

def test_valid_proposal(data, result):
    proposal = Proposal.model_validate(result)

    validate_proposal(data, proposal)


def test_overlapping_intervals(data, result):
    result["items"][0]["startAt"] = "2026-12-01T10:00:00+03:00"
    result["items"][0]["endAt"] = "2026-12-01T12:00:00+03:00"

    proposal = Proposal.model_validate(result)

    with pytest.raises(ValueError, match="Overlapping intervals"):
        validate_proposal(data, proposal)


def test_incorrect_duration(data, result):
    result["items"][0]["endAt"] = "2026-12-01T12:00:00+03:00"

    proposal = Proposal.model_validate(result)

    with pytest.raises(ValueError, match="Incorrect task duration"):
        validate_proposal(data, proposal)


def test_deadline_exceeded(data, result):
    result["items"][0]["startAt"] = "2026-12-01T15:00:00+03:00"
    result["items"][0]["endAt"] = "2026-12-01T17:00:00+03:00"

    proposal = Proposal.model_validate(result)

    with pytest.raises(ValueError, match="Task deadline exceeded"):
        validate_proposal(data, proposal)


def test_duplicate_task(data, result):
    result["items"].append(deepcopy(result["items"][0]))

    proposal = Proposal.model_validate(result)

    with pytest.raises(ValueError, match="Duplicate task"):
        validate_proposal(data, proposal)


def test_unknown_task(data, result):
    result["items"][0]["taskId"] = (
        "30e62993-67e4-44d1-98d1-e1ec086ab82e"
    )

    proposal = Proposal.model_validate(result)

    with pytest.raises(ValueError, match="Unknown task ID"):
        validate_proposal(data, proposal)


def test_missing_task(data, result):
    result["items"] = []

    proposal = Proposal.model_validate(result)

    with pytest.raises(ValueError, match="Some tasks are missing"):
        validate_proposal(data, proposal)