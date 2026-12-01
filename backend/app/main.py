#для запуска терминала: uv run uvicorn app.main:app --reload
import asyncio
from contextlib import asynccontextmanager, suppress
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.accounts import AccountError, AccountService, AuthSettings, create_router
from app.local_tasks import TaskService, create_task_router
from app.password_reset import PasswordResetService, create_reset_router
from app.orioks import OrioksService, create_orioks_router
from app.orioks_planner import OrioksPlanner, create_planner_router as create_orioks_planner_router
from app.request_logging import configure_logging, log_request, logger
from app.feedback import FeedbackService, create_feedback_router
from app.goals import create_goal_router
from app.categories import create_category_router
from app.attachments import create_attachment_router
import sqlite3


def create_app(settings: AuthSettings | None = None, *, mailer=None, orioks_client=None, postgres_engine=None,
               ai_client=None) -> FastAPI:
    configure_logging()
    if settings is None and postgres_engine is None:
        from app.config import get_settings

        if get_settings().database_url:
            from app.db.session import get_engine

            postgres_engine = get_engine()
    settings = settings or AuthSettings()
    if postgres_engine is not None:
        from app.db.repositories.feedback import PostgresFeedbackService
        from app.db.repositories.password_reset import PostgresPasswordResetStore
        from app.pg_accounts import PostgresAccounts
        from app.pg_orioks import PostgresOrioksPlanner, PostgresOrioksService
        from app.routers.files import cleanup_files

        service = PostgresAccounts(settings, postgres_engine)
        resets = PasswordResetService(service, mailer, store=PostgresPasswordResetStore(postgres_engine))
        feedback = PostgresFeedbackService(service)
        orioks = PostgresOrioksService(service, orioks_client)
        planner = PostgresOrioksPlanner(orioks)
    else:
        service = AccountService(settings)
        tasks = TaskService(service)
        resets = PasswordResetService(service, mailer)
        orioks = OrioksService(service, orioks_client)
        planner = OrioksPlanner(orioks)
        feedback = FeedbackService(service)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        service.initialize()
        cleanup = None
        if postgres_engine is None:
            tasks.initialize()
            resets.initialize()
            orioks.initialize()
            planner.initialize()
            feedback.initialize()
        else:
            async def cleanup_loop():
                while True:
                    await asyncio.sleep(30)
                    await asyncio.to_thread(cleanup_files, postgres_engine, settings.attachment_path)

            cleanup = asyncio.create_task(cleanup_loop())
        try:
            yield
        finally:
            if cleanup:
                cleanup.cancel()
                with suppress(asyncio.CancelledError):
                    await cleanup

    app = FastAPI(title='Adaptive AI Planner', version='0.5.0', lifespan=lifespan)
    app.state.accounts = service
    app.state.password_resets = resets
    app.state.orioks = orioks
    app.state.orioks_planner = planner

    @app.middleware('http')
    async def protect_browser_requests(request: Request, call_next):
        origin = request.headers.get('origin')
        if request.method not in {'GET', 'HEAD', 'OPTIONS'} and (
            (origin is not None and origin not in settings.allowed_origins)
            or request.headers.get('sec-fetch-site') == 'cross-site'
        ):
            return JSONResponse({'error': {'code': 'FORBIDDEN', 'message': 'Запрос с этого сайта запрещён.'}}, status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.exception_handler(AccountError)
    async def account_error(request: Request, exc: AccountError):
        response = JSONResponse({'error': {'code': exc.code, 'message': exc.message}}, status_code=exc.status)
        if exc.code == 'UNAUTHORIZED' and request.url.path.endswith('/refresh'):
            response.delete_cookie('refresh_token', path='/api/v1/auth', httponly=True, samesite='strict', secure=settings.cookie_secure)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        field = str(exc.errors()[0]['loc'][-1])
        if request.url.path.startswith('/api/v1/orioks/'):
            return JSONResponse({'error': {'code': 'VALIDATION_ERROR', 'message': ('Проверьте даты семестра и правила занятий.' if '/planning' in request.url.path else 'Проверьте логин и пароль ОРИОКС.'), 'field': field}}, status_code=422)
        if field in {'code', 'newPassword'}:
            message = 'Введите код из 6 цифр.' if field == 'code' else 'Новый пароль должен содержать от 8 до 128 символов.'
            return JSONResponse({'error': {'code': 'VALIDATION_ERROR', 'message': message, 'field': field}}, status_code=422)
        messages = {'email': 'Введите корректный email.', 'password': 'Пароль должен содержать от 8 до 128 символов.', 'firstName': 'Укажите имя (до 100 символов).', 'lastName': 'Укажите фамилию (до 100 символов).', 'timezone': 'Укажите существующий часовой пояс.', 'title': 'Укажите название задачи от 1 до 200 символов.', 'description': 'Описание должно содержать не более 10 000 символов.', 'deadline': 'Укажите корректный срок с часовым поясом.', 'plannedDate': 'Укажите корректную дату плана.', 'priority': 'Выберите допустимый приоритет.', 'status': 'Выберите допустимый статус.', 'category': 'Категория должна содержать от 1 до 100 символов.'}
        return JSONResponse({'error': {'code': 'VALIDATION_ERROR', 'message': messages.get(field, 'Проверьте заполненные поля.'), 'field': field}}, status_code=422)

    # Общий демонстрационный /tasks не подключается: у него нет владельцев записей.
    app.include_router(create_router(service, orioks, local_profile=postgres_engine is None))
    app.include_router(create_feedback_router(feedback))
    app.include_router(create_reset_router(resets))
    app.include_router(create_orioks_router(orioks))
    app.include_router(create_orioks_planner_router(planner))
    if postgres_engine is None:
        app.include_router(create_task_router(tasks))
        app.include_router(create_goal_router(service))
        app.include_router(create_category_router(service))
        app.include_router(create_attachment_router(service))
    else:
        from sqlalchemy.exc import DBAPIError, TimeoutError
        from app.db.errors import ConflictError, NotFoundError, RepositoryError
        from app.routers.planner import create_planner_router

        if ai_client is None:
            from app.ai_client import AIClient
            from app.config import get_settings

            config = get_settings()
            ai_client = AIClient(config.ai_service_url, config.ai_service_token.get_secret_value())
        app.include_router(create_planner_router(service, ai_client))

        @app.exception_handler(RepositoryError)
        async def repository_error(request: Request, exc: RepositoryError):
            if isinstance(exc, NotFoundError):
                status, code, message = 404, 'NOT_FOUND', 'Запись не найдена.'
            elif isinstance(exc, ConflictError):
                status, code, message = 409, 'CONFLICT', 'Запись конфликтует с существующими данными.'
            else:
                status, code, message = 422, 'VALIDATION_ERROR', 'Данные нарушают ограничения.'
            logger.info('request_id=%s db_constraint=%s error=%s',
                        request.state.request_id, exc.constraint, code)
            return JSONResponse({'error': {'code': code, 'message': message}}, status_code=status)

        @app.exception_handler(DBAPIError)
        @app.exception_handler(TimeoutError)
        async def postgres_error(request: Request, exc):
            sqlstate = getattr(getattr(exc, 'orig', None), 'sqlstate', None)
            unavailable = not sqlstate or sqlstate.startswith('08') or sqlstate in {'57P01', '57P03'}
            logger.error('request_id=%s db_exception=%s sqlstate=%s',
                         request.state.request_id, type(exc).__name__, sqlstate)
            status = 503 if unavailable else 500
            code = 'STORAGE_UNAVAILABLE' if unavailable else 'INTERNAL_ERROR'
            return JSONResponse({'error': {'code': code, 'message': 'Ошибка хранилища.'}}, status_code=status)

    app.middleware('http')(log_request)

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(request: Request, exc: sqlite3.OperationalError):
        return JSONResponse({'error': {'code': 'STORAGE_UNAVAILABLE', 'message': 'Не удалось обратиться к хранилищу. Повторите попытку.'}}, status_code=503)

    @app.get('/api/v1/health')
    def health():
        service.check_database()
        return {'status': 'ok', 'accountsStorage': 'postgresql' if postgres_engine is not None else 'local-sqlite'}

    return app


app = create_app()


