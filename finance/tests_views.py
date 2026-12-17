import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client, override_settings
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from django.utils.timezone import make_aware
from decimal import Decimal
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from unittest import mock

from finance.models import Asset, DebitCardAsset, CreditCardAsset, Transaction, AssetType, TransactionType, CashAsset, SavingAccount, EWalletAsset, InvitationCode, CommissionType, Provider, Bank, RecentAsset


def create_asset_with_balance(user, name, asset_type, currency, balance_amount):
    """Helper to create an asset with initial balance using CHANGING_BALANCE transaction"""
    asset = DebitCardAsset.objects.create(
        user=user,
        name=name,
        type=asset_type,
        currency=currency,
    )
    if balance_amount:
        Transaction.objects.create(
            user=user,
            type=TransactionType.CHANGING_BALANCE,
            amount=balance_amount,
            currency=currency,
            to_asset=asset,
            to_asset_rate=Decimal('1'),
            date=timezone.now()
        )
    return asset


class AuthViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.signup_url = reverse('signup')
        self.login_url = reverse('login')
        self.admin_user = User.objects.create_user(username='admin', password='adminpass')
        self.invitation_code = InvitationCode.generate_code(self.admin_user)
    
    def test_signup_get(self):
        response = self.client.get(self.signup_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Create Account')
    
    def test_signup_post_creates_user(self):
        response = self.client.post(self.signup_url, {
            'username': 'newuser',
            'password1': 'testpassword123',
            'password2': 'testpassword123',
            'invitation_code': self.invitation_code.code,
        })
        self.assertTrue(User.objects.filter(username='newuser').exists())
    
    def test_signup_redirects_to_transactions(self):
        response = self.client.post(self.signup_url, {
            'username': 'newuser2',
            'password1': 'testpassword123',
            'password2': 'testpassword123',
            'invitation_code': InvitationCode.generate_code(self.admin_user).code,
        }, follow=True)
        self.assertRedirects(response, reverse('transactions'))
    
    def test_login_get(self):
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Finance Manager')
    
    def test_login_success(self):
        user = User.objects.create_user(username='testuser', password='testpass123')
        response = self.client.post(self.login_url, {
            'username': 'testuser',
            'password': 'testpass123',
        })
        self.assertRedirects(response, reverse('transactions'))
    
    def test_login_invalid_credentials(self):
        response = self.client.post(self.login_url, {
            'username': 'wronguser',
            'password': 'wrongpass',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid')


class TransactionViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00'))
        self.client.login(username='testuser', password='testpass123')
    
    def test_transactions_list_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('transactions'))
        self.assertRedirects(response, f"{reverse('login')}?next=/")
    
    def test_transactions_list_get(self):
        response = self.client.get(reverse('transactions'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Transactions')
    
    def test_transactions_list_with_data(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='Salary',
            date=timezone.now()
        )
        response = self.client.get(reverse('transactions'))
        self.assertContains(response, '5000.00')
        self.assertContains(response, 'Salary')
    
    def test_transactions_navigation(self):
        response = self.client.get(reverse('transactions_month', args=[2026, 1]))
        self.assertEqual(response.status_code, 200)

    def test_transactions_page_shows_summary_tiles_and_count(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            date=make_aware(datetime(2026, 2, 18, 10, 0)),
        )

        response = self.client.get(reverse('transactions_month', args=[2026, 2]))

        self.assertContains(response, 'stat-tile--income')
        self.assertContains(response, 'stat-tile--expense')
        self.assertContains(response, 'stat-tile--balance')
        self.assertContains(response, 'stat-tile--count')
        self.assertEqual(response.context['transaction_count'], 1)

    def test_transaction_row_shows_asset_fee_and_stats_flag(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            description='Groceries for the week',
            commission_rate=Decimal('2'),
            commission_type=CommissionType.PERCENT,
            exclude_from_stats=True,
            date=make_aware(datetime(2026, 2, 18, 14, 30)),
        )

        response = self.client.get(reverse('transactions_month', args=[2026, 2]))

        self.assertNotContains(response, '14:30')
        self.assertContains(response, 'Groceries for the week')
        self.assertContains(response, 'Test Card')
        self.assertContains(response, 'Fee 2.00 ₽')
        self.assertContains(response, 'Not in stats')
        self.assertContains(response, '−100.00')

    def test_transaction_row_shows_asset_bank_logo(self):
        bank = Bank.objects.create(name='Sberbank')
        self.asset.bank = bank
        self.asset.save()

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=make_aware(datetime(2026, 2, 18, 14, 30)),
        )

        response = self.client.get(reverse('transactions_month', args=[2026, 2]))

        self.assertContains(response, '/static/banks/sberbank.svg')

    def test_transaction_row_distinguishes_asset_types(self):
        bank = Bank.objects.create(name='Sberbank')
        self.asset.name = 'Main Card'
        self.asset.bank = bank
        self.asset.save()

        credit_card = CreditCardAsset.objects.create(
            user=self.user,
            name='Credit Card',
            type=AssetType.CREDIT_CARD,
            currency='RUB',
            bank=bank,
        )

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.TRANSFER,
            amount=Decimal('50.00'),
            currency='RUB',
            from_asset=self.asset,
            to_asset=credit_card,
            date=make_aware(datetime(2026, 2, 18, 14, 30)),
        )

        response = self.client.get(reverse('transactions_month', args=[2026, 2]))

        self.assertContains(response, '>Debit<')
        self.assertContains(response, '>Credit<')
        self.assertContains(response, 'Main Card')
        self.assertContains(response, 'Credit Card')
    
    def test_transaction_add_get(self):
        response = self.client.get(reverse('transaction_add'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add Transaction')

    def test_transaction_form_has_no_time_and_amount_before_date(self):
        response = self.client.get(reverse('transaction_add'))
        content = response.content.decode()

        self.assertNotContains(response, 'name="time"')
        self.assertNotContains(response, 'type="time"')
        self.assertLess(content.index('name="amount"'), content.index('name="date"'))
        self.assertLess(content.index('name="date"'), content.index('name="type"'))

    def test_transaction_form_hides_commission_in_collapse(self):
        response = self.client.get(reverse('transaction_add'))

        self.assertContains(response, 'data-bs-toggle="collapse"')
        self.assertContains(response, 'data-bs-target="#commissionFields"')
        self.assertContains(response, 'class="collapse mt-2"')
        self.assertContains(response, 'id="commissionFields"')

    def test_transaction_add_defaults_to_noon(self):
        response = self.client.post(reverse('transaction_add'), {
            'type': TransactionType.REFILL,
            'amount': '3000',
            'currency': 'RUB',
            'category': 'Test',
            'description': 'Noon default',
            'date': '2026-02-18',
            'to_asset': self.asset.pk,
        })

        self.assertEqual(response.status_code, 302)
        transaction = Transaction.objects.get(description='Noon default')
        local_date = timezone.localtime(transaction.date)
        self.assertEqual((local_date.hour, local_date.minute), (12, 0))
    
    def test_transaction_add_post(self):
        response = self.client.post(reverse('transaction_add'), {
            'type': TransactionType.REFILL,
            'amount': '3000',
            'currency': 'RUB',
            'category': 'Test',
            'description': 'Test transaction',
            'date': '2026-02-18',
            'to_asset': self.asset.pk,
        })
        self.assertTrue(Transaction.objects.filter(amount=Decimal('3000.00')).exists())
        self.assertRedirects(response, reverse('transactions_month', args=[2026, 2]) + '#day-2026-02-18')
    
    def test_transaction_add_with_year_month_day(self):
        url = reverse('transaction_add_day', args=[2026, 2, 15])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="2026-02-15"')
    
    def test_transaction_edit_get(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Transaction')
    
    def test_transaction_edit_post(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.post(url, {
            'type': TransactionType.WASTE,
            'amount': '500',
            'currency': 'RUB',
            'category': 'Updated',
            'description': 'Updated desc',
            'date': '2026-02-18',
            'from_asset': self.asset.pk,
        })
        transaction.refresh_from_db()
        self.assertEqual(transaction.amount, Decimal('500.00'))
        self.assertEqual(transaction.category, 'Updated')

    def test_transaction_edit_preserves_time_when_not_submitted(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=make_aware(datetime(2026, 3, 1, 18, 30)),
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.post(url, {
            'type': TransactionType.REFILL,
            'amount': '1000',
            'currency': 'RUB',
            'category': '',
            'description': '',
            'date': '2026-03-02',
            'to_asset': self.asset.pk,
        })
        self.assertEqual(response.status_code, 302)
        transaction.refresh_from_db()
        local_date = timezone.localtime(transaction.date)
        self.assertEqual((local_date.hour, local_date.minute), (18, 30))
    
    def test_transaction_edit_other_user_forbidden(self):
        other_user = User.objects.create_user(username='other', password='otherpass')
        other_asset = DebitCardAsset.objects.create(
            user=other_user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB'
        )
        transaction = Transaction.objects.create(
            user=other_user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=other_asset,
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)


class TransactionExchangeRateFormTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
        self.asset_usd = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )

    def test_transaction_add_with_custom_from_asset_rate(self):
        response = self.client.post(reverse('transaction_add'), {
            'type': TransactionType.WASTE,
            'amount': '100',
            'currency': 'USD',
            'category': 'OTHER_WASTE',
            'description': 'Test with rate',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': self.asset_usd.pk,
            'from_asset_rate': '95.5',
        })
        transaction = Transaction.objects.get(user=self.user, amount=Decimal('100'))
        self.assertEqual(transaction.from_asset_rate, Decimal('95.5'))

    def test_transaction_add_with_custom_to_asset_rate(self):
        response = self.client.post(reverse('transaction_add'), {
            'type': TransactionType.REFILL,
            'amount': '1000',
            'currency': 'EUR',
            'category': 'SALARY',
            'description': 'Test refill with rate',
            'date': '2026-03-01',
            'time': '12:00',
            'to_asset': self.asset_usd.pk,
            'to_asset_rate': '0.92',
        })
        transaction = Transaction.objects.get(user=self.user, amount=Decimal('1000'))
        self.assertEqual(transaction.to_asset_rate, Decimal('0.92'))

    def test_transaction_add_transfer_with_both_rates(self):
        asset_rub = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        response = self.client.post(reverse('transaction_add'), {
            'type': TransactionType.TRANSFER,
            'amount': '1000',
            'currency': 'RUB',
            'description': 'Transfer with rates',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': asset_rub.pk,
            'from_asset_rate': '1',
            'to_asset': self.asset_usd.pk,
            'to_asset_rate': '0.011',
        })
        transaction = Transaction.objects.get(user=self.user, amount=Decimal('1000'))
        self.assertEqual(transaction.from_asset_rate, Decimal('1'))
        self.assertEqual(transaction.to_asset_rate, Decimal('0.011'))

    def test_transaction_edit_updates_rates(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='USD',
            from_asset=self.asset_usd,
            from_asset_rate=Decimal('1'),
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.post(url, {
            'type': TransactionType.WASTE,
            'amount': '50',
            'currency': 'USD',
            'category': 'OTHER_WASTE',
            'description': 'Updated',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': self.asset_usd.pk,
            'from_asset_rate': '92.5',
        })
        transaction.refresh_from_db()
        self.assertEqual(transaction.from_asset_rate, Decimal('92.5'))

    def test_transaction_form_displays_currency_in_asset_options(self):
        response = self.client.get(reverse('transaction_add'))
        self.assertContains(response, 'USD Card')
        self.assertContains(response, '(USD)')

    def test_transaction_form_includes_rate_input(self):
        response = self.client.get(reverse('transaction_add'))
        self.assertContains(response, 'name="from_asset_rate"')
        self.assertContains(response, 'name="to_asset_rate"')

    def test_transaction_form_includes_commission_input(self):
        response = self.client.get(reverse('transaction_add'))
        self.assertContains(response, 'name="commission_rate"')

    def test_transaction_add_with_commission(self):
        response = self.client.post(reverse('transaction_add'), {
            'type': TransactionType.WASTE,
            'amount': '100',
            'currency': 'RUB',
            'category': 'OTHER_WASTE',
            'description': 'Test with commission',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': self.asset_usd.pk,
            'commission_rate': '2.5',
        })
        transaction = Transaction.objects.get(user=self.user, amount=Decimal('100'))
        self.assertEqual(transaction.commission_rate, Decimal('2.5'))

    def test_transaction_edit_updates_commission(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='RUB',
            from_asset=self.asset_usd,
            commission_rate=Decimal('0'),
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.post(url, {
            'type': TransactionType.WASTE,
            'amount': '50',
            'currency': 'RUB',
            'category': 'OTHER_WASTE',
            'description': 'Updated',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': self.asset_usd.pk,
            'commission_rate': '1.5',
        })
        transaction.refresh_from_db()
        self.assertEqual(transaction.commission_rate, Decimal('1.5'))

    def test_transaction_edit_updates_commission_type(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='RUB',
            from_asset=self.asset_usd,
            commission_rate=Decimal('0'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.post(url, {
            'type': TransactionType.WASTE,
            'amount': '50',
            'currency': 'RUB',
            'category': 'OTHER_WASTE',
            'description': 'Updated',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': self.asset_usd.pk,
            'commission_rate': '5',
            'commission_type': 'ABSOLUTE',
        })
        transaction.refresh_from_db()
        self.assertEqual(transaction.commission_rate, Decimal('5'))
        self.assertEqual(transaction.commission_type, CommissionType.ABSOLUTE)

    def test_transaction_edit_commission_type_percent(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='RUB',
            from_asset=self.asset_usd,
            commission_rate=Decimal('0'),
            commission_type=CommissionType.ABSOLUTE,
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.post(url, {
            'type': TransactionType.WASTE,
            'amount': '50',
            'currency': 'RUB',
            'category': 'OTHER_WASTE',
            'description': 'Updated',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': self.asset_usd.pk,
            'commission_rate': '2.5',
            'commission_type': 'PERCENT',
        })
        transaction.refresh_from_db()
        self.assertEqual(transaction.commission_rate, Decimal('2.5'))
        self.assertEqual(transaction.commission_type, CommissionType.PERCENT)

    def test_transaction_edit_form_displays_commission_type_options(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='RUB',
            from_asset=self.asset_usd,
            commission_rate=Decimal('1.5'),
            commission_type=CommissionType.PERCENT,
            date=timezone.now()
        )
        url = reverse('transaction_edit', args=[transaction.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'commission_percent')
        self.assertContains(response, 'commission_absolute')
        self.assertContains(response, 'PERCENT')
        self.assertContains(response, 'ABSOLUTE')


class AssetViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
    
    def test_assets_list_get(self):
        response = self.client.get(reverse('assets'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Assets')
    
    def test_assets_list_with_data(self):
        create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('5000.00'))
        response = self.client.get(reverse('assets'))
        self.assertContains(response, '5000.00')
        self.assertContains(response, 'Test Card')
    
    def test_assets_list_grouped_by_type(self):
        create_asset_with_balance(self.user, 'Card1', AssetType.DEBIT_CARD, 'RUB', Decimal('1000'))
        create_asset_with_balance(self.user, 'Card2', AssetType.DEBIT_CARD, 'RUB', Decimal('2000'))
        create_asset_with_balance(self.user, 'Cash', AssetType.CASH, 'RUB', Decimal('500'))
        
        response = self.client.get(reverse('assets'))
        self.assertContains(response, 'Debit Card')
        self.assertContains(response, 'Cash')
        self.assertContains(response, '3000')  # total for DEBIT_CARD
        self.assertContains(response, '500')   # total for CASH
    
    def test_assets_list_grouped_by_type_and_currency(self):
        create_asset_with_balance(self.user, 'Card RUB', AssetType.DEBIT_CARD, 'RUB', Decimal('1000'))
        create_asset_with_balance(self.user, 'Card USD', AssetType.DEBIT_CARD, 'USD', Decimal('50'))
        
        response = self.client.get(reverse('assets'))
        self.assertContains(response, 'Debit Card')
        self.assertContains(response, 'RUB')
        self.assertContains(response, 'USD')
        self.assertContains(response, '1000')
        self.assertContains(response, '50')
    
    def test_assets_total_balance_per_currency(self):
        create_asset_with_balance(self.user, 'Card1', AssetType.DEBIT_CARD, 'RUB', Decimal('1000'))
        create_asset_with_balance(self.user, 'Cash', AssetType.CASH, 'RUB', Decimal('500'))
        create_asset_with_balance(self.user, 'Card USD', AssetType.DEBIT_CARD, 'USD', Decimal('100'))
        
        response = self.client.get(reverse('assets'))
        self.assertContains(response, 'Total Balance')
        self.assertContains(response, 'RUB')
        self.assertContains(response, 'USD')
        self.assertContains(response, '1500')  # total RUB
        self.assertContains(response, '100')   # total USD
    
    def test_asset_add_get(self):
        response = self.client.get(reverse('asset_add'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add Asset')
    
    def test_asset_add_post(self):
        response = self.client.post(reverse('asset_add'), {
            'name': 'New Card',
            'type': AssetType.DEBIT_CARD,
            'currency': 'RUB',
            'balance': '5000',
            'bank_name': 'Sberbank',
            'last_4_digits': '1234',
        })
        self.assertTrue(Asset.objects.filter(name='New Card').exists())
        self.assertRedirects(response, reverse('assets'))
        asset = Asset.objects.get(name='New Card')
        self.assertEqual(asset.balance, Decimal('5000'))
    
    def test_asset_edit_get(self):
        asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('1000.00'))
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Asset')
        self.assertContains(response, 'Test Card')
    
    def test_asset_edit_post(self):
        asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('1000.00'))
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.post(url, {
            'name': 'Updated Card',
            'type': AssetType.DEBIT_CARD,
            'currency': 'RUB',
            'balance': '2000',
            'bank': '',
            'is_active': 'on',
        })
        asset.refresh_from_db()
        self.assertEqual(asset.name, 'Updated Card')
        self.assertEqual(asset.currency, 'RUB')
        asset_from_db = Asset.objects.get(pk=asset.pk)
        self.assertEqual(asset_from_db.balance, Decimal('2000'))
    
    def test_asset_edit_can_add_field_that_was_null_at_creation(self):
        asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('1000.00'))
        asset.last_4_digits = ''
        asset.save()
        
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.post(url, {
            'name': 'Test Card',
            'type': AssetType.DEBIT_CARD,
            'currency': 'RUB',
            'balance': '1000',
            'bank': '',
            'last_4_digits': '1234',
        })
        asset.refresh_from_db()
        self.assertEqual(asset.last_4_digits, '1234')
    
    def test_asset_edit_other_user_forbidden(self):
        other_user = User.objects.create_user(username='other', password='otherpass')
        asset = DebitCardAsset.objects.create(
            user=other_user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB'
        )
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)


class AssetDeleteViewTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
    
    def test_asset_delete_get(self):
        asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('1000.00'))
        url = reverse('asset_delete', args=[asset.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
    
    def test_asset_delete_post(self):
        asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('1000.00'))
        Transaction.objects.filter(to_asset=asset).delete()
        Transaction.objects.filter(from_asset=asset).delete()
        url = reverse('asset_delete', args=[asset.pk])
        response = self.client.post(url)
        self.assertRedirects(response, reverse('assets'))
        self.assertFalse(Asset.objects.filter(pk=asset.pk).exists())
    
    def test_asset_delete_other_user_forbidden(self):
        other_user = User.objects.create_user(username='other', password='otherpass')
        asset = DebitCardAsset.objects.create(
            user=other_user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB'
        )
        url = reverse('asset_delete', args=[asset.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)


class TransactionDeleteViewTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00'))
        self.client.login(username='testuser', password='testpass123')
    
    def test_transaction_delete_get(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        url = reverse('transaction_delete', args=[transaction.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
    
    def test_transaction_delete_post(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=timezone.now()
        )
        local_date = timezone.localtime(transaction.date)
        url = reverse('transaction_delete', args=[transaction.pk])
        response = self.client.post(url)
        self.assertRedirects(response, reverse('transactions_month', args=[local_date.year, local_date.month]) + f'#day-{local_date.strftime("%Y-%m-%d")}')
        self.assertFalse(Transaction.objects.filter(pk=transaction.pk).exists())
    
    def test_transaction_delete_other_user_forbidden(self):
        other_user = User.objects.create_user(username='other', password='otherpass')
        other_asset = DebitCardAsset.objects.create(
            user=other_user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB'
        )
        transaction = Transaction.objects.create(
            user=other_user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=other_asset,
            date=timezone.now()
        )
        url = reverse('transaction_delete', args=[transaction.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)


class TransactionMonthNavigationTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00'))
        self.client.login(username='testuser', password='testpass123')
    
    def test_prev_month_navigation(self):
        now = timezone.now()
        prev_month = now - timedelta(days=1)
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            date=prev_month
        )
        
        url = reverse('transactions_month', args=[prev_month.year, prev_month.month])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '1000')


class TransactionLocalDateTest(TestCase):
    """Transactions must be grouped by local date even though dates are stored in UTC."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Test Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.client.login(username='testuser', password='testpass123')

    def create_transaction(self, local_datetime, description):
        return Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('100.00'),
            currency='RUB',
            to_asset=self.asset,
            description=description,
            date=make_aware(local_datetime),
        )

    def test_late_evening_stays_on_its_local_day(self):
        transaction = self.create_transaction(
            datetime(2026, 12, 9, 23, 30), 'Late evening'
        )

        response = self.client.get(reverse('transactions_month', args=[2026, 12]))

        grouped = response.context['transactions_by_day']
        self.assertIn(date(2026, 12, 9), grouped)
        self.assertIn(transaction, grouped[date(2026, 12, 9)]['transactions'])
        self.assertNotIn(date(2026, 12, 10), grouped)

    def test_after_midnight_moves_to_next_local_day(self):
        evening = self.create_transaction(
            datetime(2026, 12, 9, 23, 30), 'Before midnight'
        )
        after_midnight = self.create_transaction(
            datetime(2026, 12, 10, 0, 30), 'After midnight'
        )
        early_morning = self.create_transaction(
            datetime(2026, 12, 10, 1, 30), 'Early morning'
        )

        response = self.client.get(reverse('transactions_month', args=[2026, 12]))

        grouped = response.context['transactions_by_day']
        self.assertEqual(
            [t.description for t in grouped[date(2026, 12, 9)]['transactions']],
            ['Before midnight'],
        )
        self.assertEqual(
            [t.description for t in grouped[date(2026, 12, 10)]['transactions']],
            ['Early morning', 'After midnight'],
        )
        self.assertNotIn(evening, grouped[date(2026, 12, 10)]['transactions'])
        self.assertNotIn(after_midnight, grouped[date(2026, 12, 9)]['transactions'])
        self.assertNotIn(early_morning, grouped[date(2026, 12, 9)]['transactions'])
        self.assertContains(response, 'id="day-2026-12-10"')
        self.assertContains(response, 'id="day-2026-12-09"')

    def test_after_midnight_on_first_day_stays_in_new_month(self):
        transaction = self.create_transaction(
            datetime(2026, 1, 1, 0, 30), 'New year night'
        )

        january_response = self.client.get(
            reverse('transactions_month', args=[2026, 1])
        )
        december_response = self.client.get(
            reverse('transactions_month', args=[2025, 12])
        )

        january_grouped = january_response.context['transactions_by_day']
        self.assertIn(date(2026, 1, 1), january_grouped)
        self.assertIn(
            transaction, january_grouped[date(2026, 1, 1)]['transactions']
        )
        self.assertEqual(
            december_response.context['transaction_count'],
            0,
        )

    def test_year_view_groups_after_midnight_by_local_day(self):
        transaction = self.create_transaction(
            datetime(2026, 12, 10, 0, 30), 'After midnight'
        )

        response = self.client.get(reverse('transactions_year', args=[2026]))

        grouped = response.context['transactions_by_day']
        self.assertIn(date(2026, 12, 10), grouped)
        self.assertIn(transaction, grouped[date(2026, 12, 10)]['transactions'])
        self.assertNotIn(date(2026, 12, 9), grouped)

    def test_default_period_uses_local_today(self):
        with mock.patch(
            'finance.views.timezone.localdate',
            return_value=date(2026, 12, 1),
        ):
            response = self.client.get(reverse('transactions'))

        self.assertEqual(response.context['year'], 2026)
        self.assertEqual(response.context['month'], 12)

    def test_statistics_month_boundary_uses_local_date(self):
        transaction = self.create_transaction(
            datetime(2026, 1, 1, 0, 30), 'After midnight income'
        )

        january_response = self.client.get(
            reverse('statistics_month', args=[2026, 1])
        )
        december_response = self.client.get(
            reverse('statistics_month', args=[2025, 12])
        )

        self.assertEqual(
            january_response.context['total_income'], transaction.amount
        )
        self.assertEqual(
            december_response.context['total_income'], Decimal('0')
        )

    def test_edit_form_shows_local_date_for_after_midnight(self):
        transaction = self.create_transaction(
            datetime(2026, 12, 10, 0, 30), 'After midnight'
        )

        response = self.client.get(
            reverse('transaction_edit', args=[transaction.pk])
        )

        self.assertContains(response, 'value="2026-12-10"')
        self.assertEqual(response.context['initial_date'], '2026-12-10')
        self.assertIn('#day-2026-12-10', response.context['cancel_url'])

    def test_edit_redirect_and_anchor_use_local_day(self):
        transaction = self.create_transaction(
            datetime(2026, 12, 10, 0, 30), 'After midnight'
        )

        response = self.client.post(
            reverse('transaction_edit', args=[transaction.pk]),
            {
                'type': TransactionType.REFILL,
                'amount': '100',
                'currency': 'RUB',
                'category': '',
                'description': 'After midnight',
                'date': '2026-12-10',
                'to_asset': self.asset.pk,
            },
        )

        self.assertRedirects(
            response,
            reverse('transactions_month', args=[2026, 12]) + '#day-2026-12-10',
        )
        transaction.refresh_from_db()
        local_date = timezone.localtime(transaction.date)
        self.assertEqual(
            (local_date.hour, local_date.minute), (0, 30)
        )

    def test_delete_redirect_and_anchor_use_local_day(self):
        transaction = self.create_transaction(
            datetime(2026, 12, 10, 0, 30), 'After midnight'
        )

        response = self.client.post(
            reverse('transaction_delete', args=[transaction.pk])
        )

        self.assertRedirects(
            response,
            reverse('transactions_month', args=[2026, 12]) + '#day-2026-12-10',
        )

    def test_transaction_local_date_property(self):
        transaction = self.create_transaction(
            datetime(2026, 12, 10, 0, 30), 'After midnight'
        )

        self.assertEqual(transaction.local_date, date(2026, 12, 10))


class TransactionFormFieldsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00'))
        self.client.login(username='testuser', password='testpass123')
    
    def test_refill_shows_to_asset_only(self):
        response = self.client.get(reverse('transaction_add'))
        self.assertContains(response, 'To Asset')
    
    def test_waste_shows_from_asset_only(self):
        response = self.client.get(reverse('transaction_add'))
        self.assertContains(response, 'From Asset')
    
    def test_transfer_shows_both_assets(self):
        response = self.client.get(reverse('transaction_add'))
        self.assertContains(response, 'From Asset')
        self.assertContains(response, 'To Asset')


class StatisticsViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00'))
        self.client.login(username='testuser', password='testpass123')
        self.current_month = timezone.now().month
        self.current_year = timezone.now().year
    
    def test_statistics_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('statistics'))
        self.assertRedirects(response, f"{reverse('login')}?next=/statistics/")
    
    def test_statistics_list_get(self):
        response = self.client.get(reverse('statistics'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Statistics')
    
    def test_statistics_navigation(self):
        url = reverse('statistics_month', args=[2026, 1])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
    
    def test_statistics_with_income_data(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            date=test_date
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='BONUS',
            date=test_date
        )
        
        url = reverse('statistics_month_type', args=[self.current_year, self.current_month, 'income'])
        response = self.client.get(url)
        self.assertContains(response, '5000.00')
        self.assertContains(response, '1000.00')
        self.assertContains(response, 'Salary')
        self.assertContains(response, 'Bonus')
    
    def test_statistics_with_outcome_data(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=test_date
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('500.00'),
            currency='RUB',
            from_asset=self.asset,
            category='TRANSPORT',
            date=test_date
        )
        
        url = reverse('statistics_month_type', args=[self.current_year, self.current_month, 'outcome'])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '3000.00')
        self.assertContains(response, '500.00')
        self.assertContains(response, 'Products')
        self.assertContains(response, 'Transport')
    
    def test_statistics_income_subpage(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            date=test_date
        )
        
        url = reverse('statistics_month_type', args=[self.current_year, self.current_month, 'income'])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Income')
        self.assertContains(response, 'Salary')
    
    def test_statistics_outcome_subpage(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=test_date
        )
        
        url = reverse('statistics_month_type', args=[self.current_year, self.current_month, 'outcome'])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Outcome')
        self.assertContains(response, 'Products')
    
    def test_statistics_only_shows_user_data(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        other_user = User.objects.create_user(username='other', password='otherpass')
        other_asset = DebitCardAsset.objects.create(
            user=other_user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB'
        )
        
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        
        Transaction.objects.create(
            user=other_user,
            type=TransactionType.REFILL,
            amount=Decimal('99999.00'),
            currency='RUB',
            to_asset=other_asset,
            category='SALARY',
            date=test_date
        )
        
        response = self.client.get(reverse('statistics'))
        self.assertNotContains(response, '99999.00')
    
    def test_statistics_empty_month(self):
        response = self.client.get(reverse('statistics'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No outcome data')
    
    def test_statistics_empty_outcome(self):
        url = reverse('statistics_month_type', args=[self.current_year, self.current_month, 'outcome'])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No outcome data')
    
    def test_statistics_totals_display(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            date=test_date
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('2000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=test_date
        )
        
        response = self.client.get(reverse('statistics'))
        self.assertContains(response, '+5000.00')
        self.assertContains(response, '-2000.00')
    
    def test_statistics_default_period_is_month(self):
        response = self.client.get(reverse('statistics'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Month</a>')
        self.assertContains(response, f'{self.current_month}/{self.current_year}')
    
    def test_statistics_period_year(self):
        url = reverse('statistics_year_type', args=[self.current_year, 'outcome'])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Year</a>')
        self.assertContains(response, 'class="btn btn-outline-secondary active">Year</a>')
    
    def test_statistics_period_navigation(self):
        url = reverse('statistics_year', args=[self.current_year])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
    
    def test_statistics_year_shows_year_stats(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        test_date = make_aware(datetime(self.current_year, 6, 15, 12, 0))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=test_date
        )
        
        url = reverse('statistics_year', args=[self.current_year])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Year</a>')
        self.assertContains(response, f'>{self.current_year}<')
    
    def test_statistics_month_shows_month_stats(self):
        from datetime import datetime
        from django.utils.timezone import make_aware
        
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('3000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=test_date
        )
        
        url = reverse('statistics_month', args=[self.current_year, self.current_month])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Month</a>')
        self.assertContains(response, f'>{self.current_month}/{self.current_year}<')

    def test_statistics_date_jump_month(self):
        response = self.client.get(
            reverse('statistics'),
            {'period': 'month', 'month': '2025-03', 'stat_type': 'income'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['year'], 2025)
        self.assertEqual(response.context['month'], 3)
        self.assertEqual(response.context['period'], 'month')
        self.assertEqual(response.context['stat_type'], 'income')

    def test_statistics_date_jump_year(self):
        response = self.client.get(
            reverse('statistics'),
            {'period': 'year', 'month': '2025-03'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['year'], 2025)
        self.assertEqual(response.context['period'], 'year')

    def test_statistics_shows_savings_rate_and_tool_links(self):
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            date=test_date,
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('2000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=test_date,
        )

        response = self.client.get(reverse('statistics'))

        self.assertEqual(response.context['total_balance'], Decimal('3000.00'))
        self.assertEqual(response.context['savings_rate'], Decimal('60.0'))
        self.assertContains(response, reverse('statistics_dynamics'))
        self.assertContains(response, reverse('statistics_investments'))


class StatisticsDynamicsViewTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(
            self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00')
        )
        self.client.login(username='testuser', password='testpass123')

    def test_dynamics_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('statistics_dynamics'))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('statistics_dynamics')}")

    def test_dynamics_builds_configurable_period(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('3000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            date=make_aware(datetime(2026, 5, 15, 12, 0)),
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            date=make_aware(datetime(2026, 6, 15, 12, 0)),
        )

        response = self.client.get(
            reverse('statistics_dynamics'),
            {'months': 6, 'end': '2026-06'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['months'], 6)
        self.assertEqual(len(response.context['months_data']), 6)
        self.assertEqual(response.context['total_income'], Decimal('3000.00'))
        self.assertEqual(response.context['total_outcome'], Decimal('1000.00'))
        self.assertEqual(response.context['total_balance'], Decimal('2000.00'))
        self.assertEqual(response.context['average_income'], Decimal('500.00'))
        self.assertContains(response, 'dynamicsChart')

    def test_dynamics_clamps_period(self):
        response = self.client.get(reverse('statistics_dynamics'), {'months': 999})
        self.assertEqual(response.context['months'], 36)

        response = self.client.get(reverse('statistics_dynamics'), {'months': 1})
        self.assertEqual(response.context['months'], 2)


class StatisticsInvestmentsViewTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(
            self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00')
        )
        self.saving = SavingAccount.objects.create(
            user=self.user,
            name='Savings',
            type=AssetType.SAVING_ACCOUNT,
            currency='RUB',
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.CHANGING_BALANCE,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.saving,
            date=timezone.now(),
        )
        self.client.login(username='testuser', password='testpass123')

    def test_investments_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('statistics_investments'))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('statistics_investments')}")

    def test_investments_calculates_ratio(self):
        response = self.client.get(reverse('statistics_investments'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_assets'], Decimal('15000.00'))
        self.assertEqual(response.context['investment_assets'], Decimal('5000.00'))
        self.assertAlmostEqual(float(response.context['investment_ratio']), 33.33, places=2)
        self.assertContains(response, 'FIRE')
        self.assertContains(response, 'Investment ratio')

    def test_investments_builds_fire_defaults(self):
        response = self.client.get(reverse('statistics_investments'))
        self.assertIn('fire_number', response.context)
        self.assertIn('fire_progress', response.context)
        self.assertGreaterEqual(response.context['default_monthly_contribution'], Decimal('0'))


class ProfileViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.user.email = 'test@example.com'
        self.user.first_name = 'Test'
        self.user.last_name = 'User'
        self.user.save()
        self.client.login(username='testuser', password='testpass123')
    
    def test_profile_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('profile'))
        self.assertRedirects(response, f"{reverse('login')}?next=/profile/")
    
    def test_profile_get(self):
        response = self.client.get(reverse('profile'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Profile')
    
    def test_profile_shows_username(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'testuser')
    
    def test_profile_shows_email(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'test@example.com')
    
    def test_profile_shows_first_name(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'Test')
    
    def test_profile_shows_last_name(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'User')
    
    def test_profile_shows_date_joined(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'Date joined')
    
    def test_profile_shows_logout_button(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'Logout')
    
    def test_profile_shows_download_button(self):
        response = self.client.get(reverse('profile'))
        self.assertContains(response, 'Download Transactions')


class ExportTransactionsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00'))
        self.client.login(username='testuser', password='testpass123')
    
    def test_export_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('export_transactions'))
        self.assertRedirects(response, f"{reverse('login')}?next=/profile/export/")
    
    def test_export_returns_excel(self):
        response = self.client.get(reverse('export_transactions'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
    
    def test_export_has_attachment_header(self):
        response = self.client.get(reverse('export_transactions'))
        self.assertTrue(response['Content-Disposition'].startswith('attachment; filename="transactions.xlsx"'))
    
    def test_export_contains_transaction_data(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='Salary',
            description='Monthly salary',
            date=timezone.now()
        )
        
        response = self.client.get(reverse('export_transactions'))
        self.assertEqual(response.status_code, 200)
    
    def test_export_contains_multiple_transactions(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('5000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='Salary',
            date=timezone.now()
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.asset,
            category='Products',
            date=timezone.now()
        )
        
        response = self.client.get(reverse('export_transactions'))
        response = self.client.get(reverse('export_transactions'))
        self.assertEqual(response.status_code, 200)


class ImportTransactionsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = create_asset_with_balance(self.user, 'Test Card', AssetType.DEBIT_CARD, 'RUB', Decimal('10000.00'))
        self.client.login(username='testuser', password='testpass123')
    
    def test_import_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('import_transactions'))
        self.assertRedirects(response, f"{reverse('login')}?next=/profile/import/")
    
    def test_import_get_redirects_to_profile(self):
        response = self.client.get(reverse('import_transactions'))
        self.assertRedirects(response, reverse('profile'))
    
    def test_import_no_file_selected(self):
        response = self.client.post(reverse('import_transactions'), {})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No file selected')
    
    def test_import_with_empty_file(self):
        from openpyxl import Workbook
        from io import BytesIO
        
        wb = Workbook()
        ws = wb.active
        ws.append(['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'Description'])
        
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        response = self.client.post(reverse('import_transactions'), {'file': excel_file})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Successfully imported 0 transactions')
    
    def test_import_single_transaction(self):
        from openpyxl import Workbook
        from io import BytesIO
        
        wb = Workbook()
        ws = wb.active
        ws.append(['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'Description'])
        ws.append(['2026-02-20 12:00', 'Refill', 'Salary', '5000', 'RUB', '', 'Test Card', 'Monthly salary'])
        
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        response = self.client.post(reverse('import_transactions'), {'file': excel_file})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Successfully imported 1 transactions')
        self.assertTrue(Transaction.objects.filter(amount=Decimal('5000.00'), category='Salary').exists())
    
    def test_import_multiple_transactions(self):
        Transaction.objects.filter(user=self.user).delete()
        
        from openpyxl import Workbook
        from io import BytesIO
        
        wb = Workbook()
        ws = wb.active
        ws.append(['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'Description'])
        ws.append(['2026-02-20 12:00', 'Refill', 'Salary', '5000', 'RUB', '', 'Test Card', 'Test 1'])
        ws.append(['2026-02-21 12:00', 'Waste', 'Products', '1000', 'RUB', 'Test Card', '', 'Test 2'])
        
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        response = self.client.post(reverse('import_transactions'), {'file': excel_file})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Successfully imported 2 transactions')
        self.assertEqual(Transaction.objects.filter(user=self.user).count(), 2)
    
    def test_import_with_empty_description(self):
        from openpyxl import Workbook
        from io import BytesIO
        
        wb = Workbook()
        ws = wb.active
        ws.append(['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'Description'])
        ws.append(['2026-02-20 12:00', 'Refill', 'Salary', '5000', 'RUB', '', 'Test Card', None])
        
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        response = self.client.post(reverse('import_transactions'), {'file': excel_file})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Successfully imported 1 transactions')
    
    def test_import_with_empty_category(self):
        from openpyxl import Workbook
        from io import BytesIO
        
        wb = Workbook()
        ws = wb.active
        ws.append(['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'Description'])
        ws.append(['2026-02-20 12:00', 'Refill', '', '5000', 'RUB', '', 'Test Card', 'Test'])
        
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        response = self.client.post(reverse('import_transactions'), {'file': excel_file})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Successfully imported 1 transactions')
        tx = Transaction.objects.first()
        self.assertEqual(tx.category, '')
    
    def test_import_with_transfer_type(self):
        from openpyxl import Workbook
        from io import BytesIO
        
        wb = Workbook()
        ws = wb.active
        ws.append(['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'Description'])
        ws.append(['2026-02-20 12:00', 'Transfer', '', '1000', 'RUB', 'Test Card', 'Test Card', 'Transfer test'])
        
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        response = self.client.post(reverse('import_transactions'), {'file': excel_file})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Successfully imported 1 transactions')
        self.assertTrue(Transaction.objects.filter(type=TransactionType.TRANSFER).exists())
    
    def test_import_only_creates_for_current_user(self):
        Transaction.objects.filter(user=self.user).delete()
        
        other_user = User.objects.create_user(username='other', password='otherpass')
        other_asset = DebitCardAsset.objects.create(
            user=other_user,
            name='Other Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB'
        )
        
        from openpyxl import Workbook
        from io import BytesIO
        
        wb = Workbook()
        ws = wb.active
        ws.append(['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'Description'])
        ws.append(['2026-02-20 12:00', 'Refill', 'Salary', '99999', 'RUB', '', 'Other Card', 'Other user data'])
        
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        response = self.client.post(reverse('import_transactions'), {'file': excel_file})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Transaction.objects.filter(user=self.user).count(), 1)
        self.assertFalse(Transaction.objects.filter(user=other_user).exists())


class AssetFormFieldsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
    
    def test_asset_form_has_all_types_in_select(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'CASH')
        self.assertContains(response, 'Cash')
        self.assertContains(response, 'DEBIT_CARD')
        self.assertContains(response, 'Debit Card')
        self.assertContains(response, 'DEPOSIT')
        self.assertContains(response, 'Deposit')
        self.assertContains(response, 'CREDIT_CARD')
        self.assertContains(response, 'Credit Card')
        self.assertContains(response, 'BROKERAGE')
        self.assertContains(response, 'Brokerage Account')
        self.assertContains(response, 'SAVING_ACCOUNT')
        self.assertContains(response, 'Saving Account')
    
    def test_cash_asset_form_shows_location_field(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'id="cashFields"')
        self.assertContains(response, 'Location')
    
    def test_debit_card_form_shows_bank_and_last_4_digits(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'id="cardFields"')
        self.assertContains(response, 'Bank')
        self.assertContains(response, 'Last 4 Digits')
    
    def test_deposit_form_shows_interest_rate_and_term_fields(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'id="depositFields"')
        self.assertContains(response, 'Interest Rate')
        self.assertContains(response, 'Term (months)')
    
    def test_credit_card_form_shows_credit_limit_and_grace_period(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'id="creditCardFields"')
        self.assertContains(response, 'Credit Limit')
        self.assertContains(response, 'Grace Period')
    
    def test_brokerage_form_shows_broker_name_and_account_number(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'id="brokerageFields"')
        self.assertContains(response, 'Broker Name')
        self.assertContains(response, 'Account Number')
    
    def test_saving_account_form_shows_interest_rate_field(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'id="savingAccountFields"')
        self.assertContains(response, 'Interest Rate')


class SavingAccountViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
    
    def test_create_saving_account(self):
        response = self.client.post(reverse('asset_add'), {
            'name': 'Emergency Fund',
            'type': AssetType.SAVING_ACCOUNT,
            'currency': 'RUB',
            'balance': '50000',
            'interest_rate': '5.5',
            'bank_name': 'Em Bank'
        })
        self.assertRedirects(response, reverse('assets'))
        asset = SavingAccount.objects.get(name='Emergency Fund')
        self.assertEqual(asset.interest_rate, Decimal('5.5'))
        self.assertEqual(asset.type, AssetType.SAVING_ACCOUNT)
    
    def test_edit_saving_account(self):
        asset = SavingAccount.objects.create(
            user=self.user,
            name='Test Savings',
            type=AssetType.SAVING_ACCOUNT,
            currency='RUB',
            interest_rate=Decimal('3.0')
        )
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.post(url, {
            'name': 'Updated Savings',
            'type': AssetType.SAVING_ACCOUNT,
            'currency': 'RUB',
            'balance': '10000',
            'interest_rate': '4.5',
            'is_active': 'on',
        })
        asset.refresh_from_db()
        self.assertEqual(asset.name, 'Updated Savings')
        self.assertEqual(asset.interest_rate, Decimal('4.5'))
    
    def test_saving_account_edit_page_has_interest_rate(self):
        asset = SavingAccount.objects.create(
            user=self.user,
            name='Test Savings',
            type=AssetType.SAVING_ACCOUNT,
            currency='RUB',
            interest_rate=Decimal('3.0')
        )
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.get(url)
        self.assertContains(response, 'interest_rate')
        self.assertContains(response, '3')


class EWalletFormFieldsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')

    def test_e_wallet_form_shows_provider_name_field(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'id="eWalletFields"')
        self.assertContains(response, 'Provider')

    def test_e_wallet_type_in_asset_types(self):
        response = self.client.get(reverse('asset_add'))
        self.assertContains(response, 'E_WALLET')
        self.assertContains(response, 'E-Wallet')


class EWalletViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
        self.provider = Provider.objects.create(name='Yandex')
        self.provider_qiwi = Provider.objects.create(name='Qiwi')

    def test_create_e_wallet(self):
        response = self.client.post(reverse('asset_add'), {
            'name': 'Yandex Money',
            'type': AssetType.E_WALLET,
            'currency': 'RUB',
            'balance': '10000',
            'provider': self.provider.pk
        })
        self.assertRedirects(response, reverse('assets'))
        asset = EWalletAsset.objects.get(name='Yandex Money')
        self.assertEqual(asset.provider_name, 'Yandex')
        self.assertEqual(asset.type, AssetType.E_WALLET)
        self.assertEqual(asset.balance, Decimal('10000.00'))

    def test_edit_e_wallet(self):
        asset = EWalletAsset.objects.create(
            user=self.user,
            name='Qiwi Wallet',
            type=AssetType.E_WALLET,
            currency='RUB',
            provider=self.provider_qiwi
        )
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.post(url, {
            'name': 'Updated Qiwi',
            'type': AssetType.E_WALLET,
            'currency': 'USD',
            'balance': '5000',
            'provider': self.provider_qiwi.pk,
            'is_active': 'on',
        })
        asset.refresh_from_db()
        self.assertEqual(asset.name, 'Updated Qiwi')
        self.assertEqual(asset.provider_name, 'Qiwi')
        self.assertEqual(asset.currency, 'USD')

    def test_e_wallet_edit_page_has_provider_name(self):
        provider = Provider.objects.create(name='Test Provider')
        asset = EWalletAsset.objects.create(
            user=self.user,
            name='Test Wallet',
            type=AssetType.E_WALLET,
            currency='RUB',
            provider=provider
        )
        url = reverse('asset_edit', args=[asset.pk])
        response = self.client.get(url)
        self.assertContains(response, 'provider')
        self.assertContains(response, 'Test Provider')


class ProviderViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')

    def test_banks_page_shows_providers(self):
        Provider.objects.create(name='Qiwi')
        Provider.objects.create(name='YooMoney')
        response = self.client.get(reverse('banks'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Providers')
        self.assertContains(response, 'Qiwi')
        self.assertContains(response, 'YooMoney')

    def test_banks_page_shows_add_provider_button(self):
        response = self.client.get(reverse('banks'))
        self.assertContains(response, 'Add Provider')

    def test_provider_add_get(self):
        response = self.client.get(reverse('provider_add'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add Provider')
        self.assertContains(response, 'Provider Name')

    def test_provider_add_post(self):
        response = self.client.post(reverse('provider_add'), {
            'name': 'WebMoney'
        })
        self.assertRedirects(response, reverse('banks'))
        provider = Provider.objects.get(name='WebMoney')
        self.assertEqual(provider.name, 'WebMoney')

    def test_provider_edit_get(self):
        provider = Provider.objects.create(name='Test Provider')
        url = reverse('provider_edit', args=[provider.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Provider')
        self.assertContains(response, 'Test Provider')

    def test_provider_edit_post(self):
        provider = Provider.objects.create(name='Old Name')
        url = reverse('provider_edit', args=[provider.pk])
        response = self.client.post(url, {
            'name': 'New Name'
        })
        self.assertRedirects(response, reverse('banks'))
        provider.refresh_from_db()
        self.assertEqual(provider.name, 'New Name')

    def test_provider_view_page(self):
        provider = Provider.objects.create(name='Qiwi')
        wallet = EWalletAsset.objects.create(
            user=self.user,
            name='My Qiwi',
            type=AssetType.E_WALLET,
            currency='RUB',
            provider=provider
        )
        url = reverse('provider_view', args=[provider.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Qiwi')
        self.assertContains(response, 'My Qiwi')

    def test_provider_view_shows_e_wallets(self):
        provider = Provider.objects.create(name='YooMoney')
        wallet1 = EWalletAsset.objects.create(
            user=self.user,
            name='Personal Wallet',
            type=AssetType.E_WALLET,
            currency='RUB',
            provider=provider
        )
        wallet2 = EWalletAsset.objects.create(
            user=self.user,
            name='Business Wallet',
            type=AssetType.E_WALLET,
            currency='USD',
            provider=provider
        )
        url = reverse('provider_view', args=[provider.pk])
        response = self.client.get(url)
        self.assertContains(response, 'Personal Wallet')
        self.assertContains(response, 'Business Wallet')

    def test_banks_page_shows_separate_sections_for_banks_and_providers(self):
        Bank.objects.create(name='Sberbank')
        Provider.objects.create(name='Qiwi')
        response = self.client.get(reverse('banks'))
        self.assertContains(response, 'Banks')
        self.assertContains(response, 'Sberbank')
        self.assertContains(response, 'Providers')
        self.assertContains(response, 'Qiwi')


class RecentAssetOrderingViewTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
        self.first = DebitCardAsset.objects.create(
            user=self.user,
            name='First Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.second = DebitCardAsset.objects.create(
            user=self.user,
            name='Second Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )

    def test_transaction_add_records_recent_assets(self):
        self.client.post(reverse('transaction_add'), {
            'type': TransactionType.REFILL,
            'amount': '100',
            'currency': 'RUB',
            'category': 'SALARY',
            'description': '',
            'date': '2026-03-01',
            'time': '12:00',
            'to_asset': self.second.pk,
        })

        self.assertTrue(
            RecentAsset.objects.filter(user=self.user, asset=self.second).exists()
        )

    def test_transaction_edit_records_recent_assets(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50.00'),
            currency='RUB',
            from_asset=self.first,
            to_asset=self.second,
            description='',
            date=timezone.now(),
        )

        self.client.post(reverse('transaction_edit', args=[transaction.pk]), {
            'type': TransactionType.TRANSFER,
            'amount': '50',
            'currency': 'RUB',
            'description': 'Moved',
            'date': '2026-03-01',
            'time': '12:00',
            'from_asset': self.first.pk,
            'to_asset': self.second.pk,
        })

        self.assertTrue(
            RecentAsset.objects.filter(user=self.user, asset=self.first).exists()
        )
        self.assertTrue(
            RecentAsset.objects.filter(user=self.user, asset=self.second).exists()
        )

    def test_transaction_form_puts_recent_assets_first(self):
        RecentAsset.record_usage(self.user, [self.first.pk])
        RecentAsset.record_usage(self.user, [self.second.pk])

        response = self.client.get(reverse('transaction_add'))
        content = response.content.decode()

        self.assertLess(
            content.index('Second Card'),
            content.index('First Card'),
        )


class StatisticsCurrencyConversionTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
        self.rub_asset = DebitCardAsset.objects.create(
            user=self.user,
            name='RUB Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.usd_asset = DebitCardAsset.objects.create(
            user=self.user,
            name='USD Card',
            type=AssetType.DEBIT_CARD,
            currency='USD',
        )
        now = timezone.now()
        self.current_year = now.year
        self.current_month = now.month
        self.test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))

    def test_outcome_totals_convert_mixed_currencies_to_rub(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('100.00'),
            currency='USD',
            from_asset=self.rub_asset,
            from_asset_rate=Decimal('0.011'),
            category='PRODUCTS',
            description='',
            date=self.test_date,
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('5000.00'),
            currency='RUB',
            from_asset=self.rub_asset,
            category='PRODUCTS',
            description='',
            date=self.test_date,
        )

        url = reverse('statistics_month_type', args=[self.current_year, self.current_month, 'outcome'])
        response = self.client.get(url)

        self.assertAlmostEqual(float(response.context['total_outcome']), 14090.91, places=2)
        self.assertAlmostEqual(
            float(response.context['outcome_data'][0]['amount']),
            14090.91,
            places=2,
        )

    def test_income_uses_static_rate_when_no_rub_asset_is_involved(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('10.00'),
            currency='USD',
            to_asset=self.usd_asset,
            category='SALARY',
            description='',
            date=self.test_date,
        )

        url = reverse('statistics_month_type', args=[self.current_year, self.current_month, 'income'])
        response = self.client.get(url)

        self.assertAlmostEqual(float(response.context['total_income']), 900.00, places=2)

    def test_transactions_month_totals_convert_currencies(self):
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('100.00'),
            currency='USD',
            to_asset=self.rub_asset,
            to_asset_rate=Decimal('0.011'),
            category='SALARY',
            description='',
            date=self.test_date,
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('1000.00'),
            currency='RUB',
            from_asset=self.rub_asset,
            category='PRODUCTS',
            description='',
            date=self.test_date,
        )

        response = self.client.get(reverse('transactions'))

        self.assertAlmostEqual(float(response.context['month_income']), 9090.91, places=2)
        self.assertEqual(response.context['month_expense'], Decimal('1000.00'))
        self.assertAlmostEqual(float(response.context['month_balance']), 8090.91, places=2)


class BankImageMediaTest(TestCase):
    PNG_BYTES = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
        b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
        b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
    )

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
        self.media_root = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media_root)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, True)

    def test_banks_page_uses_media_url_for_logo(self):
        Bank.objects.create(name='Media Bank', image='banks/media.png')

        response = self.client.get(reverse('banks'))

        self.assertContains(response, '/media/banks/media.png')

    def test_bank_without_image_uses_static_logo(self):
        Bank.objects.create(name='Sberbank')

        response = self.client.get(reverse('banks'))

        self.assertContains(response, '/static/banks/sberbank.svg')

    def test_bank_logo_has_rounded_corners(self):
        Bank.objects.create(name='Media Bank', image='banks/media.png')

        response = self.client.get(reverse('banks'))

        self.assertContains(response, 'class="bank-logo"')
        self.assertContains(response, 'border-radius: 18.75%')

    def test_migrated_bundled_logo_uses_static_url(self):
        Bank.objects.create(name='Sberbank', image='banks/sberbank.svg')

        response = self.client.get(reverse('banks'))

        self.assertContains(response, '/static/banks/sberbank.svg')
        self.assertNotContains(response, '/media/banks/sberbank.svg')

    def test_bank_static_logo_fallback_is_case_insensitive(self):
        bank = Bank.objects.create(name='sberbank')

        self.assertEqual(bank.image_url, '/static/banks/sberbank.svg')

    def test_bank_without_image_and_unknown_name_has_no_logo_url(self):
        bank = Bank.objects.create(name='Local Credit Union')

        self.assertIsNone(bank.image_url)

    def test_bank_form_accepts_logo_upload(self):
        bank = Bank.objects.create(name='Upload Bank')

        upload = SimpleUploadedFile('logo.png', self.PNG_BYTES, content_type='image/png')
        self.client.post(reverse('bank_edit', args=[bank.pk]), {
            'name': bank.name,
            'cashback_categories_limit': '3',
            'image': upload,
        })

        bank.refresh_from_db()
        self.assertTrue(bank.image.name.startswith('banks/'))

    def test_bank_admin_allows_logo_editing(self):
        admin_user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='adminpass',
        )
        self.client.login(username='admin', password='adminpass')
        bank = Bank.objects.create(name='Admin Bank')

        response = self.client.get(reverse('admin:finance_bank_change', args=[bank.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="image"')


class ProviderImageMediaTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')
        self.media_root = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media_root)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, True)

    def test_provider_without_image_uses_static_logo(self):
        Provider.objects.create(name='Qiwi')

        response = self.client.get(reverse('banks'))

        self.assertContains(response, '/static/providers/qiwi.svg')

    def test_migrated_bundled_provider_logo_uses_static_url(self):
        Provider.objects.create(name='Qiwi', image='providers/qiwi.svg')

        response = self.client.get(reverse('banks'))

        self.assertContains(response, '/static/providers/qiwi.svg')
        self.assertNotContains(response, '/media/providers/qiwi.svg')

    def test_provider_custom_logo_uses_media_url(self):
        provider = Provider.objects.create(name='Custom Wallet', image='providers/custom.png')

        self.assertEqual(provider.image_url, '/media/providers/custom.png')

    def test_provider_static_logo_fallback_is_case_insensitive(self):
        provider = Provider.objects.create(name='qiwi')

        self.assertEqual(provider.image_url, '/static/providers/qiwi.svg')

    def test_provider_without_image_and_unknown_name_has_no_logo_url(self):
        provider = Provider.objects.create(name='Local Wallet')

        self.assertIsNone(provider.image_url)


class TransactionFiltersTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Test Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.client.login(username='testuser', password='testpass123')
        now = timezone.now()
        self.current_year = now.year
        self.current_month = now.month
        self.test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            description='',
            date=self.test_date,
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('200.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            description='',
            date=self.test_date,
        )

    def _listed_transactions(self, response):
        return [
            transaction
            for day_data in response.context['transactions_by_day'].values()
            for transaction in day_data['transactions']
        ]

    def test_transaction_page_has_type_and_category_filters(self):
        response = self.client.get(reverse('transactions'))

        self.assertContains(response, 'name="type"')
        self.assertContains(response, 'name="category"')

    def test_filter_by_operation_type(self):
        response = self.client.get(reverse('transactions'), {'type': TransactionType.WASTE})

        transactions = self._listed_transactions(response)
        self.assertEqual(len(transactions), 1)
        self.assertEqual(transactions[0].type, TransactionType.WASTE)
        self.assertEqual(response.context['selected_type'], TransactionType.WASTE)

    def test_filter_by_category(self):
        response = self.client.get(reverse('transactions'), {'category': 'SALARY'})

        transactions = self._listed_transactions(response)
        self.assertEqual(len(transactions), 1)
        self.assertEqual(transactions[0].category, 'SALARY')

    def test_filter_by_type_and_category(self):
        response = self.client.get(reverse('transactions'), {
            'type': TransactionType.WASTE,
            'category': 'PRODUCTS',
        })

        transactions = self._listed_transactions(response)
        self.assertEqual(len(transactions), 1)
        self.assertEqual(transactions[0].type, TransactionType.WASTE)
        self.assertEqual(transactions[0].category, 'PRODUCTS')

    def test_year_view_shows_whole_year(self):
        Transaction.objects.filter(user=self.user).update(
            date=make_aware(datetime(self.current_year, 1, 15, 12, 0))
        )

        response = self.client.get(reverse('transactions_year', args=[self.current_year]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['period'], 'year')
        self.assertEqual(len(self._listed_transactions(response)), 2)


class StatisticsCategoryLinksTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Test Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.client.login(username='testuser', password='testpass123')
        now = timezone.now()
        self.current_year = now.year
        self.current_month = now.month
        test_date = make_aware(datetime(self.current_year, self.current_month, 15, 12, 0))

        Transaction.objects.create(
            user=self.user,
            type=TransactionType.REFILL,
            amount=Decimal('1000.00'),
            currency='RUB',
            to_asset=self.asset,
            category='SALARY',
            description='',
            date=test_date,
        )
        Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('200.00'),
            currency='RUB',
            from_asset=self.asset,
            category='PRODUCTS',
            description='',
            date=test_date,
        )

    def test_income_category_links_to_filtered_month_page(self):
        response = self.client.get(reverse('statistics_month_type', args=[self.current_year, self.current_month, 'income']))

        expected_url = (
            reverse('transactions_month', args=[self.current_year, self.current_month])
            + '?type=REFILL&category=SALARY'
        )
        self.assertEqual(response.context['income_data'][0]['url'], expected_url)
        self.assertContains(response, '?type=REFILL&amp;category=SALARY')

    def test_outcome_category_links_to_filtered_month_page(self):
        response = self.client.get(reverse('statistics_month_type', args=[self.current_year, self.current_month, 'outcome']))

        expected_url = (
            reverse('transactions_month', args=[self.current_year, self.current_month])
            + '?type=WASTE&category=PRODUCTS'
        )
        self.assertEqual(response.context['outcome_data'][0]['url'], expected_url)

    def test_year_category_link_uses_year_transactions_page(self):
        response = self.client.get(reverse('statistics_year_type', args=[self.current_year, 'income']))

        expected_url = (
            reverse('transactions_year', args=[self.current_year])
            + '?type=REFILL&category=SALARY'
        )
        self.assertEqual(response.context['income_data'][0]['url'], expected_url)


class BankAssetsUiTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='bankui', password='testpass123')
        self.client.login(username='bankui', password='testpass123')
        self.bank = Bank.objects.create(name='UI Bank', cashback_categories_limit=3)

    def _create_bank_card(self, name, balance, digits='1234'):
        asset = create_asset_with_balance(
            self.user, name, AssetType.DEBIT_CARD, 'RUB', Decimal(balance)
        )
        asset.bank = self.bank
        asset.last_4_digits = digits
        asset.save()
        return asset

    def test_bank_page_shows_asset_total_and_card_details(self):
        self._create_bank_card('Main card', '100.00')
        self._create_bank_card('Second card', '50.00', digits='9876')

        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))

        self.assertContains(response, '150.00')
        self.assertContains(response, '•••• 1234')
        self.assertContains(response, '•••• 9876')
        self.assertContains(response, 'asset-row-main')
        self.assertContains(response, 'asset-row-action')

    def test_bank_page_add_asset_link_prefills_bank(self):
        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))

        expected_url = (
            reverse('asset_add')
            + f'?bank={self.bank.pk}&type=DEBIT_CARD'
        )
        self.assertContains(response, expected_url)

    def test_bank_asset_rows_do_not_nest_anchor_tags(self):
        class AnchorNestingParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.depth = 0
                self.has_nested_anchor = False

            def handle_starttag(self, tag, attrs):
                if tag == 'a':
                    if self.depth:
                        self.has_nested_anchor = True
                    self.depth += 1

            def handle_endtag(self, tag):
                if tag == 'a' and self.depth:
                    self.depth -= 1

        self._create_bank_card('Main card', '100.00')
        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))
        parser = AnchorNestingParser()
        parser.feed(response.content.decode())

        self.assertFalse(parser.has_nested_anchor)

    def test_bank_page_empty_assets_state_prefills_bank(self):
        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))

        self.assertContains(response, 'No assets in this bank yet')
        self.assertContains(response, 'Add the first asset')

    def test_bank_page_shows_selected_category_limit(self):
        from finance.models import (
            BankCashbackCategory,
            BankCashbackMonth,
            BankCashbackMonthCategory,
            BankCashbackSelection,
            CashbackCategory,
        )

        today = timezone.now()
        month = BankCashbackMonth.objects.create(
            bank=self.bank,
            user=self.user,
            year=today.year,
            month=today.month,
        )
        category = CashbackCategory.objects.create(name='Groceries')
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month,
            category=category,
            percent=Decimal('5.0'),
            limit=Decimal('1000.00'),
        )
        bank_category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=category,
            percent=Decimal('5.0'),
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=bank_category,
            user=self.user,
            is_selected=True,
        )

        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))

        self.assertContains(response, 'Groceries')
        self.assertContains(response, '5.0%')
        self.assertContains(response, '≤ 1000 ₽')

    def test_bank_page_cashback_form_uses_reversed_action(self):
        today = timezone.now()
        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))

        expected_action = reverse(
            'bank_save_month_selection',
            args=[self.bank.pk, today.year, today.month],
        )
        self.assertContains(response, f'action="{expected_action}"')
        self.assertContains(response, 'currentSelectedIds')
        self.assertContains(response, 'nextSelectedIds')

    def test_bank_page_cashback_modal_has_data_url(self):
        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))

        expected_url = reverse('bank_add_new_category', args=[self.bank.pk])
        self.assertContains(response, f'data-add-category-url="{expected_url}"')

    def test_cashback_limits_page_renders(self):
        today = timezone.now()
        response = self.client.get(
            reverse(
                'bank_cashback_edit',
                args=[self.bank.pk, today.year, today.month],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Cashback Limits')
        self.assertContains(response, self.bank.name)

    def test_bank_page_blocks_adding_categories_over_month_limit(self):
        from finance.models import (
            BankCashbackCategory,
            BankCashbackMonth,
            BankCashbackMonthCategory,
            BankCashbackSelection,
            CashbackCategory,
        )

        today = timezone.now()
        month = BankCashbackMonth.objects.create(
            bank=self.bank,
            user=self.user,
            year=today.year,
            month=today.month,
            max_categories=1,
        )
        selected_category = CashbackCategory.objects.create(name='Selected category')
        available_category = CashbackCategory.objects.create(name='Available category')

        for category in (selected_category, available_category):
            BankCashbackMonthCategory.objects.create(
                bank_cashback_month=month,
                category=category,
                percent=Decimal('5.0'),
            )
            BankCashbackCategory.objects.create(
                bank=self.bank,
                category=category,
                percent=Decimal('5.0'),
            )

        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=BankCashbackCategory.objects.get(
                bank=self.bank, category=selected_category
            ),
            user=self.user,
            is_selected=True,
        )

        response = self.client.get(reverse('bank_view', args=[self.bank.pk]))

        self.assertContains(response, 'Category limit reached')
        self.assertContains(response, 'Available category')


class AssetPrefillUiTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='prefill', password='testpass123')
        self.client.login(username='prefill', password='testpass123')
        self.bank = Bank.objects.create(name='Prefill Bank')
        self.provider = Provider.objects.create(name='Prefill Wallet')

    def test_asset_add_prefills_bank_from_query(self):
        url = reverse('asset_add') + f'?bank={self.bank.pk}&type=DEBIT_CARD'
        response = self.client.get(url)

        self.assertEqual(response.context['prefill_bank'], self.bank)
        self.assertEqual(response.context['prefill_type'], AssetType.DEBIT_CARD)
        self.assertContains(response, f'<option value="{self.bank.pk}" selected>', html=False)
        self.assertContains(response, 'Adding an asset to')

    def test_asset_add_prefills_provider_from_query(self):
        url = reverse('asset_add') + f'?provider={self.provider.pk}&type=E_WALLET'
        response = self.client.get(url)

        self.assertEqual(response.context['prefill_provider'], self.provider)
        self.assertEqual(response.context['prefill_type'], AssetType.E_WALLET)
        self.assertContains(response, f'<option value="{self.provider.pk}" selected>', html=False)
        self.assertContains(response, 'Adding an e-wallet to')

    def test_asset_add_ignores_invalid_prefill(self):
        response = self.client.get(reverse('asset_add') + '?bank=999999&type=UNKNOWN')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['prefill_bank'])
        self.assertEqual(response.context['prefill_type'], '')


class CashbackOverviewUiTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='overview', password='testpass123')
        self.client.login(username='overview', password='testpass123')
        self.bank = Bank.objects.create(name='Overview Bank', cashback_categories_limit=3)

    def test_overview_lists_unconfigured_banks(self):
        response = self.client.get(reverse('cashback_overview'))

        self.assertContains(response, 'Overview Bank')
        self.assertContains(response, 'Not configured for this month')
        self.assertContains(response, 'Set up')

    def test_overview_empty_state_still_mentions_no_data(self):
        response = self.client.get(reverse('cashback_overview'))

        self.assertContains(response, 'No cashback data for this month')

    def test_overview_card_has_selection_limit_data(self):
        from finance.models import (
            BankCashbackCategory,
            BankCashbackMonth,
            BankCashbackSelection,
            CashbackCategory,
        )

        today = timezone.now()
        month = BankCashbackMonth.objects.create(
            bank=self.bank,
            user=self.user,
            year=today.year,
            month=today.month,
        )
        category = CashbackCategory.objects.create(name='Groceries')
        bank_category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=category,
            percent=Decimal('5.0'),
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=bank_category,
            user=self.user,
            is_selected=True,
        )

        response = self.client.get(
            reverse('cashback_overview_month', args=[today.year, today.month])
        )

        self.assertContains(response, 'data-max-categories="3"')
        self.assertContains(response, 'data-selected-count="1"')
        self.assertContains(response, 'Configure percentages')
        self.assertContains(response, 'Groceries')

    def test_overview_shows_category_limit(self):
        from finance.models import (
            BankCashbackCategory,
            BankCashbackMonth,
            BankCashbackMonthCategory,
            BankCashbackSelection,
            CashbackCategory,
        )

        today = timezone.now()
        month = BankCashbackMonth.objects.create(
            bank=self.bank,
            user=self.user,
            year=today.year,
            month=today.month,
        )
        category = CashbackCategory.objects.create(name='Cafes')
        BankCashbackMonthCategory.objects.create(
            bank_cashback_month=month,
            category=category,
            percent=Decimal('4.0'),
            limit=Decimal('500.00'),
        )
        bank_category = BankCashbackCategory.objects.create(
            bank=self.bank,
            category=category,
            percent=Decimal('4.0'),
        )
        BankCashbackSelection.objects.create(
            bank_cashback_month=month,
            bank_cashback_category=bank_category,
            user=self.user,
            is_selected=True,
        )

        response = self.client.get(
            reverse('cashback_overview_month', args=[today.year, today.month])
        )

        self.assertContains(response, '≤ 500 ₽')
        self.assertContains(response, '4.0%')


class BanksPageUiTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='banksui', password='testpass123')
        self.client.login(username='banksui', password='testpass123')

    def test_banks_page_shows_cashback_navigation(self):
        Bank.objects.create(name='Nav Bank', cashback_categories_limit=4)
        response = self.client.get(reverse('banks'))

        self.assertContains(response, 'Cashback')
        self.assertContains(response, '4 cashback categories')

    def test_banks_page_empty_state_invites_first_bank(self):
        response = self.client.get(reverse('banks'))

        self.assertContains(response, 'No banks yet')
        self.assertContains(response, 'Add your first bank')


class CashbackCategoriesUiTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='catsui', password='testpass123')
        self.client.login(username='catsui', password='testpass123')

    def test_categories_page_shows_count_and_empty_linked_category(self):
        from finance.models import CashbackCategory

        CashbackCategory.objects.create(name='No Icon Category')
        response = self.client.get(reverse('cashback_categories_list'))

        self.assertContains(response, '1 category available')
        self.assertContains(response, 'No Icon Category')
        self.assertContains(response, 'No linked expense category')

    def test_categories_page_empty_state(self):
        response = self.client.get(reverse('cashback_categories_list'))

        self.assertContains(response, 'No cashback categories yet')
        self.assertContains(response, 'Create your first category')
