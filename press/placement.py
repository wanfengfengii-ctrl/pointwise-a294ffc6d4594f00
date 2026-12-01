from press.amendments import current_authorization
from press.intake import read_intake
from press.journal import DeskJournal
from press.receipts import make_press_ticket
from proof.strips import fits_paper
from service import BusinessError, identifier, write_transaction


def place(connection, order_id, option_id, submission_id):
    identifier(order_id, 'order id')
    identifier(option_id, 'option id')
    identifier(submission_id, 'submission id')
    journal = DeskJournal(connection)
    with write_transaction(connection):
        previous = journal.read_submission(submission_id)
        if previous is not None:
            if (previous.order_id, previous.option.id) != (order_id, option_id):
                raise BusinessError(409, 'submission_conflict', 'Submission id is bound to a different placement')
            return previous
        copy = read_intake(connection, order_id)
        if journal.read_placement(order_id) is not None:
            raise BusinessError(409, 'already_placed', 'This desk already pressed its strip for the order')
        option = copy.strip.find(option_id)
        amendment_id = None
        amendment = current_authorization(connection, order_id) if copy.desk == 'A' else None
        if amendment is not None:
            if option_id not in amendment['options']:
                raise BusinessError(409, 'option_retired',
                                    'The old option is retired by the effective amendment and cannot be started')
            amendment_id = amendment['amendment_id']
        else:
            if option is None or option_id not in copy.allowed:
                raise BusinessError(403, 'choice_not_authorized', 'The option is outside this order grant')
        if option is None:
            raise BusinessError(403, 'choice_not_authorized', 'The option is outside this order grant')
        if not fits_paper(copy.frame, copy.strip, option):
            raise BusinessError(400, 'invalid_dimensions', 'The chosen overlap does not fit the received materials')
        ticket = make_press_ticket(copy, submission_id, option, amendment_id)
        journal.record_placement(ticket)
    return ticket
