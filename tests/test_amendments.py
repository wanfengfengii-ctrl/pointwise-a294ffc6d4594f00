import json
from copy import deepcopy

from amendment_fixture import issue_example, pair
from demo import REQUIREMENTS, load_sample
from tests import ClassroomTest


def rich_proof():
    proof = load_sample()
    proof['strips']['A']['options'].append({'id': 'spare', 'category': 'reinforced', 'mm': 7})
    proof['strips']['A']['options'].append({'id': 'new-left', 'category': 'ordinary', 'mm': 4})
    proof['trials'] = [pair('left', 'left'), pair('left', 'right'), pair('right', 'right'),
                       pair('new-left', 'right'), pair('spare', 'right')]
    return proof


class AmendmentTests(ClassroomTest):
    def register_amendment(self, proposal, policy='desk', **kwargs):
        return self.call('staff', 'POST', '/amendments', {**proposal, 'policy': policy}, **kwargs)

    def apply(self, packet, evidence=None, **kwargs):
        body = {'packet': packet}
        if evidence is not None:
            body['evidence'] = evidence
        return self.call('A', 'POST', '/amendments/apply', body, **kwargs)

    def amend_finish(self, order, tickets, evidence=None, **kwargs):
        body = {'order_id': order['order_id'], 'tickets': tickets}
        if evidence is not None:
            body['amendment_evidence'] = evidence
        return self.call('staff', 'POST', '/finish', body, **kwargs)

    def offline_intakes(self, order):
        self.stop('staff')
        for desk in ('A', 'B'):
            self.start(desk)
            self.intake(desk, order)
            self.stop(desk)

    def fixture_order(self, tag, policy='desk'):
        order, proposal = issue_example(self.live['staff'], tag)
        registered = self.register_amendment(proposal, policy)
        return order, registered

    # --- desk policy -----------------------------------------------------

    def test_desk_policy_effective_flow_replaces_with_spare(self):
        order, registered = self.fixture_order('desk-main', 'desk')
        self.offline_intakes(order)
        self.start('A')
        result = self.apply(registered['packet'])
        self.assertEqual(result['status'], 'effective')
        self.assertEqual(result['policy'], 'desk')
        self.assertEqual(result['amendment_id'], registered['amendment_id'])
        self.assertEqual(result['evidence']['kind'], 'amendment-basis')
        # Retired old option right cannot be started; spare is now first-pressable.
        self.press('A', order, 'right', 'old-right', status=409, error='option_retired')
        self.assertEqual([item['id'] for item in self.options('A', order)['options']],
                         ['left', 'spare'])
        a_ticket = self.press('A', order, 'spare', 'new-spare')
        self.assertEqual(a_ticket['body']['amendment_id'], registered['amendment_id'])
        evidence = result['evidence']
        self.stop('A')

        self.start('B')
        b_ticket = self.press('B', order, 'right', 'b-right')
        self.stop('B')

        self.start('staff')
        waiting = self.amend_finish(order, [b_ticket])
        self.assertEqual(waiting['status'], 'pending')
        self.assertEqual(waiting['missing'], ['A'])
        self.assertEqual(waiting['amendment']['status'], 'pending')
        finished = self.amend_finish(order, [a_ticket], evidence)
        self.assertEqual(finished['status'], 'finished')
        self.assertEqual(finished['amendment']['status'], 'effective')
        self.assertEqual(finished['amendment']['evidence'], evidence)
        actual = {desk: ticket['body']['option']['id'] for desk, ticket in finished['tickets'].items()}
        self.assertEqual(actual, {'A': 'spare', 'B': 'right'})
        self.assertEqual(self.call('staff', 'GET', f"/finished/{finished['frame_id']}"), finished)
        self.assertEqual(self.call('staff', 'GET', f"/amendments/{registered['amendment_id']}"),
                         finished['amendment'])

    def test_desk_policy_ineligible_when_unsafe_old_option_was_pressed(self):
        order, registered = self.fixture_order('desk-ineligible', 'desk')
        self.offline_intakes(order)
        self.start('A')
        a_ticket = self.press('A', order, 'right', 'unsafe-right')
        result = self.apply(registered['packet'])
        self.assertEqual(result['status'], 'ineligible')
        self.assertIsNone(result['evidence'])
        # The original ticket is still retrievable unchanged.
        self.assertEqual(self.press('A', order, 'right', 'unsafe-right'), a_ticket)
        self.stop('A')
        self.start('B')
        b_ticket = self.press('B', order, 'right', 'b-right')
        self.stop('B')
        self.start('staff')
        review = self.amend_finish(order, [a_ticket, b_ticket])
        self.assertEqual(review['status'], 'ineligible')
        self.assertEqual(review['amendment']['status'], 'ineligible')
        self.assertIsNone(review['amendment']['evidence'])
        self.assertEqual(self.count('staff', 'finished_frames'), 0)
        self.assertEqual(self.count('staff', 'received_tickets'), 2)
        # More original tickets can still be received, but no frame is ever signed.
        again = self.amend_finish(order, [])
        self.assertEqual(again['status'], 'ineligible')
        self.assertEqual(self.count('staff', 'finished_frames'), 0)

    def test_carry_over_of_safe_pressed_option_not_on_replacement_list(self):
        tag = 'carry-over'
        proof = rich_proof()
        edition = self.call('staff', 'POST', '/editions', proof)
        self.call('staff', 'POST', '/sessions', {'session_id': tag, 'name': '承接场'})
        self.call('staff', 'POST', f'/sessions/{tag}/desks', {'A': '甲桌', 'B': '乙桌'})
        self.call('staff', 'POST', f'/sessions/{tag}/exercises',
                  {'exercise_id': tag, 'edition_id': edition['edition_id'], 'requirements': REQUIREMENTS})
        order = self.call('staff', 'POST', '/orders', {'request_id': tag, 'exercise_id': tag})
        proposal = {
            'request_id': f'change-{tag}', 'order_id': order['order_id'],
            'trials': [pair('left', 'right'), pair('new-left', 'right'), pair('spare', 'right')],
            'options': ['new-left', 'spare'],
        }
        registered = self.register_amendment(proposal, 'desk')
        self.offline_intakes(order)
        self.start('A')
        original = self.press('A', order, 'left', 'a-left')
        self.assertNotIn('amendment_id', original['body'])
        result = self.apply(registered['packet'])
        self.assertEqual(result['status'], 'effective')
        self.assertEqual(self.press('A', order, 'left', 'a-left'), original)
        self.stop('A')
        self.start('B')
        b_ticket = self.press('B', order, 'right', 'b-right')
        self.stop('B')
        self.start('staff')
        finished = self.amend_finish(order, [original, b_ticket], result['evidence'])
        self.assertEqual(finished['status'], 'finished')
        actual = {desk: ticket['body']['option']['id'] for desk, ticket in finished['tickets'].items()}
        self.assertEqual(actual, {'A': 'left', 'B': 'right'})

    # --- staff policy ----------------------------------------------------

    def test_staff_policy_commitment_and_effectiveness_slip(self):
        tag = 'staff-main'
        order, registered = self.fixture_order(tag, 'staff')
        self.assertEqual(self.call('staff', 'GET', f"/amendments/{registered['amendment_id']}")['status'],
                         'pending')
        self.offline_intakes(order)
        self.start('A')
        first = self.apply(registered['packet'])
        self.assertEqual(first['status'], 'pending')
        self.assertEqual(first['policy'], 'staff')
        self.assertEqual(first['evidence']['kind'], 'amendment-commitment')
        slip = first['evidence']
        # Before the slip returns, the replacement is not first-pressable; shared old items remain.
        self.press('A', order, 'spare', 'early-spare', status=403, error='choice_not_authorized')
        self.assertEqual([item['id'] for item in self.options('A', order)['options']],
                         ['left', 'right'])
        self.stop('A')

        self.start('staff')
        waiting = self.amend_finish(order, [], slip)
        self.assertEqual(waiting['status'], 'pending')
        self.assertEqual(waiting['amendment']['status'], 'effective')
        self.stop('staff')

        self.start('A')
        second = self.apply(registered['packet'], slip)
        self.assertEqual(second['status'], 'effective')
        self.assertEqual(second['evidence'], slip)
        a_ticket = self.press('A', order, 'spare', 'spare-after-slip')
        self.assertEqual(a_ticket['body']['amendment_id'], registered['amendment_id'])
        self.stop('A')
        self.start('B')
        b_ticket = self.press('B', order, 'right', 'b-right')
        self.stop('B')
        self.start('staff')
        finished = self.amend_finish(order, [a_ticket, b_ticket])
        self.assertEqual(finished['status'], 'finished')
        self.assertEqual(finished['amendment']['evidence'], slip)

    def test_staff_policy_ineligible_ruling_never_finishes(self):
        tag = 'staff-ineligible'
        order, registered = self.fixture_order(tag, 'staff')
        self.offline_intakes(order)
        self.start('A')
        a_ticket = self.press('A', order, 'right', 'unsafe-right')
        result = self.apply(registered['packet'])
        self.assertEqual(result['status'], 'pending')
        self.assertEqual(result['evidence']['body']['ruling'],
                         {'verdict': 'ineligible', 'pressed_option': 'right'})
        returned = self.apply(registered['packet'], result['evidence'])
        self.assertEqual(returned['status'], 'ineligible')
        self.stop('A')
        self.start('B')
        b_ticket = self.press('B', order, 'right', 'b-right')
        self.stop('B')
        self.start('staff')
        review = self.amend_finish(order, [a_ticket, b_ticket], result['evidence'])
        self.assertEqual(review['status'], 'ineligible')
        self.assertEqual(review['amendment']['status'], 'ineligible')
        self.assertEqual(self.count('staff', 'finished_frames'), 0)
        self.assertEqual(self.count('staff', 'received_tickets'), 2)
        self.stop('staff')
        self.start('A')
        self.assertEqual(self.press('A', order, 'right', 'unsafe-right'), a_ticket)

    def test_pending_amendment_waits_for_basis_then_finishes(self):
        tag = 'pending-basis'
        order, registered = self.fixture_order(tag, 'desk')
        self.offline_intakes(order)
        self.start('A')
        result = self.apply(registered['packet'])
        self.assertEqual(result['status'], 'effective')
        a_ticket = self.press('A', order, 'left', 'shared-left')
        self.stop('A')
        self.start('B')
        b_ticket = self.press('B', order, 'right', 'b-right')
        self.stop('B')
        self.start('staff')
        pending = self.amend_finish(order, [a_ticket, b_ticket])
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['missing'], [])
        self.assertEqual(pending['amendment']['status'], 'pending')
        self.assertEqual(self.count('staff', 'finished_frames'), 0)
        finished = self.amend_finish(order, [], result['evidence'])
        self.assertEqual(finished['status'], 'finished')
        self.assertEqual(self.amend_finish(order, []), finished)

    # --- registration guards ---------------------------------------------

    def test_rejected_amendment_keeps_original_order_grant(self):
        tag = 'rejected'
        proof = rich_proof()
        proof['strips']['B']['options'][0]['category'] = 'standard-2'
        proof['trials'].append(pair('right', 'left'))
        edition = self.call('staff', 'POST', '/editions', proof)
        self.call('staff', 'POST', '/sessions', {'session_id': tag, 'name': '拒登场'})
        self.call('staff', 'POST', f'/sessions/{tag}/desks', {'A': '甲桌', 'B': '乙桌'})
        requirements = {'A': ['ordinary', 'reinforced'], 'B': ['standard', 'standard-2']}
        self.call('staff', 'POST', f'/sessions/{tag}/exercises',
                  {'exercise_id': tag, 'edition_id': edition['edition_id'], 'requirements': requirements})
        order = self.call('staff', 'POST', '/orders', {'request_id': tag, 'exercise_id': tag})
        bad_proposal = {
            'request_id': f'change-{tag}', 'order_id': order['order_id'],
            'trials': [pair('left', 'right'), pair('spare', 'right')],
            'options': ['left', 'spare'],
        }
        # Replacement grant fails to cover both required B categories through the retrial.
        self.register_amendment(bad_proposal, 'desk', status=400, error='invalid_trials')
        self.assertEqual(self.call('staff', 'GET', f"/orders/{order['order_id']}"), order)

    def test_registration_replay_conflict_and_duplicate_amendment(self):
        order, proposal = issue_example(self.live['staff'], 'guards')
        ok = self.register_amendment(proposal, 'desk')
        self.assertEqual(self.register_amendment(proposal, 'desk'), ok)
        changed = {**proposal, 'options': ['spare']}
        self.register_amendment(changed, 'desk', status=409, error='request_conflict')
        self.register_amendment({**proposal, 'request_id': 'second-change'}, 'desk',
                                status=409, error='amendment_conflict')
        self.call('staff', 'GET', '/amendments/amendment-missing', status=404, error='amendment_not_found')

    def test_unknown_order_rejects_amendment(self):
        _, proposal = issue_example(self.live['staff'], 'ghost-base')
        missing = {**proposal, 'request_id': 'no-such', 'order_id': 'order-ghost'}
        self.register_amendment(missing, 'desk', status=404, error='order_not_found')

    def test_packet_seal_and_desk_guards(self):
        from service import seal_envelope
        order, registered = self.fixture_order('mismatch', 'desk')
        self.offline_intakes(order)
        self.start('A')
        tampered = deepcopy(registered['packet'])
        tampered['body']['copy_id'] = '00' * 32
        self.call('A', 'POST', '/amendments/apply', {'packet': tampered},
                  status=400, error='invalid_input')
        # A properly sealed packet naming an unknown order has no local intake.
        foreign_body = deepcopy(registered['packet']['body'])
        foreign_body['order_id'] = 'order-elsewhere'
        foreign = seal_envelope('desk-amendment', foreign_body)
        self.call('A', 'POST', '/amendments/apply',
                  {'packet': foreign}, status=404, error='copy_not_received')

    def test_restart_replays_amendment_and_ticket(self):
        order, registered = self.fixture_order('restart', 'desk')
        self.offline_intakes(order)
        self.start('A')
        result = self.apply(registered['packet'])
        self.assertEqual(self.apply(registered['packet']), result)
        a_ticket = self.press('A', order, 'spare', 'spare-restart')
        self.start('A')
        self.assertEqual(self.apply(registered['packet']), result)
        self.assertEqual(self.press('A', order, 'spare', 'spare-restart'), a_ticket)
        self.assertEqual(self.options('A', order)['placement'], a_ticket['body'])

    def test_amendment_after_finish_and_missing_required_category(self):
        order, proposal = issue_example(self.live['staff'], 'late')
        # Finish the ordinary order first; amendment registration must be refused.
        tickets = self.offline_tickets(order)
        finished = self.finish(order, [tickets['B'], tickets['A']])
        self.assertEqual(finished['status'], 'finished')
        self.register_amendment(proposal, 'desk', status=409, error='amendment_conflict')
        # Replacement options missing a required category are rejected.
        tag = 'missing-category'
        order_two, proposal_two = issue_example(self.live['staff'], tag)
        weak = {**proposal_two, 'request_id': f'change-{tag}', 'options': ['spare']}
        self.register_amendment(weak, 'desk', status=400, error='invalid_requirements')

    def test_unknown_replacement_and_bad_policy_rejected(self):
        _, proposal = issue_example(self.live['staff'], 'bad-options')
        unknown = {**proposal, 'request_id': 'unknown-opt', 'options': ['left', 'ghost']}
        self.register_amendment(unknown, 'desk', status=400, error='invalid_input')
        self.call('staff', 'POST', '/amendments', {**proposal, 'policy': 'principal'},
                  status=400, error='invalid_input')

    def test_evidence_from_another_amendment_is_rejected(self):
        order_one, _ = self.fixture_order('ev-one', 'desk')
        order_two, registered_two = self.fixture_order('ev-two', 'desk')
        self.offline_intakes(order_one)
        self.offline_intakes(order_two)
        self.start('A')
        # Apply the second amendment; try to file its basis against the first order at finish.
        result_two = self.apply(registered_two['packet'])
        self.stop('A')
        self.start('staff')
        self.amend_finish(order_one, [], result_two['evidence'],
                          status=409, error='amendment_conflict')

    def test_shared_option_pressable_while_staff_policy_pending(self):
        tag = 'shared-pending'
        order, registered = self.fixture_order(tag, 'staff')
        self.offline_intakes(order)
        self.start('A')
        first = self.apply(registered['packet'])
        self.assertEqual(first['status'], 'pending')
        # Both original options remain first-pressable while staff still holds the commitment.
        self.assertEqual([item['id'] for item in self.options('A', order)['options']],
                         ['left', 'right'])
        shared = self.press('A', order, 'left', 'shared-left')
        self.assertNotIn('amendment_id', shared['body'])
        self.stop('A')
        self.start('B')
        b_ticket = self.press('B', order, 'right', 'b-right')
        self.stop('B')
        self.start('staff')
        # Filing the commitment makes the carry-over ruling effective; original tickets finish.
        finished = self.amend_finish(order, [shared, b_ticket], first['evidence'])
        self.assertEqual(finished['status'], 'finished')
        actual = {desk: ticket['body']['option']['id'] for desk, ticket in finished['tickets'].items()}
        self.assertEqual(actual, {'A': 'left', 'B': 'right'})

    def test_desk_b_routes_reject_amendment_apply(self):
        order, registered = self.fixture_order('b-blocked', 'desk')
        self.offline_intakes(order)
        self.start('B')
        self.call('B', 'POST', '/amendments/apply', {'packet': registered['packet']},
                  status=400, error='wrong_desk')

    def test_amendment_survives_desk_database_restart(self):
        order, registered = self.fixture_order('persist', 'desk')
        self.offline_intakes(order)
        self.start('A')
        result = self.apply(registered['packet'])
        self.assertEqual(result['status'], 'effective')
        self.start('A')  # reopen the desk on the same database file
        self.assertEqual(self.apply(registered['packet'])['status'], 'effective')
        a_ticket = self.press('A', order, 'spare', 'persisted-spare')
        self.start('A')
        self.assertEqual(self.options('A', order)['placement'], a_ticket['body'])
        self.assertEqual(self.press('A', order, 'spare', 'persisted-spare'), a_ticket)
