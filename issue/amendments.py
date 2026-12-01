"""Staff-side registration and evidence handling for single-desk order amendments."""
import json
from dataclasses import dataclass

from finish.registry import FinishRegistry
from issue.ledger import OrderLedger
from lesson.exercises import read_exercise
from proof.editions import read_edition
from proof.trials import TrialRelation, validate_trials
from service import (BusinessError, fields, identifier, json_bytes, open_envelope, seal_envelope,
                     write_transaction)

POLICIES = ('desk', 'staff')


def seal_amendment_packet(record, granted_b):
    body = {'amendment_id': record.amendment_id, 'order_id': record.order_id, 'policy': record.policy,
            'copy_id': record.copy_id, 'granted_b': list(granted_b), 'options': list(record.options),
            'trials': record.trials.to_data()}
    return seal_envelope('desk-amendment', body)


def decode_amendment_packet(value):
    data = open_envelope(value, 'desk-amendment')
    fields(data, 'amendment_id', 'order_id', 'policy', 'copy_id', 'granted_b', 'options', 'trials')
    if data['policy'] not in POLICIES:
        raise BusinessError(400, 'invalid_input', 'Unknown amendment policy')
    options = data['options']
    if not isinstance(options, list) or not options:
        raise BusinessError(400, 'invalid_input', 'Amendment needs replacement options')
    options = [identifier(option, 'replacement option id') for option in options]
    if len(set(options)) != len(options):
        raise BusinessError(400, 'invalid_input', 'Duplicate replacement option')
    granted_b = data['granted_b']
    if not isinstance(granted_b, list) or not granted_b:
        raise BusinessError(400, 'invalid_input', 'Amendment packet needs the desk B grant snapshot')
    granted_b = [identifier(option, 'desk B option id') for option in granted_b]
    if len(set(granted_b)) != len(granted_b):
        raise BusinessError(400, 'invalid_input', 'Duplicate desk B grant entry')
    copy_id = data['copy_id']
    if not isinstance(copy_id, str) or len(copy_id) != 64 or any(ch not in '0123456789abcdef' for ch in copy_id):
        raise BusinessError(400, 'invalid_input', 'Invalid copy seal in amendment packet')
    return {'amendment_id': identifier(data['amendment_id'], 'amendment id'),
            'order_id': identifier(data['order_id'], 'order id'), 'policy': data['policy'],
            'copy_id': copy_id, 'granted_b': tuple(granted_b), 'options': tuple(sorted(options)),
            'trials_raw': data['trials']}


def _common_evidence_fields(data):
    names = ('amendment_id', 'order_id', 'policy', 'copy_id', 'granted_b', 'options', 'trials')
    if set(data) - set(names) - {'status', 'ruling'} or set(names) - set(data):
        raise BusinessError(400, 'invalid_evidence', 'Unexpected amendment evidence fields')
    if data['policy'] not in POLICIES:
        raise BusinessError(400, 'invalid_evidence', 'Unknown amendment policy')
    options = data['options']
    if not isinstance(options, list) or not options:
        raise BusinessError(400, 'invalid_evidence', 'Evidence needs replacement options')
    granted_b = data['granted_b']
    if not isinstance(granted_b, list) or not granted_b:
        raise BusinessError(400, 'invalid_evidence', 'Evidence needs the desk B grant snapshot')
    return options, tuple(granted_b)


def decode_amendment_evidence(value):
    if not isinstance(value, dict):
        raise BusinessError(400, 'invalid_evidence', 'Amendment evidence must be an object')
    kind = value.get('kind')
    if kind == 'amendment-basis':
        data = open_envelope(value, 'amendment-basis')
        fields(data, 'amendment_id', 'order_id', 'policy', 'copy_id', 'granted_b', 'options', 'trials',
               'status')
        if data['status'] != 'effective':
            raise BusinessError(400, 'invalid_evidence', 'Only an effective amendment basis can be filed')
    elif kind == 'amendment-commitment':
        data = open_envelope(value, 'amendment-commitment')
        fields(data, 'amendment_id', 'order_id', 'policy', 'copy_id', 'granted_b', 'options', 'trials',
               'ruling')
        ruling = data['ruling']
        if not isinstance(ruling, dict) or set(ruling) != {'verdict', 'pressed_option'}:
            raise BusinessError(400, 'invalid_evidence', 'Invalid amendment ruling')
        if ruling['verdict'] not in ('carry_over', 'ineligible', 'undecided'):
            raise BusinessError(400, 'invalid_evidence', 'Unknown amendment verdict')
        if ruling['pressed_option'] is not None:
            identifier(ruling['pressed_option'], 'pressed option')
    else:
        raise BusinessError(400, 'invalid_evidence', 'Unknown amendment evidence kind')
    options, granted_b = _common_evidence_fields(data)
    return {'kind': kind,
            'amendment_id': identifier(data['amendment_id'], 'amendment id'),
            'order_id': identifier(data['order_id'], 'order id'), 'policy': data['policy'],
            'copy_id': data['copy_id'], 'granted_b': granted_b, 'options': tuple(sorted(options)),
            'trials_raw': data['trials'], 'status': data.get('status'), 'ruling': data.get('ruling')}


@dataclass(frozen=True)
class AmendmentRecord:
    amendment_id: str
    request_id: str
    order_id: str
    policy: str
    copy_id: str
    granted_b: tuple[str, ...]
    options: tuple[str, ...]
    trials: TrialRelation
    status: str
    evidence: dict | None

    def to_storage(self):
        return {'amendment_id': self.amendment_id, 'request_id': self.request_id, 'order_id': self.order_id,
                'policy': self.policy, 'copy_id': self.copy_id, 'granted_b': list(self.granted_b),
                'options': list(self.options), 'trials': self.trials.to_data(),
                'status': self.status, 'evidence': self.evidence}

    @classmethod
    def from_storage(cls, value):
        relation = TrialRelation(frozenset(
            (pair[0]['option_id'], pair[1]['option_id']) for pair in value['trials']))
        return cls(value['amendment_id'], value['request_id'], value['order_id'], value['policy'],
                   value['copy_id'], tuple(value['granted_b']), tuple(value['options']),
                   relation, value['status'], value['evidence'])

    def view(self):
        return {'amendment_id': self.amendment_id, 'order_id': self.order_id, 'policy': self.policy,
                'status': self.status, 'evidence': self.evidence}


class AmendmentRegistry:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS amendments (
                amendment_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                order_id TEXT NOT NULL UNIQUE REFERENCES issued_orders(order_id),
                record_data BLOB NOT NULL
            )
        ''')

    def find_request(self, request_id):
        row = self.connection.execute('SELECT record_data FROM amendments WHERE request_id = ?',
                                      (request_id,)).fetchone()
        return None if row is None else AmendmentRecord.from_storage(json.loads(row['record_data']))

    def read(self, amendment_id):
        row = self.connection.execute('SELECT record_data FROM amendments WHERE amendment_id = ?',
                                      (amendment_id,)).fetchone()
        return None if row is None else AmendmentRecord.from_storage(json.loads(row['record_data']))

    def by_order(self, order_id):
        row = self.connection.execute('SELECT record_data FROM amendments WHERE order_id = ?',
                                      (order_id,)).fetchone()
        return None if row is None else AmendmentRecord.from_storage(json.loads(row['record_data']))

    def save(self, record):
        self.connection.execute('INSERT INTO amendments VALUES (?, ?, ?, ?)',
                                (record.amendment_id, record.request_id, record.order_id,
                                 json_bytes(record.to_storage())))

    def update(self, record):
        self.connection.execute('UPDATE amendments SET record_data = ? WHERE amendment_id = ?',
                                (json_bytes(record.to_storage()), record.amendment_id))


def register_amendment(connection, value):
    if not isinstance(value, dict) or set(value) - {'request_id', 'order_id', 'trials', 'options', 'policy'}:
        raise BusinessError(400, 'invalid_input',
                            "Expected fields: request_id, order_id, trials, options and optional policy")
    data = value
    if not {'request_id', 'order_id', 'trials', 'options'} <= set(data):
        raise BusinessError(400, 'invalid_input',
                            "Expected fields: request_id, order_id, trials, options and optional policy")
    request_id = identifier(data['request_id'], 'request id')
    order_id = identifier(data['order_id'], 'order id')
    policy = data.get('policy', 'desk')
    if policy not in POLICIES:
        raise BusinessError(400, 'invalid_input', 'Amendment policy must be desk or staff')
    raw_options = data['options']
    if not isinstance(raw_options, list) or not raw_options:
        raise BusinessError(400, 'invalid_input', 'Amendment needs replacement options')
    options = [identifier(option, 'replacement option id') for option in raw_options]
    if len(set(options)) != len(options):
        raise BusinessError(400, 'invalid_input', 'Duplicate replacement option')
    registry = AmendmentRegistry(connection)
    with write_transaction(connection):
        order = OrderLedger(connection).read_order(order_id)
        if order is None:
            raise BusinessError(404, 'order_not_found', 'Issued order is missing')
        exercise = read_exercise(connection, order.receipt.exercise_id)
        edition = read_edition(connection, order.edition_id)
        if exercise.edition_id != edition.edition_id:
            raise BusinessError(409, 'amendment_conflict', 'Exercise edition disagrees with the order')
        trials = validate_trials(data['trials'], edition.strips)
        strip_a = edition.strips['A']
        replacements = tuple(sorted(options))
        granted_b = tuple(sorted(order.copies['B'].allowed))
        previous = registry.find_request(request_id)
        if previous is not None:
            if (previous.order_id, previous.policy, previous.granted_b, previous.options,
                    previous.trials.to_data()) != (
                    order_id, policy, granted_b, replacements, trials.to_data()):
                raise BusinessError(409, 'request_conflict', 'Request id is bound to another amendment')
            return previous
        if FinishRegistry(connection).get_by_order(order_id) is not None:
            raise BusinessError(409, 'amendment_conflict', 'The order already has a finished frame')
        if registry.by_order(order_id) is not None:
            raise BusinessError(409, 'amendment_conflict', 'The order already has a registered amendment')
        for option_id in replacements:
            if strip_a.find(option_id) is None:
                raise BusinessError(400, 'invalid_input', 'Replacement option is absent from the frozen edition')
        required_categories = set(exercise.requirements.categories['A'])
        covered = {option.category for option in strip_a.options if option.id in replacements}
        if required_categories - covered:
            raise BusinessError(400, 'invalid_requirements',
                                'Replacement options must keep every required desk A category')
        for option_id in replacements:
            if not all(trials.allows(option_id, b_option) for b_option in granted_b):
                raise BusinessError(400, 'invalid_trials',
                                    'Each replacement option must pair with every authorized desk B option')
        record = AmendmentRecord(f'amendment-{request_id}', request_id, order_id, policy,
                                 order.copies['A'].copy_id, granted_b, replacements, trials, 'pending', None)
        registry.save(record)
    return record


def read_amendment(connection, amendment_id):
    identifier(amendment_id, 'amendment id')
    record = AmendmentRegistry(connection).read(amendment_id)
    if record is None:
        raise BusinessError(404, 'amendment_not_found', 'Amendment is missing')
    return record


def file_evidence(connection, amendment, envelope):
    evidence = decode_amendment_evidence(envelope)
    if evidence['amendment_id'] != amendment.amendment_id or evidence['order_id'] != amendment.order_id:
        raise BusinessError(409, 'amendment_conflict', 'Evidence belongs to another amendment')
    if evidence['policy'] != amendment.policy:
        raise BusinessError(409, 'amendment_conflict', 'Evidence policy disagrees with the registration')
    if evidence['copy_id'] != amendment.copy_id:
        raise BusinessError(409, 'amendment_conflict', 'Evidence source copy disagrees with the order')
    if (evidence['granted_b'], evidence['options'], evidence['trials_raw']) != (
            amendment.granted_b, tuple(amendment.options), amendment.trials.to_data()):
        raise BusinessError(409, 'amendment_conflict', 'Evidence content disagrees with the registration')
    expected_kind = 'amendment-basis' if amendment.policy == 'desk' else 'amendment-commitment'
    if evidence['kind'] != expected_kind:
        raise BusinessError(409, 'amendment_conflict', 'Evidence kind disagrees with the published policy')
    if amendment.policy == 'desk':
        status = 'effective'
    else:
        status = 'ineligible' if evidence['ruling']['verdict'] == 'ineligible' else 'effective'
    return AmendmentRecord(amendment.amendment_id, amendment.request_id, amendment.order_id, amendment.policy,
                           amendment.copy_id, amendment.granted_b, amendment.options, amendment.trials,
                           status, envelope)
