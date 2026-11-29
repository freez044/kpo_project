"""Standalone schedule proposal service."""
import json
import logging
import os
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from openai import APIError, APIResponseValidationError, APIStatusError, APITimeoutError, RateLimitError
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from services.ai.llm_client import InvalidModelResponse, LLMClient, LLMConfigurationError
from services.ai.assistant import AssistantRequest, interpret
from services.ai.prompts import SCHEDULE_SYSTEM_PROMPT

log = logging.getLogger('uvicorn.error')
INACTIVE = {'DONE', 'CANCELLED', 'IN_HOLD'}
PRIORITY_ORDER = {'URGENT': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3}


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
    reason: str = Field(min_length=1, max_length=300)


class Unscheduled(Contract):
    taskId: UUID
    reason: Literal['INACTIVE', 'DURATION_REQUIRED', 'NO_FREE_SLOT']


class Proposal(Contract):
    schemaVersion: Literal[1]
    items: list[Item] = Field(max_length=1000)
    unscheduled: list[Unscheduled] = Field(max_length=1000)




def task_order(task: Task):
    return (PRIORITY_ORDER[task.priority], task.deadline is None, task.deadline, task.id)


def ineligible_reason(task: Task):
    if task.status in INACTIVE:
        return 'INACTIVE'
    if task.durationMinutes is None:
        return 'DURATION_REQUIRED'
    return None


def first_free_start(data: ProposalRequest, task: Task, occupied):
    cursor = data.windowFrom.astimezone(UTC)
    latest_end = min(data.windowUntil, task.deadline or data.windowUntil).astimezone(UTC)
    length = timedelta(minutes=task.durationMinutes)
    for start, end in occupied:
        if min(start, latest_end) - cursor >= length:
            return cursor
        cursor = max(cursor, end)
        if latest_end - cursor < length:
            return None
    if latest_end - cursor >= length:
        return cursor
    return None


def busy_intervals(data: ProposalRequest) -> list[tuple[datetime, datetime]]:
    return sorted((interval.startAt.astimezone(UTC), interval.endAt.astimezone(UTC))
                  for interval in data.busyIntervals)


def mock_proposal(data: ProposalRequest) -> Proposal:
    items, unscheduled = [], []
    occupied = busy_intervals(data)
    for task in sorted(data.tasks, key=task_order):
        reason = ineligible_reason(task)
        if reason:
            unscheduled.append(Unscheduled(taskId=task.id, reason=reason))
            continue
        start = first_free_start(data, task, occupied)
        if start is None:
            unscheduled.append(Unscheduled(taskId=task.id, reason='NO_FREE_SLOT'))
            continue
        end = start + timedelta(minutes=task.durationMinutes)
        items.append(Item(taskId=task.id, startAt=start, endAt=end,
                          reason='Тестовое предложение в первом свободном интервале.'))
        occupied.append((start, end))
        occupied.sort()
    return Proposal(schemaVersion=1, items=items, unscheduled=unscheduled)


def validate_proposal(data: ProposalRequest, proposal: Proposal) -> None:
    tasks = {task.id: task for task in data.tasks}
    processed = set()
    occupied = busy_intervals(data)

    for item in proposal.items:
        task = tasks.get(item.taskId)
        if task is None:
            raise ValueError('Unknown task ID')
        if item.taskId in processed:
            raise ValueError('Duplicate task')
        if task.status in INACTIVE:
            raise ValueError('Inactive task scheduled')
        if task.durationMinutes is None:
            raise ValueError('Task duration is missing')

        start, end = item.startAt.astimezone(UTC), item.endAt.astimezone(UTC)
        if start < data.windowFrom or end > data.windowUntil:
            raise ValueError('Interval outside planning window')
        if end - start != timedelta(minutes=task.durationMinutes):
            raise ValueError('Incorrect task duration')
        if task.deadline is not None and end > task.deadline:
            raise ValueError('Task deadline exceeded')
        if any(start < busy_end and end > busy_start for busy_start, busy_end in occupied):
            raise ValueError('Overlapping intervals')

        occupied.append((start, end))
        processed.add(item.taskId)

    occupied.sort()
    for item in proposal.unscheduled:
        task = tasks.get(item.taskId)
        if task is None:
            raise ValueError('Unknown unscheduled task')
        if item.taskId in processed:
            raise ValueError('Duplicate task')
        expected = ineligible_reason(task) or 'NO_FREE_SLOT'
        if item.reason != expected:
            raise ValueError('Incorrect unscheduled reason')
        if expected == 'NO_FREE_SLOT' and first_free_start(data, task, occupied) is not None:
            raise ValueError('Unscheduled task has a free slot')
        processed.add(item.taskId)

    if processed != set(tasks):
        raise ValueError('Some tasks are missing')


def generate_proposal(data: ProposalRequest, client: LLMClient) -> Proposal:
    if not data.tasks:
        return Proposal(schemaVersion=1, items=[], unscheduled=[])

    schema = json.dumps(Proposal.model_json_schema(), ensure_ascii=False)
    context = data.model_dump(mode='json', include={'timezone', 'windowFrom', 'windowUntil', 'busyIntervals'})
    context['tasks'] = [
        task.model_dump(mode='json', include={'id', 'status', 'priority', 'deadline', 'durationMinutes'})
        for task in sorted(data.tasks, key=task_order)
    ]
    response = client.generate(
        system_prompt=f'{SCHEDULE_SYSTEM_PROMPT}\nJSON schema:\n{schema}',
        user_prompt=json.dumps(context, ensure_ascii=False),
    )
    try:
        proposal = Proposal.model_validate_json(response)
        validate_proposal(data, proposal)
    except ValueError:
        raise InvalidModelResponse('Invalid schedule proposal') from None
    return proposal


def create_app(token=None, *, mode=None, llm_client=None):
    load_dotenv(Path(__file__).resolve().parents[2] / '.env')
    service = FastAPI(title='Planner AI', version='1.1.0')
    secret = token if token is not None else os.getenv('AI_SERVICE_TOKEN', '')
    mode = mode if mode is not None else os.getenv('AI_MODE', 'mock')
    if mode not in {'mock', 'llm'}:
        raise ValueError('Invalid AI service mode')

    if mode == 'llm' and llm_client is None:
        try:
            llm_client = LLMClient()
        except LLMConfigurationError:
            log.warning('ai_provider_configuration_unavailable')

    def authenticate(authorization: Annotated[str | None, Header()] = None):
        if not secret:
            raise HTTPException(503, 'Service authentication is not configured.')
        if not compare_digest((authorization or '').encode(), ('Bearer ' + secret).encode()):
            raise HTTPException(401, 'Invalid service credentials.', headers={'WWW-Authenticate': 'Bearer'})

    @service.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({'detail': 'Invalid proposal request.'}, status_code=422)

    @service.get('/health')
    def health():
        return {'status': 'ok', 'mode': mode, 'ready': bool(secret and (mode == 'mock' or llm_client is not None))}

    def run(request, build):
        request_id = request.headers.get('X-Request-ID', '')
        if not request_id.isascii() or not request_id.isalnum() or len(request_id) > 64:
            request_id = uuid4().hex
        try:
            if mode == 'llm' and llm_client is None:
                raise HTTPException(503, 'Model provider is not configured.')
            return build(llm_client if mode == 'llm' else None), request_id
        except APITimeoutError:
            raise provider_error(request_id, 504, 'Model provider timed out.', 'timeout') from None
        except RateLimitError:
            raise provider_error(request_id, 429, 'Model provider rate limit reached.', 'rate_limit', 429) from None
        except InvalidModelResponse:
            raise provider_error(request_id, 502, 'Invalid model response.', 'invalid_proposal') from None
        except APIResponseValidationError:
            raise provider_error(request_id, 502, 'Invalid model response.', 'invalid_provider_response') from None
        except APIError as exc:
            upstream_status = exc.status_code if isinstance(exc, APIStatusError) else None
            if upstream_status in {408, 504}:
                raise provider_error(request_id, 504, 'Model provider timed out.', 'timeout', upstream_status) from None
            failure = 'provider_http' if upstream_status is not None else 'provider_connection'
            raise provider_error(request_id, 502, 'Model provider request failed.', failure, upstream_status) from None

    @service.post('/internal/v1/schedule-proposals', response_model=Proposal,
                  dependencies=[Depends(authenticate)])
    def propose(data: ProposalRequest, request: Request):
        result, request_id = run(request, lambda client: generate_proposal(data, client) if client else mock_proposal(data))
        log.info('ai_proposal request_id=%s mode=%s tasks=%s scheduled=%s',
                 request_id, mode, len(data.tasks), len(result.items))
        return result

    @service.post('/internal/v1/assistant', dependencies=[Depends(authenticate)])
    def assistant(data: AssistantRequest, request: Request):
        result, request_id = run(request, lambda client: interpret(data, client))
        log.info('ai_assistant request_id=%s mode=%s kind=%s', request_id, mode, data.kind)
        model = 'mock' if mode == 'mock' else getattr(llm_client, 'model', 'provider')
        return {'result': result, 'model': model[:100]}

    return service


def provider_error(request_id, status, detail, failure, upstream_status=None):
    log.warning('ai_proposal_failed request_id=%s status=%s failure=%s upstream_status=%s',
                request_id, status, failure, upstream_status)
    return HTTPException(status, detail)


app = create_app()
