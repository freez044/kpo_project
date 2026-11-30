"""Идентификаторы кейсов, русские описания и машиночитаемый протокол ЛР 5."""
from pathlib import Path
from datetime import datetime,timezone
import json,re
import pytest

@pytest.fixture(autouse=True)
def local_network_only(monkeypatch,request):
    """API-набор не обращается к внешним серверам; ОРИОКС и SMTP заменены фикстурами."""
    if request.node.get_closest_marker('postgresql'):
        yield
        return
    import socket
    original_connect=socket.socket.connect
    original_getaddrinfo=socket.getaddrinfo
    def allowed(host):
        if isinstance(host,bytes):host=host.decode()
        return host in (None,'','localhost','127.0.0.1','::1')
    def connect(sock,address):
        if isinstance(address,tuple) and not allowed(address[0]):
            raise AssertionError('Внешнее соединение запрещено в локальном наборе тестов')
        return original_connect(sock,address)
    def getaddrinfo(host,*args,**kwargs):
        if not allowed(host):raise AssertionError('Внешний DNS запрещён в локальном наборе тестов')
        return original_getaddrinfo(host,*args,**kwargs)
    monkeypatch.setattr(socket.socket,'connect',connect)
    monkeypatch.setattr(socket,'getaddrinfo',getaddrinfo)
    yield

BASE=Path(__file__).resolve().parent
CATALOG=json.loads((BASE/'test_catalog.json').read_text(encoding='utf-8'))
BY_FUNCTION={row['function']:row for row in CATALOG}
RESULTS=[]

def pytest_addoption(parser):
    parser.addoption('--case-report',default=None,help='Путь к JSON-протоколу кейсов')

def pytest_configure(config):
    config.addinivalue_line('markers','known_issue: воспроизводит зарегистрированный дефект')
    config.addinivalue_line('markers','postgresql: отдельная PostgreSQL БД; не входит в безопасный запуск')

def pytest_make_parametrize_id(config,val,argname):
    if isinstance(val,dict):
        return '-'.join(pytest_make_parametrize_id(config,v,k) for k,v in val.items())
    if val is None:return argname+'-null'
    if isinstance(val,str):
        if not val:return argname+'-empty'
        if not val.strip():return argname+'-spaces'+str(len(val))
        if len(val)>25:return argname+'-len'+str(len(val))
        ascii_value=re.sub('[^a-zA-Z0-9_-]','_',val)
        return argname+'-'+(ascii_value if ascii_value.strip('_') else 'unicode'+str(len(val)))
    return argname+'-'+str(val)

def pytest_collection_modifyitems(config,items):
    for item in items:
        entry=BY_FUNCTION.get(getattr(item,'originalname',item.name))
        if entry:
            item.user_properties.extend([('test_case',entry['id']),('uml',','.join(entry['uml'])),('title_ru',entry['title']),('technique',entry['technique'])])
            if entry['id'].startswith('TC-PG'):item.add_marker(pytest.mark.postgresql)

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item,call):
    outcome=yield
    report=outcome.get_result()
    if report.when!='call' and not report.failed:return
    entry=BY_FUNCTION.get(getattr(item,'originalname',item.name),{})
    status=report.outcome
    if hasattr(report,'wasxfail'):status='xfailed' if report.skipped else 'xpassed'
    RESULTS.append({'nodeid':item.nodeid,'case_id':entry.get('id'),'title':entry.get('title'),'uml':entry.get('uml',[]),'technique':entry.get('technique'),'outcome':status,'duration':report.duration,'phase':report.when,'detail':str(report.longrepr) if report.failed or hasattr(report,'wasxfail') else ''})

def pytest_sessionfinish(session,exitstatus):
    target=session.config.getoption('--case-report')
    if target:
        path=Path(target);path.parent.mkdir(parents=True,exist_ok=True)
        payload={'timestamp_utc':datetime.now(timezone.utc).isoformat(),'exitstatus':int(exitstatus),'collected':session.testscollected,'results':RESULTS}
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
