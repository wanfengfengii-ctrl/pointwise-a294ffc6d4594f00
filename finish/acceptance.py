from finish.history import render_finished_frame
from finish.intake import receive_tickets
from finish.readiness import check_readiness
from finish.registry import FinishRegistry, FinishedFrame
from issue.amendments import AmendmentRecord, AmendmentRegistry, file_evidence
from issue.orders import get_issued_order
from proof.editions import read_edition
from service import BusinessError, DESKS


def make_finished_frame(order, tickets, amendment, evidence_envelope):
    bound = None
    if amendment is not None:
        bound = {**amendment.view(), 'evidence': evidence_envelope}
    return FinishedFrame(f'frame-{order.order_id}', order.order_id, order.edition_id,
                         {desk: tickets[desk] for desk in DESKS}, bound)


def _received_view(tickets):
    return {desk: tickets[desk].placement_id for desk in sorted(tickets)}


def finish(connection, order_id, envelopes, evidence_envelope=None):
    registry = FinishRegistry(connection)
    amendments = AmendmentRegistry(connection)
    with registry.transaction():
        order = get_issued_order(connection, order_id)
        edition = read_edition(connection, order.edition_id)
        amendment = amendments.by_order(order_id)
        if evidence_envelope is not None:
            if amendment is None:
                raise BusinessError(404, 'amendment_not_found', 'Evidence has no registered amendment')
            original = registry.get_by_order(order_id)
            if original is not None:
                if original.amendment is not None and original.amendment['evidence'] != evidence_envelope:
                    raise BusinessError(409, 'amendment_conflict',
                                        'A different amendment basis is already bound to the finished frame')
                return render_finished_frame(original)
            amendment = file_evidence(connection, amendment, evidence_envelope)
            amendments.update(amendment)
        tickets = receive_tickets(registry, order, edition, envelopes, amendment)
        original = registry.get_by_order(order_id)
        if original is not None:
            return render_finished_frame(original)
        if amendment is None:
            readiness = check_readiness(tickets, edition.trials)
            if readiness.missing:
                return {'status': 'pending', 'order_id': order_id, 'missing': list(readiness.missing),
                        'received': _received_view(tickets)}
            if readiness.compatible:
                frame = make_finished_frame(order, tickets, None, None)
                registry.save_finished(frame)
                return render_finished_frame(frame)
            connection.commit()
            raise BusinessError(409, 'incompatible_pair',
                                'The actual placed overlaps are incompatible in this edition')

        relation = amendment.trials
        readiness = check_readiness(tickets, relation)
        view = {**amendment.view(), 'evidence': amendment.evidence}
        if amendment.status == 'pending':
            # Desk-policy disqualification produces no evidence: staff rules independently from
            # the origin-checked original tickets once both desks have filed.
            if (amendment.policy == 'desk' and not readiness.missing and 'A' in tickets
                    and tickets['A'].amendment_id is None):
                pressed = tickets['A'].option.id
                if not all(relation.allows(pressed, b_option) for b_option in amendment.granted_b):
                    amendment = AmendmentRecord(amendment.amendment_id, amendment.request_id,
                                                amendment.order_id, amendment.policy, amendment.copy_id,
                                                amendment.granted_b, amendment.options, amendment.trials,
                                                'ineligible', None)
                    amendments.update(amendment)
                    view = {**amendment.view(), 'evidence': None}
                    return {'status': 'ineligible', 'order_id': order_id, 'missing': [],
                            'received': _received_view(tickets), 'amendment': view}
            return {'status': 'pending', 'order_id': order_id, 'missing': list(readiness.missing),
                    'received': _received_view(tickets), 'amendment': view}
        if amendment.status == 'ineligible':
            return {'status': 'ineligible', 'order_id': order_id, 'missing': list(readiness.missing),
                    'received': _received_view(tickets), 'amendment': view}
        if readiness.missing:
            return {'status': 'pending', 'order_id': order_id, 'missing': list(readiness.missing),
                    'received': _received_view(tickets), 'amendment': view}
        if not readiness.compatible:
            connection.commit()
            raise BusinessError(409, 'incompatible_pair',
                                'The actual placed overlaps are incompatible under the retrial relation')
        frame = make_finished_frame(order, tickets, amendment, amendment.evidence)
        registry.save_finished(frame)
        return render_finished_frame(frame)
