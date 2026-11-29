from services.ai.app import ProposalRequest, generate_proposal
from services.ai.llm_client import LLMClient

data = ProposalRequest.model_validate({
    "schemaVersion": 1,
    "trigger": "USER_REQUEST",
    "idempotencyKey": "test-1",
    "timezone": "Europe/Moscow",
    "windowFrom": "2026-12-01T09:00:00+03:00",
    "windowUntil": "2026-12-01T18:00:00+03:00",
    "tasks": [
        {
            "id": "10e62993-67e4-44d1-98d1-e1ec086ab82e",
            "title": "Подготовиться к экзамену",
            "status": "BACKLOG",
            "priority": "HIGH",
            "durationMinutes": 120,
            "deadline": "2026-12-01T16:00:00+03:00",
        },
        {
            "id": "20e62993-67e4-44d1-98d1-e1ec086ab82e",
            "title": "Выполнить лабораторную работу",
            "status": "BACKLOG",
            "priority": "MEDIUM",
            "durationMinutes": 90,
        },
    ],
    "busyIntervals": [
        {
            "startAt": "2026-12-01T09:00:00+03:00",
            "endAt": "2026-12-01T11:00:00+03:00",
        },
        {
            "startAt": "2026-12-01T13:00:00+03:00",
            "endAt": "2026-12-01T14:00:00+03:00",
        },
    ],
})

client = LLMClient()

proposal = generate_proposal(data, client)

print(proposal.model_dump_json(indent=4))