from dataclasses import dataclass

from issue.packages import DeskCopy
from proof.strips import Overlap, validate_overlap
from service import BusinessError, desk_code, fields, identifier, open_envelope, seal_envelope, text


@dataclass(frozen=True)
class PressTicket:
    placement_id: str
    order_id: str
    edition_id: str
    session_id: str
    desk: str
    desk_name: str
    copy_id: str
    submission_id: str
    option: Overlap
    amendment_id: str | None = None

    def to_data(self):
        data = {'placement_id': self.placement_id, 'order_id': self.order_id,
                'edition_id': self.edition_id, 'session_id': self.session_id, 'desk': self.desk,
                'desk_name': self.desk_name, 'copy_id': self.copy_id,
                'submission_id': self.submission_id, 'option': self.option.to_data()}
        if self.amendment_id is not None:
            data['amendment_id'] = self.amendment_id
        return data

    def to_envelope(self):
        return seal_envelope('press-ticket', self.to_data())


def _placement_id(order_id, desk):
    return f'press-{order_id}-{desk}'


def make_press_ticket(copy: DeskCopy, submission_id, option: Overlap, amendment_id=None):
    return PressTicket(_placement_id(copy.order_id, copy.desk), copy.order_id, copy.edition_id,
                       copy.session_id, copy.desk, copy.desk_name, copy.copy_id, submission_id, option,
                       amendment_id)


def decode_press_ticket(value):
    try:
        data = open_envelope(value, 'press-ticket')
        names = ('placement_id', 'order_id', 'edition_id', 'session_id', 'desk', 'desk_name',
                 'copy_id', 'submission_id', 'option')
        if set(data) - set(names) - {'amendment_id'} or set(names) - set(data):
            raise BusinessError(400, 'invalid_ticket', 'Unexpected press ticket fields')
        desk = desk_code(data['desk'])
        order_id = identifier(data['order_id'], 'order id')
        if data['placement_id'] != _placement_id(order_id, desk):
            raise BusinessError(400, 'invalid_ticket', 'Placement id disagrees with order or desk')
        copy_id = data['copy_id']
        if (not isinstance(copy_id, str) or len(copy_id) != 64
                or any(ch not in '0123456789abcdef' for ch in copy_id)):
            raise BusinessError(400, 'invalid_ticket', 'Invalid source copy seal')
        amendment_id = data.get('amendment_id')
        if amendment_id is not None:
            amendment_id = identifier(amendment_id, 'amendment id')
        return PressTicket(data['placement_id'], order_id, identifier(data['edition_id'], 'edition id'),
                           identifier(data['session_id'], 'session id'), desk,
                           text(data['desk_name'], 'desk name'), copy_id,
                           identifier(data['submission_id'], 'submission id'), validate_overlap(data['option']),
                           amendment_id)
    except BusinessError as error:
        raise BusinessError(400, 'invalid_ticket', str(error)) from error
