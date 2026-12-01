"""Desk A handling of a registered single-desk amendment packet."""
import json

from issue.amendments import decode_amendment_packet
from press.intake import read_intake
from press.journal import DeskJournal
from proof.trials import TrialRelation
from service import (BusinessError, fields, json_bytes, open_envelope, seal_envelope, write_transaction)


def _basis_body(record):
    return {'amendment_id': record['amendment_id'], 'order_id': record['order_id'], 'policy': record['policy'],
            'copy_id': record['copy_id'], 'granted_b': list(record['granted_b']),
            'options': list(record['options']), 'trials': record['trials'], 'status': 'effective'}


def seal_basis(record):
    return seal_envelope('amendment-basis', _basis_body(record))


def seal_commitment(record, ruling):
    body = {'amendment_id': record['amendment_id'], 'order_id': record['order_id'], 'policy': record['policy'],
            'copy_id': record['copy_id'], 'granted_b': list(record['granted_b']),
            'options': list(record['options']), 'trials': record['trials'], 'ruling': ruling}
    return seal_envelope('amendment-commitment', body)


def decode_commitment(value):
    data = open_envelope(value, 'amendment-commitment')
    fields(data, 'amendment_id', 'order_id', 'policy', 'copy_id', 'granted_b', 'options', 'trials', 'ruling')
    ruling = data['ruling']
    if not isinstance(ruling, dict) or set(ruling) != {'verdict', 'pressed_option'}:
        raise BusinessError(400, 'invalid_evidence', 'Invalid amendment ruling')
    if ruling['verdict'] not in ('carry_over', 'ineligible', 'undecided'):
        raise BusinessError(400, 'invalid_evidence', 'Unknown amendment verdict')
    return data


def add_amendment_table(connection):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS desk_amendments (
            amendment_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL UNIQUE,
            record_data BLOB NOT NULL
        )
    ''')


def store_amendment(connection, record):
    with write_transaction(connection):
        payload = json_bytes(record)
        row = connection.execute('SELECT record_data FROM desk_amendments WHERE amendment_id = ?',
                                 (record['amendment_id'],)).fetchone()
        if row is None:
            connection.execute('INSERT INTO desk_amendments VALUES (?, ?, ?)',
                               (record['amendment_id'], record['order_id'], payload))
        else:
            previous = json.loads(row['record_data'])
            if previous['order_id'] != record['order_id']:
                raise BusinessError(409, 'amendment_conflict',
                                    'A different amendment result is already on file for this order')
            connection.execute('UPDATE desk_amendments SET record_data = ? WHERE amendment_id = ?',
                               (payload, record['amendment_id']))


def read_amendment(connection, amendment_id):
    row = connection.execute('SELECT record_data FROM desk_amendments WHERE amendment_id = ?',
                             (amendment_id,)).fetchone()
    return None if row is None else json.loads(row['record_data'])


def find_amendment_for_order(connection, order_id):
    add_amendment_table(connection)
    row = connection.execute('SELECT record_data FROM desk_amendments WHERE order_id = ?',
                             (order_id,)).fetchone()
    return None if row is None else json.loads(row['record_data'])


def current_authorization(connection, order_id):
    """Return the effective amendment record for the order, or None."""
    record = find_amendment_for_order(connection, order_id)
    if record is None or record['status'] != 'effective':
        return None
    return record


def validate_offline_trials(raw_pairs, copy, granted_b):
    pairs = set()
    for pair in raw_pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise BusinessError(400, 'invalid_trials', 'Each trial must have two endpoints')
        by_desk = {}
        for endpoint in pair:
            if not isinstance(endpoint, dict) or set(endpoint) != {'desk', 'option_id'}:
                raise BusinessError(400, 'invalid_trials', 'Each trial must have desk and option_id')
            desk = endpoint['desk']
            if desk not in ('A', 'B') or desk in by_desk:
                raise BusinessError(400, 'invalid_trials', 'Each trial needs one endpoint per desk')
            by_desk[desk] = endpoint['option_id']
        if copy.strip.find(by_desk['A']) is None or by_desk['B'] not in granted_b:
            raise BusinessError(400, 'invalid_trials', 'Retrial endpoint is outside the sealed order grant')
        pairs.add((by_desk['A'], by_desk['B']))
    return TrialRelation(frozenset(pairs))


def apply_amendment(connection, value):
    if not isinstance(value, dict) or set(value) - {'packet', 'evidence'} or 'packet' not in value:
        raise BusinessError(400, 'invalid_input', 'Expected a sealed amendment packet and optional evidence')
    packet = decode_amendment_packet(value['packet'])
    order_id = packet['order_id']
    copy = read_intake(connection, order_id)
    if copy.desk != 'A':
        raise BusinessError(400, 'wrong_desk', 'Only desk A may apply an amendment')
    if copy.copy_id != packet['copy_id']:
        raise BusinessError(409, 'amendment_conflict', 'Amendment packet disagrees with the received copy')
    journal = DeskJournal(connection)
    add_amendment_table(connection)

    granted_b = packet['granted_b']
    trials = validate_offline_trials(packet['trials_raw'], copy, granted_b)
    for option_id in packet['options']:
        if copy.strip.find(option_id) is None:
            raise BusinessError(400, 'invalid_input', 'Replacement option is absent from the desk A strip')

    existing = read_amendment(connection, packet['amendment_id'])
    if existing is not None:
        if (existing['order_id'], existing['copy_id']) != (order_id, packet['copy_id']):
            raise BusinessError(409, 'amendment_conflict', 'Amendment is bound to another order or copy')
        record = existing
        if value.get('evidence') is not None:
            commitment = decode_commitment(value['evidence'])
            if commitment['amendment_id'] != packet['amendment_id']:
                raise BusinessError(409, 'amendment_conflict', 'Evidence belongs to another amendment')
            if record['policy'] != 'staff' or record['status'] != 'pending':
                raise BusinessError(409, 'amendment_conflict',
                                    'The effectiveness slip can only activate a pending staff-policy ruling')
            if record['evidence'] != value['evidence']:
                raise BusinessError(409, 'amendment_conflict', 'The returned slip is not the desk ruling')
            record = {**record,
                      'status': 'effective' if record['ruling']['verdict'] != 'ineligible' else 'ineligible'}
            store_amendment(connection, record)
        return _response(record)

    if value.get('evidence') is not None:
        raise BusinessError(400, 'invalid_evidence', 'No local ruling exists yet for the returned evidence')

    ticket = journal.read_placement(order_id)
    if ticket is None:
        ruling = {'verdict': 'undecided', 'pressed_option': None}
    else:
        pressed = ticket.option.id
        safe = all(trials.allows(pressed, b_option) for b_option in granted_b)
        ruling = {'verdict': 'carry_over' if safe else 'ineligible', 'pressed_option': pressed}

    record = {'amendment_id': packet['amendment_id'], 'order_id': order_id, 'policy': packet['policy'],
              'copy_id': packet['copy_id'], 'granted_b': list(granted_b),
              'options': list(packet['options']), 'trials': packet['trials_raw'], 'ruling': ruling}
    if packet['policy'] == 'desk':
        if ruling['verdict'] == 'ineligible':
            record['status'] = 'ineligible'
            record['evidence'] = None
        else:
            record['status'] = 'effective'
            record['evidence'] = seal_basis(record)
    else:
        record['status'] = 'pending'
        record['evidence'] = seal_commitment(record, ruling)
    store_amendment(connection, record)
    return _response(record)


def _response(record):
    return {'amendment_id': record['amendment_id'], 'order_id': record['order_id'],
            'policy': record['policy'], 'status': record['status'], 'evidence': record['evidence']}
