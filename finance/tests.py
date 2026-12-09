from django.test import TestCase
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from django.utils.timezone import make_aware
from decimal import Decimal
from datetime import datetime

from finance.models import (
    Asset, CashAsset, DebitCardAsset, DepositAsset, 
    CreditCardAsset, BrokerageAsset, EWalletAsset, Transaction, 
    AssetType, TransactionType, WasteCategory, RefillCategory, BrokerageAccountType,
    BankAsset, BankInvestment, SavingAccount, InvitationCode, Bank, CommissionType,
    Provider, RecentAsset, RECENT_ASSETS_LIMIT,
)
from finance.currency import CurrencyConverter
from finance.exchange_rate import ExchangeRateService


class UserModelTest(TestCase):
    def test_create_user(self):
        user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.assertEqual(user.username, 'testuser')
        self.assertEqual(user.email, 'test@example.com')
        self.assertTrue(user.check_password('testpass123'))


class AssetModelTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )

    def test_create_cash_asset(self):
        asset = CashAsset.objects.create(
            user=self.user,
            name='Wallet Cash',
            type=AssetType.CASH,
            currency='RUB',
            location='Wallet'
        )
        self.assertEqual(asset.name, 'Wallet Cash')
        self.assertEqual(asset.type, AssetType.CASH)
        self.assertEqual(asset.location, 'Wallet')
        self.assertTrue(asset.is_active)
        self.assertEqual(asset.balance, Decimal('0'))

    def test_create_cash_asset_with_initial_balance(self):
        asset = CashAsset.objects.create(
            user=self.user,
            name='Wallet Cash',
            type=AssetType.CASH,
            currency='RUB',
            location='Wallet'
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=asset,
            date=timezone.now()
        )
        self.assertEqual(asset.balance, Decimal('5000.00'))

    def test_create_bank_card_asset(self):
        bank = Bank.objects.create(name='Sberbank')
        asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Sberbank Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
            bank=bank,
            last_4_digits='1234'
        )
        self.assertEqual(asset.bank_name, 'Sberbank')
        self.assertEqual(asset.last_4_digits, '1234')

    def test_create_deposit_asset(self):
        asset = DepositAsset.objects.create(
            user=self.user,
            name='Savings Deposit',
            type=AssetType.DEPOSIT,
            currency='RUB',
            interest_rate=Decimal('4.5'),
            term_months=12,
            renewal_date='2027-01-01',
            is_capitalized=True
        )
        self.assertEqual(asset.interest_rate, Decimal('4.5'))
        self.assertEqual(asset.term_months, 12)

    def test_create_credit_card_asset(self):
        asset = CreditCardAsset.objects.create(
            user=self.user,
            name='Credit Card',
            type=AssetType.CREDIT_CARD,
            currency='RUB',
            credit_limit=Decimal('100000.00'),
            grace_period_days=25,
            last_4_digits='5678',
            billing_day=1
        )
        self.assertEqual(asset.credit_limit, Decimal('100000.00'))
        self.assertEqual(asset.balance, Decimal('0'))

    def test_create_brokerage_asset(self):
        asset = BrokerageAsset.objects.create(
            user=self.user,
            name='Tinkoff Invest',
            type=AssetType.BROKERAGE,
            currency='RUB',
            broker_name='Tinkoff',
            account_number='123456789',
            brokerage_account_type=BrokerageAccountType.BROKERAGE
        )
        self.assertEqual(asset.broker_name, 'Tinkoff')
        self.assertEqual(asset.brokerage_account_type, BrokerageAccountType.BROKERAGE)

    def test_user_asset_relation(self):
        CashAsset.objects.create(
            user=self.user,
            name='Cash',
            type=AssetType.CASH,
        )
        DebitCardAsset.objects.create(
            user=self.user,
            name='Card',
            type=AssetType.DEBIT_CARD,
        )
        self.assertEqual(CashAsset.objects.filter(user=self.user).count(), 1)
        self.assertEqual(DebitCardAsset.objects.filter(user=self.user).count(), 1)

    def test_asset_str_representation(self):
        asset = CashAsset.objects.create(
            user=self.user,
            name='Test Cash',
            type=AssetType.CASH,
        )
        self.assertEqual(str(asset), 'Cash: Test Cash')


class TransactionModelTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Sberbank Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_create_refill_transaction(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='Salary',
            date=timezone.now()
        )
        self.assertEqual(transaction.type, TransactionType.REFILL)
        self.assertEqual(transaction.to_asset, self.asset)
        self.assertIsNone(transaction.from_asset)

    def test_create_waste_transaction(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('1500.00'),
            currency='RUB',
            from_asset=self.asset,
            category='Food',
            date=timezone.now()
        )
        self.assertEqual(transaction.type, TransactionType.WASTE)
        self.assertEqual(transaction.from_asset, self.asset)
        self.assertIsNone(transaction.to_asset)

    def test_create_transfer_transaction(self):
        to_asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Tinkoff Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            to_asset=to_asset,
            category='Transfer',
            date=timezone.now()
        )
        self.assertEqual(transaction.type, TransactionType.TRANSFER)
        self.assertEqual(transaction.from_asset, self.asset)
        self.assertEqual(transaction.to_asset, to_asset)

    def test_transaction_str_representation(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        self.assertIn('1000.00', str(transaction))
        self.assertIn('RUB', str(transaction))

    def test_user_transaction_relation(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            to_asset=self.asset,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('500.00'),
            from_asset=self.asset,
            date=timezone.now()
        )
        self.assertEqual(self.user.transactions.count(), 2)

    def test_asset_incoming_transactions(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            to_asset=self.asset,
            date=timezone.now()
        )
        self.assertEqual(self.asset.incoming_transactions.count(), 1)

    def test_asset_outgoing_transactions(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('1000.00'),
            from_asset=self.asset,
            date=timezone.now()
        )
        self.assertEqual(self.asset.outgoing_transactions.count(), 1)


class ExchangeRateServiceTest(TestCase):
    def test_same_currency_returns_one(self):
        result = ExchangeRateService.get_rate('RUB', 'RUB')
        self.assertEqual(result, Decimal('1'))

    def test_same_currency_with_date(self):
        from datetime import date
        result = ExchangeRateService.get_rate('RUB', 'RUB', date(2025, 1, 1))
        self.assertEqual(result, Decimal('1'))


class TransactionExchangeRateTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset_rub = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        self.asset_eur = DebitCardAsset.objects.create(
            user=self.user,
            name='EUR Card',
            type=AssetType.DEBIT_CARD,
            currency='EUR',
        )

    def test_transaction_with_default_rate(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        self.assertEqual(transaction.to_asset_rate, Decimal('1'))

    def test_transaction_with_custom_from_asset_rate(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('95.5'),
            date=timezone.now()
        )
        self.assertEqual(transaction.from_asset_rate, Decimal('95.5'))

    def test_transaction_with_custom_to_asset_rate(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='EUR',
            to_asset=self.asset_eur,
            to_asset_rate=Decimal('88.5'),
            date=timezone.now()
        )
        self.assertEqual(transaction.to_asset_rate, Decimal('88.5'))

    def test_transfer_with_different_currencies(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('90.0'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        self.assertEqual(transaction.from_asset_rate, Decimal('90.0'))
        self.assertEqual(transaction.to_asset_rate, Decimal('1'))


class AssetBalanceWithExchangeRateTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset_rub = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_refill_with_same_currency_uses_rate_one(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        self.assertEqual(self.asset_rub.balance, Decimal('1000.00'))

    def test_refill_with_custom_rate_applies_division(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('100.00'),
            currency='USD',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.011'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 9090.91, places=2)

    def test_waste_with_custom_rate_applies_division(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='USD',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('0.011'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 5454.55, places=2)

    def test_transfer_between_different_currencies(self):
        asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=asset_usd,
            to_asset_rate=Decimal('0.011'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 9900.00, places=2)
        self.assertAlmostEqual(float(asset_usd.balance), 9090.91, places=2)

    def test_transfer_rub_to_yuan_with_exchange_rate(self):
        asset_cny = DebitCardAsset.objects.create(
            user=self.user,
            name='CNY Card',
            type=AssetType.DEBIT_CARD,
            currency='CNY',
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('1200.00'),
            currency='RUB',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('100.00'),
            currency='CNY',
            to_asset=asset_cny,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1200.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('12'),
            to_asset=asset_cny,
            to_asset_rate=Decimal('12'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 0.00, places=2)
        self.assertAlmostEqual(float(asset_cny.balance), 200.00, places=2)


class TransferWithSmallConversionRateTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset_rub = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        self.asset_eur = DebitCardAsset.objects.create(
            user=self.user,
            name='EUR Card',
            type=AssetType.DEBIT_CARD,
            currency='EUR',
        )
        self.asset_gbp = DebitCardAsset.objects.create(
            user=self.user,
            name='GBP Card',
            type=AssetType.DEBIT_CARD,
            currency='GBP',
        )
        self.asset_cny = DebitCardAsset.objects.create(
            user=self.user,
            name='CNY Card',
            type=AssetType.DEBIT_CARD,
            currency='CNY',
        )
        self.asset_jpy = DebitCardAsset.objects.create(
            user=self.user,
            name='JPY Card',
            type=AssetType.DEBIT_CARD,
            currency='JPY',
        )

    def _set_initial_balance(self, asset, amount, currency='RUB'):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=amount,
            currency=currency,
            to_asset=asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

    def test_transfer_usd_to_rub_with_small_rate_00823(self):
        self._set_initial_balance(self.asset_usd, Decimal('1000.00'), 'USD')
        self.assertEqual(self.asset_usd.balance, Decimal('1000.00'))
        self.assertEqual(self.asset_rub.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 900.00, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 1215.07, places=2)

    def test_transfer_rub_to_usd_with_small_rate_00823(self):
        self._set_initial_balance(self.asset_rub, Decimal('10000.00'), 'RUB')
        self.assertEqual(self.asset_rub.balance, Decimal('10000.00'))
        self.assertEqual(self.asset_usd.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 9000.00, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 12150.67, places=2)

    def test_transfer_eur_to_rub_with_rate_009(self):
        self._set_initial_balance(self.asset_eur, Decimal('500.00'), 'EUR')
        self.assertEqual(self.asset_eur.balance, Decimal('500.00'))
        self.assertEqual(self.asset_rub.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='EUR',
            from_asset=self.asset_eur,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.009'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_eur.balance), 400.00, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 11111.11, places=2)

    def test_transfer_rub_to_jpy_with_very_small_rate_00066(self):
        self._set_initial_balance(self.asset_rub, Decimal('50000.00'), 'RUB')
        self.assertEqual(self.asset_rub.balance, Decimal('50000.00'))
        self.assertEqual(self.asset_jpy.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('10000.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_jpy,
            to_asset_rate=Decimal('0.0066'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 40000.00, places=2)
        self.assertAlmostEqual(float(self.asset_jpy.balance), 1515151.52, places=2)

    def test_transfer_usd_to_eur_with_both_small_rates(self):
        self._set_initial_balance(self.asset_usd, Decimal('1000.00'), 'USD')
        self.assertEqual(self.asset_usd.balance, Decimal('1000.00'))
        self.assertEqual(self.asset_eur.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_eur,
            to_asset_rate=Decimal('0.92'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 900.00, places=2)
        self.assertAlmostEqual(float(self.asset_eur.balance), 108.70, places=2)

    def test_multiple_transfers_with_small_rates_accumulate_correctly(self):
        self._set_initial_balance(self.asset_usd, Decimal('5000.00'), 'USD')
        self.assertEqual(self.asset_usd.balance, Decimal('5000.00'))
        self.assertEqual(self.asset_rub.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('200.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 4700.00, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 3645.20, places=2)

    def test_transfer_between_cny_and_usd_with_small_rate(self):
        self._set_initial_balance(self.asset_cny, Decimal('10000.00'), 'CNY')
        self.assertEqual(self.asset_cny.balance, Decimal('10000.00'))
        self.assertEqual(self.asset_usd.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='CNY',
            from_asset=self.asset_cny,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('7.25'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_cny.balance), 9000.00, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 137.93, places=2)

    def test_transfer_with_rate_one_and_small_rate(self):
        self._set_initial_balance(self.asset_rub, Decimal('5000.00'), 'RUB')
        self._set_initial_balance(self.asset_usd, Decimal('100.00'), 'USD')
        self.assertEqual(self.asset_rub.balance, Decimal('5000.00'))
        self.assertEqual(self.asset_usd.balance, Decimal('100.00'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('0.0823'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 3784.93, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 200.00, places=2)

    def test_transfer_gbp_to_rub_with_small_rate_0075(self):
        self._set_initial_balance(self.asset_gbp, Decimal('1000.00'), 'GBP')
        self.assertEqual(self.asset_gbp.balance, Decimal('1000.00'))
        self.assertEqual(self.asset_rub.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('50.00'),
            currency='GBP',
            from_asset=self.asset_gbp,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.0075'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_gbp.balance), 950.00, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 6666.67, places=2)

    def test_transfer_rub_to_usd_with_typical_rate_00823_no_initial_balance(self):
        asset_rub_new = DebitCardAsset.objects.create(
            user=self.user,
            name='New RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        asset_usd_new = DebitCardAsset.objects.create(
            user=self.user,
            name='New USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        self._set_initial_balance(asset_rub_new, Decimal('10000.00'), 'RUB')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('8230.00'),
            currency='RUB',
            from_asset=asset_rub_new,
            from_asset_rate=Decimal('1'),
            to_asset=asset_usd_new,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(asset_rub_new.balance), 1770.00, places=2)
        self.assertAlmostEqual(float(asset_usd_new.balance), 100000.00, places=2)

    def test_refill_with_small_rate_and_transfer(self):
        self._set_initial_balance(self.asset_usd, Decimal('500.00'), 'USD')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('100.00'),
            currency='RUB',
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 1715.07, places=2)

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 1615.07, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 1215.07, places=2)


class TransferWithDifferentAssetTypesAndCurrenciesTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.cash_rub = CashAsset.objects.create(
            user=self.user,
            name='RUB Cash',
            type=AssetType.CASH,
            currency='RUB',
            location='Wallet'
        )
        self.card_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        self.wallet_eur = EWalletAsset.objects.create(
            user=self.user,
            name='EUR Wallet',
            type=AssetType.E_WALLET,
            currency='EUR',
            provider=Provider.objects.create(name='TestProvider')
        )
        self.deposit_rub = DepositAsset.objects.create(
            user=self.user,
            name='RUB Deposit',
            type=AssetType.DEPOSIT,
            currency='RUB',
            interest_rate=Decimal('5.0'),
            term_months=12,
            renewal_date='2027-01-01',
        )

    def _set_initial_balance(self, asset, amount, currency='RUB'):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=amount,
            currency=currency,
            to_asset=asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

    def test_transfer_cash_to_card_different_currencies(self):
        self._set_initial_balance(self.cash_rub, Decimal('10000.00'), 'RUB')
        self.assertEqual(self.cash_rub.balance, Decimal('10000.00'))
        self.assertEqual(self.card_usd.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('5000.00'),
            currency='RUB',
            from_asset=self.cash_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.card_usd,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.cash_rub.balance), 5000.00, places=2)
        self.assertAlmostEqual(float(self.card_usd.balance), 60753.34, places=2)

    def test_transfer_card_to_wallet_different_currencies(self):
        self._set_initial_balance(self.card_usd, Decimal('500.00'), 'USD')
        self.assertEqual(self.card_usd.balance, Decimal('500.00'))
        self.assertEqual(self.wallet_eur.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.card_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.wallet_eur,
            to_asset_rate=Decimal('0.92'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.card_usd.balance), 400.00, places=2)
        self.assertAlmostEqual(float(self.wallet_eur.balance), 108.70, places=2)

    def test_transfer_wallet_to_deposit_same_currency(self):
        self._set_initial_balance(self.wallet_eur, Decimal('1000.00'), 'EUR')
        self.assertEqual(self.wallet_eur.balance, Decimal('1000.00'))
        self.assertEqual(self.deposit_rub.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='EUR',
            from_asset=self.wallet_eur,
            from_asset_rate=Decimal('1'),
            to_asset=self.deposit_rub,
            to_asset_rate=Decimal('0.009'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.wallet_eur.balance), 900.00, places=2)
        self.assertAlmostEqual(float(self.deposit_rub.balance), 11111.11, places=2)


class TransactionDecimalPrecisionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset_rub = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )

    def test_transfer_with_four_decimal_rate_precision(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('123.45'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 9876.55, places=2)
        expected_usd = Decimal('123.45') / Decimal('0.0823')
        self.assertAlmostEqual(float(self.asset_usd.balance), float(expected_usd), places=2)

    def test_transfer_with_extremely_small_rate(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('1000.00'),
            currency='USD',
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('10.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.001'),
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 990.00, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 10000.00, places=2)

    def test_balance_calculation_with_many_decimal_places(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

        for i in range(5):
            Transaction.objects.create(
                user=self.user,
                type=TransactionType.TRANSFER,
                amount=Decimal('100.00'),
                currency='RUB',
                from_asset=self.asset_rub,
                from_asset_rate=Decimal('1'),
                to_asset=self.asset_usd,
                to_asset_rate=Decimal('0.0823'),
                date=timezone.now()
            )
        self.assertAlmostEqual(float(self.asset_rub.balance), 9500.00, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 6075.33, places=2)


class AssetBalanceCalculationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Sberbank Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def _set_initial_balance(self, amount):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=amount,
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )

    def test_balance_with_only_refill(self):
        self._set_initial_balance(Decimal('10000.00'))
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('15000.00'))

    def test_balance_with_only_waste(self):
        self._set_initial_balance(Decimal('10000.00'))
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            date=timezone.now()
        )
        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('7000.00'))

    def test_balance_with_refill_and_waste(self):
        self._set_initial_balance(Decimal('10000.00'))
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            date=timezone.now()
        )
        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('17000.00'))

    def test_balance_with_currency_conversion(self):
        self._set_initial_balance(Decimal('10000.00'))
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='USD',
            to_asset=self.asset,
            to_asset_rate=Decimal('0.01'),
            date=timezone.now()
        )
        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('110000.00'))

    def test_balance_empty_asset(self):
        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('0'))

    def test_balance_at_specific_time(self):
        from datetime import timedelta
        now = timezone.now()
        past = now - timedelta(days=2)
        future = now + timedelta(days=1)

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=past
        )

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=past
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('2000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=future
        )

        balance_at_past = self.asset.calculate_balance(at_time=past)
        self.assertEqual(balance_at_past, Decimal('11000.00'))

        balance_at_now = self.asset.calculate_balance(at_time=now)
        self.assertEqual(balance_at_now, Decimal('11000.00'))

        balance_at_future = self.asset.calculate_balance(at_time=future)
        self.assertEqual(balance_at_future, Decimal('13000.00'))

    def test_balance_with_transfer(self):
        to_asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Tinkoff Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self._set_initial_balance(Decimal('10000.00'))
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('5000.00'),
            currency='RUB',
            from_asset=self.asset,
            to_asset=to_asset,
            date=timezone.now()
        )
        calculated_from = self.asset.calculate_balance()
        self.assertEqual(calculated_from, Decimal('5000.00'))

    def test_balance_ignores_other_assets(self):
        other_asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self._set_initial_balance(Decimal('10000.00'))
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=other_asset,
            date=timezone.now()
        )
        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('10000.00'))

    def test_balance_counts_all_transactions(self):
        from datetime import timedelta
        now = timezone.now()
        
        self._set_initial_balance(Decimal('10000.00'))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('5000.00'),
            currency='RUB',
            from_asset=self.asset,
            date=now - timedelta(days=3)
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('3000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=now - timedelta(days=2)
        )

        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('8000.00'))


class AssetChangingBalanceTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Sberbank Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_balance_property_returns_calculated_balance(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('15000.00'))

    def test_changing_balance_transaction_increases_balance(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('5000.00'))

    def test_changing_balance_transaction_decreases_balance(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('-3000.00'))

    def test_changing_balance_excluded_from_summary(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('2000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        non_changing = Transaction.objects.filter(
            user=self.user
        ).exclude(type=TransactionType.CHANGING_BALANCE)
        self.assertEqual(non_changing.count(), 1)

    def test_balance_calculation_includes_changing_balance_transactions(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('2000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        calculated = self.asset.calculate_balance()
        self.assertEqual(calculated, Decimal('7000.00'))


class TransactionCategoryTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Test Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_create_waste_transaction_with_category(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('500.00'),
            currency='RUB',
            from_asset=self.asset,
            category=WasteCategory.PRODUCTS,
            date=timezone.now()
        )
        self.assertEqual(transaction.category, WasteCategory.PRODUCTS)
        self.assertEqual(transaction.get_category_display(), 'Products')

    def test_create_waste_transaction_with_all_categories(self):
        categories = [
            WasteCategory.PRODUCTS,
            WasteCategory.CAFE_AND_RESTAURANTS,
            WasteCategory.TRANSPORT,
            WasteCategory.HCS,
            WasteCategory.LEISURE,
            WasteCategory.CLOTHING_AND_SHOES,
            WasteCategory.SPORT,
            WasteCategory.HEALTH_AND_BEAUTY,
            WasteCategory.SUBSCRIPTIONS,
            WasteCategory.TAXES_AND_PENALTIES,
            WasteCategory.LEARNING,
            WasteCategory.GIFTS,
            WasteCategory.TECHNIQUE,
            WasteCategory.TRAVELING,
            WasteCategory.REALTY,
            WasteCategory.OTHER,
        ]
        for category in categories:
            transaction = Transaction.objects.create(
                user=self.user,
                type=TransactionType.WASTE,
                amount=Decimal('100.00'),
                currency='RUB',
                from_asset=self.asset,
                category=category,
                date=timezone.now()
            )
            self.assertEqual(transaction.category, category)

    def test_create_refill_transaction_with_category(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category=RefillCategory.SALARY,
            date=timezone.now()
        )
        self.assertEqual(transaction.category, RefillCategory.SALARY)
        self.assertEqual(transaction.get_category_display(), 'Salary')

    def test_create_refill_transaction_with_all_categories(self):
        categories = [
            RefillCategory.SALARY,
            RefillCategory.BONUS,
            RefillCategory.CASHBACK,
            RefillCategory.SALE,
            RefillCategory.INVESTMENT,
            RefillCategory.OTHER,
        ]
        for category in categories:
            transaction = Transaction.objects.create(
                user=self.user,
                type=TransactionType.REFILL,
                amount=Decimal('1000.00'),
                currency='RUB',
                to_asset=self.asset,
                category=category,
                date=timezone.now()
            )
            self.assertEqual(transaction.category, category)

    def test_transaction_without_category(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            date=timezone.now()
        )
        self.assertEqual(transaction.category, '')

    def test_waste_category_display(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('200.00'),
            currency='RUB',
            from_asset=self.asset,
            category=WasteCategory.CAFE_AND_RESTAURANTS,
            date=timezone.now()
        )
        self.assertEqual(transaction.get_category_display(), 'Cafe and restaurants')

    def test_refill_category_display(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('3000.00'),
            currency='RUB',
            to_asset=self.asset,
            category=RefillCategory.CASHBACK,
            date=timezone.now()
        )
        self.assertEqual(transaction.get_category_display(), 'Cashback')


class TransactionDateTimeTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Test Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_transaction_datetime_stores_time(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        test_time = datetime(2026, 2, 21, 15, 30, 0)
        test_datetime = make_aware(test_time)
        
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('500.00'),
            currency='RUB',
            from_asset=self.asset,
            date=test_datetime
        )
        
        transaction.refresh_from_db()
        self.assertIsNotNone(transaction.date)
        self.assertEqual(transaction.date.minute, 30)

    def test_transaction_datetime_with_different_minutes(self):
        
        minutes = [0, 15, 30, 45, 59]
        
        for minute in minutes:
            test_time = datetime(2026, 2, 21, 15, minute, 0)
            test_datetime = make_aware(test_time)
            
            transaction = Transaction.objects.create(
                user=self.user,
                type=TransactionType.REFILL,
                amount=Decimal('100.00'),
                currency='RUB',
                to_asset=self.asset,
                date=test_datetime
            )
            
            transaction.refresh_from_db()
            self.assertEqual(transaction.date.minute, minute, f"Minute mismatch for minute {minute}")


class BankAssetTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')

    def test_card_asset_inherits_bank_name(self):
        bank = Bank.objects.create(name='Sberbank')
        asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Sberbank Card',
            type=AssetType.DEBIT_CARD,
            bank=bank,
            last_4_digits='1234'
        )
        self.assertEqual(asset.bank_name, 'Sberbank')
        self.assertIsInstance(asset, BankAsset)

    def test_credit_card_inherits_bank_name(self):
        bank = Bank.objects.create(name='Tinkoff')
        asset = CreditCardAsset.objects.create(
            user=self.user,
            name='Tinkoff Credit',
            type=AssetType.CREDIT_CARD,
            bank=bank,
            credit_limit=Decimal('100000.00')
        )
        self.assertEqual(asset.bank_name, 'Tinkoff')
        self.assertIsInstance(asset, BankAsset)

    def test_bank_asset_is_abstract(self):
        self.assertTrue(BankAsset._meta.abstract)


class BankInvestmentTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')

    def test_deposit_asset_inherits_interest_rate(self):
        asset = DepositAsset.objects.create(
            user=self.user,
            name='Savings Deposit',
            type=AssetType.DEPOSIT,
            interest_rate=Decimal('4.5')
        )
        self.assertEqual(asset.interest_rate, Decimal('4.5'))
        self.assertIsInstance(asset, BankInvestment)

    def test_bank_investment_is_abstract(self):
        self.assertTrue(BankInvestment._meta.abstract)


class SavingAccountTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')

    def test_create_saving_account(self):
        asset = SavingAccount.objects.create(
            user=self.user,
            name='Emergency Fund',
            type=AssetType.SAVING_ACCOUNT,
            interest_rate=Decimal('5.5'),
            currency='RUB'
        )
        self.assertEqual(asset.name, 'Emergency Fund')
        self.assertEqual(asset.interest_rate, Decimal('5.5'))
        self.assertEqual(asset.type, AssetType.SAVING_ACCOUNT)
        self.assertIsInstance(asset, BankInvestment)

    def test_saving_account_inherits_from_asset(self):
        asset = SavingAccount.objects.create(
            user=self.user,
            name='Savings',
            type=AssetType.SAVING_ACCOUNT
        )
        self.assertIsInstance(asset, Asset)
        self.assertIsInstance(asset, BankInvestment)

    def test_saving_account_has_interest_rate(self):
        asset = SavingAccount.objects.create(
            user=self.user,
            name='Test Savings',
            type=AssetType.SAVING_ACCOUNT,
            interest_rate=Decimal('3.25')
        )
        self.assertEqual(asset.interest_rate, Decimal('3.25'))

    def test_saving_account_balance_from_transactions(self):
        asset = SavingAccount.objects.create(
            user=self.user,
            name='Test Savings',
            type=AssetType.SAVING_ACCOUNT,
            interest_rate=Decimal('3.0')
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=asset,
            date=timezone.now()
        )
        self.assertEqual(asset.balance, Decimal('10000.00'))


class EWalletAssetTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.provider = Provider.objects.create(name='Yandex')

    def test_create_e_wallet_asset(self):
        asset = EWalletAsset.objects.create(
            user=self.user,
            name='Yandex Money',
            type=AssetType.E_WALLET,
            currency='RUB',
            provider=self.provider
        )
        self.assertEqual(asset.name, 'Yandex Money')
        self.assertEqual(asset.type, AssetType.E_WALLET)
        self.assertEqual(asset.provider_name, 'Yandex')
        self.assertTrue(asset.is_active)
        self.assertEqual(asset.balance, Decimal('0'))

    def test_e_wallet_inherits_from_asset(self):
        asset = EWalletAsset.objects.create(
            user=self.user,
            name='Qiwi Wallet',
            type=AssetType.E_WALLET,
        )
        self.assertIsInstance(asset, Asset)

    def test_e_wallet_with_initial_balance(self):
        provider = Provider.objects.create(name='Webmoney')
        asset = EWalletAsset.objects.create(
            user=self.user,
            name='Webmoney',
            type=AssetType.E_WALLET,
            currency='RUB',
            provider=provider
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=asset,
            date=timezone.now()
        )
        self.assertEqual(asset.balance, Decimal('10000.00'))

    def test_e_wallet_str_representation(self):
        asset = EWalletAsset.objects.create(
            user=self.user,
            name='Test Wallet',
            type=AssetType.E_WALLET,
        )
        self.assertEqual(str(asset), 'E-Wallet: Test Wallet')

    def test_e_wallet_transactions(self):
        asset = EWalletAsset.objects.create(
            user=self.user,
            name='Test Wallet',
            type=AssetType.E_WALLET,
            currency='RUB'
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=asset,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('2000.00'),
            currency='RUB',
            from_asset=asset,
            date=timezone.now()
        )
        self.assertEqual(asset.incoming_transactions.count(), 1)
        self.assertEqual(asset.outgoing_transactions.count(), 1)
        self.assertEqual(asset.balance, Decimal('3000.00'))

    def test_user_e_wallet_relation(self):
        EWalletAsset.objects.create(
            user=self.user,
            name='Wallet 1',
            type=AssetType.E_WALLET,
        )
        EWalletAsset.objects.create(
            user=self.user,
            name='Wallet 2',
            type=AssetType.E_WALLET,
        )
        self.assertEqual(EWalletAsset.objects.filter(user=self.user).count(), 2)


class TransactionCommissionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Sberbank Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_transaction_with_default_commission(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('0'),
            date=timezone.now()
        )
        self.assertEqual(transaction.commission_rate, Decimal('0'))

    def test_transaction_with_custom_commission(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('0.02'),
            date=timezone.now()
        )
        self.assertEqual(transaction.commission_rate, Decimal('0.02'))

    def test_transaction_default_commission_type_is_percent(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('0.02'),
            date=timezone.now()
        )
        self.assertEqual(transaction.commission_type, CommissionType.PERCENT)

    def test_transaction_with_absolute_commission_type(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('10.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertEqual(transaction.commission_type, CommissionType.ABSOLUTE)

    def test_commission_amount_for_percent_type(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('5'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertEqual(transaction.commission_amount, Decimal('5.00'))

    def test_commission_amount_for_absolute_type(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('15.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertEqual(transaction.commission_amount, Decimal('15.00'))

    def test_commission_amount_zero_rate(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('0'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertEqual(transaction.commission_amount, Decimal('0'))




class AssetBalanceWithCommissionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Sberbank Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_waste_with_no_commission(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('0'),
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('900.00'))

    def test_waste_with_commission_deducted_additionally(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('1'),
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('899.00'))

    def test_transfer_with_commission(self):
        asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            from_asset_rate=Decimal('1'),
            to_asset=asset_usd,
            to_asset_rate=Decimal('0.01'),
            commission_rate=Decimal('1'),
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('9899.00'))
        self.assertEqual(asset_usd.balance, Decimal('10000.00'))

    def test_waste_with_absolute_commission_type(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('895.00'))

    def test_transfer_with_absolute_commission(self):
        asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('10000.00'),
            currency='RUB',
            to_asset=self.asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            from_asset_rate=Decimal('1'),
            to_asset=asset_usd,
            to_asset_rate=Decimal('0.01'),
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertEqual(self.asset.balance, Decimal('9895.00'))
        self.assertEqual(asset_usd.balance, Decimal('10000.00'))


class TransferCommissionCrossCurrencyTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset_rub = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        self.asset_eur = DebitCardAsset.objects.create(
            user=self.user,
            name='EUR Card',
            type=AssetType.DEBIT_CARD,
            currency='EUR',
        )

    def _set_initial_balance(self, asset, amount, currency='RUB'):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=amount,
            currency=currency,
            to_asset=asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

    def test_transfer_rub_to_usd_with_percent_commission(self):
        self._set_initial_balance(self.asset_rub, Decimal('10000.00'), 'RUB')
        self.assertEqual(self.asset_rub.balance, Decimal('10000.00'))
        self.assertEqual(self.asset_usd.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('2'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 8980.00, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 12150.67, places=2)

    def test_transfer_rub_to_usd_with_absolute_commission(self):
        self._set_initial_balance(self.asset_rub, Decimal('10000.00'), 'RUB')
        self.assertEqual(self.asset_rub.balance, Decimal('10000.00'))
        self.assertEqual(self.asset_usd.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 8995.00, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 12150.67, places=2)

    def test_transfer_usd_to_eur_with_percent_commission(self):
        self._set_initial_balance(self.asset_usd, Decimal('1000.00'), 'USD')
        self.assertEqual(self.asset_usd.balance, Decimal('1000.00'))
        self.assertEqual(self.asset_eur.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_eur,
            to_asset_rate=Decimal('0.92'),
            commission_rate=Decimal('1.5'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 898.50, places=2)
        self.assertAlmostEqual(float(self.asset_eur.balance), 108.70, places=2)

    def test_transfer_usd_to_eur_with_absolute_commission(self):
        self._set_initial_balance(self.asset_usd, Decimal('1000.00'), 'USD')
        self.assertEqual(self.asset_usd.balance, Decimal('1000.00'))
        self.assertEqual(self.asset_eur.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_eur,
            to_asset_rate=Decimal('0.92'),
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 895.00, places=2)
        self.assertAlmostEqual(float(self.asset_eur.balance), 108.70, places=2)

    def test_transfer_eur_to_rub_with_percent_commission_small_rate(self):
        self._set_initial_balance(self.asset_eur, Decimal('500.00'), 'EUR')
        self.assertEqual(self.asset_eur.balance, Decimal('500.00'))
        self.assertEqual(self.asset_rub.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='EUR',
            from_asset=self.asset_eur,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.009'),
            commission_rate=Decimal('3'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_eur.balance), 397.00, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 11111.11, places=2)

    def test_transfer_eur_to_rub_with_absolute_commission_small_rate(self):
        self._set_initial_balance(self.asset_eur, Decimal('500.00'), 'EUR')
        self.assertEqual(self.asset_eur.balance, Decimal('500.00'))
        self.assertEqual(self.asset_rub.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('100.00'),
            currency='EUR',
            from_asset=self.asset_eur,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_rub,
            to_asset_rate=Decimal('0.009'),
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_eur.balance), 395.00, places=2)
        self.assertAlmostEqual(float(self.asset_rub.balance), 11111.11, places=2)

    def test_multiple_transfers_with_commission_cross_currency(self):
        self._set_initial_balance(self.asset_rub, Decimal('20000.00'), 'RUB')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('2'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('2000.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('1'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 16960.00, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 36452.00, places=1)

    def test_transfer_with_very_high_percent_commission(self):
        self._set_initial_balance(self.asset_rub, Decimal('10000.00'), 'RUB')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset_usd,
            to_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('5'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 8950.00, places=2)
        self.assertAlmostEqual(float(self.asset_usd.balance), 12150.67, places=2)


class TransferCommissionSameCurrencyTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset1 = DebitCardAsset.objects.create(
            user=self.user,
            name='Card 1',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.asset2 = DebitCardAsset.objects.create(
            user=self.user,
            name='Card 2',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def _set_initial_balance(self, asset, amount):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=amount,
            currency='RUB',
            to_asset=asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

    def test_transfer_same_currency_with_percent_commission(self):
        self._set_initial_balance(self.asset1, Decimal('5000.00'))
        self.assertEqual(self.asset1.balance, Decimal('5000.00'))
        self.assertEqual(self.asset2.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset1,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset2,
            to_asset_rate=Decimal('1'),
            commission_rate=Decimal('1'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset1.balance), 3990.00, places=2)
        self.assertAlmostEqual(float(self.asset2.balance), 1000.00, places=2)

    def test_transfer_same_currency_with_absolute_commission(self):
        self._set_initial_balance(self.asset1, Decimal('5000.00'))
        self.assertEqual(self.asset1.balance, Decimal('5000.00'))
        self.assertEqual(self.asset2.balance, Decimal('0'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset1,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset2,
            to_asset_rate=Decimal('1'),
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset1.balance), 3995.00, places=2)
        self.assertAlmostEqual(float(self.asset2.balance), 1000.00, places=2)

    def test_multiple_transfers_same_currency_with_commission(self):
        self._set_initial_balance(self.asset1, Decimal('10000.00'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset1,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset2,
            to_asset_rate=Decimal('1'),
            commission_rate=Decimal('2'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('500.00'),
            currency='RUB',
            from_asset=self.asset1,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset2,
            to_asset_rate=Decimal('1'),
            commission_rate=Decimal('1'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset1.balance), 8475.00, places=2)
        self.assertAlmostEqual(float(self.asset2.balance), 1500.00, places=2)

    def test_transfer_with_zero_commission(self):
        self._set_initial_balance(self.asset1, Decimal('5000.00'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset1,
            from_asset_rate=Decimal('1'),
            to_asset=self.asset2,
            to_asset_rate=Decimal('1'),
            commission_rate=Decimal('0'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertEqual(self.asset1.balance, Decimal('4000.00'))
        self.assertEqual(self.asset2.balance, Decimal('1000.00'))


class WasteWithCommissionCrossCurrencyTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        self.asset_rub = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def _set_initial_balance(self, asset, amount, currency='RUB'):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=amount,
            currency=currency,
            to_asset=asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

    def test_waste_usd_asset_with_percent_commission(self):
        self._set_initial_balance(self.asset_usd, Decimal('500.00'), 'USD')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            commission_rate=Decimal('2.5'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 397.50, places=2)

    def test_waste_usd_asset_with_absolute_commission(self):
        self._set_initial_balance(self.asset_usd, Decimal('500.00'), 'USD')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 395.00, places=2)

    def test_waste_rub_asset_with_percent_commission_in_usd(self):
        self._set_initial_balance(self.asset_rub, Decimal('10000.00'), 'RUB')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('1'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 8772.78, places=2)

    def test_waste_rub_asset_with_absolute_commission_in_usd(self):
        self._set_initial_balance(self.asset_rub, Decimal('10000.00'), 'RUB')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_rub,
            from_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('3.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_rub.balance), 8781.93, places=2)

    def test_multiple_waste_with_different_commission_rates(self):
        self._set_initial_balance(self.asset_usd, Decimal('1000.00'), 'USD')

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            commission_rate=Decimal('1'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('200.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            commission_rate=Decimal('2'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            commission_rate=Decimal('3.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset_usd.balance), 642.00, places=2)


class CommissionCalculationEdgeCasesTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Test Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def _set_initial_balance(self, amount):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=amount,
            currency='RUB',
            to_asset=self.asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )

    def test_commission_calculation_with_small_amount_percent(self):
        self._set_initial_balance(Decimal('100.00'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('10.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('0.5'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset.balance), 89.95, places=2)

    def test_commission_calculation_with_small_percent_rate(self):
        self._set_initial_balance(Decimal('10000.00'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('0.1'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset.balance), 8999.00, places=2)

    def test_commission_calculation_with_high_decimal_places(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('1234.56'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('2.35'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        expected_commission = Decimal('1234.56') * Decimal('2.35') / Decimal('100')
        self.assertAlmostEqual(float(transaction.commission_amount), float(expected_commission), places=2)

    def test_absolute_commission_greater_than_amount(self):
        self._set_initial_balance(Decimal('100.00'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('30.00'),
            currency='RUB',
            from_asset=self.asset,
            commission_rate=Decimal('5.00'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset.balance), 65.00, places=2)

    def test_transfer_with_precision_in_commission(self):
        asset2 = DebitCardAsset.objects.create(
            user=self.user,
            name='Card 2',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        self._set_initial_balance(Decimal('10000.00'))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('999.99'),
            currency='RUB',
            from_asset=self.asset,
            from_asset_rate=Decimal('1'),
            to_asset=asset2,
            to_asset_rate=Decimal('0.0823'),
            commission_rate=Decimal('2.99'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        self.assertAlmostEqual(float(self.asset.balance), 8970.11, places=1)


class InvitationCodeModelTest(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='admin',
            password='adminpass123'
        )

    def test_generate_invitation_code(self):
        code = InvitationCode.generate_code(self.admin_user)
        self.assertIsNotNone(code.code)
        self.assertEqual(len(code.code), 22)
        self.assertEqual(code.created_by, self.admin_user)
        self.assertFalse(code.is_used)

    def test_invitation_code_unique(self):
        code1 = InvitationCode.generate_code(self.admin_user)
        code2 = InvitationCode.generate_code(self.admin_user)
        self.assertNotEqual(code1.code, code2.code)

    def test_invitation_code_mark_as_used(self):
        code = InvitationCode.generate_code(self.admin_user)
        new_user = User.objects.create_user(username='newuser', password='pass123')
        code.used_by = new_user
        code.used_at = timezone.now()
        code.save()
        self.assertTrue(code.is_used)
        self.assertEqual(code.used_by, new_user)

    def test_invitation_code_str_representation(self):
        code = InvitationCode.generate_code(self.admin_user)
        self.assertIn('available', str(code))
        code.used_by = User.objects.create_user(username='used', password='pass')
        code.save()
        self.assertIn('used', str(code))


class InvitationCodeAdminTest(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='adminpass123',
        )
        self.client.force_login(self.admin_user)

    def test_changelist_shows_generate_button(self):
        response = self.client.get(reverse('admin:finance_invitationcode_changelist'))

        self.assertContains(response, 'Generate invitation code')
        self.assertContains(response, reverse('admin:finance_invitationcode_generate'))

    def test_changelist_shows_signup_link_with_code(self):
        code = InvitationCode.generate_code(self.admin_user)

        response = self.client.get(reverse('admin:finance_invitationcode_changelist'))

        expected_link = f'{reverse("signup")}?invitation_code={code.code}'
        self.assertContains(response, expected_link)
        self.assertContains(response, 'Open signup')

    def test_change_page_shows_signup_link_with_code(self):
        code = InvitationCode.generate_code(self.admin_user)

        response = self.client.get(
            reverse('admin:finance_invitationcode_change', args=[code.pk])
        )

        expected_link = f'{reverse("signup")}?invitation_code={code.code}'
        self.assertContains(response, expected_link)

    def test_generate_button_creates_code(self):
        response = self.client.get(reverse('admin:finance_invitationcode_generate'))

        self.assertRedirects(
            response,
            reverse('admin:finance_invitationcode_changelist'),
        )
        code = InvitationCode.objects.get()
        self.assertEqual(code.created_by, self.admin_user)
        self.assertFalse(code.is_used)


class InvitationCodeSignupTest(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='admin',
            password='adminpass123'
        )
        self.invitation_code = InvitationCode.generate_code(self.admin_user)

    def test_signup_with_valid_invitation_code(self):
        response = self.client.post('/signup/', {
            'username': 'newuser',
            'password1': 'complexpassword123',
            'password2': 'complexpassword123',
            'invitation_code': self.invitation_code.code
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(username='newuser').exists())
        self.invitation_code.refresh_from_db()
        self.assertTrue(self.invitation_code.is_used)

    def test_signup_link_prefills_invitation_code(self):
        response = self.client.get('/signup/', {
            'invitation_code': self.invitation_code.code,
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'name="invitation_code" class="form-control" value="{self.invitation_code.code}"',
        )

    def test_signup_without_invitation_code(self):
        response = self.client.post('/signup/', {
            'username': 'newuser',
            'password1': 'complexpassword123',
            'password2': 'complexpassword123',
            'invitation_code': ''
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='newuser').exists())

    def test_signup_with_invalid_invitation_code(self):
        response = self.client.post('/signup/', {
            'username': 'newuser',
            'password1': 'complexpassword123',
            'password2': 'complexpassword123',
            'invitation_code': 'invalidcode123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='newuser').exists())

    def test_signup_with_used_invitation_code(self):
        user = User.objects.create_user(username='firstuser', password='pass123')
        self.invitation_code.used_by = user
        self.invitation_code.used_at = timezone.now()
        self.invitation_code.save()
        
        response = self.client.post('/signup/', {
            'username': 'seconduser',
            'password1': 'complexpassword123',
            'password2': 'complexpassword123',
            'invitation_code': self.invitation_code.code
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='seconduser').exists())

    def test_invitation_code_single_use(self):
        self.client.post('/signup/', {
            'username': 'firstuser',
            'password1': 'complexpassword123',
            'password2': 'complexpassword123',
            'invitation_code': self.invitation_code.code
        })
        self.invitation_code.refresh_from_db()
        self.assertTrue(self.invitation_code.is_used)
        
        codes = InvitationCode.objects.filter(code=self.invitation_code.code)
        self.assertEqual(codes.count(), 1)


class ProviderModelTest(TestCase):
    def test_create_provider(self):
        provider = Provider.objects.create(name='Qiwi')
        self.assertEqual(provider.name, 'Qiwi')
        self.assertFalse(provider.image)

    def test_provider_str(self):
        provider = Provider.objects.create(name='YooMoney')
        self.assertEqual(str(provider), 'YooMoney')

    def test_provider_unique_name(self):
        Provider.objects.create(name='UniqueProvider')
        with self.assertRaises(Exception):
            Provider.objects.create(name='UniqueProvider')

    def test_provider_ordering(self):
        Provider.objects.create(name='Zebra')
        Provider.objects.create(name='Alpha')
        Provider.objects.create(name='Beta')
        providers = list(Provider.objects.all())
        self.assertEqual(providers[0].name, 'Alpha')
        self.assertEqual(providers[1].name, 'Beta')
        self.assertEqual(providers[2].name, 'Zebra')


class BankCashbackModelTest(TestCase):
    def setUp(self):
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=5)

    def test_create_bank_with_cashback_limit(self):
        self.assertEqual(self.bank.cashback_categories_limit, 5)

    def test_create_bank_default_cashback_limit(self):
        bank = Bank.objects.create(name='Tinkoff')
        self.assertEqual(bank.cashback_categories_limit, 3)

    def test_create_cashback_category(self):
        from finance.models import BankCashbackCategory, CashbackCategory
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0'),
            limit=Decimal('3000.00')
        )
        self.assertEqual(category.percent, Decimal('5.0'))
        self.assertEqual(category.limit, Decimal('3000.00'))

    def test_create_cashback_month(self):
        from finance.models import BankCashbackMonth
        cashback_month = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=2026,
            month=3,
            common_limit=Decimal('10000.00'),
            max_categories=4
        )
        self.assertEqual(cashback_month.year, 2026)
        self.assertEqual(cashback_month.month, 3)
        self.assertEqual(cashback_month.common_limit, Decimal('10000.00'))
        self.assertEqual(cashback_month.get_max_categories(), 4)

    def test_cashback_month_defaults_to_bank_limit(self):
        from finance.models import BankCashbackMonth
        cashback_month = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=2026,
            month=3
        )
        self.assertIsNone(cashback_month.max_categories)
        self.assertEqual(cashback_month.get_max_categories(), 5)

    def test_cashback_selection(self):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        cashback_month = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=2026,
            month=3
        )
        selection = BankCashbackSelection.objects.create(
            bank_cashback_month=cashback_month,
            bank_cashback_category=category,
            is_selected=True
        )
        self.assertTrue(selection.is_selected)

    def test_unique_cashback_category_per_bank(self):
        from finance.models import BankCashbackCategory, CashbackCategory
        cashback_cat = CashbackCategory.objects.create(name='Products')
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        with self.assertRaises(Exception):
            BankCashbackCategory.objects.create(
                bank=self.bank,
                category=cashback_cat,
                percent=Decimal('3.0')
            )

    def test_unique_cashback_month_per_bank(self):
        from finance.models import BankCashbackMonth
        BankCashbackMonth.objects.create(
            bank=self.bank,
            year=2026,
            month=3
        )
        with self.assertRaises(Exception):
            BankCashbackMonth.objects.create(
                bank=self.bank,
                year=2026,
                month=3
            )

    def test_cashback_category_str(self):
        from finance.models import BankCashbackCategory, CashbackCategory
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        self.assertIn('Sberbank', str(category))
        self.assertIn('Products', str(category))


class BankCashbackViewTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=3)
        self.client.force_login(self.user)

    def test_bank_view_shows_empty_cashback(self):
        from finance.models import CASHBACK_CATEGORIES
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Show all categories')
        self.assertContains(response, str(self.bank.cashback_categories_limit))

    def test_add_cashback_categories(self):
        from finance.models import CashbackCategory
        today = timezone.now()
        
        # Create some test cashback categories
        CashbackCategory.objects.get_or_create(name='Products')
        CashbackCategory.objects.get_or_create(name='Transport')
        
        response = self.client.get(f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/add/')
        self.assertEqual(response.status_code, 302)
        
        from finance.models import BankCashbackCategory, BankCashbackMonth
        categories = BankCashbackCategory.objects.filter(bank=self.bank)
        self.assertEqual(categories.count(), CashbackCategory.objects.count())
        
        month_obj = BankCashbackMonth.objects.filter(bank=self.bank, year=today.year, month=today.month)
        self.assertTrue(month_obj.exists())

    def test_select_cashback_category(self):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory
        today = timezone.now()
        
        BankCashbackMonth.objects.create(bank=self.bank, year=today.year, month=today.month)
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        
        response = self.client.get(f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/select/{category.pk}/')
        self.assertEqual(response.status_code, 302)
        
        selection = BankCashbackSelection.objects.filter(
            bank_cashback_month__bank=self.bank,
            bank_cashback_category=category
        ).first()
        self.assertIsNotNone(selection)
        self.assertTrue(selection.is_selected)

    def test_select_cashback_category_first_time(self):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory
        today = timezone.now()
        
        BankCashbackMonth.objects.create(bank=self.bank, year=today.year, month=today.month)
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        
        self.assertFalse(BankCashbackSelection.objects.filter(
            bank_cashback_month__bank=self.bank,
            bank_cashback_category=category
        ).exists())
        
        response = self.client.get(f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/select/{category.pk}/')
        self.assertEqual(response.status_code, 302)
        
        selection = BankCashbackSelection.objects.get(
            bank_cashback_month__bank=self.bank,
            bank_cashback_category=category
        )
        self.assertTrue(selection.is_selected)

    def test_deselect_cashback_category(self):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory
        today = timezone.now()
        
        month = BankCashbackMonth.objects.create(bank=self.bank, year=today.year, month=today.month)
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=category,
            is_selected=True
        )
        
        response = self.client.get(f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/select/{category.pk}/')
        self.assertEqual(response.status_code, 302)
        
        selection = BankCashbackSelection.objects.get(
            bank_cashback_month=month,
            bank_cashback_category=category
        )
        self.assertFalse(selection.is_selected)

    def test_cannot_select_more_than_limit(self):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory
        today = timezone.now()
        
        month = BankCashbackMonth.objects.create(bank=self.bank, year=today.year, month=today.month, max_categories=2)
        
        cat1 = BankCashbackCategory.objects.create(bank=self.bank, category=CashbackCategory.objects.create(name='Products'), percent=Decimal('5.0'))
        cat2 = BankCashbackCategory.objects.create(bank=self.bank, category=CashbackCategory.objects.create(name='Cafe and restaurants'), percent=Decimal('3.0'))
        cat3 = BankCashbackCategory.objects.create(bank=self.bank, category=CashbackCategory.objects.create(name='Transport'), percent=Decimal('2.0'))
        
        BankCashbackSelection.objects.create(bank_cashback_month=month, bank_cashback_category=cat1, is_selected=True)
        BankCashbackSelection.objects.create(bank_cashback_month=month, bank_cashback_category=cat2, is_selected=True)
        
        response = self.client.get(f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/select/{cat3.pk}/')
        self.assertEqual(response.status_code, 302)
        
        selection = BankCashbackSelection.objects.get(bank_cashback_month=month, bank_cashback_category=cat3)
        self.assertFalse(selection.is_selected)

    def test_bank_view_with_cashback(self):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory
        today = timezone.now()
        
        month = BankCashbackMonth.objects.create(bank=self.bank, year=today.year, month=today.month)
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=category,
            is_selected=True
        )
        
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Products')
        self.assertContains(response, '5.0%')

    def test_cashback_edit_limits(self):
        from finance.models import BankCashbackMonth
        today = timezone.now()
        
        month = BankCashbackMonth.objects.create(
            bank=self.bank, 
            year=today.year, 
            month=today.month,
            common_limit=Decimal('5000.00')
        )
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/edit/',
            {'common_limit': '10000', 'max_categories': '4'}
        )
        self.assertEqual(response.status_code, 302)
        
        month.refresh_from_db()
        self.assertEqual(month.common_limit, Decimal('10000.00'))
        self.assertEqual(month.max_categories, 4)


class CashbackOverviewViewTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=3)
        self.client.force_login(self.user)

    def test_cashback_overview_empty(self):
        response = self.client.get('/cashback/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No cashback data')

    def test_cashback_overview_with_data(self):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory
        today = timezone.now()
        
        month = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month,
            common_limit=Decimal('10000.00')
        )
        cashback_cat = CashbackCategory.objects.create(name='Products')
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cashback_cat,
            percent=Decimal('5.0')
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=category,
            is_selected=True
        )
        
        response = self.client.get(f'/cashback/{today.year}/{today.month}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Sberbank')
        self.assertContains(response, 'Products')

    def test_cashback_overview_navigation(self):
        from datetime import datetime
        response = self.client.get('/cashback/')
        self.assertEqual(response.status_code, 200)
        
        next_month = datetime.now().month + 1
        next_year = datetime.now().year
        if next_month > 12:
            next_month = 1
            next_year += 1
        
        response = self.client.get(f'/cashback/{next_year}/{next_month}/')
        self.assertEqual(response.status_code, 200)

    def test_cashback_overview_available_does_not_include_other_months(self):
        """Test that overview available categories don't include categories from other months."""
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackMonthCategory, BankCashbackSelection, CashbackCategory
        from datetime import datetime

        today = datetime.now()
        year = today.year
        month = today.month

        if month == 12:
            next_year = year + 1
            next_month_num = 1
        else:
            next_year = year
            next_month_num = month + 1

        cat1 = CashbackCategory.objects.create(name='Products')
        cat2 = CashbackCategory.objects.create(name='Fuel')

        # Current month: configure and select cat1
        current_month = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=year,
            month=month
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=current_month,
            category=cat1,
            percent=Decimal('5.0')
        )
        bank_cat1 = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cat1,
            percent=Decimal('5.0')
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=current_month,
            bank_cashback_category=bank_cat1,
            is_selected=True
        )

        # Next month: configure and select cat2
        next_month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=next_year,
            month=next_month_num
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=next_month_obj,
            category=cat2,
            percent=Decimal('2.0')
        )
        bank_cat2 = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cat2,
            percent=Decimal('2.0')
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=next_month_obj,
            bank_cashback_category=bank_cat2,
            is_selected=True
        )

        # Current month overview should only show cat1, not cat2
        response = self.client.get(f'/cashback/{year}/{month}/')
        self.assertEqual(response.status_code, 200)

        # Should show cat1 (Products) since it's selected for current month
        self.assertContains(response, 'Products')
        # Should NOT show cat2 (Fuel) since it belongs to next month only
        self.assertNotContains(response, 'Fuel')


class CashbackUserIsolationTest(TestCase):
    """Cashback data is owned by the user who created it."""

    def setUp(self):
        from finance.models import CashbackCategory

        self.user = User.objects.create_user(username='first', password='testpass123')
        self.other_user = User.objects.create_user(username='second', password='testpass123')
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=3)
        self.category = CashbackCategory.objects.create(name='Products')
        self.client.force_login(self.user)

    def _create_month_for(self, user):
        from finance.models import BankCashbackCategory, BankCashbackMonth, BankCashbackMonthCategory

        today = timezone.now()
        month = BankCashbackMonth.objects.create(
            bank=self.bank,
            user=user,
            year=today.year,
            month=today.month,
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month,
            category=self.category,
            percent=Decimal('5.0'),
        )
        bank_category, _ = BankCashbackCategory.objects.get_or_create(
            bank=self.bank,
            category=self.category,
            defaults={'percent': Decimal('5.0')},
        )
        return month, bank_category

    def test_selection_assigns_creator(self):
        from finance.models import BankCashbackSelection

        today = timezone.now()
        month, bank_category = self._create_month_for(self.user)

        response = self.client.get(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/select/{bank_category.pk}/'
        )

        self.assertEqual(response.status_code, 302)
        selection = BankCashbackSelection.objects.get(bank_cashback_month=month)
        self.assertEqual(selection.user, self.user)

    def test_selection_is_not_visible_to_other_user(self):
        from finance.models import BankCashbackSelection

        today = timezone.now()
        month, bank_category = self._create_month_for(self.user)
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=bank_category,
            user=self.user,
            is_selected=True,
        )
        self._create_month_for(self.other_user)

        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(
            [cat.category.name for cat in response.context['current_selected']],
            ['Products'],
        )

        self.client.force_login(self.other_user)
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.context['current_selected'], [])

    def test_cashback_overview_is_not_visible_to_other_user(self):
        from finance.models import BankCashbackSelection

        today = timezone.now()
        month, bank_category = self._create_month_for(self.user)
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=bank_category,
            user=self.user,
            is_selected=True,
        )
        self._create_month_for(self.other_user)

        self.client.force_login(self.other_user)
        response = self.client.get(f'/cashback/{today.year}/{today.month}/')
        self.assertEqual(response.status_code, 200)
        bank_entry = response.context['banks_with_cashback'][0]
        self.assertEqual(bank_entry['categories'], [])

    def test_saved_month_categories_are_user_specific(self):
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, CashbackCategory

        today = timezone.now()
        other_category = CashbackCategory.objects.create(name='Transport')

        self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [self.category.pk],
                f'percent_{self.category.pk}': '5.0',
            },
        )
        self.client.force_login(self.other_user)
        self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [other_category.pk],
                f'percent_{other_category.pk}': '3.0',
            },
        )

        first_month = BankCashbackMonth.objects.get(user=self.user, bank=self.bank)
        second_month = BankCashbackMonth.objects.get(user=self.other_user, bank=self.bank)
        self.assertEqual(
            list(
                BankCashbackMonthCategory.objects.filter(
                    bank_cashback_month=first_month
                ).values_list('category__name', flat=True)
            ),
            ['Products'],
        )
        self.assertEqual(
            list(
                BankCashbackMonthCategory.objects.filter(
                    bank_cashback_month=second_month
                ).values_list('category__name', flat=True)
            ),
            ['Transport'],
        )

    def test_selection_inherits_user_from_month(self):
        from finance.models import BankCashbackSelection

        month, bank_category = self._create_month_for(self.user)
        selection = BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=bank_category,
        )

        self.assertEqual(selection.user, self.user)

    def test_same_month_can_exist_for_different_users(self):
        from finance.models import BankCashbackMonth

        today = timezone.now()
        BankCashbackMonth.objects.create(
            bank=self.bank, user=self.user, year=today.year, month=today.month
        )
        BankCashbackMonth.objects.create(
            bank=self.bank, user=self.other_user, year=today.year, month=today.month
        )

        self.assertEqual(
            BankCashbackMonth.objects.filter(
                bank=self.bank, year=today.year, month=today.month
            ).count(),
            2,
        )


class CashbackCategoryModelTest(TestCase):
    """Tests for the new CashbackCategory model."""
    
    def test_create_cashback_category(self):
        from finance.models import CashbackCategory
        category = CashbackCategory.objects.create(
            name='Test Category',
            image='cashback_categories/test.svg',
            waste_category='PRODUCTS'
        )
        self.assertEqual(category.name, 'Test Category')
        self.assertEqual(category.image, 'cashback_categories/test.svg')
        self.assertEqual(category.waste_category, 'PRODUCTS')
    
    def test_cashback_category_str(self):
        from finance.models import CashbackCategory
        category = CashbackCategory.objects.create(name='Products')
        self.assertEqual(str(category), 'Products')
    
    def test_cashback_category_optional_waste_category(self):
        from finance.models import CashbackCategory
        category = CashbackCategory.objects.create(
            name='Custom Category',
            waste_category=None
        )
        self.assertIsNone(category.waste_category)
    
    def test_cashback_category_unique_name(self):
        from finance.models import CashbackCategory
        CashbackCategory.objects.create(name='Products')
        with self.assertRaises(Exception):
            CashbackCategory.objects.create(name='Products')
    
    def test_cashback_category_ordering(self):
        from finance.models import CashbackCategory
        CashbackCategory.objects.create(name='Zebra')
        CashbackCategory.objects.create(name='Apple')
        CashbackCategory.objects.create(name='Mango')
        
        categories = list(CashbackCategory.objects.values_list('name', flat=True))
        self.assertEqual(categories, ['Apple', 'Mango', 'Zebra'])


class BankCashbackCategoryForeignKeyTest(TestCase):
    """Tests for BankCashbackCategory with ForeignKey to CashbackCategory."""
    
    def setUp(self):
        from finance.models import CashbackCategory, Bank
        self.bank = Bank.objects.create(name='Test Bank')
        self.cashback_cat = CashbackCategory.objects.create(name='Products')
    
    def test_bank_cashback_category_with_fk(self):
        from finance.models import BankCashbackCategory
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cashback_cat,
            percent=Decimal('5.0'),
            limit=Decimal('3000.00')
        )
        self.assertEqual(category.category.name, 'Products')
        self.assertEqual(category.percent, Decimal('5.0'))
    
    def test_bank_cashback_category_str(self):
        from finance.models import BankCashbackCategory
        category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cashback_cat,
            percent=Decimal('5.0')
        )
        self.assertIn('Test Bank', str(category))
        self.assertIn('Products', str(category))
        self.assertIn('5.0', str(category))


class BankSaveCategoriesViewTest(TestCase):
    """Tests for the bank_save_categories view (Step 1)."""
    
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=3)
        self.client.force_login(self.user)
        
        from finance.models import CashbackCategory
        self.cat1 = CashbackCategory.objects.create(name='Products')
        self.cat2 = CashbackCategory.objects.create(name='Transport')
        self.cat3 = CashbackCategory.objects.create(name='Cafe')
    
    def test_save_categories_creates_month_categories(self):
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory
        today = timezone.now()
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [self.cat1.pk, self.cat2.pk],
                f'percent_{self.cat1.pk}': '5.0',
                f'percent_{self.cat2.pk}': '3.0',
                f'limit_{self.cat1.pk}': '3000',
            }
        )
        self.assertEqual(response.status_code, 302)
        
        # Check that BankCashbackMonth was created
        month_obj = BankCashbackMonth.objects.get(bank=self.bank, year=today.year, month=today.month)
        self.assertIsNotNone(month_obj)
        
        # Check that BankCashbackMonthCategory objects were created
        self.assertEqual(BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj).count(), 2)
        
        cat1_month = BankCashbackMonthCategory.objects.get(bank_cashback_month=month_obj, category=self.cat1)
        self.assertEqual(cat1_month.percent, Decimal('5.0'))
        self.assertEqual(cat1_month.limit, Decimal('3000'))
    
    def test_save_categories_redirects_to_bank_view(self):
        today = timezone.now()
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [self.cat1.pk],
                f'percent_{self.cat1.pk}': '5.0',
            }
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f'/bank/{self.bank.pk}/')
    
    def test_save_categories_updates_existing(self):
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory
        today = timezone.now()
        
        # Create initial month and category
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('1.0')
        )
        
        # Update via view
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [self.cat1.pk],
                f'percent_{self.cat1.pk}': '10.0',
            }
        )
        self.assertEqual(response.status_code, 302)
        
        cat1_month = BankCashbackMonthCategory.objects.get(bank_cashback_month=month_obj, category=self.cat1)
        self.assertEqual(cat1_month.percent, Decimal('10.0'))

    def test_save_categories_then_bank_view_shows_categories(self):
        """Test that after Step 1, the bank page shows categories in Available section."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory
        today = timezone.now()
        
        # Step 1: Save categories
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [self.cat1.pk, self.cat2.pk],
                f'percent_{self.cat1.pk}': '5.0',
                f'percent_{self.cat2.pk}': '3.0',
            }
        )
        self.assertEqual(response.status_code, 302)
        
        # Verify month categories exist in database
        month_obj = BankCashbackMonth.objects.get(bank=self.bank, year=today.year, month=today.month)
        month_cats = BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj)
        self.assertEqual(month_cats.count(), 2)
        
        # Check bank page shows "Available categories" with Products and Transport
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Available categories')
        self.assertContains(response, 'Products')
        self.assertContains(response, 'Transport')
        self.assertContains(response, 'Save')
    
    def test_save_categories_debug_flow(self):
        """Debug test to trace the full flow."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory
        today = timezone.now()
        
        # Initial state - should show "Show all categories"
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Show all categories')
        
        # Initial database state - no month categories
        self.assertEqual(BankCashbackMonthCategory.objects.count(), 0)
        
        # Step 1: Save categories via POST
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [str(self.cat1.pk), str(self.cat2.pk)],
                f'percent_{self.cat1.pk}': '5.0',
                f'percent_{self.cat2.pk}': '3.0',
                f'limit_{self.cat1.pk}': '3000',
            }
        )
        self.assertEqual(response.status_code, 302)
        
        # Database should have month and 2 BankCashbackMonthCategory objects
        month_obj = BankCashbackMonth.objects.get(bank=self.bank, year=today.year, month=today.month)
        month_cats = BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj)
        self.assertEqual(month_cats.count(), 2, f"Expected 2 month categories, got {month_cats.count()}")
        
        # Verify the saved data
        cat1_month = BankCashbackMonthCategory.objects.get(bank_cashback_month=month_obj, category=self.cat1)
        self.assertEqual(cat1_month.percent, Decimal('5.0'))
        self.assertEqual(cat1_month.limit, Decimal('3000'))
        
        cat2_month = BankCashbackMonthCategory.objects.get(bank_cashback_month=month_obj, category=self.cat2)
        self.assertEqual(cat2_month.percent, Decimal('3.0'))
        
        # After Step 1, bank page should show month config exists
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        
        # Check that month object was created
        self.assertIn('current_month_obj', response.context)
        self.assertIsNotNone(response.context['current_month_obj'])
        
        # Check rendered HTML has Save form (since month exists)
        content = response.content.decode()
        self.assertIn('Save', content)
        
    def test_save_categories_persists_in_database(self):
        """Test that saved categories persist in database after Step 1."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory
        today = timezone.now()
        
        # Save categories via POST
        self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [str(self.cat1.pk), str(self.cat2.pk)],
                f'percent_{self.cat1.pk}': '5.0',
                f'percent_{self.cat2.pk}': '3.0',
                f'limit_{self.cat1.pk}': '3000',
            }
        )
        
        # Get the month
        month_obj = BankCashbackMonth.objects.get(bank=self.bank, year=today.year, month=today.month)
        
        # Verify in database
        cat1_month = BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj, category=self.cat1).first()
        self.assertIsNotNone(cat1_month, "BankCashbackMonthCategory for cat1 should exist")
        self.assertEqual(cat1_month.percent, Decimal('5.0'))
        self.assertEqual(cat1_month.limit, Decimal('3000'))
        
        cat2_month = BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj, category=self.cat2).first()
        self.assertIsNotNone(cat2_month, "BankCashbackMonthCategory for cat2 should exist")
        self.assertEqual(cat2_month.percent, Decimal('3.0'))
        self.assertIsNone(cat2_month.limit)
        
        # Verify cat3 was NOT saved
        cat3_month = BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj, category=self.cat3).first()
        self.assertIsNone(cat3_month, "BankCashbackMonthCategory for cat3 should NOT exist")


class BankAddNewCategoryViewTest(TestCase):
    """Tests for the bank_add_new_category view."""
    
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=3)
        self.client.force_login(self.user)
    
    def test_add_new_category_creates_cashback_category(self):
        from finance.models import CashbackCategory
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/add-category/',
            {'name': 'New Category'}
        )
        self.assertEqual(response.status_code, 302)
        
        # Check CashbackCategory was created
        self.assertTrue(CashbackCategory.objects.filter(name='New Category').exists())
    
    def test_add_new_category_with_existing_name(self):
        from finance.models import CashbackCategory
        
        # Create existing category
        CashbackCategory.objects.create(name='Existing Category')
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/add-category/',
            {'name': 'Existing Category'}
        )
        self.assertEqual(response.status_code, 302)
        
        # Should only have one CashbackCategory
        self.assertEqual(CashbackCategory.objects.filter(name='Existing Category').count(), 1)
    
    def test_add_new_category_empty_name(self):
        from finance.models import CashbackCategory
        
        initial_count = CashbackCategory.objects.count()
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/add-category/',
            {'name': ''}
        )
        self.assertEqual(response.status_code, 302)
        
        # No new categories should be created
        self.assertEqual(CashbackCategory.objects.count(), initial_count)


class BankSelectCategoriesViewTest(TestCase):
    """Tests for the bank_select_categories view (Step 2)."""
    
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=3)
        self.client.force_login(self.user)
        
        from finance.models import CashbackCategory, BankCashbackCategory
        self.cat1 = CashbackCategory.objects.create(name='Products')
        self.cat2 = CashbackCategory.objects.create(name='Transport')
        self.cat3 = CashbackCategory.objects.create(name='Cafe')
        
        # Create bank categories
        self.bank_cat1 = BankCashbackCategory.objects.create(
            bank=self.bank, category=self.cat1, percent=Decimal('5.0')
        )
        self.bank_cat2 = BankCashbackCategory.objects.create(
            bank=self.bank, category=self.cat2, percent=Decimal('3.0')
        )
        self.bank_cat3 = BankCashbackCategory.objects.create(
            bank=self.bank, category=self.cat3, percent=Decimal('2.0')
        )
    
    def test_select_categories_creates_month_and_selections(self):
        from finance.models import BankCashbackMonth, BankCashbackSelection
        today = timezone.now()
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/choose/',
            {
                'selected_categories[]': [self.bank_cat1.pk, self.bank_cat2.pk]
            }
        )
        self.assertEqual(response.status_code, 302)
        
        # Check BankCashbackMonth was created
        month = BankCashbackMonth.objects.get(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        self.assertIsNotNone(month)
        
        # Check selections were created
        selections = BankCashbackSelection.objects.filter(
            bank_cashback_month=month,
            is_selected=True
        )
        self.assertEqual(selections.count(), 2)
    
    def test_select_categories_respects_max_limit(self):
        from finance.models import BankCashbackMonth, BankCashbackSelection
        today = timezone.now()
        
        # Set max_categories to 2
        self.bank.cashback_categories_limit = 2
        self.bank.save()
        
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/choose/',
            {
                'selected_categories[]': [self.bank_cat1.pk, self.bank_cat2.pk, self.bank_cat3.pk]
            }
        )
        self.assertEqual(response.status_code, 302)
        
        # Check only 2 were selected
        month = BankCashbackMonth.objects.get(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        selections = BankCashbackSelection.objects.filter(
            bank_cashback_month=month,
            is_selected=True
        )
        self.assertEqual(selections.count(), 2)
    
    def test_select_categories_view_get_request(self):
        today = timezone.now()
        
        response = self.client.get(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/choose/'
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Products')
        self.assertContains(response, 'Transport')
        self.assertContains(response, 'Cafe')


class BankViewWithNewCategoriesTest(TestCase):
    """Tests for bank_view with the new category system."""
    
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.bank = Bank.objects.create(name='Sberbank', cashback_categories_limit=3)
        self.client.force_login(self.user)
        
        from finance.models import CashbackCategory
        self.cat1 = CashbackCategory.objects.create(name='Products')
        self.cat2 = CashbackCategory.objects.create(name='Transport')
    
    def test_bank_view_shows_show_all_categories_button_when_no_month(self):
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Show all categories')
    
    def test_bank_view_shows_available_categories_when_month_categories_exist(self):
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory
        
        # Create month and month-specific categories
        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        # Also create BankCashbackCategory (would be created by Step 1)
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Available categories')
        self.assertContains(response, 'Products')
    
    def test_bank_view_passes_available_categories_to_template(self):
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory
        
        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        # Create BankCashbackMonthCategory (month-specific config)
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat2,
            percent=Decimal('3.0')
        )
        # Create BankCashbackCategory (bank-level)
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat2,
            percent=Decimal('3.0')
        )
        
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)

        # Check current_available is in context
        self.assertIn('current_available', response.context)
        self.assertEqual(len(response.context['current_available']), 2)

    def test_bank_view_shows_saved_percent_in_form(self):
        """Test that month category form shows saved percent instead of default 1%."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory

        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        # Create month-specific category with custom percent
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('7.5'),
            limit=Decimal('5000')
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat2,
            percent=Decimal('2.0')
        )
        # Create BankCashbackCategory (bank-level)
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('7.5')
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat2,
            percent=Decimal('2.0')
        )

        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()

        # Check that form inputs have saved values with one decimal (floatformat:1)
        self.assertIn('value="7.5"', content)
        self.assertIn('value="2.0"', content)
        # Check that the current config modal has the correct values for checked categories
        import re
        modal_match = re.search(r'id="currentConfigModal".*?id="nextConfigModal"', content, re.DOTALL)
        self.assertIsNotNone(modal_match, "Current config modal not found")
        modal_content = modal_match.group(0)
        # In the current month modal, cat1 and cat2 are checked, so they should have their saved values
        self.assertIn('value="7.5"', modal_content)
        self.assertIn('value="2.0"', modal_content)

    def test_bank_view_form_percent_matches_database(self):
        """Integration test: saved percent in DB appears in the form."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory

        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        saved_percent = Decimal('12.5')
        saved_limit = Decimal('10000')
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=saved_percent,
            limit=saved_limit
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=saved_percent
        )

        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()

        # The form should contain the saved percent value with one decimal (floatformat:1)
        self.assertIn('value="12.5"', content)
        # Check that limit is also present (Django renders Decimal as 10000.00)
        self.assertIn('value="10000.00"', content)
        # Make sure default 1.0 is not present for the saved category
        import re
        modal_match = re.search(r'id="currentConfigModal".*?id="nextConfigModal"', content, re.DOTALL)
        self.assertIsNotNone(modal_match)
        modal_content = modal_match.group(0)
        # The cat1 is checked, so it should have 12.5, not 1.0
        self.assertIn('value="12.5"', modal_content)

    def test_uncheck_category_removes_from_month_categories(self):
        """Test that unchecking a category in the form removes it from BankCashbackMonthCategory."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory

        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        # Create two month-specific categories
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat2,
            percent=Decimal('3.0')
        )
        # Create bank-level categories
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat2,
            percent=Decimal('3.0')
        )

        # Verify both categories exist
        self.assertEqual(BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj).count(), 2)

        # Uncheck cat1 (only send cat2 in category_ids[])
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [str(self.cat2.pk)],
                f'percent_{self.cat2.pk}': '3.0',
            }
        )
        self.assertEqual(response.status_code, 302)

        # Verify cat1 was removed from month categories
        self.assertEqual(BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj).count(), 1)
        remaining = BankCashbackMonthCategory.objects.get(bank_cashback_month=month_obj)
        self.assertEqual(remaining.category, self.cat2)

    def test_uncheck_category_removes_it_from_view(self):
        """Test that after unchecking, category does not appear in Selected or Available sections."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory

        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        # Create month-specific category for cat1
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('5.0')
        )

        # Uncheck cat1 (send empty category_ids[])
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [],
            }
        )
        self.assertEqual(response.status_code, 302)

        # Verify cat1 was removed from month categories
        self.assertEqual(BankCashbackMonthCategory.objects.filter(bank_cashback_month=month_obj).count(), 0)

        # Check that the bank view no longer shows cat1 (it was unconfigured)
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        # cat1 should NOT be in Selected or Available sections
        self.assertNotIn('Selected categories', content)

    def test_bank_view_shows_corect_checkbox_state(self):
        """Test that the config modal shows correct checkbox state based on month categories."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory

        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        # Only cat1 is in month categories (checked), cat2 is not (unchecked)
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat2,
            percent=Decimal('3.0')
        )

        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()

        import re
        modal_match = re.search(r'id="currentConfigModal".*?id="nextConfigModal"', content, re.DOTALL)
        self.assertIsNotNone(modal_match)
        modal_content = modal_match.group(0)

        # cat1 checkbox should be checked
        self.assertIn('id="current_cat_1"\n                        checked>', modal_content)
        # cat2 checkbox should NOT be checked
        self.assertNotIn('id="current_cat_2"\n                        checked>', modal_content)

    def test_uncheck_category_removes_selection(self):
        """Test that unchecking a category removes it from BankCashbackSelection too."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory, BankCashbackSelection

        today = timezone.now()
        month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=today.year,
            month=today.month
        )
        # Create month category for cat1
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month_obj,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        # Create bank-level category
        bank_cat = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        # Create selection (cat1 is selected)
        BankCashbackSelection.objects.create(
            bank_cashback_month=month_obj,
            bank_cashback_category=bank_cat,
            is_selected=True
        )

        # Verify selection exists
        self.assertEqual(BankCashbackSelection.objects.filter(
            bank_cashback_month=month_obj,
            is_selected=True
        ).count(), 1)

        # Uncheck cat1 (send empty category_ids[])
        response = self.client.post(
            f'/bank/{self.bank.pk}/cashback/{today.year}/{today.month}/save/',
            {
                'category_ids[]': [],
            }
        )
        self.assertEqual(response.status_code, 302)

        # Verify selection was also removed
        self.assertEqual(BankCashbackSelection.objects.filter(
            bank_cashback_month=month_obj,
            is_selected=True
        ).count(), 0)

        # Check that the main page no longer shows cat1 as "Selected"
        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertNotIn('Selected categories', content)

    def test_next_month_does_not_show_previous_month_categories_as_available(self):
        """Test that next month's available categories don't include previous month's."""
        from finance.models import BankCashbackMonth, BankCashbackMonthCategory, BankCashbackCategory, BankCashbackSelection, CashbackCategory
        from datetime import datetime

        today = datetime.now()
        current_year = today.year
        current_month = today.month

        if current_month == 12:
            next_year = current_year + 1
            next_month_num = 1
        else:
            next_year = current_year
            next_month_num = current_month + 1

        cat3 = CashbackCategory.objects.create(name='Fuel')

        # Setup current month: configure cat1 and cat2, select cat1
        current_month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=current_year,
            month=current_month
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=current_month_obj,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=current_month_obj,
            category=self.cat2,
            percent=Decimal('3.0')
        )
        bank_cat1 = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat1,
            percent=Decimal('5.0')
        )
        BankCashbackCategory.objects.create(
            bank=self.bank,
            category=self.cat2,
            percent=Decimal('3.0')
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=current_month_obj,
            bank_cashback_category=bank_cat1,
            is_selected=True
        )

        # Setup next month: configure only cat3, select cat3
        next_month_obj = BankCashbackMonth.objects.create(
            bank=self.bank,
            year=next_year,
            month=next_month_num
        )
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=next_month_obj,
            category=cat3,
            percent=Decimal('2.0')
        )
        bank_cat3 = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=cat3,
            percent=Decimal('2.0')
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=next_month_obj,
            bank_cashback_category=bank_cat3,
            is_selected=True
        )

        response = self.client.get(f'/bank/{self.bank.pk}/')
        self.assertEqual(response.status_code, 200)

        # Next month's selected should only have cat3 (Fuel)
        self.assertEqual(len(response.context['next_selected']), 1)
        self.assertEqual(response.context['next_selected'][0].category, cat3)

        # Next month's available should be empty (only cat3 is configured for
        # next month and it's already selected)
        # BUG: Cat1 and cat2 from current month should NOT appear here
        self.assertEqual(len(response.context['next_available']), 0)


class RecentAssetTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )

    def _create_asset(self, name):
        return DebitCardAsset.objects.create(
            user=self.user,
            name=name,
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_record_usage_keeps_only_latest_three_assets(self):
        assets = [self._create_asset(f'Card {i}') for i in range(RECENT_ASSETS_LIMIT + 1)]

        for asset in assets:
            RecentAsset.record_usage(self.user, [asset.pk])

        self.assertEqual(RecentAsset.objects.filter(user=self.user).count(), RECENT_ASSETS_LIMIT)
        recent_ids = list(
            RecentAsset.objects.filter(user=self.user).values_list('asset_id', flat=True)
        )
        self.assertNotIn(assets[0].pk, recent_ids)
        self.assertIn(assets[-1].pk, recent_ids)

    def test_record_usage_updates_existing_entry(self):
        first = self._create_asset('First')
        second = self._create_asset('Second')

        RecentAsset.record_usage(self.user, [first.pk])
        RecentAsset.record_usage(self.user, [second.pk])
        RecentAsset.record_usage(self.user, [first.pk])

        self.assertEqual(RecentAsset.objects.filter(user=self.user).count(), 2)
        newest = RecentAsset.objects.filter(user=self.user).first()
        self.assertEqual(newest.asset_id, first.pk)

    def test_order_assets_puts_recent_assets_first(self):
        first = self._create_asset('First')
        second = self._create_asset('Second')
        third = self._create_asset('Third')

        RecentAsset.record_usage(self.user, [first.pk])
        RecentAsset.record_usage(self.user, [second.pk])
        RecentAsset.record_usage(self.user, [third.pk])

        ordered = RecentAsset.order_assets(
            self.user,
            Asset.objects.filter(user=self.user),
        )
        self.assertEqual([asset.pk for asset in ordered[:3]], [third.pk, second.pk, first.pk])

    def test_record_usage_ignores_other_users_assets(self):
        other_user = User.objects.create_user(username='other', password='otherpass')
        other_asset = DebitCardAsset.objects.create(
            user=other_user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

        RecentAsset.record_usage(self.user, [other_asset.pk])

        self.assertFalse(RecentAsset.objects.filter(user=self.user).exists())


class CurrencyConverterToBaseTest(TestCase):
    def test_rub_amount_is_not_converted(self):
        self.assertEqual(
            CurrencyConverter.to_base(Decimal('100'), 'RUB', Decimal('0.5')),
            Decimal('100'),
        )

    def test_asset_rate_is_used_for_conversion(self):
        self.assertAlmostEqual(
            float(CurrencyConverter.to_base(Decimal('100'), 'USD', Decimal('0.011'))),
            9090.91,
            places=2,
        )

    def test_static_rate_is_used_without_asset_rate(self):
        self.assertEqual(
            CurrencyConverter.to_base(Decimal('100'), 'USD'),
            Decimal('9000.0'),
        )

    def test_unknown_currency_falls_back_to_original_amount(self):
        self.assertEqual(
            CurrencyConverter.to_base(Decimal('100'), 'GBP'),
            Decimal('100'),
        )

