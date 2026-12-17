# -*- coding: utf-8 -*-
##############################################################################
#
#    OpenERP, Open Source Management Solution
#    Copyright (C) 2026 Didotech S.r.l.
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
##############################################################################
"""
The pre-closing checks of fyc.run must open the list of the account moves
to fix, instead of raising an error message.

Fixtures live in fiscal years 2091/2092, created inside the test transaction,
so the tests can run on a copy of a production database.
"""

import openerp.netsvc as netsvc
import openerp.tests.common as test_common
from openerp.osv import osv


FYC_MODEL = 'account_fiscal_year_closing.fyc'


class FycRunCase(test_common.TransactionCase):
    """Shared fixtures; holds no test method."""

    def setUp(self):
        super(FycRunCase, self).setUp()
        cr, uid = self.cr, self.uid
        self.wizard = self.registry('fyc.run')
        self.fyc_model = self.registry(FYC_MODEL)
        self.move_model = self.registry('account.move')
        self.line_model = self.registry('account.move.line')
        fiscalyear_model = self.registry('account.fiscalyear')
        period_model = self.registry('account.period')

        user = self.registry('res.users').browse(cr, uid, uid)
        self.company_id = user.company_id.id

        journal_ids = self.registry('account.journal').search(cr, uid, [
            ('company_id', '=', self.company_id),
            ('type', '=', 'general'),
            ('centralisation', '=', False),
        ], limit=1, order='id')
        assert journal_ids, 'No non-centralised general journal available'
        self.journal_id = journal_ids[0]
        # The journal is only a container: no date check, no auto posting
        # (rolled back with the test transaction).
        cr.execute(
            'UPDATE account_journal SET allow_date = false, entry_posted = false '
            'WHERE id = %s', (self.journal_id,))

        account_ids = self.registry('account.account').search(cr, uid, [
            ('company_id', '=', self.company_id),
            ('type', '=', 'other'),
            ('currency_id', '=', False),
        ], limit=1, order='id')
        assert account_ids, 'No account of type "other" available'
        self.account_id = account_ids[0]

        self.fy_2091 = fiscalyear_model.create(cr, uid, {
            'name': 'TEST FYC 2091', 'code': 'TF91',
            'company_id': self.company_id,
            'date_start': '2091-01-01', 'date_stop': '2091-12-31',
        })
        self.fy_2092 = fiscalyear_model.create(cr, uid, {
            'name': 'TEST FYC 2092', 'code': 'TF92',
            'company_id': self.company_id,
            'date_start': '2092-01-01', 'date_stop': '2092-12-31',
        })

        def period(name, fiscalyear_id, start, stop, special=False):
            return period_model.create(cr, uid, {
                'name': name, 'code': name[-12:],
                'fiscalyear_id': fiscalyear_id,
                'date_start': start, 'date_stop': stop, 'special': special,
            })

        self.period_2091 = period(
            'TFYC 2091', self.fy_2091, '2091-01-01', '2091-12-31')
        self.lp_period = period(
            'TFYC LP91', self.fy_2091, '2091-12-31', '2091-12-31', True)
        self.nlp_period = period(
            'TFYC NLP91', self.fy_2091, '2091-12-31', '2091-12-31', True)
        self.c_period = period(
            'TFYC C91', self.fy_2091, '2091-12-31', '2091-12-31', True)
        self.period_2092 = period(
            'TFYC 2092', self.fy_2092, '2092-01-01', '2092-12-31')

        self.fyc_id = self.fyc_model.create(cr, uid, {
            'name': 'TEST FYC run checks 2091',
            'company_id': self.company_id,
            'closing_fiscalyear_id': self.fy_2091,
            'opening_fiscalyear_id': self.fy_2092,
        })
        self._configure()

    def _configure(self, **kwargs):
        vals = {
            'check_invalid_period_moves': True,
            'check_draft_moves': True,
            'check_unbalanced_moves': True,
            'force_recreation_period_moves': False,
            'create_loss_and_profit': False,
            'create_net_loss_and_profit': False,
            'create_closing': False,
            'create_opening': False,
            'lp_period_id': self.lp_period,
            'nlp_period_id': self.nlp_period,
            'c_period_id': self.c_period,
        }
        vals.update(kwargs)
        self.fyc_model.write(self.cr, self.uid, [self.fyc_id], vals)

    def _fyc(self):
        return self.fyc_model.browse(self.cr, self.uid, self.fyc_id)

    def _make_move(self, date='2091-03-15', period_id=None, state='posted',
                   debit=100.0, credit=100.0):
        cr, uid = self.cr, self.uid
        period_id = period_id or self.period_2091
        move_id = self.move_model.create(cr, uid, {
            'ref': 'TEST FYC',
            'journal_id': self.journal_id,
            'period_id': period_id,
            'date': date,
        })
        for line_debit, line_credit in ((debit, 0.0), (0.0, credit)):
            # check=False: unbalanced moves must be storable
            self.line_model.create(cr, uid, {
                'name': 'TEST FYC',
                'move_id': move_id,
                'account_id': self.account_id,
                'journal_id': self.journal_id,
                'period_id': period_id,
                'date': date,
                'debit': line_debit,
                'credit': line_credit,
            }, context={}, check=False)
        # Force the exact state under test, whatever the ORM did on create
        cr.execute(
            'UPDATE account_move SET date = %s, period_id = %s, state = %s '
            'WHERE id = %s', (date, period_id, state, move_id))
        return move_id

    def _call(self, method, *args):
        try:
            return method(self.cr, self.uid, *args)
        except osv.except_osv, e:
            self.fail('except_osv raised instead of returning an action: %s'
                      % (e.value,))

    def _check(self, name):
        return self._call(getattr(self.wizard, name), self._fyc(), {})

    def _run(self):
        return self._call(self.wizard.run, [], {'active_id': self.fyc_id})

    def assertMovesAction(self, result, move_ids):
        self.assertTrue(isinstance(result, dict),
                        'Expected an action dict, got %r' % (result,))
        self.assertEqual(result.get('type'), 'ir.actions.act_window')
        self.assertEqual(result.get('res_model'), 'account.move')
        self.assertEqual(result.get('view_type'), 'form')
        self.assertEqual(result.get('view_mode'), 'tree,form')
        self.assertEqual(result.get('target'), 'current')
        self.assertTrue(result.get('name'))
        domain = result.get('domain')
        self.assertEqual(len(domain), 1)
        field, operator, ids = domain[0]
        self.assertEqual((field, operator), ('id', 'in'))
        self.assertEqual(sorted(set(ids)), sorted(move_ids))


class TestCheckInvalidPeriodMoves(FycRunCase):

    def test_date_after_year_with_period_of_the_year(self):
        # A move booked in a 2091 period but dated 2092 would be closed in the wrong year
        move_id = self._make_move(date='2092-03-01')
        self.assertMovesAction(
            self._check('_check_invalid_period_moves'), [move_id])

    def test_date_before_year_with_period_of_the_year(self):
        # A move booked in a 2091 period but dated 2090 belongs to the previous year
        move_id = self._make_move(date='2090-06-15')
        self.assertMovesAction(
            self._check('_check_invalid_period_moves'), [move_id])

    def test_date_in_year_with_period_of_another_year(self):
        # A move dated 2091 but booked in a 2092 period would be left out of the closing
        move_id = self._make_move(date='2091-03-15', period_id=self.period_2092)
        self.assertMovesAction(
            self._check('_check_invalid_period_moves'), [move_id])

    def test_all_invalid_moves_are_listed_and_valid_ones_are_not(self):
        # The user must see in a single list every move to fix, and only those
        bad_ids = [
            self._make_move(date='2092-03-01'),
            self._make_move(date='2090-06-15'),
            self._make_move(date='2091-03-15', period_id=self.period_2092),
        ]
        self._make_move()
        self.assertMovesAction(
            self._check('_check_invalid_period_moves'), bad_ids)

    def test_no_invalid_moves_returns_false(self):
        # With coherent dates and periods the closing must not be interrupted
        self._make_move()
        self.assertTrue(self._check('_check_invalid_period_moves') is False)


class TestCheckDraftMoves(FycRunCase):

    def test_draft_move_in_year(self):
        # Draft moves are ignored by the closing balances: the user must post them first
        move_id = self._make_move(state='draft')
        self._make_move()
        self.assertMovesAction(self._check('_check_draft_moves'), [move_id])

    def test_all_draft_moves_are_listed(self):
        # Every draft move of the year belongs to the same list
        move_ids = [self._make_move(state='draft'),
                    self._make_move(state='draft', date='2091-09-10')]
        self.assertMovesAction(self._check('_check_draft_moves'), move_ids)

    def test_no_draft_moves_returns_false(self):
        # Only posted moves: nothing to fix
        self._make_move()
        self.assertTrue(self._check('_check_draft_moves') is False)

    def test_draft_moves_in_closing_periods_are_ignored(self):
        # L&P, Net L&P and Closing periods hold the closing's own (draft) entries
        for period_id in (self.lp_period, self.nlp_period, self.c_period):
            self._make_move(date='2091-12-31', period_id=period_id, state='draft')
        self.assertTrue(self._check('_check_draft_moves') is False)

    def test_draft_move_in_another_year_is_ignored(self):
        # Only the fiscal year being closed is checked
        self._make_move(date='2092-03-15', period_id=self.period_2092, state='draft')
        self.assertTrue(self._check('_check_draft_moves') is False)


class TestCheckUnbalancedMoves(FycRunCase):

    def test_unbalanced_move_in_year(self):
        # An unbalanced move would make the closing entries wrong
        move_id = self._make_move(debit=100.0, credit=92.50)
        self._make_move()
        self.assertMovesAction(self._check('_check_unbalanced_moves'), [move_id])

    def test_all_unbalanced_moves_are_listed(self):
        # Every unbalanced move, in either direction, belongs to the same list
        move_ids = [self._make_move(debit=100.0, credit=92.50),
                    self._make_move(debit=50.0, credit=80.0)]
        self.assertMovesAction(self._check('_check_unbalanced_moves'), move_ids)

    def test_balanced_moves_return_false(self):
        # Balanced moves: nothing to fix
        self._make_move()
        self.assertTrue(self._check('_check_unbalanced_moves') is False)

    def test_unbalanced_draft_move_is_left_to_the_draft_check(self):
        # A draft move may legitimately be incomplete: it is not an unbalanced move
        self._make_move(state='draft', debit=100.0, credit=92.50)
        self.assertTrue(self._check('_check_unbalanced_moves') is False)

    def test_unbalanced_moves_in_closing_periods_are_ignored(self):
        # The closing periods stay out of the balance check
        for period_id in (self.lp_period, self.nlp_period, self.c_period):
            self._make_move(date='2091-12-31', period_id=period_id,
                            debit=100.0, credit=92.50)
        self.assertTrue(self._check('_check_unbalanced_moves') is False)


class TestRunWithChecks(FycRunCase):

    def setUp(self):
        super(TestRunWithChecks, self).setUp()
        # Bring the closing to 'draft' through its workflow, so that a 'run'
        # signal wrongly sent by the wizard would really change the state.
        wf_service = netsvc.LocalService('workflow')
        wf_service.trg_validate(self.uid, FYC_MODEL, self.fyc_id, 'draft', self.cr)
        assert self._fyc().state == 'draft'
        self._configure()

        self.created = []
        self.removed = []

        def fake_create_closing_move(cr, uid, operation, fyc, context):
            self.created.append(operation)
            return False

        def fake_create_opening_move(cr, uid, operation, fyc, context):
            self.created.append(operation)
            return False

        def fake_remove_move(cr, uid, operation, fyc, context):
            self.removed.append(operation)
            return False

        # The model instance is shared by the registry: always restore it
        fakes = {
            'create_closing_move': fake_create_closing_move,
            'create_opening_move': fake_create_opening_move,
            'remove_move': fake_remove_move,
        }
        for name, fake in fakes.items():
            setattr(self.wizard, name, fake)
            self.addCleanup(delattr, self.wizard, name)

    def test_run_returns_invalid_period_action(self):
        # The "Run" button must land the user on the moves with a wrong period
        move_id = self._make_move(date='2092-03-01')
        self.assertMovesAction(self._run(), [move_id])

    def test_run_returns_draft_action(self):
        # The "Run" button must land the user on the draft moves
        move_id = self._make_move(state='draft')
        self.assertMovesAction(self._run(), [move_id])

    def test_run_returns_unbalanced_action(self):
        # The "Run" button must land the user on the unbalanced moves
        move_id = self._make_move(debit=100.0, credit=92.50)
        self.assertMovesAction(self._run(), [move_id])

    def test_invalid_period_check_comes_before_draft_check(self):
        # Check order is unchanged: periods first
        move_id = self._make_move(date='2092-03-01')
        self._make_move(state='draft')
        self.assertMovesAction(self._run(), [move_id])

    def test_draft_check_comes_before_unbalanced_check(self):
        # Check order is unchanged: drafts before balance
        move_id = self._make_move(state='draft')
        self._make_move(debit=100.0, credit=92.50)
        self.assertMovesAction(self._run(), [move_id])

    def test_disabled_invalid_period_check_gives_no_action(self):
        # A check switched off by the user is skipped: the next one answers
        self._configure(check_invalid_period_moves=False)
        self._make_move(date='2092-03-01')
        draft_id = self._make_move(state='draft')
        self.assertMovesAction(self._run(), [draft_id])

    def test_disabled_draft_check_gives_no_action(self):
        # A check switched off by the user is skipped: the next one answers
        self._configure(check_draft_moves=False)
        self._make_move(state='draft')
        unbalanced_id = self._make_move(debit=100.0, credit=92.50)
        self.assertMovesAction(self._run(), [unbalanced_id])

    def test_disabled_unbalanced_check_gives_no_action(self):
        # With the last check off an unbalanced move does not stop the closing
        self._configure(check_unbalanced_moves=False, create_loss_and_profit=True)
        self._make_move(debit=100.0, credit=92.50)
        result = self._run()
        self.assertEqual(result, {'type': 'ir.actions.act_window_close'})
        self.assertEqual(self.created, ['loss_and_profit'])

    def test_problems_prevent_move_creation(self):
        # No closing entry may be generated while there are moves to fix
        self._configure(create_loss_and_profit=True)
        move_id = self._make_move(state='draft')
        self.assertMovesAction(self._run(), [move_id])
        self.assertEqual(self.created, [])
        self.assertFalse(self._fyc().loss_and_profit_move_id)

    def test_problems_prevent_move_removal(self):
        # Entries already generated must not be deleted while there are moves to fix
        existing_id = self._make_move(date='2091-12-31', period_id=self.lp_period)
        self._configure(loss_and_profit_move_id=existing_id)
        move_id = self._make_move(state='draft')
        self.assertMovesAction(self._run(), [move_id])
        self.assertEqual(self.removed, [])
        self.assertEqual(self._fyc().loss_and_profit_move_id.id, existing_id)

    def test_problems_leave_state_unchanged(self):
        # The closing must not advance to "in progress" if it was stopped by a check
        self._configure(create_loss_and_profit=True)
        move_id = self._make_move(debit=100.0, credit=92.50)
        self.assertMovesAction(self._run(), [move_id])
        self.assertEqual(self._fyc().state, 'draft')

    def test_no_problems_runs_the_closing(self):
        # Control case: with clean moves the entries are created and the workflow advances
        self._configure(create_loss_and_profit=True)
        self._make_move()
        result = self._run()
        self.assertEqual(result, {'type': 'ir.actions.act_window_close'})
        self.assertEqual(self.created, ['loss_and_profit'])
        self.assertEqual(self._fyc().state, 'in_progress')


# vim:expandtab:smartindent:tabstop=4:softtabstop=4:shiftwidth=4:
