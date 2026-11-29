"""Standalone mock schedule proposal service."""
from hmac import compare_digest
import logging
import os
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

log = logging.getLogger('uvicorn.error')


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Interval(Contract):
    startAt: AwareDatetime
    endAt: AwareDatetime

    @model_validator(mode='after')
    def ordered(self):
        if self.endAt <= self.startAt:
            raise ValueError('Invalid interval.')
        return self


class Task(Contract):
    id: UUID
    title: str = Field(min_length=1, max_length=200)
    status: Literal['BACKLOG', 'PLANNED', 'IN_PROGRESS', 'IN_HOLD', 'DONE', 'CANCELLED']
    priority: Literal['LOW', 'MEDIUM', 'HIGH', 'URGENT']
    deadline: AwareDatetime | None = None
    durationMinutes: int | None = Field(default=None, ge=1, le=44_640)


class ProposalRequest(Contract):
    schemaVersion: Literal[1]
    trigger: Literal['USER_REQUEST', 'TASK_CREATED', 'GOAL_CREATED']
    idempotencyKey: str = Field(min_length=1, max_length=128)
    timezone: str = Field(min_length=1, max_length=64)
    windowFrom: AwareDatetime
    windowUntil: AwareDatetime
    tasks: list[Task] = Field(max_length=1000)
    busyIntervals: list[Interval] = Field(max_length=5000)
    taskId: UUID | None = None
    goalId: UUID | None = None
    prompt: str | None = Field(default=None, max_length=4000)

    @model_validator(mode='after')
    def validate_context(self):
        try:
            ZoneInfo(self.timezone)
        except (KeyError, ValueError) as exc:
            raise ValueError('Unknown timezone.') from exc
        if not timedelta(0) < self.windowUntil - self.windowFrom <= timedelta(days=31):
            raise ValueError('Invalid planning window.')
        ids = {task.id for task in self.tasks}
        if len(ids) != len(self.tasks) or (self.taskId is not None and self.taskId not in ids):
            raise ValueError('Invalid task identifiers.')
        if self.trigger == 'TASK_CREATED' and self.taskId is None:
            raise ValueError('taskId is required.')
        if self.trigger == 'GOAL_CREATED' and self.goalId is None:
            raise ValueError('goalId is required.')
        return self


class Item(Interval):
    taskId: UUID
    reason: str


class Unscheduled(Contract):
    taskId: UUID
    reason: Literal['INACTIVE', 'DURATION_REQUIRED', 'NO_FREE_SLOT']


class Proposal(Contract):
    schemaVersion: Literal[1] = 1
    items: list[Item]
    unscheduled: list[Unscheduled]


def mock_proposal(data: ProposalRequest) -> Proposal:
    items, unscheduled = [], []
    occupied = sorted((block.startAt, block.endAt) for block in data.busyIntervals)
    for task in data.tasks:
        if task.status in {'DONE', 'CANCELLED', 'IN_HOLD'}:
            unscheduled.append(Unscheduled(taskId=task.id, reason='INACTIVE'))
            continue
        if task.durationMinutes is None:
            unscheduled.append(Unscheduled(taskId=task.id, reason='DURATION_REQUIRED'))
            continue
        cursor = data.windowFrom
        length = timedelta(minutes=task.durationMinutes)
        limit = min(data.windowUntil, task.deadline or data.windowUntil)
        for start, end in occupied:
            if cursor + length <= start:
                break
            cursor = max(cursor, end)
        if cursor + length > limit:
            unscheduled.append(Unscheduled(taskId=task.id, reason='NO_FREE_SLOT'))
            continue
        item = Item(taskId=task.id, startAt=cursor, endAt=cursor + length,
                    reason='Тестовое предложение в первом свободном интервале.')
        items.append(item)
        occupied.append((item.startAt, item.endAt))
        occupied.sort()
    return Proposal(items=items, unscheduled=unscheduled)


def create_app(token=None):
    service = FastAPI(title='Planner AI Mock', version='1.0.0')
    secret = token if token is not None else os.getenv('AI_SERVICE_TOKEN', '')

    def authenticate(authorization: Annotated[str | None, Header()] = None):
        if not secret:
            raise HTTPException(503, 'Service authentication is not configured.')
        if not compare_digest((authorization or '').encode(), ('Bearer ' + secret).encode()):
            raise HTTPException(401, 'Invalid service credentials.')

    @service.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({'detail': 'Invalid proposal request.'}, status_code=422)

    @service.get('/health')
    def health():
        return {'status': 'ok', 'mode': 'mock', 'ready': bool(secret)}

    @service.post('/internal/v1/schedule-proposals', response_model=Proposal,
                  dependencies=[Depends(authenticate)])
    def propose(data: ProposalRequest, request: Request):
        result = mock_proposal(data)
        request_id = request.headers.get('X-Request-ID', '')
        if not request_id.isascii() or not request_id.isalnum() or len(request_id) > 64:
            request_id = uuid4().hex
        log.info('ai_proposal request_id=%s tasks=%s scheduled=%s',
                 request_id, len(data.tasks), len(result.items))
        return result

    return service


app = create_app()

