"""Platurum (BR-260, track cloud-play, plan v2 D6/D7): the Drive REST v3 requests of the app's hidden folder (`appDataFolder`, scope
drive.appdata), and the reading of their answers. No Android code here: one coroutine = one HTTP request through Electrum's
make_aiohttp_session (the person's proxy/Tor honoured), returning the status and at most `max_body` + 1 bytes of the body. The token comes
from the caller; nothing here talks to Play services, and nothing here logs a token, a header or a request.

The shapes of the requests and answers are a hypothesis (H1 of the plan): the owner's phone decides.
"""
import dataclasses
import json
import uuid
from typing import Dict, List, Optional, Sequence, Tuple

import aiohttp

from electrum.util import make_aiohttp_session

FILES = '/drive/v3/files'
UPLOAD = '/upload/drive/v3/files'
FOLDER = 'appDataFolder'
LIST_FIELDS = 'nextPageToken,files(id,name,createdTime)'
PAGE_SIZE = 100
MAX_JSON = 4 * 1024 * 1024  # bytes of a listing page or a creation answer we read at most

# 403 reasons of a well-formed Drive error that are temporary: the copy is retried (plan v2 D7, edit E7)
TEMPORARY_403 = frozenset({'storageQuotaExceeded', 'rateLimitExceeded', 'userRateLimitExceeded', 'dailyLimitExceeded',
                           'quotaExceeded', 'sharingRateLimitExceeded'})


@dataclasses.dataclass(frozen=True)
class Reply:
    status: int
    body: bytes


@dataclasses.dataclass(frozen=True)
class Request:
    method: str
    path: str
    params: Optional[Tuple[Tuple[str, str], ...]] = None
    data: Optional[bytes] = None
    content_type: Optional[str] = None
    max_body: int = MAX_JSON


async def send(base_url: str, request: Request, token: str, *, proxy, timeout: aiohttp.ClientTimeout) -> Reply:
    """the one request; aiohttp's and the proxy's errors propagate (the caller maps them)"""
    headers = {'Authorization': f'Bearer {token}'}
    if request.content_type:
        headers['Content-Type'] = request.content_type
    async with make_aiohttp_session(proxy, timeout=timeout) as session:
        async with session.request(request.method, base_url + request.path, params=request.params, data=request.data,
                                   headers=headers, allow_redirects=False) as resp:
            # an answer that is not a success is read as an error answer (its JSON says why), whatever the request's own limit
            limit = request.max_body if 200 <= resp.status < 300 else MAX_JSON
            chunks = []
            got = 0
            while got <= limit:
                chunk = await resp.content.read(limit + 1 - got)
                if not chunk:
                    break
                chunks.append(chunk)
                got += len(chunk)
            return Reply(resp.status, b''.join(chunks)[:limit + 1])


def quote_q(value: str) -> str:
    """a string literal of Drive's query language: backslash and quote escaped"""
    return "'" + value.replace('\\', '\\\\').replace("'", "\\'") + "'"


def list_request(name: Optional[str], page_token: Optional[str]) -> Request:
    q = f"{quote_q(FOLDER)} in parents and trashed = false"
    if name is not None:
        q = f"name = {quote_q(name)} and " + q
    params = [('spaces', FOLDER), ('q', q), ('fields', LIST_FIELDS), ('pageSize', str(PAGE_SIZE))]
    if page_token:
        params.append(('pageToken', page_token))
    return Request('GET', FILES, params=tuple(params))


def create_request(name: str) -> Request:
    """a new EMPTY text file `name` in the app's folder (multipart: the metadata, then no bytes)"""
    boundary = 'part-' + uuid.uuid4().hex
    meta = json.dumps({'name': name, 'parents': [FOLDER], 'mimeType': 'text/plain'})
    body = (f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n'
            f'--{boundary}\r\nContent-Type: text/plain\r\n\r\n\r\n--{boundary}--\r\n').encode('utf-8')
    return Request('POST', UPLOAD, params=(('uploadType', 'multipart'), ('fields', 'id,name,createdTime')), data=body,
                   content_type=f'multipart/related; boundary={boundary}')


def write_request(file_id: str, data: bytes) -> Request:
    return Request('PATCH', f'{UPLOAD}/{file_id}', params=(('uploadType', 'media'),), data=data, content_type='text/plain')


def read_request(file_id: str, max_bytes: int) -> Request:
    return Request('GET', f'{FILES}/{file_id}', params=(('alt', 'media'),), max_body=max_bytes)


class BadAnswer(Exception):
    """a 2xx answer that is not what the request asks for"""


def _json(body: bytes):
    if len(body) > MAX_JSON:
        raise BadAnswer('answer too long')
    try:
        return json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as e:
        raise BadAnswer('not JSON') from e


def parse_page(body: bytes) -> Tuple[List[Dict[str, str]], Optional[str]]:
    """the files of one listing page (id, name, createdTime or None) and the next page's token"""
    data = _json(body)
    if not isinstance(data, dict) or not isinstance(data.get('files', []), list):
        raise BadAnswer('no file list')
    files = []
    for f in data.get('files', []):
        if not isinstance(f, dict) or not isinstance(f.get('id'), str) or not f['id'] or not isinstance(f.get('name'), str):
            raise BadAnswer('a file without id or name')
        created = f.get('createdTime')
        files.append({'id': f['id'], 'name': f['name'], 'createdTime': created if isinstance(created, str) else None})
    token = data.get('nextPageToken')
    return files, (token if isinstance(token, str) and token else None)


def parse_created(body: bytes) -> Dict[str, str]:
    data = _json(body)
    if not isinstance(data, dict) or not isinstance(data.get('id'), str) or not data['id']:
        raise BadAnswer('no id of the new file')
    return {'id': data['id'], 'name': data.get('name') if isinstance(data.get('name'), str) else ''}


def oldest(files: Sequence[Dict[str, str]]) -> Dict[str, str]:
    """of files of one name: the one created first (a file without its time last), ties by id — sorted here, the server's order
    is not trusted (plan v2 D6)"""
    return min(files, key=lambda f: (f['createdTime'] is None, f['createdTime'] or '', f['id']))


def error_reasons(body: bytes) -> Optional[List[str]]:
    """the reasons of a well-formed Drive error answer ({"error": {...}}): its `errors[].reason` only — the reasons plan v2 D7
    judges. Google's `error.details[]` (an ErrorInfo's UPPER_SNAKE reason, never one of TEMPORARY_403) is not read: beside a
    temporary reason it would turn a passing limit into a lost access. None: the body is not one (a proxy's or a block page)"""
    try:
        data = json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get('error'), dict):
        return None
    errors = data['error'].get('errors')
    reasons = []
    if isinstance(errors, list):
        reasons = [e['reason'] for e in errors if isinstance(e, dict) and isinstance(e.get('reason'), str)]
    return reasons
