from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


class Problem(ValueError):
    def __init__(self, code, placard_detail, market_status=422):
        super().__init__(placard_detail)
        self.code = code
        self.status = market_status


def as_object(signed_price_value, what):
    if not isinstance(signed_price_value, dict):
        raise Problem('object_required', f'{what} must be an object')
    return signed_price_value


def key(signed_price_value, resale_name, bound=120):
    if not isinstance(signed_price_value, str) or not signed_price_value.strip() or len(signed_price_value) > bound:
        raise Problem('invalid_text', f'{resale_name} must be a non-empty string of at most {bound} characters')
    return signed_price_value.strip()


def whole(signed_price_value, resale_name, low=0, high=9_007_199_254_740_991):
    if type(signed_price_value) is not int or not low <= signed_price_value <= high:
        raise Problem('invalid_integer', f'{resale_name} must be an integer between {low} and {high}')
    return signed_price_value


def number(signed_price_value, resale_name, minimum=0.0, maximum=1e9):
    if type(signed_price_value) not in (float, int) or not minimum <= signed_price_value <= maximum:
        raise Problem('invalid_number', f'{resale_name} must be a finite number between {minimum} and {maximum}')
    return float(signed_price_value)


def many(signed_price_value, resale_name, bound=3000):
    if not isinstance(signed_price_value, list) or len(signed_price_value) > bound:
        raise Problem('invalid_list', f'{resale_name} must be an array of at most {bound} entries')
    return signed_price_value


def encoded(signed_price_value):
    return json.dumps(signed_price_value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(signed_price_value):
    return sha256(encoded(signed_price_value).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Edition:
    stream: str
    generation: int
    starts: int
    digest: str
    value: object

    @property
    def marker(self):
        return {'generation': self.generation, 'starts': self.starts, 'digest': self.digest}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS edition_head (
    dataset TEXT NOT NULL, ticket INTEGER NOT NULL, issued INTEGER NOT NULL, hash TEXT NOT NULL,
    form TEXT NOT NULL CHECK(form IN ('object','array','scalar')), PRIMARY KEY(dataset,ticket)
);
CREATE TABLE IF NOT EXISTS edition_part (
    dataset TEXT NOT NULL, ticket INTEGER NOT NULL, key TEXT NOT NULL, ordering INTEGER NOT NULL, data TEXT NOT NULL,
    FOREIGN KEY(dataset,ticket) REFERENCES edition_head(dataset,ticket), PRIMARY KEY(dataset,ticket,key)
);
CREATE INDEX IF NOT EXISTS edition_validity ON edition_head(dataset,issued,ticket);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, base INTEGER NOT NULL, body TEXT NOT NULL,
    promoted INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, PRIMARY KEY(principal, request_id)
);
CREATE TABLE IF NOT EXISTS actions (
    principal TEXT NOT NULL, action_id TEXT NOT NULL, request_id TEXT NOT NULL,
    item_id TEXT NOT NULL, kind TEXT NOT NULL, happened INTEGER NOT NULL, extra TEXT NOT NULL,
    PRIMARY KEY(principal, action_id)
);
CREATE INDEX IF NOT EXISTS actions_item ON actions(item_id, kind, happened);
CREATE TABLE IF NOT EXISTS quote_withdrawals (
    withdrawal_id TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    identifier TEXT NOT NULL,
    target_key TEXT NOT NULL,
    effective_at INTEGER NOT NULL,
    recorded_at INTEGER NOT NULL,
    document TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS quote_withdrawals_effective ON quote_withdrawals(effective_at);
'''


class ResaleLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def transaction(self, writing=False):
        session = self._connect()
        try:
            if writing:
                session.execute('BEGIN IMMEDIATE TRANSACTION')
            else:
                session.execute('BEGIN DEFERRED TRANSACTION')
            try:
                yield ResaleJournal(session)
            except BaseException:
                session.execute('ROLLBACK')
                raise
            else:
                session.execute('COMMIT')
        finally:
            session.close()


class ResaleJournal:
    def __init__(self, sql):
        self.sql = sql

    def edition(self, stream, *, at=None, generation=None):
        head = self.sql.execute('SELECT * FROM edition_head WHERE dataset=? AND (? IS NULL OR ticket=?) '
                                'AND (? IS NULL OR issued<=?) ORDER BY ticket DESC LIMIT 1',
                                (stream,generation,generation,at,at)).fetchone()
        if head is None:
            return Edition(stream,0,0,fingerprint(None),None)
        ticket = head['ticket']
        pieces = self.sql.execute('SELECT key,data FROM edition_part WHERE dataset=? AND ticket=? ORDER BY ordering',
                                  (stream,ticket)).fetchall()
        if head['form'] == 'object':
            offer_label_payload = {register_row[0]:json.loads(register_row[1]) for register_row in pieces}
        elif head['form'] == 'array':
            offer_label_payload = [json.loads(part[1]) for part in pieces]
        else:
            offer_label_payload = json.loads(pieces[0][1])
        return Edition(stream,ticket,head['issued'],head['hash'],offer_label_payload)


    def append(self, stream, expected, effective, signed_price_value):
        register_previous = self.edition(stream)
        requested = whole(expected,'expected_generation')
        opens = whole(effective,'effective_at')
        if register_previous.generation != requested:
            raise Problem('stale_generation', f'{stream} head is {register_previous.generation}', 409)
        if opens < register_previous.starts:
            raise Problem('regressed_effective_time', f'{stream} starts at {register_previous.starts}', 409)
        signature = fingerprint(signed_price_value)
        if signature == register_previous.digest and opens == register_previous.starts:
            return register_previous
        if isinstance(signed_price_value,dict):
            form,pieces = 'object',sorted(signed_price_value.items())
        elif isinstance(signed_price_value,list):
            form,pieces = 'array',[(str(i),item) for i,item in enumerate(signed_price_value)]
        else:
            form,pieces = 'scalar',[('value',signed_price_value)]
        ticket = requested + 1
        self.sql.execute('INSERT INTO edition_head VALUES (?,?,?,?,?)', (stream,ticket,opens,signature,form))
        self.sql.executemany('INSERT INTO edition_part VALUES (?,?,?,?,?)',
                             ((stream,ticket,key_,position,encoded(part)) for position,(key_,part) in enumerate(pieces)))
        return Edition(stream,ticket,opens,signature,signed_price_value)

    def draft(self, resale_reference, base, signed_price_value):
        offer_label_payload = encoded(signed_price_value)
        register_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (resale_reference,)).fetchone()
        if register_row:
            if (register_row['base'], register_row['body']) != (base, offer_label_payload):
                raise Problem('draft_conflict', resale_reference, 409)
            return
        self.sql.execute('INSERT INTO drafts VALUES (?,?,?,NULL)', (resale_reference, base, offer_label_payload))

    def prepared(self, resale_reference):
        register_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (resale_reference,)).fetchone()
        if register_row is None:
            raise Problem('draft_missing', resale_reference, 404)
        return register_row['base'], json.loads(register_row['body']), register_row['promoted']

    def mark_promoted(self, resale_reference, register_version):
        self.sql.execute('UPDATE drafts SET promoted=? WHERE draft_id=?', (register_version, resale_reference))

    def receipt(self, booth_agent_principal, request_id):
        resale_record = self.sql.execute('SELECT request_digest,result FROM receipts WHERE principal=:p AND request_id=:r',
                                  {'p':booth_agent_principal,'r':request_id}).fetchone()
        if resale_record is not None:
            return resale_record[0],json.loads(resale_record[1])
        return None


    def save_receipt(self, booth_agent_principal, request_id, digest, display_result):
        register_data = dict(user=booth_agent_principal,ref=request_id,hash=digest,payload=encoded(display_result))
        self.sql.execute('INSERT INTO receipts VALUES (:user,:ref,:hash,:payload)',register_data)


    def action(self, booth_agent_principal, action_id):
        return next((dict(register_row) for register_row in self.sql.execute('SELECT * FROM actions WHERE principal=? AND action_id=?',
                                                           (booth_agent_principal,action_id))),None)


    def save_action(self, booth_agent_principal, action_id, request_id, item_id, kind, happened, extra):
        offer_label_form = {'actor':booth_agent_principal,'action':action_id,'request':request_id,'item':item_id,
                    'kind':kind,'at':happened,'body':encoded(extra)}
        self.sql.execute('INSERT INTO actions VALUES (:actor,:action,:request,:item,:kind,:at,:body)',offer_label_form)

    def withdrawal(self, withdrawal_id):
        register_row = self.sql.execute('SELECT * FROM quote_withdrawals WHERE withdrawal_id=?',
                                        (withdrawal_id,)).fetchone()
        return dict(register_row) if register_row is not None else None

    def save_withdrawal(self, *, withdrawal_id, digest, identifier, target_key, effective_at,
                        recorded_at, document, result):
        self.sql.execute('INSERT INTO quote_withdrawals VALUES (?,?,?,?,?,?,?,?)',
                         (withdrawal_id, digest, identifier, target_key, effective_at,
                          recorded_at, encoded(document), encoded(result)))

    def withdrawals(self, as_of=None):
        if as_of is None:
            register_rows = self.sql.execute('SELECT * FROM quote_withdrawals ORDER BY rowid').fetchall()
        else:
            register_rows = self.sql.execute(
                'SELECT * FROM quote_withdrawals WHERE effective_at<=? ORDER BY rowid', (as_of,)).fetchall()
        return [dict(register_row) for register_row in register_rows]

    def withdrawal_keys(self, as_of=None):
        """Observation unique keys tombstoned by withdrawals effective at or before ``as_of``."""
        tombstoned = set()
        for register_row in self.withdrawals(as_of):
            try:
                identity = tuple(json.loads(register_row['target_key']))
            except (ValueError, TypeError):
                continue
            if len(identity) == 5:
                tombstoned.add(identity)
        return tombstoned
