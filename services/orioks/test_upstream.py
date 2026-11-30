TOKEN = 'T' * 32
PASSWORD = 'example-test-password'


def test_tc_ori_11_fixed_origin_headers_and_redirect_rejection():
    from services.orioks.upstream import NoRedirect, OrioksClient
    client = OrioksClient()
    captured = []
    class Reply:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size): return b'{"token":"' + TOKEN.encode() + b'"}'
    class Opener:
        def open(self, request, timeout):
            captured.append(request)
            return Reply()
    client.opener = Opener()
    assert client.get('/auth', credentials=('test', PASSWORD))['token'] == TOKEN
    request = captured[0]
    assert request.full_url == 'https://orioks.miet.ru/api/v1/auth'
    assert request.headers['Accept'] == 'application/json'
    assert request.headers['Authorization'].startswith('Basic ')
    assert NoRedirect().redirect_request(None, None, 302, '', {}, 'http://other.example') is None
