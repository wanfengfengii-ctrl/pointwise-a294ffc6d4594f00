from issue.amendments import AmendmentRecord
from issue.ledger import IssuedOrder
from press.receipts import PressTicket, decode_press_ticket
from proof.snapshots import EditionSnapshot
from proof.strips import fits_paper
from service import BusinessError


def validate_ticket_origin(order: IssuedOrder, edition: EditionSnapshot, ticket: PressTicket,
                           amendment: AmendmentRecord | None):
    copy = order.copies[ticket.desk]
    if ((ticket.order_id, ticket.edition_id, ticket.session_id, ticket.desk_name, ticket.copy_id)
            != (order.order_id, order.edition_id, order.session_id, copy.desk_name, copy.copy_id)):
        raise BusinessError(409, 'ticket_origin_mismatch', 'Ticket does not belong to this order and desk copy')
    strip = edition.strips[ticket.desk]
    if (copy.frame != edition.frame or copy.strip != strip
            or strip.find(ticket.option.id) != ticket.option
            or not fits_paper(edition.frame, strip, ticket.option)):
        raise BusinessError(409, 'ticket_origin_mismatch', 'Measured materials disagree with the ticket or its copy')
    if amendment is None:
        if ticket.amendment_id is not None:
            raise BusinessError(409, 'ticket_origin_mismatch',
                                'An amendment ticket cannot be filed against an ordinary order')
        return
    if ticket.desk != 'A':
        if ticket.amendment_id is not None:
            raise BusinessError(409, 'ticket_origin_mismatch', 'Desk B tickets keep the original grant')
        return
    if ticket.amendment_id == amendment.amendment_id:
        if ticket.option.id not in amendment.options:
            raise BusinessError(409, 'ticket_origin_mismatch',
                                'The amendment ticket option is outside the replacement grant')
    elif ticket.amendment_id is None:
        # Original ticket carried over under the amendment ruling.
        pass
    else:
        raise BusinessError(409, 'ticket_origin_mismatch', 'Ticket names a different amendment')


def receive_tickets(registry, order, edition, envelopes, amendment=None):
    if not isinstance(envelopes, list):
        raise BusinessError(400, 'invalid_input', 'Tickets must be an array')
    for envelope in envelopes:
        ticket = decode_press_ticket(envelope)
        validate_ticket_origin(order, edition, ticket, amendment)
        registry.store_ticket(ticket)
    return registry.read_tickets(order.order_id)
