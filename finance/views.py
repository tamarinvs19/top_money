from django.utils import timezone
from django.utils.timezone import make_aware
import calendar
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from math import ceil, log
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db import models, transaction
from django.http import JsonResponse, HttpResponse, Http404
from django.conf import settings
from django import forms
from django.views.decorators.http import require_POST
from urllib.parse import urlencode
import os
import shutil

from finance.models import Asset, Transaction, AssetType, TransactionType, WasteCategory, RefillCategory, BrokerageAccountType, get_asset_type_label
from finance.models import CashAsset, DebitCardAsset, DepositAsset, CreditCardAsset, BrokerageAsset, SavingAccount, EWalletAsset, Bank, BANKS, BankAsset, Provider, PROVIDERS, CashbackCategory
from finance.models import InvitationCode, BankCashbackCategory, BankCashbackMonth, BankCashbackSelection, CashbackCategory, BankCashbackMonthCategory, RecentAsset
from finance.models import ShoppingPlan, ShoppingItem, invalidate_shopping_items_cache, shopping_item_option_data
from finance.models import Family, FamilyMembership
from finance.forms import FamilyForm, ShoppingItemForm, ShoppingPlanForm
from finance.exchange_rate import ExchangeRateService
from finance.currency import CurrencyConverter


DEFAULT_TRANSACTION_TIME = '12:00'


def transaction_shopping_items_context(user, transaction=None):
    """Return selectable shopping items and currently attached item ids."""
    options = list(ShoppingItem.selectable_for_user(user))
    if transaction is None:
        return options, set()

    selected_ids = {
        str(pk) for pk in transaction.shopping_items.values_list('pk', flat=True)
    }
    known_ids = {option['id'] for option in options}
    missing_ids = selected_ids - known_ids
    if missing_ids:
        for item in (
            ShoppingItem.accessible_to(user)
            .filter(pk__in=missing_ids)
            .select_related('plan')
        ):
            options.append(shopping_item_option_data(item))
    return options, selected_ids


def selected_shopping_item_ids_from_post(request, transaction=None):
    """Resolve submitted shopping item ids limited to accessible items."""
    allowed_ids = {
        option['id']
        for option in transaction_shopping_items_context(request.user, transaction)[0]
    }

    selected = []
    for raw_id in request.POST.getlist('shopping_items'):
        try:
            item_id = str(uuid.UUID(str(raw_id)))
        except (TypeError, ValueError, AttributeError):
            continue
        if item_id in allowed_ids and item_id not in selected:
            selected.append(item_id)
    return selected


def cashback_month_for_user(bank, year, month, user):
    """Return the user's cashback month, falling back to legacy unowned rows."""
    months = BankCashbackMonth.objects.filter(bank=bank, year=year, month=month)
    return months.filter(user=user).first() or months.filter(user__isnull=True).first()


def get_or_create_cashback_month(bank, year, month, user):
    cashback_month = cashback_month_for_user(bank, year, month, user)
    if cashback_month is not None:
        if cashback_month.user_id is None:
            cashback_month.user = user
            cashback_month.save(update_fields=['user'])
        return cashback_month, False
    return BankCashbackMonth.objects.create(
        bank=bank,
        user=user,
        year=year,
        month=month,
        common_limit=None,
        max_categories=None,
    ), True


def cashback_selection_queryset(cashback_month, user):
    """Return selections owned by the user, including legacy unowned rows."""
    return BankCashbackSelection.objects.filter(
        models.Q(user=user) | models.Q(user__isnull=True),
        bank_cashback_month=cashback_month,
    )


def cashback_selection_for_user(cashback_month, bank_category, user):
    selections = BankCashbackSelection.objects.filter(
        bank_cashback_month=cashback_month,
        bank_cashback_category=bank_category,
    )
    selection = selections.filter(user=user).first()
    if selection is None:
        selection = selections.filter(user__isnull=True).first()
        if selection is not None:
            selection.user = user
            selection.save(update_fields=['user'])
    return selection


def set_cashback_selection(cashback_month, bank_category, user, is_selected):
    selection = cashback_selection_for_user(cashback_month, bank_category, user)
    if selection is None:
        selection = BankCashbackSelection.objects.create(
            bank_cashback_month=cashback_month,
            bank_cashback_category=bank_category,
            user=user,
            is_selected=is_selected,
        )
    elif selection.is_selected != is_selected:
        selection.is_selected = is_selected
        selection.save(update_fields=['is_selected'])
    return selection


def transaction_amount_in_rub(transaction):
    if transaction.currency == CurrencyConverter.BASE_CURRENCY:
        return transaction.amount

    for asset, rate in (
        (transaction.from_asset, transaction.from_asset_rate),
        (transaction.to_asset, transaction.to_asset_rate),
    ):
        if asset and asset.currency == CurrencyConverter.BASE_CURRENCY and rate:
            return CurrencyConverter.to_base(transaction.amount, transaction.currency, rate)

    return CurrencyConverter.to_base(transaction.amount, transaction.currency)


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def asset_totals_by_currency(assets) -> dict:
    """Return per-currency balances for a list of assets."""
    totals = {}
    for asset in assets:
        totals[asset.currency] = totals.get(asset.currency, Decimal('0')) + asset.balance
    return totals


def month_date_range(year: int, month: int) -> tuple[datetime, datetime]:
    last_day = calendar.monthrange(year, month)[1]
    return (
        make_aware(datetime(year, month, 1)),
        make_aware(datetime(year, month, last_day, 23, 59, 59, 999999)),
    )


def build_monthly_statistics(user, end_year: int, end_month: int, months: int) -> dict:
    """Build income/outcome/balance buckets for a sequence of months."""
    months = max(int(months), 1)
    start_year, start_month = shift_month(end_year, end_month, -(months - 1))
    start_date, _ = month_date_range(start_year, start_month)
    _, end_date = month_date_range(end_year, end_month)

    transactions = (
        Transaction.objects.filter(
            user=user,
            date__gte=start_date,
            date__lte=end_date,
            type__in=[TransactionType.REFILL, TransactionType.WASTE],
        )
        .exclude(exclude_from_stats=True)
        .select_related('from_asset', 'to_asset')
    )

    buckets = []
    buckets_by_index = {}
    for offset in range(months):
        year, month = shift_month(start_year, start_month, offset)
        bucket = {
            'year': year,
            'month': month,
            'label': f'{month:02d}/{year}',
            'short_label': f'{calendar.month_abbr[month]} {year}',
            'income': Decimal('0'),
            'outcome': Decimal('0'),
            'balance': Decimal('0'),
            'savings_rate': Decimal('0'),
        }
        buckets.append(bucket)
        buckets_by_index[year * 12 + (month - 1)] = bucket

    for transaction in transactions:
        local_date = timezone.localtime(transaction.date)
        bucket = buckets_by_index.get(local_date.year * 12 + (local_date.month - 1))
        if bucket is None:
            continue
        amount = transaction_amount_in_rub(transaction)
        if transaction.type == TransactionType.REFILL:
            bucket['income'] += amount
        elif transaction.type == TransactionType.WASTE:
            bucket['outcome'] += amount

    total_income = Decimal('0')
    total_outcome = Decimal('0')
    for bucket in buckets:
        bucket['balance'] = bucket['income'] - bucket['outcome']
        if bucket['income'] > 0:
            bucket['savings_rate'] = bucket['balance'] / bucket['income'] * 100
        total_income += bucket['income']
        total_outcome += bucket['outcome']

    total_balance = total_income - total_outcome
    return {
        'months': buckets,
        'start_year': start_year,
        'start_month': start_month,
        'end_year': end_year,
        'end_month': end_month,
        'total_income': total_income,
        'total_outcome': total_outcome,
        'total_balance': total_balance,
        'average_income': total_income / months,
        'average_outcome': total_outcome / months,
        'average_balance': total_balance / months,
        'average_savings_rate': (
            total_balance / total_income * 100 if total_income > 0 else Decimal('0')
        ),
    }


def calculate_fire(
    current_investments: Decimal,
    monthly_contribution: Decimal,
    annual_return: Decimal,
    annual_expenses: Decimal,
    withdrawal_rate: Decimal,
) -> dict:
    """Calculate a FIRE target and an estimated time to reach it."""
    if annual_expenses <= 0 or withdrawal_rate <= 0:
        return {
            'fire_number': Decimal('0'),
            'fire_progress': Decimal('0'),
            'months_to_fire': None,
            'fire_years': None,
            'fire_remaining_months': None,
            'fire_date': None,
        }

    fire_number = annual_expenses / (withdrawal_rate / Decimal('100'))
    fire_progress = (
        current_investments / fire_number * 100 if fire_number > 0 else Decimal('0')
    )

    if current_investments >= fire_number:
        months_to_fire = 0
    else:
        monthly_contribution = max(monthly_contribution, Decimal('0'))
        monthly_rate = (1 + float(annual_return) / 100) ** (1 / 12) - 1
        if monthly_rate <= 0:
            if monthly_contribution <= 0:
                months_to_fire = None
            else:
                months_to_fire = ceil(
                    float((fire_number - current_investments) / monthly_contribution)
                )
        else:
            numerator = float(fire_number) * monthly_rate + float(monthly_contribution)
            denominator = (
                float(current_investments) * monthly_rate + float(monthly_contribution)
            )
            if numerator <= 0 or denominator <= 0:
                months_to_fire = None
            else:
                months_to_fire = max(
                    ceil(log(numerator / denominator) / log(1 + monthly_rate)),
                    0,
                )

    fire_date = None
    fire_years = None
    fire_remaining_months = None
    if months_to_fire is not None:
        today = timezone.localdate()
        year, month = shift_month(today.year, today.month, months_to_fire)
        day = min(today.day, calendar.monthrange(year, month)[1])
        fire_date = datetime(year, month, day).date()
        fire_years = months_to_fire // 12
        fire_remaining_months = months_to_fire % 12

    return {
        'fire_number': fire_number,
        'fire_progress': fire_progress,
        'months_to_fire': months_to_fire,
        'fire_years': fire_years,
        'fire_remaining_months': fire_remaining_months,
        'fire_date': fire_date,
    }


def investment_overview(user) -> dict:
    """Return current investment assets and their share of total assets."""
    investment_types = {
        AssetType.BROKERAGE.value,
        AssetType.DEPOSIT.value,
        AssetType.SAVING_ACCOUNT.value,
    }
    total_assets = Decimal('0')
    investment_assets = Decimal('0')

    for asset in Asset.objects.select_subclasses().filter(user=user, is_active=True):
        balance = CurrencyConverter.to_base(asset.balance, asset.currency)
        total_assets += balance
        if asset.type in investment_types:
            investment_assets += balance

    investment_ratio = (
        investment_assets / total_assets * 100 if total_assets > 0 else Decimal('0')
    )
    return {
        'total_assets': total_assets,
        'investment_assets': investment_assets,
        'investment_ratio': investment_ratio,
    }


class SignupForm(UserCreationForm):
    invitation_code = forms.CharField(max_length=32, required=True, label='Invitation Code')
    
    def clean_invitation_code(self):
        code = self.cleaned_data.get('invitation_code', '').strip()
        if not code:
            raise forms.ValidationError('Invitation code is required.')
        try:
            invitation = InvitationCode.objects.get(code=code)
            if invitation.is_used:
                raise forms.ValidationError('This invitation code has already been used.')
        except InvitationCode.DoesNotExist:
            raise forms.ValidationError('Invalid invitation code.')
        return code


def signup(request):
    if request.method == 'POST':
        form = SignupForm(request.POST)
        if form.is_valid():
            user = form.save()
            code = InvitationCode.objects.get(code=form.cleaned_data['invitation_code'])
            code.used_by = user
            code.used_at = timezone.now()
            code.save()
            login(request, user)
            return redirect('transactions')
    else:
        form = SignupForm(initial={
            'invitation_code': request.GET.get('invitation_code', '').strip(),
        })
    return render(request, 'registration/signup.html', {'form': form})


@login_required
def transactions(request, year=None, month=None, asset_uuid=None):
    today = timezone.localdate()
    period = 'month'
    if year is None:
        year = today.year
        month = today.month
    elif month is None:
        period = 'year'
    
    if period == 'year':
        start_date = make_aware(datetime(int(year), 1, 1))
        end_date = make_aware(datetime(int(year), 12, 31, 23, 59, 59, 999999))
        prev_date = int(year) - 1
        next_date = int(year) + 1
    else:
        current_date = make_aware(datetime(int(year), int(month), 1))
        prev_date = current_date - timedelta(days=1)
        next_date = current_date + timedelta(days=31)
        next_date = next_date.replace(day=1)
        start_date = current_date
        if int(month) == 12:
            end_date = make_aware(datetime(int(year) + 1, 1, 1)) - timedelta(seconds=1)
        else:
            from calendar import monthrange
            _, days = monthrange(int(year), int(month))
            end_date = make_aware(datetime(int(year), int(month), days, 23, 59, 59, 999999))
    
    transactions_list = Transaction.objects.filter(
        user=request.user,
        date__gte=start_date,
        date__lte=end_date
    ).select_related('from_asset', 'to_asset').order_by('-date')
    
    if asset_uuid:
        transactions_list = transactions_list.filter(
            models.Q(from_asset_id=asset_uuid) | models.Q(to_asset_id=asset_uuid)
        )

    transaction_types = TransactionType.choices
    waste_categories = WasteCategory.choices
    refill_categories = RefillCategory.choices

    valid_types = {value for value, _ in transaction_types}
    valid_categories = (
        {value for value, _ in waste_categories}
        | {value for value, _ in refill_categories}
    )
    selected_type = request.GET.get('type', '')
    if selected_type not in valid_types:
        selected_type = ''
    selected_category = request.GET.get('category', '')
    if selected_category not in valid_categories:
        selected_category = ''

    if selected_type:
        transactions_list = transactions_list.filter(type=selected_type)
    if selected_category:
        transactions_list = transactions_list.filter(category=selected_category)

    transactions_list = list(transactions_list)
    asset_ids = {
        asset_id
        for t in transactions_list
        for asset_id in (t.from_asset_id, t.to_asset_id)
        if asset_id
    }
    if asset_ids:
        assets_by_id = {
            asset.pk: asset
            for asset in Asset.objects.select_subclasses().select_related(
                'debitcardasset__bank',
                'creditcardasset__bank',
                'depositasset__bank',
                'savingaccount__bank',
                'ewalletasset__provider',
            ).filter(pk__in=asset_ids)
        }
        for t in transactions_list:
            from_asset = assets_by_id.get(t.from_asset_id)
            if from_asset is not None:
                t.from_asset = from_asset
            to_asset = assets_by_id.get(t.to_asset_id)
            if to_asset is not None:
                t.to_asset = to_asset

    if period == 'year':
        if asset_uuid:
            prev_url = reverse('transactions_year_asset', args=[prev_date, asset_uuid])
            next_url = reverse('transactions_year_asset', args=[next_date, asset_uuid])
        else:
            prev_url = reverse('transactions_year', args=[prev_date])
            next_url = reverse('transactions_year', args=[next_date])
    else:
        if asset_uuid:
            prev_url = reverse(
                'transactions_month_asset',
                args=[prev_date.year, prev_date.month, asset_uuid],
            )
            next_url = reverse(
                'transactions_month_asset',
                args=[next_date.year, next_date.month, asset_uuid],
            )
        else:
            prev_url = reverse('transactions_month', args=[prev_date.year, prev_date.month])
            next_url = reverse('transactions_month', args=[next_date.year, next_date.month])
    
    grouped = {}
    for t in transactions_list:
        day = t.local_date
        if day not in grouped:
            grouped[day] = {'transactions': [], 'day_total': Decimal('0')}
        grouped[day]['transactions'].append(t)
        
        if t.type == TransactionType.REFILL:
            amount = transaction_amount_in_rub(t)
        elif t.type == TransactionType.WASTE:
            amount = -transaction_amount_in_rub(t)
        else:
            amount = Decimal('0')
        grouped[day]['day_total'] += amount
    
    month_income = Decimal('0')
    month_expense = Decimal('0')
    
    for day_data in grouped.values():
        for t in day_data['transactions']:
            if t.type == TransactionType.REFILL:
                month_income += transaction_amount_in_rub(t)
            elif t.type == TransactionType.WASTE:
                month_expense += transaction_amount_in_rub(t)
    
    month_balance = month_income - month_expense
    transaction_count = sum(len(day_data['transactions']) for day_data in grouped.values())
    
    return render(request, 'transactions.html', {
        'transactions_by_day': grouped,
        'transaction_count': transaction_count,
        'year': int(year),
        'month': int(month) if month is not None else None,
        'period': period,
        'asset': Asset.objects.filter(id=asset_uuid).first() or "",
        'prev_url': prev_url,
        'next_url': next_url,
        'transaction_types': transaction_types,
        'waste_categories': waste_categories,
        'refill_categories': refill_categories,
        'selected_type': selected_type,
        'selected_category': selected_category,
        'month_income': month_income,
        'month_expense': month_expense,
        'month_balance': month_balance,
    })


@login_required
def transaction_add(request, year=None, month=None, day=None):
    if year and month and day:
        initial_date = make_aware(datetime(int(year), int(month), int(day), 12, 0))
    elif year and month:
        initial_date = make_aware(datetime(int(year), int(month), 1, 12, 0))
    else:
        initial_date = timezone.localtime().replace(
            hour=12, minute=0, second=0, microsecond=0
        )
    
    assets = RecentAsset.order_assets(
        request.user,
        Asset.objects.select_subclasses().filter(user=request.user, is_active=True),
    )
    
    if request.method == 'POST':
        t_type = request.POST.get('type')
        amount = Decimal(request.POST.get('amount'))
        currency = request.POST.get('currency')
        category = request.POST.get('category') or ''
        description = request.POST.get('description')
        date_str = request.POST.get('date')
        time_str = request.POST.get('time') or DEFAULT_TRANSACTION_TIME
        date = make_aware(datetime.strptime(f'{date_str} {time_str}', '%Y-%m-%d %H:%M'))
        
        from_asset_id = request.POST.get('from_asset')
        to_asset_id = request.POST.get('to_asset')
        from_asset_rate = Decimal(request.POST.get('from_asset_rate', '1'))
        to_asset_rate = Decimal(request.POST.get('to_asset_rate', '1'))
        commission_rate = Decimal(request.POST.get('commission_rate', '0') or '0')
        commission_type = request.POST.get('commission_type', 'PERCENT')
        
        transaction = Transaction.objects.create(
            user=request.user,
            type=t_type,
            amount=amount,
            currency=currency,
            category=category,
            description=description,
            exclude_from_stats=request.POST.get('exclude_from_stats') == 'on',
            date=date,
            from_asset_id=from_asset_id if from_asset_id else None,
            from_asset_rate=from_asset_rate,
            to_asset_id=to_asset_id if to_asset_id else None,
            to_asset_rate=to_asset_rate,
            commission_rate=commission_rate,
            commission_type=commission_type,
        )
        transaction.shopping_items.set(selected_shopping_item_ids_from_post(request))
        RecentAsset.record_usage(request.user, [transaction.from_asset_id, transaction.to_asset_id])
        
        url = reverse('transactions_month', kwargs={'year': date.year, 'month': date.month})
        return redirect(f'{url}#day-{date.strftime("%Y-%m-%d")}')
    
    cancel_url = reverse('transactions_month', kwargs={'year': initial_date.year, 'month': initial_date.month})
    shopping_items, selected_shopping_item_ids = transaction_shopping_items_context(request.user)
    return render(request, 'transaction_form.html', {
        'assets': assets,
        'shopping_items': shopping_items,
        'selected_shopping_item_ids': selected_shopping_item_ids,
        'transaction_types': [t for t in TransactionType.choices if t[0] != TransactionType.CHANGING_BALANCE],
        'transaction_categories': WasteCategory.choices,
        'refill_categories': RefillCategory.choices,
        'initial_date': initial_date.strftime('%Y-%m-%d'),
        'cancel_url': f'{cancel_url}#day-{initial_date.strftime("%Y-%m-%d")}',
    })


@login_required
def transaction_edit(request, pk):
    transaction = get_object_or_404(Transaction, pk=pk, user=request.user)
    assets = RecentAsset.order_assets(
        request.user,
        Asset.objects.select_subclasses().filter(user=request.user, is_active=True),
    )
    
    if request.method == 'POST':
        transaction.type = request.POST.get('type')
        transaction.amount = Decimal(request.POST.get('amount'))
        transaction.currency = request.POST.get('currency')
        transaction.category = request.POST.get('category') or ''
        transaction.description = request.POST.get('description')
        time_str = request.POST.get('time') or timezone.localtime(transaction.date).strftime('%H:%M')
        transaction.date = make_aware(datetime.strptime(f"{request.POST.get('date')} {time_str}", '%Y-%m-%d %H:%M'))
        
        from_asset_id = request.POST.get('from_asset')
        to_asset_id = request.POST.get('to_asset')
        from_asset_rate = Decimal(request.POST.get('from_asset_rate', '1'))
        to_asset_rate = Decimal(request.POST.get('to_asset_rate', '1'))
        commission_rate = Decimal(request.POST.get('commission_rate', '0') or '0')
        commission_type = request.POST.get('commission_type', 'PERCENT')
        
        transaction.from_asset_id = from_asset_id if from_asset_id else None
        transaction.from_asset_rate = from_asset_rate
        transaction.to_asset_id = to_asset_id if to_asset_id else None
        transaction.to_asset_rate = to_asset_rate
        transaction.commission_rate = commission_rate
        transaction.commission_type = commission_type
        transaction.exclude_from_stats = request.POST.get('exclude_from_stats') == 'on'
        selected_shopping_items = selected_shopping_item_ids_from_post(
            request,
            transaction,
        )
        transaction.save()
        transaction.shopping_items.set(selected_shopping_items)
        RecentAsset.record_usage(request.user, [transaction.from_asset_id, transaction.to_asset_id])
        
        local_date = timezone.localtime(transaction.date)
        url = reverse('transactions_month', kwargs={'year': local_date.year, 'month': local_date.month})
        return redirect(f'{url}#day-{local_date.strftime("%Y-%m-%d")}')
    
    local_date = timezone.localtime(transaction.date)
    cancel_url = reverse('transactions_month', kwargs={'year': local_date.year, 'month': local_date.month})
    shopping_items, selected_shopping_item_ids = transaction_shopping_items_context(
        request.user,
        transaction,
    )
    return render(request, 'transaction_form.html', {
        'transaction': transaction,
        'assets': assets,
        'shopping_items': shopping_items,
        'selected_shopping_item_ids': selected_shopping_item_ids,
        'transaction_types': [t for t in TransactionType.choices if t[0] != TransactionType.CHANGING_BALANCE],
        'transaction_categories': WasteCategory.choices,
        'refill_categories': RefillCategory.choices,
        'initial_date': local_date.strftime('%Y-%m-%d'),
        'cancel_url': f'{cancel_url}#day-{local_date.strftime("%Y-%m-%d")}',
    })


@login_required
def assets(request):
    assets_list = Asset.objects.select_subclasses().filter(user=request.user, is_active=True)
    
    grouped = {}
    total_by_currency = {}
    
    for asset in assets_list:
        asset_type = get_asset_type_label(asset.type)
        if asset_type not in grouped:
            grouped[asset_type] = {'assets': [], 'totals_by_currency': {}}
        grouped[asset_type]['assets'].append(asset)
        
        if asset.currency not in grouped[asset_type]['totals_by_currency']:
            grouped[asset_type]['totals_by_currency'][asset.currency] = Decimal('0')
        grouped[asset_type]['totals_by_currency'][asset.currency] += asset.balance
        
        if asset.currency not in total_by_currency:
            total_by_currency[asset.currency] = Decimal('0')
        total_by_currency[asset.currency] += asset.balance
    
    return render(request, 'assets.html', {
        'assets_by_type': grouped,
        'total_by_currency': total_by_currency,
    })


@login_required
def asset_add(request):
    if request.method == 'POST':
        name = request.POST.get('name')
        asset_type = request.POST.get('type')
        currency = request.POST.get('currency')
        balance = Decimal(request.POST.get('balance', '0'))

        if asset_type == AssetType.CASH:
            asset = CashAsset.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
                location=request.POST.get('location', ''),
            )
        elif asset_type == AssetType.DEBIT_CARD:
            asset = DebitCardAsset.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
                bank_id=request.POST.get('bank') or None,
                last_4_digits=request.POST.get('last_4_digits', ''),
            )
        elif asset_type == AssetType.CREDIT_CARD:
            asset = CreditCardAsset.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
                bank_id=request.POST.get('bank') or None,
                credit_limit=request.POST.get('credit_limit') or None,
                grace_period_days=request.POST.get('grace_period_days') or None,
                last_4_digits=request.POST.get('last_4_digits', ''),
                billing_day=request.POST.get('billing_day') or None,
            )
        elif asset_type == AssetType.DEPOSIT:
            renewal_date = request.POST.get('renewal_date')
            asset = DepositAsset.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
                bank_id=request.POST.get('bank') or None,
                interest_rate=request.POST.get('interest_rate') or None,
                term_months=request.POST.get('term_months') or None,
                renewal_date=renewal_date if renewal_date else None,
                is_capitalized=request.POST.get('is_capitalized') == 'on',
            )
        elif asset_type == AssetType.SAVING_ACCOUNT:
            asset = SavingAccount.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
                bank_id=request.POST.get('bank') or None,
                interest_rate=request.POST.get('interest_rate') or None,
            )
        elif asset_type == AssetType.BROKERAGE:
            asset = BrokerageAsset.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
                broker_name=request.POST.get('broker_name', ''),
                account_number=request.POST.get('account_number', ''),
                brokerage_account_type=request.POST.get('brokerage_account_type', ''),
            )
        elif asset_type == AssetType.E_WALLET:
            asset = EWalletAsset.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
                provider_id=request.POST.get('provider') or None,
            )
        else:
            asset = Asset.objects.create(
                user=request.user,
                name=name,
                type=asset_type,
                currency=currency,
            )
        
        if balance != 0:
            Transaction.objects.create(
                user=request.user,
                type=TransactionType.CHANGING_BALANCE,
                amount=balance,
                currency=currency,
                to_asset=asset,
                to_asset_rate=Decimal('1'),
                description='Initial balance',
                date=timezone.now()
            )
        
        return redirect('assets')
    
    prefill_type = request.GET.get('type', '')
    if prefill_type not in AssetType.values:
        prefill_type = ''

    def query_object(model, key):
        value = request.GET.get(key)
        if not value:
            return None
        try:
            return model.objects.filter(pk=value).first()
        except (TypeError, ValueError):
            return None

    prefill_bank = query_object(Bank, 'bank')
    prefill_provider = query_object(Provider, 'provider')

    bank_asset_types = {
        AssetType.DEBIT_CARD,
        AssetType.CREDIT_CARD,
        AssetType.DEPOSIT,
        AssetType.SAVING_ACCOUNT,
    }
    if prefill_bank and prefill_type not in bank_asset_types:
        prefill_type = AssetType.DEBIT_CARD
    if prefill_provider and prefill_type != AssetType.E_WALLET:
        prefill_type = AssetType.E_WALLET

    return render(request, 'asset_form.html', {
        'asset_types': AssetType.choices,
        'brokerage_account_types': BrokerageAccountType.choices,
        'banks': Bank.objects.all(),
        'providers': Provider.objects.all(),
        'prefill_type': prefill_type,
        'prefill_bank': prefill_bank,
        'prefill_provider': prefill_provider,
    })


@login_required
def asset_edit(request, pk):
    asset = get_object_or_404(Asset, pk=pk, user=request.user)
    current_balance = asset.balance

    if asset.type == AssetType.CASH:
        asset = get_object_or_404(CashAsset, pk=pk)
    elif asset.type == AssetType.DEBIT_CARD:
        asset = get_object_or_404(DebitCardAsset, pk=pk)
    elif asset.type == AssetType.CREDIT_CARD:
        asset = get_object_or_404(CreditCardAsset, pk=pk)
    elif asset.type == AssetType.DEPOSIT:
        asset = get_object_or_404(DepositAsset, pk=pk)
    elif asset.type == AssetType.SAVING_ACCOUNT:
        asset = get_object_or_404(SavingAccount, pk=pk)
    elif asset.type == AssetType.BROKERAGE:
        asset = get_object_or_404(BrokerageAsset, pk=pk)
    elif asset.type == AssetType.E_WALLET:
        asset = get_object_or_404(EWalletAsset, pk=pk)
    
    if request.method == 'POST':
        asset.name = request.POST.get('name')
        asset.currency = request.POST.get('currency')
        asset.is_active = request.POST.get('is_active') == 'on'
        
        new_balance = Decimal(request.POST.get('balance', '0'))
        
        if asset.type == AssetType.CASH:
            asset.location = request.POST.get('location', '')
        elif asset.type == AssetType.DEBIT_CARD:
            asset.bank_id = request.POST.get('bank') or None
            asset.last_4_digits = request.POST.get('last_4_digits', '')
        elif asset.type == AssetType.CREDIT_CARD:
            asset.bank_id = request.POST.get('bank') or None
            asset.credit_limit = request.POST.get('credit_limit') or None
            asset.grace_period_days = request.POST.get('grace_period_days') or None
            asset.last_4_digits = request.POST.get('last_4_digits', '')
            asset.billing_day = request.POST.get('billing_day') or None
        elif asset.type == AssetType.DEPOSIT:
            asset.bank_id = request.POST.get('bank') or None
            asset.interest_rate = request.POST.get('interest_rate') or None
            asset.term_months = request.POST.get('term_months') or None
            asset.renewal_date = request.POST.get('renewal_date') or None
            asset.is_capitalized = request.POST.get('is_capitalized') == 'on'
        elif asset.type == AssetType.SAVING_ACCOUNT:
            asset.bank_id = request.POST.get('bank') or None
            asset.interest_rate = request.POST.get('interest_rate') or None
        elif asset.type == AssetType.BROKERAGE:
            asset.broker_name = request.POST.get('broker_name', '')
            asset.account_number = request.POST.get('account_number', '')
            asset.brokerage_account_type = request.POST.get('brokerage_account_type', '')
        elif asset.type == AssetType.E_WALLET:
            asset.provider_id = request.POST.get('provider') or None
        
        if new_balance != current_balance:
            balance_diff = new_balance - current_balance
            if balance_diff > 0:
                Transaction.objects.create(
                    user=request.user,
                    type=TransactionType.CHANGING_BALANCE,
                    amount=abs(balance_diff),
                    currency=asset.currency,
                    to_asset=asset,
                    to_asset_rate=Decimal('1'),
                    description='Balance correction',
                    date=timezone.now()
                )
            else:
                Transaction.objects.create(
                    user=request.user,
                    type=TransactionType.CHANGING_BALANCE,
                    amount=abs(balance_diff),
                    currency=asset.currency,
                    from_asset=asset,
                    from_asset_rate=Decimal('1'),
                    description='Balance correction',
                    date=timezone.now()
                )
        
        asset.save()
        return redirect('assets')
    
    return render(request, 'asset_form.html', {
        'asset': asset,
        'asset_types': AssetType.choices,
        'brokerage_account_types': BrokerageAccountType.choices,
        'banks': Bank.objects.all(),
        'providers': Provider.objects.all(),
    })


@login_required
def asset_delete(request, pk):
    asset = get_object_or_404(Asset, pk=pk, user=request.user)
    if request.method == 'POST':
        asset.delete()
        return redirect('assets')
    return HttpResponse(f"Delete asset: {asset.name}")


@login_required
def statistics(request, year=None, month=None, stat_type='outcome'):
    today = timezone.localdate()

    query_stat_type = request.GET.get('stat_type')
    if query_stat_type in ['income', 'outcome']:
        stat_type = query_stat_type
    if stat_type not in ['income', 'outcome']:
        stat_type = 'outcome'

    if year is None:
        jump_period = request.GET.get('period', 'month')
        jump_month = request.GET.get('month', '').strip()
        jump_year = request.GET.get('year', '').strip()

        if jump_month:
            try:
                parsed = datetime.strptime(jump_month, '%Y-%m')
            except ValueError:
                parsed = None
            if parsed is not None:
                year = parsed.year
                month = parsed.month if jump_period == 'month' else None
        elif jump_year:
            try:
                year = int(jump_year)
                month = None
            except ValueError:
                pass

    if year is None:
        year = today.year
        month = today.month
        period = 'month'
    elif month is None:
        month = 1
        period = 'year'
    else:
        period = 'month'
    
    if period == 'year':
        start_date = make_aware(datetime(int(year), 1, 1))
        end_date = make_aware(datetime(int(year), 12, 31, 23, 59, 59, 999999))
        prev_year = int(year) - 1
        next_year = int(year) + 1
        prev_date = prev_year
        next_date = next_year
    else:
        current_date = make_aware(datetime(int(year), int(month), 1))
        start_date = current_date
        if int(month) == 12:
            end_date = make_aware(datetime(int(year) + 1, 1, 1)) - timedelta(seconds=1)
        else:
            from calendar import monthrange
            _, days = monthrange(int(year), int(month))
            end_date = make_aware(datetime(int(year), int(month), days, 23, 59, 59, 999999))
        prev_year = int(year)
        next_year = int(year)
        if int(month) == 1:
            prev_year = int(year) - 1
            prev_month = 12
        else:
            prev_month = int(month) - 1
        if int(month) == 12:
            next_year = int(year) + 1
            next_month = 1
        else:
            next_month = int(month) + 1
        prev_date = (prev_year, prev_month)
        next_date = (next_year, next_month)
    
    transactions_list = Transaction.objects.filter(
        user=request.user,
        date__gte=start_date,
        date__lte=end_date
    ).select_related('from_asset', 'to_asset').exclude(
        type=TransactionType.CHANGING_BALANCE
    ).exclude(exclude_from_stats=True)
    
    income_by_category = {}
    outcome_by_category = {}
    total_income = Decimal('0')
    total_outcome = Decimal('0')
    
    for t in transactions_list:
        if t.type == TransactionType.REFILL:
            cat = t.category if t.category else 'OTHER_REFILL'
            amount = transaction_amount_in_rub(t)
            income_by_category[cat] = income_by_category.get(cat, Decimal('0')) + amount
            total_income += amount
        elif t.type == TransactionType.WASTE:
            cat = t.category if t.category else 'OTHER_WASTE'
            amount = transaction_amount_in_rub(t)
            outcome_by_category[cat] = outcome_by_category.get(cat, Decimal('0')) + amount
            total_outcome += amount
    
    income_sorted = sorted(income_by_category.items(), key=lambda x: x[1], reverse=True)
    outcome_sorted = sorted(outcome_by_category.items(), key=lambda x: x[1], reverse=True)
    
    def format_category(cat):
        for choice in RefillCategory.choices:
            if choice[0] == cat:
                return choice[1]
        for choice in WasteCategory.choices:
            if choice[0] == cat:
                return choice[1]
        return cat
    
    def category_filter_url(category, transaction_type):
        params = urlencode({'type': transaction_type, 'category': category})
        if period == 'year':
            base_url = reverse('transactions_year', args=[year])
        else:
            base_url = reverse('transactions_month', args=[year, month])
        return f'{base_url}?{params}'

    income_data = []
    colors = ['#ff6b6b', '#ffa07a', '#ffd93d', '#6bcb77', '#4d96ff', '#9b59b6', '#ff9ff3', '#54a0ff', '#5f27cd', '#48dbfb', '#ff9f43', '#ee5a24', '#009432', '#1289A7', '#D980FA']
    for i, (cat, amount) in enumerate(income_sorted):
        percent = (amount / total_income * 100) if total_income > 0 else 0
        income_data.append({
            'category': format_category(cat),
            'code': cat,
            'url': category_filter_url(cat, TransactionType.REFILL),
            'amount': amount,
            'percent': percent,
            'color': colors[i % len(colors)],
        })
    
    outcome_data = []
    for i, (cat, amount) in enumerate(outcome_sorted):
        percent = (amount / total_outcome * 100) if total_outcome > 0 else 0
        outcome_data.append({
            'category': format_category(cat),
            'code': cat,
            'url': category_filter_url(cat, TransactionType.WASTE),
            'amount': amount,
            'percent': percent,
            'color': colors[i % len(colors)],
        })

    total_balance = total_income - total_outcome
    savings_rate = (
        total_balance / total_income * 100 if total_income > 0 else Decimal('0')
    )
    period_months = 1 if period == 'month' else 12
    average_income = total_income / period_months
    average_outcome = total_outcome / period_months
    investment = investment_overview(request.user)
    latest = timezone.localdate()
    last_year_stats = build_monthly_statistics(
        request.user, latest.year, latest.month, 12
    )
    monthly_contribution = max(
        last_year_stats['average_income'] - last_year_stats['average_outcome'],
        Decimal('0'),
    )
    fire = calculate_fire(
        investment['investment_assets'],
        monthly_contribution,
        Decimal('7'),
        last_year_stats['average_outcome'] * 12,
        Decimal('4'),
    )
    
    return render(request, 'statistics.html', {
        'year': int(year),
        'month': int(month),
        'period': period,
        'prev_year': prev_date[0] if period == 'month' else prev_date,
        'prev_month': prev_date[1] if period == 'month' else None,
        'next_year': next_date[0] if period == 'month' else next_date,
        'next_month': next_date[1] if period == 'month' else None,
        'stat_type': stat_type,
        'income_data': income_data,
        'outcome_data': outcome_data,
        'total_income': total_income,
        'total_outcome': total_outcome,
        'total_balance': total_balance,
        'savings_rate': savings_rate,
        'average_income': average_income,
        'average_outcome': average_outcome,
        'investment_assets': investment['investment_assets'],
        'investment_ratio': investment['investment_ratio'],
        'fire_number': fire['fire_number'],
        'fire_progress': fire['fire_progress'],
        'fire_years': fire['fire_years'],
        'fire_remaining_months': fire['fire_remaining_months'],
    })


@login_required
def statistics_dynamics(request):
    today = timezone.localdate()
    try:
        months = int(request.GET.get('months', 12))
    except (TypeError, ValueError):
        months = 12
    months = min(max(months, 2), 36)

    end_year = today.year
    end_month = today.month
    end_value = request.GET.get('end', '').strip()
    if end_value:
        try:
            parsed = datetime.strptime(end_value, '%Y-%m')
        except ValueError:
            parsed = None
        if parsed is not None:
            end_year = parsed.year
            end_month = parsed.month

    monthly_stats = build_monthly_statistics(
        request.user, end_year, end_month, months
    )
    months_data = monthly_stats['months']
    chart_data = {
        'labels': [item['short_label'] for item in months_data],
        'income': [float(item['income']) for item in months_data],
        'outcome': [float(item['outcome']) for item in months_data],
        'balance': [float(item['balance']) for item in months_data],
        'average_income': float(monthly_stats['average_income']),
        'average_outcome': float(monthly_stats['average_outcome']),
        'average_balance': float(monthly_stats['average_balance']),
    }

    prev_year, prev_month = shift_month(end_year, end_month, -months)
    next_year, next_month = shift_month(end_year, end_month, months)
    return render(request, 'statistics_dynamics.html', {
        'months': months,
        'period_options': [6, 12, 24, 36],
        'end_year': end_year,
        'end_month': end_month,
        'end_value': f'{end_year}-{end_month:02d}',
        'prev_end_value': f'{prev_year}-{prev_month:02d}',
        'next_end_value': f'{next_year}-{next_month:02d}',
        'months_data': months_data,
        'chart_data': chart_data,
        'total_income': monthly_stats['total_income'],
        'total_outcome': monthly_stats['total_outcome'],
        'total_balance': monthly_stats['total_balance'],
        'average_income': monthly_stats['average_income'],
        'average_outcome': monthly_stats['average_outcome'],
        'average_balance': monthly_stats['average_balance'],
        'average_savings_rate': monthly_stats['average_savings_rate'],
    })


@login_required
def statistics_investments(request):
    investment = investment_overview(request.user)
    today = timezone.localdate()
    last_year_stats = build_monthly_statistics(
        request.user, today.year, today.month, 12
    )
    average_monthly_income = last_year_stats['average_income']
    average_monthly_outcome = last_year_stats['average_outcome']
    default_monthly_contribution = max(
        average_monthly_income - average_monthly_outcome,
        Decimal('0'),
    )
    default_annual_expenses = average_monthly_outcome * 12
    default_annual_return = Decimal('7')
    default_withdrawal_rate = Decimal('4')
    fire = calculate_fire(
        investment['investment_assets'],
        default_monthly_contribution,
        default_annual_return,
        default_annual_expenses,
        default_withdrawal_rate,
    )

    return render(request, 'statistics_investments.html', {
        **investment,
        **fire,
        'average_monthly_income': average_monthly_income,
        'average_monthly_outcome': average_monthly_outcome,
        'default_monthly_contribution': default_monthly_contribution,
        'default_annual_expenses': default_annual_expenses,
        'default_annual_return': default_annual_return,
        'default_withdrawal_rate': default_withdrawal_rate,
    })


@login_required
def profile(request):
    family = Family.for_user(request.user)
    return render(request, 'profile.html', {
        'user': request.user,
        'family': family,
        'family_form': FamilyForm() if family is None else None,
    })


@login_required
def family_detail(request):
    family = Family.for_user(request.user)
    if family is None:
        return render(request, 'family.html', {
            'family': None,
            'form': FamilyForm(),
        })

    shared_plans = (
        ShoppingPlan.objects
        .filter(is_family_shared=True, user__family_membership__family=family)
        .select_related('user')
        .annotate(total_items=models.Count('items'))
    )
    return render(request, 'family.html', {
        'family': family,
        'memberships': family.memberships.select_related('user').order_by('joined_at'),
        'invite_url': request.build_absolute_uri(
            reverse('family_join', kwargs={'token': family.invite_token})
        ),
        'shared_plans': shared_plans,
    })


@login_required
def family_create(request):
    if Family.for_user(request.user) is not None:
        return redirect('family')

    if request.method != 'POST':
        return redirect('family')

    form = FamilyForm(request.POST)
    if form.is_valid():
        with transaction.atomic():
            family = form.save(commit=False)
            family.created_by = request.user
            family.save()
            FamilyMembership.objects.create(family=family, user=request.user)
        return redirect('family')

    return render(request, 'family.html', {
        'family': None,
        'form': form,
    })


@login_required
def family_join(request, token):
    family = get_object_or_404(Family, invite_token=token)
    current_membership = getattr(request.user, 'family_membership', None)

    if current_membership is not None:
        if current_membership.family_id == family.pk:
            return redirect('family')
        return render(request, 'family_join.html', {
            'family': family,
            'current_family': current_membership.family,
        })

    if request.method == 'POST':
        FamilyMembership.objects.get_or_create(family=family, user=request.user)
        return redirect('family')

    return render(request, 'family_join.html', {'family': family})


@login_required
def export_transactions(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment

    transactions = Transaction.objects.filter(
        user=request.user
    ).select_related('from_asset', 'to_asset').order_by('-date')

    wb = Workbook()
    ws = wb.active
    ws.title = "Transactions"

    headers = ['Date', 'Type', 'Category', 'Amount', 'Currency', 'From Asset', 'To Asset', 'From Asset Rate', 'To Asset Rate', 'Commission Rate', 'Description']
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = Font(bold=True)

    for row, t in enumerate(transactions, 2):
        ws.cell(row=row, column=1, value=timezone.localtime(t.date).strftime('%Y-%m-%d %H:%M'))
        ws.cell(row=row, column=2, value=t.get_type_display())
        ws.cell(row=row, column=3, value=t.category or '')
        ws.cell(row=row, column=4, value=float(t.amount))
        ws.cell(row=row, column=5, value=t.currency)
        ws.cell(row=row, column=6, value=f'{t.from_asset.type}: {t.from_asset.name}' if t.from_asset else '')
        ws.cell(row=row, column=7, value=f'{t.to_asset.type}: {t.to_asset.name}' if t.to_asset else '')
        ws.cell(row=row, column=8, value=float(t.from_asset_rate) if t.from_asset_rate else 1.0)
        ws.cell(row=row, column=9, value=float(t.to_asset_rate) if t.to_asset_rate else 1.0)
        ws.cell(row=row, column=10, value=float(t.commission_rate) if t.commission_rate else 0.0)
        ws.cell(row=row, column=11, value=t.description or '')

    for col in ws.columns:
        max_length = 0
        column = col[0].column_letter
        for cell in col:
            if cell.value:
                max_length = max(max_length, len(str(cell.value)))
        ws.column_dimensions[column].width = min(max_length + 2, 50)

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="transactions.xlsx"'
    wb.save(response)
    return response


import csv
import io


def import_transactions_csv(request, csv_file):
    assets = {f"{a.type}: {a.name}": a for a in Asset.objects.filter(user=request.user)}
    
    decoded = csv_file.read().decode('utf-8-sig')
    reader = csv.reader(io.StringIO(decoded))
    
    headers = next(reader)
    date_idx = headers.index('Date') if 'Date' in headers else 0
    type_idx = headers.index('Type') if 'Type' in headers else 1
    category_idx = headers.index('Category') if 'Category' in headers else 2
    amount_idx = headers.index('Amount') if 'Amount' in headers else 3
    currency_idx = headers.index('Currency') if 'Currency' in headers else 4
    from_asset_idx = headers.index('From Asset') if 'From Asset' in headers else 5
    to_asset_idx = headers.index('To Asset') if 'To Asset' in headers else 6
    from_asset_rate_idx = headers.index('From Asset Rate') if 'From Asset Rate' in headers else -1
    to_asset_rate_idx = headers.index('To Asset Rate') if 'To Asset Rate' in headers else -1
    commission_rate_idx = headers.index('Commission Rate') if 'Commission Rate' in headers else -1
    description_idx = headers.index('Description') if 'Description' in headers else 7
    
    imported_count = 0
    for row in reader:
        if not row[date_idx]:
            continue
        
        date_str = row[date_idx]
        if isinstance(date_str, str):
            t_date = make_aware(datetime.strptime(date_str, '%Y-%m-%d %H:%M'))
        else:
            t_date = make_aware(date_str)
        
        t_type_str = row[type_idx] if type_idx < len(row) else ''
        t_type = TransactionType.WASTE
        for choice in TransactionType.choices:
            if choice[1].lower() == t_type_str.lower():
                t_type = choice[0]
                break
        
        category = row[category_idx] if category_idx < len(row) and row[category_idx] else ''
        amount = Decimal(str(row[amount_idx])) if amount_idx < len(row) else Decimal('0')
        currency = row[currency_idx] if currency_idx < len(row) else 'RUB'
        
        from_asset_name = row[from_asset_idx] if from_asset_idx < len(row) else ''
        to_asset_name = row[to_asset_idx] if to_asset_idx < len(row) else ''
        description = row[description_idx] if description_idx < len(row) and row[description_idx] else ''
        
        from_asset = assets.get(from_asset_name) if from_asset_name else None
        to_asset = assets.get(to_asset_name) if to_asset_name else None
        
        if from_asset_rate_idx >= 0 and from_asset_rate_idx < len(row) and row[from_asset_rate_idx]:
            from_asset_rate = Decimal(str(row[from_asset_rate_idx]))
        else:
            from_asset_rate = Decimal('1')
        
        if to_asset_rate_idx >= 0 and to_asset_rate_idx < len(row) and row[to_asset_rate_idx]:
            to_asset_rate = Decimal(str(row[to_asset_rate_idx]))
        else:
            to_asset_rate = Decimal('1')
        
        if commission_rate_idx >= 0 and commission_rate_idx < len(row) and row[commission_rate_idx]:
            commission_rate = Decimal(str(row[commission_rate_idx]))
        else:
            commission_rate = Decimal('0')
        
        Transaction.objects.create(
            user=request.user,
            type=t_type,
            amount=amount,
            currency=currency,
            category=category,
            description=description,
            date=t_date,
            from_asset=from_asset,
            from_asset_rate=from_asset_rate,
            to_asset=to_asset,
            to_asset_rate=to_asset_rate,
            commission_rate=commission_rate,
        )
        imported_count += 1
    
    return render(request, 'profile.html', {
        'user': request.user,
        'success': f'Successfully imported {imported_count} transactions'
    })


@login_required
def import_transactions(request):
    if request.method == 'POST':
        excel_file = request.FILES.get('file')
        if not excel_file:
            return render(request, 'profile.html', {
                'user': request.user,
                'error': 'No file selected'
            })
        
        try:
            file_name = excel_file.name.lower()
            if file_name.endswith('.csv'):
                return import_transactions_csv(request, excel_file)
            
            from openpyxl import load_workbook
            
            wb = load_workbook(excel_file)
            ws = wb.active
            
            headers = [cell.value for cell in ws[1]]
            date_idx = headers.index('Date') if 'Date' in headers else 0
            type_idx = headers.index('Type') if 'Type' in headers else 1
            category_idx = headers.index('Category') if 'Category' in headers else 2
            amount_idx = headers.index('Amount') if 'Amount' in headers else 3
            currency_idx = headers.index('Currency') if 'Currency' in headers else 4
            from_asset_idx = headers.index('From Asset') if 'From Asset' in headers else 5
            to_asset_idx = headers.index('To Asset') if 'To Asset' in headers else 6
            from_asset_rate_idx = headers.index('From Asset Rate') if 'From Asset Rate' in headers else -1
            to_asset_rate_idx = headers.index('To Asset Rate') if 'To Asset Rate' in headers else -1
            commission_rate_idx = headers.index('Commission Rate') if 'Commission Rate' in headers else -1
            description_idx = headers.index('Description') if 'Description' in headers else 7
            
            assets = {f"{a.type}: {a.name}": a for a in Asset.objects.filter(user=request.user)}
            
            imported_count = 0
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row[date_idx]:
                    continue
                
                date_str = row[date_idx]
                if isinstance(date_str, str):
                    t_date = make_aware(datetime.strptime(date_str, '%Y-%m-%d %H:%M'))
                else:
                    t_date = make_aware(date_str)
                
                t_type_str = row[type_idx] if type_idx < len(row) else ''
                t_type = TransactionType.WASTE
                for choice in TransactionType.choices:
                    if choice[1].lower() == t_type_str.lower():
                        t_type = choice[0]
                        break
                
                category = row[category_idx] if category_idx < len(row) and row[category_idx] else ''
                amount = Decimal(str(row[amount_idx])) if amount_idx < len(row) else Decimal('0')
                currency = row[currency_idx] if currency_idx < len(row) else 'RUB'
                
                from_asset_name = row[from_asset_idx] if from_asset_idx < len(row) else ''
                to_asset_name = row[to_asset_idx] if to_asset_idx < len(row) else ''
                description = row[description_idx] if description_idx < len(row) and row[description_idx] else ''
                
                from_asset = assets.get(from_asset_name) if from_asset_name else None
                to_asset = assets.get(to_asset_name) if to_asset_name else None
                
                if from_asset_rate_idx >= 0 and from_asset_rate_idx < len(row) and row[from_asset_rate_idx]:
                    from_asset_rate = Decimal(str(row[from_asset_rate_idx]))
                else:
                    from_asset_rate = Decimal('1')
                
                if to_asset_rate_idx >= 0 and to_asset_rate_idx < len(row) and row[to_asset_rate_idx]:
                    to_asset_rate = Decimal(str(row[to_asset_rate_idx]))
                else:
                    to_asset_rate = Decimal('1')
                
                if commission_rate_idx >= 0 and commission_rate_idx < len(row) and row[commission_rate_idx]:
                    commission_rate = Decimal(str(row[commission_rate_idx]))
                else:
                    commission_rate = Decimal('0')
                
                Transaction.objects.create(
                    user=request.user,
                    type=t_type,
                    amount=amount,
                    currency=currency,
                    category=category,
                    description=description,
                    date=t_date,
                    from_asset=from_asset,
                    from_asset_rate=from_asset_rate,
                    to_asset=to_asset,
                    to_asset_rate=to_asset_rate,
                    commission_rate=commission_rate,
                )
                imported_count += 1
            
            return render(request, 'profile.html', {
                'user': request.user,
                'success': f'Successfully imported {imported_count} transactions'
            })
        except Exception as e:
            return render(request, 'profile.html', {
                'user': request.user,
                'error': f'Error importing file: {str(e)}'
            })
    
    return redirect('profile')


@login_required
def transaction_delete(request, pk):
    transaction = get_object_or_404(Transaction, pk=pk, user=request.user)
    if request.method == 'POST':
        t_date = timezone.localtime(transaction.date)
        transaction.delete()
        url = reverse('transactions_month', kwargs={'year': t_date.year, 'month': t_date.month})
        return redirect(f'{url}#day-{t_date.strftime("%Y-%m-%d")}')
    return HttpResponse(f"Delete transaction: {transaction.id}")


def api_exchange_rate(request):
    from_currency = request.GET.get('from', 'RUB')
    to_currency = request.GET.get('to', 'RUB')
    date_str = request.GET.get('date')

    at_date = None
    if date_str:
        try:
            at_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            pass

    rate = ExchangeRateService.get_rate(from_currency, to_currency, at_date)
    return JsonResponse({'rate': str(rate)})


@login_required
def banks(request):
    banks_list = Bank.objects.all()
    providers_list = Provider.objects.all()
    return render(request, 'banks.html', {'banks': banks_list, 'providers': providers_list})


@login_required
def bank_add(request):
    if request.method == 'POST':
        name = request.POST.get('name')
        image = request.FILES.get('image')
        Bank.objects.create(name=name, image=image)
        return redirect('banks')
    return render(request, 'bank_form.html')


@login_required
def bank_edit(request, pk):
    bank = get_object_or_404(Bank, pk=pk)
    if request.method == 'POST':
        bank.name = request.POST.get('name')
        if request.FILES.get('image'):
            bank.image = request.FILES.get('image')
        bank.cashback_categories_limit = int(request.POST.get('cashback_categories_limit', 3))
        bank.save()
        return redirect('banks')
    return render(request, 'bank_form.html', {'bank': bank})


@login_required
def bank_view(request, pk):
    bank = get_object_or_404(Bank, pk=pk)
    assets = []
    for asset_class in [DebitCardAsset, CreditCardAsset, DepositAsset, SavingAccount]:
        assets.extend(
            asset_class.objects.filter(bank=bank, user=request.user).select_related('bank')
        )
    assets.sort(key=lambda asset: (asset.get_type_display(), asset.name))

    today = timezone.now()
    current_year = today.year
    current_month = today.month

    if current_month == 12:
        next_year = current_year + 1
        next_month = 1
    else:
        next_year = current_year
        next_month = current_month + 1

    current_month_obj = cashback_month_for_user(bank, current_year, current_month, request.user)
    next_month_obj = cashback_month_for_user(bank, next_year, next_month, request.user)

    def get_month_data(month_obj):
        """Get selected and available categories for a specific month."""
        if not month_obj:
            return None, [], [], {}, {}
        
        # Get selections for this month owned by the current user
        selections = cashback_selection_queryset(month_obj, request.user).filter(
            is_selected=True
        ).select_related('bank_cashback_category__category')
        
        selected_ids = set(s.bank_cashback_category_id for s in selections)
        
        # Selected bank cashback categories
        selected = [s.bank_cashback_category for s in selections]
        selected.sort(key=lambda category: category.category.name)
        
        # Get month-specific category configs
        month_cat_configs = BankCashbackMonthCategory.objects.filter(
            bank_cashback_month=month_obj
        )
        month_category_ids = {}
        month_category_values = {}
        for mc in month_cat_configs:
            month_category_ids[mc.category_id] = True
            month_category_values[mc.category_id] = {
                'percent': mc.percent,
                'limit': mc.limit
            }
        
        # Available: BankCashbackCategory objects for this bank that are not selected
        # and have been configured for this month via BankCashbackMonthCategory
        available = list(
            BankCashbackCategory.objects.filter(
                bank=bank,
                category_id__in=month_category_ids
            ).exclude(id__in=selected_ids).select_related('category')
        )

        # Prefer the user's month-specific percent/limit over the shared bank value.
        for cat in selected + available:
            values = month_category_values.get(cat.category_id)
            if values:
                cat.percent = values['percent']
                cat.limit = values['limit']
        
        return month_obj, selected, available, month_category_ids, month_category_values

    current_month_obj, current_selected, current_available, current_month_cat_ids, current_month_cat_values = get_month_data(current_month_obj)
    next_month_obj, next_selected, next_available, next_month_cat_ids, next_month_cat_values = get_month_data(next_month_obj)

    # Get all cashback categories for the modal
    all_cashback_categories = CashbackCategory.objects.all()

    return render(request, 'bank_view.html', {
        'bank': bank,
        'assets': assets,
        'asset_count': len(assets),
        'asset_totals_by_currency': asset_totals_by_currency(assets),
        'current_year': current_year,
        'current_month': current_month,
        'next_year': next_year,
        'next_month': next_month,
        'current_month_obj': current_month_obj,
        'next_month_obj': next_month_obj,
        'current_selected': current_selected,
        'current_available': current_available,
        'next_selected': next_selected,
        'next_available': next_available,
        'current_max_categories': (
            current_month_obj.get_max_categories()
            if current_month_obj else bank.cashback_categories_limit
        ),
        'next_max_categories': (
            next_month_obj.get_max_categories()
            if next_month_obj else bank.cashback_categories_limit
        ),
        'current_month_category_ids': current_month_cat_ids,
        'next_month_category_ids': next_month_cat_ids,
        'current_month_category_values': current_month_cat_values,
        'next_month_category_values': next_month_cat_values,
        'all_cashback_categories': all_cashback_categories,
    })


@login_required
def add_cashback_categories(request, pk, year, month):
    bank = get_object_or_404(Bank, pk=pk)

    cashback_month, created = get_or_create_cashback_month(
        bank, int(year), int(month), request.user
    )

    # Get all cashback categories and create bank-specific ones
    for cashback_cat in CashbackCategory.objects.all():
        BankCashbackCategory.objects.get_or_create(
            bank=bank,
            category=cashback_cat,
            defaults={
                'percent': Decimal('1.0'),
                'limit': None
            }
        )

    return redirect('bank_view', pk=pk)


@login_required
def select_cashback_category(request, pk, year, month, category_id):
    bank = get_object_or_404(Bank, pk=pk)
    cashback_month = cashback_month_for_user(bank, int(year), int(month), request.user)
    if cashback_month is None:
        raise Http404
    category = get_object_or_404(BankCashbackCategory, pk=category_id, bank=bank)

    selection = cashback_selection_for_user(cashback_month, category, request.user)
    created = selection is None
    if created:
        selection = BankCashbackSelection.objects.create(
            bank_cashback_month=cashback_month,
            bank_cashback_category=category,
            user=request.user,
            is_selected=True,
        )

    selected_count = cashback_selection_queryset(
        cashback_month, request.user
    ).filter(is_selected=True).count()

    max_categories = cashback_month.get_max_categories()

    if created:
        if selected_count > max_categories:
            selection.is_selected = False
            selection.save(update_fields=['is_selected'])
        return redirect('bank_view', pk=pk)

    if selection.is_selected:
        selection.is_selected = False
        selection.save(update_fields=['is_selected'])
    elif selected_count < max_categories:
        selection.is_selected = True
        selection.save(update_fields=['is_selected'])

    return redirect('bank_view', pk=pk)


@login_required
def bank_cashback_edit(request, pk, year, month):
    bank = get_object_or_404(Bank, pk=pk)
    cashback_month, created = get_or_create_cashback_month(
        bank, int(year), int(month), request.user
    )

    if request.method == 'POST':
        common_limit = request.POST.get('common_limit')
        cashback_month.common_limit = Decimal(common_limit) if common_limit else None
        max_categories = request.POST.get('max_categories')
        cashback_month.max_categories = int(max_categories) if max_categories else None
        cashback_month.save()
        return redirect('bank_view', pk=pk)

    return render(request, 'bank_cashback_edit.html', {
        'bank': bank,
        'cashback_month': cashback_month,
    })


@login_required
def provider_add(request):
    if request.method == 'POST':
        name = request.POST.get('name')
        image = request.FILES.get('image')
        Provider.objects.create(name=name, image=image)
        return redirect('banks')
    return render(request, 'provider_form.html')


@login_required
def provider_edit(request, pk):
    provider = get_object_or_404(Provider, pk=pk)
    if request.method == 'POST':
        provider.name = request.POST.get('name')
        if request.FILES.get('image'):
            provider.image = request.FILES.get('image')
        provider.save()
        return redirect('banks')
    return render(request, 'provider_form.html', {'provider': provider})


@login_required
def provider_view(request, pk):
    provider = get_object_or_404(Provider, pk=pk)
    assets = list(
        EWalletAsset.objects.filter(
            provider=provider,
            user=request.user,
        ).select_related('provider')
    )
    return render(request, 'provider_view.html', {
        'provider': provider,
        'assets': assets,
        'asset_count': len(assets),
        'asset_totals_by_currency': asset_totals_by_currency(assets),
    })


@login_required
def cashback_overview(request, year=None, month=None):
    today = timezone.now()
    if year is None:
        year = today.year
    if month is None:
        month = today.month

    year = int(year)
    month = int(month)

    if month == 1:
        prev_year = year - 1
        prev_month = 12
    else:
        prev_year = year
        prev_month = month - 1

    if month == 12:
        next_year = year + 1
        next_month = 1
    else:
        next_year = year
        next_month = month + 1

    banks_with_cashback = []
    banks_without_cashback = []
    all_banks = Bank.objects.all()
    selected_total = 0

    for bank in all_banks:
        cashback_month = cashback_month_for_user(bank, year, month, request.user)
        if cashback_month:
            selections = cashback_selection_queryset(
                cashback_month, request.user
            ).filter(
                is_selected=True
            ).select_related('bank_cashback_category__category')
            
            selected_ids = set(s.bank_cashback_category_id for s in selections)
            categories = [s.bank_cashback_category for s in selections]
            categories.sort(key=lambda category: category.category.name)
            
            # Get month-specific category configs to scope available categories
            month_cat_configs = BankCashbackMonthCategory.objects.filter(
                bank_cashback_month=cashback_month
            )
            month_category_ids = set(mc.category_id for mc in month_cat_configs)
            month_category_values = {
                mc.category_id: {'percent': mc.percent, 'limit': mc.limit}
                for mc in month_cat_configs
            }
            
            # Get BankCashbackCategory for this month only, excluding selected ones
            all_bank_cats = list(
                BankCashbackCategory.objects.filter(
                    bank=bank,
                    category_id__in=month_category_ids
                ).exclude(id__in=selected_ids).select_related('category')
            )

            # Prefer the user's month-specific percent/limit over the shared bank value.
            for cat in categories + all_bank_cats:
                values = month_category_values.get(cat.category_id)
                if values:
                    cat.percent = values['percent']
                    cat.limit = values['limit']
            
            selected_total += len(categories)
            banks_with_cashback.append({
                'bank': bank,
                'cashback_month': cashback_month,
                'categories': categories,
                'selected_count': len(categories),
                'max_categories': cashback_month.get_max_categories(),
                'available': list(all_bank_cats),
                'selected_ids': selected_ids,
            })
        else:
            banks_without_cashback.append(bank)

    return render(request, 'cashback_overview.html', {
        'year': year,
        'month': month,
        'prev_year': prev_year,
        'prev_month': prev_month,
        'next_year': next_year,
        'next_month': next_month,
        'banks_with_cashback': banks_with_cashback,
        'banks_without_cashback': banks_without_cashback,
        'configured_bank_count': len(banks_with_cashback),
        'selected_total': selected_total,
    })


@login_required
def cashback_overview_save(request, pk, year, month):
    """
    Save category selections from cashback overview page.
    """
    bank = get_object_or_404(Bank, pk=pk)
    cashback_month, created = get_or_create_cashback_month(
        bank, int(year), int(month), request.user
    )
    
    if request.method == 'POST':
        selected_ids_str = request.POST.getlist('selected_ids[]')
        selected_ids = [int(cid) for cid in selected_ids_str if cid.strip()]
        
        # Deselect all of the current user's selections first
        cashback_selection_queryset(cashback_month, request.user).update(is_selected=False)
        
        # Select the chosen ones (up to max limit)
        max_categories = cashback_month.get_max_categories()
        selected_count = 0
        
        for bank_cat_id in selected_ids:
            if selected_count >= max_categories:
                break
            try:
                bank_cat = BankCashbackCategory.objects.get(pk=bank_cat_id, bank=bank)
                set_cashback_selection(cashback_month, bank_cat, request.user, True)
                selected_count += 1
            except BankCashbackCategory.DoesNotExist:
                pass
    
    return redirect('cashback_overview_month', year=year, month=month)


@login_required
def cashback_overview_select(request, year, month, bank_id):
    bank = get_object_or_404(Bank, pk=bank_id)
    cashback_month, created_month = get_or_create_cashback_month(
        bank, int(year), int(month), request.user
    )
    category_id = request.POST.get('category_id')

    if category_id:
        category = get_object_or_404(BankCashbackCategory, pk=category_id, bank=bank)
        selection = cashback_selection_for_user(cashback_month, category, request.user)
        created = selection is None
        if created:
            selection = BankCashbackSelection.objects.create(
                bank_cashback_month=cashback_month,
                bank_cashback_category=category,
                user=request.user,
                is_selected=True,
            )

        selected_count = cashback_selection_queryset(
            cashback_month, request.user
        ).filter(is_selected=True).count()

        max_categories = cashback_month.get_max_categories()

        if created:
            if selected_count > max_categories:
                selection.is_selected = False
                selection.save(update_fields=['is_selected'])
        elif selection.is_selected:
            selection.is_selected = False
            selection.save(update_fields=['is_selected'])
        elif selected_count < max_categories:
            selection.is_selected = True
            selection.save(update_fields=['is_selected'])

    return redirect('cashback_overview', year=year, month=month)


@login_required
def bank_save_categories(request, pk, year, month):
    """
    Step 1: Save selected categories with their percents and limits for a specific month.
    This creates/updates BankCashbackMonthCategory records and redirects back to bank view.
    """
    bank = get_object_or_404(Bank, pk=pk)
    
    # Get or create the user's BankCashbackMonth for this month
    cashback_month, created = get_or_create_cashback_month(
        bank, int(year), int(month), request.user
    )

    if request.method == 'POST':
        # Get the list of category IDs from the form
        category_ids = request.POST.getlist('category_ids[]')

        # First, remove categories not in the list
        removed_categories = BankCashbackMonthCategory.objects.filter(
            bank_cashback_month=cashback_month
        ).exclude(category_id__in=category_ids)
        # Also remove corresponding selections for removed categories
        removed_cat_ids = [rc.category_id for rc in removed_categories]
        if removed_cat_ids:
            BankCashbackSelection.objects.filter(
                bank_cashback_month=cashback_month,
                bank_cashback_category__category_id__in=removed_cat_ids
            ).delete()
        removed_categories.delete()

        # Then create/update the selected categories
        for cat_id in category_ids:
            category = get_object_or_404(CashbackCategory, pk=cat_id)
            percent = Decimal(request.POST.get(f'percent_{cat_id}', '0'))
            limit = request.POST.get(f'limit_{cat_id}')
            limit = Decimal(limit) if limit else None
            
            # Create/update month-specific category config
            BankCashbackMonthCategory.objects.update_or_create(
                bank_cashback_month=cashback_month,
                category=category,
                defaults={
                    'percent': percent,
                    'limit': limit,
                }
            )
            
            # Also create/update bank-level category (for use in selections)
            BankCashbackCategory.objects.update_or_create(
                bank=bank,
                category=category,
                defaults={
                    'percent': percent,
                    'limit': limit,
                }
            )
    
    return redirect('bank_view', pk=pk)


@login_required
def bank_add_new_category(request, pk):
    """
    Add a new cashback category globally.
    """
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if name:
            # Just create the CashbackCategory - it will be available for selection
            CashbackCategory.objects.get_or_create(name=name)
    
    return redirect(request.POST.get('next', 'bank_view'), pk=pk)


@login_required
def bank_select_categories(request, pk, year, month):
    """
    Step 2: Select categories for the month (up to max_categories limit).
    """
    bank = get_object_or_404(Bank, pk=pk)
    
    cashback_month, created = get_or_create_cashback_month(
        bank, int(year), int(month), request.user
    )
    
    # Get all categories available for this bank
    bank_categories = list(
        BankCashbackCategory.objects.filter(bank=bank).select_related('category')
    )

    # Show this user's month-specific percent/limit when available.
    month_category_values = {
        mc.category_id: mc
        for mc in BankCashbackMonthCategory.objects.filter(
            bank_cashback_month=cashback_month
        )
    }
    for cat in bank_categories:
        month_category = month_category_values.get(cat.category_id)
        if month_category is not None:
            cat.percent = month_category.percent
            cat.limit = month_category.limit
    
    # Get currently selected categories for this month
    selections = cashback_selection_queryset(
        cashback_month, request.user
    ).filter(
        is_selected=True
    ).select_related('bank_cashback_category')
    selected_ids = set(s.bank_cashback_category_id for s in selections)
    
    if request.method == 'POST':
        # Handle selection/unselection
        selected_category_ids = set(int(cid) for cid in request.POST.getlist('selected_categories[]'))
        
        max_categories = cashback_month.get_max_categories()
        
        # First, deselect all of the current user's selections
        cashback_selection_queryset(cashback_month, request.user).update(is_selected=False)
        
        # Then select up to max_categories
        selected_count = 0
        for cat in bank_categories:
            if cat.id in selected_category_ids and selected_count < max_categories:
                set_cashback_selection(cashback_month, cat, request.user, True)
                selected_count += 1
        
        return redirect('bank_view', pk=pk)
    
    # Prepare data for template
    categories_with_selection = []
    for cat in bank_categories:
        categories_with_selection.append({
            'bank_category': cat,
            'is_selected': cat.id in selected_ids,
        })
    
    return render(request, 'bank_select_categories.html', {
        'bank': bank,
        'cashback_month': cashback_month,
        'year': year,
        'month': month,
        'categories': categories_with_selection,
        'max_categories': cashback_month.get_max_categories(),
        'selected_count': len(selected_ids),
    })


@login_required
def bank_save_month_selection(request, pk, year, month):
    """
    Save the month's category selections.
    """
    bank = get_object_or_404(Bank, pk=pk)
    
    cashback_month, created = get_or_create_cashback_month(
        bank, int(year), int(month), request.user
    )
    
    if request.method == 'POST':
        selected_ids_str = request.POST.get('selected_ids', '')
        selected_ids = [int(cid) for cid in selected_ids_str.split(',') if cid.strip()]
        
        # Deselect all of the current user's selections first
        cashback_selection_queryset(cashback_month, request.user).update(is_selected=False)
        
        # Select the chosen ones (up to max limit)
        max_categories = cashback_month.get_max_categories()
        selected_count = 0
        
        for bank_cat_id in selected_ids:
            if selected_count >= max_categories:
                break
            try:
                bank_cat = BankCashbackCategory.objects.get(pk=bank_cat_id, bank=bank)
                set_cashback_selection(cashback_month, bank_cat, request.user, True)
                selected_count += 1
            except BankCashbackCategory.DoesNotExist:
                pass
    
    return redirect('bank_view', pk=pk)


@login_required
def cashback_categories_list(request):
    categories = CashbackCategory.objects.all()
    return render(request, 'cashback_categories_list.html', {
        'categories': categories,
    })


@login_required
def cashback_category_create(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        icon = request.POST.get('icon', '🛒')
        color = request.POST.get('color', '#4CAF50')
        
        if not name:
            return redirect('cashback_category_create')
        
        if CashbackCategory.objects.filter(name=name).exists():
            return redirect('cashback_category_create')
        
        svg_content = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <rect x="8" y="8" width="48" height="48" rx="8" fill="{color}"/>
  <text x="32" y="40" font-family="Arial" font-size="24" fill="white" text-anchor="middle">{icon}</text>
</svg>'''
        
        safe_name = name.lower().replace(' ', '_').replace("'", '')
        filename = f'cashback_categories/{safe_name}.svg'
        filepath = os.path.join(settings.STATIC_ROOT, filename)
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, 'w') as f:
            f.write(svg_content)
        
        static_dir = settings.STATICFILES_DIRS[0] if settings.STATICFILES_DIRS else os.path.join(settings.BASE_DIR, 'static')
        shutil.copy(filepath, os.path.join(static_dir, filename))
        
        category = CashbackCategory.objects.create(
            name=name,
            image=filename
        )
        
        return redirect('cashback_categories_list')
    
    icons = [
        '🛒', '🍽️', '🍔', '💊', '🚕', '🛍️', '❤️', '⛽', '🏠', '🔧',
        '🐾', '🐕', '🚖', '⚽', '🎭', '📚', '✈️', '🌍', '👶', '💐',
        '🎨', '📖', '💪', '📱', '🧹', '📦', '🏪', '🎯', '🎲', '🎁',
        '🍕', '☕', '🍺', '🍷', '🎮', '🎸', '🎬', '📷', '🏋️', '🧘',
        '💇', '💅', '👗', '👠', '⌚', '💻', '📺', '🎧', '🎤', '🏆',
        '🥇', '🎪', '🎡', '🎢', '🏕️', '🏖️', '🗽', '🏰', '⛺', '🌴',
        '🍜', '🍣', '🍱', '🥗', '🍰', '🧁', '🍩', '🍪', '🥤', '🍵',
        '🌸', '🌺', '🌻', '🌹', '🥀', '🌷', '🌱', '🌲', '🍎', '🍇',
        '🍕', '🌭', '🍟', '🌮', '🌯', '🥙', '🥪', '🍞', '🥐', '🥯',
        '💰', '💳', '💵', '💎', '🪙', '💴', '💶', '💷', '🏦', '🏧',
        '🛠️', '🔩', '⚙️', '🔧', '🔨', '⛏️', '🔪', '🗡️', '⚔️', '🔫',
        '💡', '🔮', '🧲', '🔭', '🔬', '🧪', '🧬', '🩺', '🩻', '🩭',
        '🎓', '📝', '📒', '📓', '📔', '📕', '📗', '📘', '📙', '📚',
        '🎒', '👝', '👛', '👜', '🎒', '🧳', '👛', '💼', '📁', '📂',
    ]
    colors = [
        '#4CAF50', '#E91E63', '#FF9800', '#2196F3', '#9C27B0', '#F44336',
        '#607D8B', '#795548', '#9E9E9E', '#FF5722', '#8D6E63', '#673AB7',
        '#3F51B5', '#03A9F4', '#00BCD4', '#CDDC39', '#FFEB3B', '#FFC107',
        '#FF9800', '#FF5722', '#E91E63', '#9C27B0', '#673AB7', '#3F51B5',
        '#2196F3', '#03A9F4', '#00BCD4', '#009688', '#4CAF50', '#8BC34A',
        '#CDDC39', '#FFC107', '#FF9800', '#FF5722', '#795548', '#9E9E9E',
        '#607D8B', '#263238', '#ECEFF1', '#CFD8DC', '#B0BEC5', '#90A4AE',
        '#78909C', '#607D8B', '#546E7A', '#455A64', '#37474F', '#263238',
        '#FFCDD2', '#F8BBD9', '#E1BEE7', '#D1C4E9', '#C5CAE9', '#BBDEFB',
        '#B3E5FC', '#B2EBF2', '#B2DFDB', '#C8E6C9', '#DCEDC8', '#F0F4C3',
        '#FFF9C4', '#FFECB3', '#FFE0B2', '#FFCCBC', '#D7CCC8', '#CFD8DC',
    ]
    
    return render(request, 'cashback_category_create.html', {
        'icons': icons,
        'colors': colors,
    })


@login_required
def cashback_category_edit(request, pk):
    category = get_object_or_404(CashbackCategory, pk=pk)
    
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        icon = request.POST.get('icon', '🛒')
        color = request.POST.get('color', '#4CAF50')
        
        if name:
            category.name = name
        
        svg_content = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <rect x="8" y="8" width="48" height="48" rx="8" fill="{color}"/>
  <text x="32" y="40" font-family="Arial" font-size="24" fill="white" text-anchor="middle">{icon}</text>
</svg>'''
        
        filename = f'cashback_categories/{category.name.lower().replace(" ", "_")}.svg'
        filepath = os.path.join(settings.STATIC_ROOT, filename)
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, 'w') as f:
            f.write(svg_content)
        
        shutil.copy(filepath, os.path.join(settings.STATICFILES_DIRS[0], filename))
        
        category.image = filename
        category.save()
        
        return redirect('cashback_categories_list')
    
    icons = [
        '🛒', '🍽️', '🍔', '💊', '🚕', '🛍️', '❤️', '⛽', '🏠', '🔧',
        '🐾', '🐕', '🚖', '⚽', '🎭', '📚', '✈️', '🌍', '👶', '💐',
        '🎨', '📖', '💪', '📱', '🧹', '📦', '🏪', '🎯', '🎲', '🎁',
        '🍕', '☕', '🍺', '🍷', '🎮', '🎸', '🎬', '📷', '🏋️', '🧘',
        '💇', '💅', '👗', '👠', '⌚', '💻', '📺', '🎧', '🎤', '🏆',
        '🥇', '🎪', '🎡', '🎢', '🏕️', '🏖️', '🗽', '🏰', '⛺', '🌴',
        '🍜', '🍣', '🍱', '🥗', '🍰', '🧁', '🍩', '🍪', '🥤', '🍵',
        '🌸', '🌺', '🌻', '🌹', '🥀', '🌷', '🌱', '🌲', '🍎', '🍇',
        '🍕', '🌭', '🍟', '🌮', '🌯', '🥙', '🥪', '🍞', '🥐', '🥯',
        '💰', '💳', '💵', '💎', '🪙', '💴', '💶', '💷', '🏦', '🏧',
        '🛠️', '🔩', '⚙️', '🔧', '🔨', '⛏️', '🔪', '🗡️', '⚔️', '🔫',
        '💡', '🔮', '🧲', '🔭', '🔬', '🧪', '🧬', '🩺', '🩻', '🩭',
        '🎓', '📝', '📒', '📓', '📔', '📕', '📗', '📘', '📙', '📚',
        '🎒', '👝', '👛', '👜', '🎒', '🧳', '👛', '💼', '📁', '📂',
    ]
    colors = [
        '#4CAF50', '#E91E63', '#FF9800', '#2196F3', '#9C27B0', '#F44336',
        '#607D8B', '#795548', '#9E9E9E', '#FF5722', '#8D6E63', '#673AB7',
        '#3F51B5', '#03A9F4', '#00BCD4', '#CDDC39', '#FFEB3B', '#FFC107',
        '#FF9800', '#FF5722', '#E91E63', '#9C27B0', '#673AB7', '#3F51B5',
        '#2196F3', '#03A9F4', '#00BCD4', '#009688', '#4CAF50', '#8BC34A',
        '#CDDC39', '#FFC107', '#FF9800', '#FF5722', '#795548', '#9E9E9E',
        '#607D8B', '#263238', '#ECEFF1', '#CFD8DC', '#B0BEC5', '#90A4AE',
        '#78909C', '#607D8B', '#546E7A', '#455A64', '#37474F', '#263238',
        '#FFCDD2', '#F8BBD9', '#E1BEE7', '#D1C4E9', '#C5CAE9', '#BBDEFB',
        '#B3E5FC', '#B2EBF2', '#B2DFDB', '#C8E6C9', '#DCEDC8', '#F0F4C3',
        '#FFF9C4', '#FFECB3', '#FFE0B2', '#FFCCBC', '#D7CCC8', '#CFD8DC',
    ]
    
    return render(request, 'cashback_category_edit.html', {
        'category': category,
        'icons': icons,
        'colors': colors,
    })


@login_required
def shopping_plans(request):
    plans = (
        ShoppingPlan.accessible_to(request.user)
        .select_related('user')
        .annotate(
            total_items=models.Count(
                'items',
                filter=models.Q(items__is_archived=False),
            ),
            done_items=models.Count(
                'items',
                filter=models.Q(items__is_archived=False, items__is_done=True),
            ),
            next_deadline=models.Min(
                'items__deadline',
                filter=models.Q(items__is_archived=False, items__is_done=False),
            ),
        )
    )
    return render(request, 'shopping_plans.html', {'plans': plans})


@login_required
def shopping_plan_add(request):
    if request.method == 'POST':
        form = ShoppingPlanForm(request.POST)
        if form.is_valid():
            plan = form.save(commit=False)
            plan.user = request.user
            plan.save()
            return redirect('shopping_plan_detail', pk=plan.pk)
    else:
        form = ShoppingPlanForm()
    return render(request, 'shopping_plan_form.html', {'form': form})


@login_required
def shopping_plan_detail(request, pk):
    plan = get_object_or_404(
        ShoppingPlan.accessible_to(request.user).select_related('user'),
        pk=pk,
    )
    items = plan.items.filter(is_archived=False)
    total_items = items.count()
    done_items = items.filter(is_done=True).count()
    archived_items = plan.items.filter(is_archived=True).count()
    return render(request, 'shopping_plan_detail.html', {
        'plan': plan,
        'items': items,
        'total_items': total_items,
        'done_items': done_items,
        'archived_items': archived_items,
        'is_owner': plan.user_id == request.user.id,
    })


@login_required
def shopping_plan_edit(request, pk):
    plan = get_object_or_404(ShoppingPlan, pk=pk, user=request.user)
    if request.method == 'POST':
        form = ShoppingPlanForm(request.POST, instance=plan)
        if form.is_valid():
            form.save()
            return redirect('shopping_plan_detail', pk=plan.pk)
    else:
        form = ShoppingPlanForm(instance=plan)
    return render(request, 'shopping_plan_form.html', {'form': form, 'plan': plan})


@login_required
def shopping_plan_delete(request, pk):
    plan = get_object_or_404(ShoppingPlan, pk=pk, user=request.user)
    if request.method == 'POST':
        plan.delete()
        return redirect('shopping_plans')
    return render(request, 'confirm_delete.html', {
        'object': plan,
        'object_type': 'shopping plan',
        'cancel_url': reverse('shopping_plan_detail', kwargs={'pk': plan.pk}),
    })


def shopping_item_template_data(item):
    return {
        'id': str(item.pk),
        'name': item.name,
        'description': item.description,
        'quantity': str(item.quantity),
        'unit': item.unit,
        'unit_label': item.get_unit_display(),
        'deadline': timezone.localtime(item.deadline).strftime('%Y-%m-%dT%H:%M'),
        'photo_url': item.photo.url if item.photo else '',
    }


@login_required
def shopping_item_add(request, plan_pk):
    plan = get_object_or_404(ShoppingPlan.accessible_to(request.user), pk=plan_pk)
    if request.method == 'POST':
        form = ShoppingItemForm(request.POST, request.FILES)
        if form.is_valid():
            item = form.save(commit=False)
            item.plan = plan
            source_item = None
            source_item_id = request.POST.get('source_item_id')
            if source_item_id:
                try:
                    source_pk = uuid.UUID(source_item_id)
                except (TypeError, ValueError):
                    source_pk = None
                if source_pk is not None:
                    source_item = plan.items.filter(
                        pk=source_pk,
                        is_archived=True,
                    ).first()
            if source_item and source_item.photo and not request.FILES.get('photo'):
                item.photo = source_item.photo
            item.save()
            return redirect('shopping_plan_detail', pk=plan.pk)
    else:
        form = ShoppingItemForm()

    archived_items = list(
        plan.items.filter(is_archived=True).order_by('-updated_at')
    )
    return render(request, 'shopping_item_form.html', {
        'form': form,
        'plan': plan,
        'archived_items': archived_items,
        'archived_templates': [
            shopping_item_template_data(item) for item in archived_items
        ],
    })


@login_required
def shopping_item_edit(request, pk):
    item = get_object_or_404(ShoppingItem.accessible_to(request.user), pk=pk)
    if request.method == 'POST':
        form = ShoppingItemForm(request.POST, request.FILES, instance=item)
        if form.is_valid():
            form.save()
            return redirect('shopping_plan_detail', pk=item.plan_id)
    else:
        form = ShoppingItemForm(instance=item)
    return render(request, 'shopping_item_form.html', {
        'form': form,
        'plan': item.plan,
        'item': item,
    })


@login_required
def shopping_item_delete(request, pk):
    item = get_object_or_404(ShoppingItem.accessible_to(request.user), pk=pk)
    plan = item.plan
    if request.method == 'POST':
        item.delete()
        return redirect('shopping_plan_detail', pk=plan.pk)
    return render(request, 'confirm_delete.html', {
        'object': item,
        'object_type': 'product',
        'cancel_url': reverse('shopping_plan_detail', kwargs={'pk': plan.pk}),
    })


@login_required
@require_POST
def shopping_item_toggle(request, pk):
    item = get_object_or_404(ShoppingItem.accessible_to(request.user), pk=pk)
    item.is_done = not item.is_done
    item.save(update_fields=['is_done', 'updated_at'])
    return redirect('shopping_plan_detail', pk=item.plan_id)


@login_required
@require_POST
def shopping_plan_archive_bought(request, pk):
    plan = get_object_or_404(ShoppingPlan.accessible_to(request.user), pk=pk)
    plan.items.filter(is_done=True, is_archived=False).update(
        is_archived=True,
        updated_at=timezone.now(),
    )
    invalidate_shopping_items_cache()
    return redirect('shopping_plan_detail', pk=plan.pk)


@login_required
def shopping_item_suggestions(request, plan_pk):
    plan = get_object_or_404(ShoppingPlan.accessible_to(request.user), pk=plan_pk)
    query = request.GET.get('q', '').strip()
    if len(query) < 2:
        return JsonResponse({'items': []})

    archived_items = (
        plan.items.filter(is_archived=True, name__icontains=query)
        .order_by('-updated_at')[:30]
    )

    suggestions = []
    seen_names = set()
    for item in archived_items:
        key = item.name.strip().casefold()
        if not key or key in seen_names:
            continue
        seen_names.add(key)
        suggestions.append(shopping_item_template_data(item))
        if len(suggestions) >= 8:
            break

    return JsonResponse({'items': suggestions})
