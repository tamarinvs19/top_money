import uuid
from decimal import Decimal

from django.core.cache import cache
from django.db import models
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.templatetags.static import static
from model_utils.managers import InheritanceManager
from django.contrib.auth.models import User
from django.utils import timezone


class Bank(models.Model):
    name = models.CharField(max_length=100, unique=True)
    image = models.ImageField(upload_to='banks/', blank=True, null=True)
    cashback_categories_limit = models.PositiveIntegerField(default=3, help_text='Number of cashback categories user can select for this bank')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def image_url(self):
        static_filename = BANK_STATIC_LOGOS.get(self.name.casefold())
        image_name = self.image.name if self.image else None
        if static_filename and image_name in (None, f'banks/{static_filename}'):
            return static(f'banks/{static_filename}')
        if self.image:
            return self.image.url
        return None


CASHBACK_CATEGORIES = [
    ('ALL_GOODS', 'All goods'),
    ('SUPERMARKETS', 'Supermarkets'),
    ('CAFE_AND_RESTAURANTS', 'Cafe and restaurants'),
    ('RESTAURANTS', 'Restaurants'),
    ('FASTFOOD', 'Fastfood'),
    ('PHARMACY', 'Pharmacy'),
    ('YANDEX_TAXI', 'Yandex Taxi'),
    ('YANDEX_GROCERY', 'Yandex Grocery'),
    ('HEALTH', 'Health'),
    ('GAS_STATIONS', 'Gas stations'),
    ('HOUSE_AND_RENOVATION', 'House and renovation'),
    ('CAR_SERVICES', 'Car services'),
    ('PET_SUPPLIES', 'Pet supplies'),
    ('TBANK_SUPERMARKETS', 'Supermarkets in City'),
    ('TBANK_SHOPING', 'Shoping in City'),
    ('DIXIE_DELIVERY', 'Dixie delivery'),
    ('CLOTHING_AND_SHOES', 'Clothing and shoes'),
    ('ENTERTAINMENT', 'Entertainment'),
    ('PETS', 'Pets'),
    ('TAXI', 'Taxi'),
    ('SPORT_STORES', 'Sport stores'),
    ('THEATERS_MUSEUMS_EXHIBITIONS', 'Theaters, museums, and exhibitions'),
    ('BOOKS', 'Books'),
    ('AIR_TRAIN_TICKETS', 'Air and train tickets'),
    ('TRAVEL_AGENCIES', 'Travel agencies'),
    ('CHILDREN_PRODUCTS', 'Children\'s products'),
    ('FLOWERS', 'Flowers'),
    ('MARKETPLACES', 'Marketplaces'),
    ('HOUSEHOLD_SERVICES', 'Household services'),
    ('ART', 'Art'),
    ('EDUCATION', 'Education'),
    ('FITNESS', 'Fitness'),
    ('ELECTRONICS_AND_HOUSEHOLD_APPLIANCES', 'Electronics and household appliances'),
    ('PRODUCTS', 'Products'),
    ('HCS', 'HCS'),
    ('TRANSPORT', 'Transport'),
    ('SUBSCRIPTIONS', 'Subscriptions'),
    ('TRAVELING', 'Traveling'),
]


BANKS = [
    ('Sberbank', 'sberbank.svg'),
    ('T-Bank', 'tbank.svg'),
    ('Alfa-Bank', 'alfa.svg'),
    ('VTB', 'vtb.svg'),
    ('Gazprombank', 'gazprombank.svg'),
    ('Rosselkhozbank', 'rosselkhozbank.svg'),
    ('Otkritie', 'otkritie.svg'),
    ('Raiffeisenbank', 'raiffeisen.svg'),
    ('MKB', 'mkb.svg'),
    ('UniCredit Bank', 'unicredit.svg'),
    ('PSBank', 'psbank.svg'),
    ('Russian Standard Bank', 'russianstandard.svg'),
    ('MTS Bank', 'mts.svg'),
    ('BIN', 'bin.svg'),
    ('Ozon Bank', 'ozon.svg'),
    ('Yandex Bank', 'yandex.svg'),
    ('BCS Bank', 'bcs.svg'),
    ('DOM.RF Bank', 'domrf.svg'),
    ('Svoi Bank', 'svoi.svg'),
]

BANK_STATIC_LOGOS = {
    name.casefold(): filename for name, filename in BANKS
}


class Provider(models.Model):
    name = models.CharField(max_length=100, unique=True)
    image = models.ImageField(upload_to='providers/', blank=True, null=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def image_url(self):
        static_filename = PROVIDER_STATIC_LOGOS.get(self.name.casefold())
        image_name = self.image.name if self.image else None
        if static_filename and image_name in (None, f'providers/{static_filename}'):
            return static(f'providers/{static_filename}')
        if self.image:
            return self.image.url
        return None


PROVIDERS = [
    ('Qiwi', 'qiwi.svg'),
    ('WebMoney', 'webmoney.svg'),
    ('Finuslugi', 'finuslugi.svg'),
    ('Alibaba', 'alibaba.svg'),
]

PROVIDER_STATIC_LOGOS = {
    name.casefold(): filename for name, filename in PROVIDERS
}


class AssetType(models.TextChoices):
    CASH = 'CASH', 'Cash'
    DEBIT_CARD = 'DEBIT_CARD', 'Debit Card'
    CREDIT_CARD = 'CREDIT_CARD', 'Credit Card'
    DEPOSIT = 'DEPOSIT', 'Deposit'
    SAVING_ACCOUNT = 'SAVING_ACCOUNT', 'Saving Account'
    E_WALLET = 'E_WALLET', 'E-Wallet'
    BROKERAGE = 'BROKERAGE', 'Brokerage Account'


def get_asset_type_label(name: str):
    return dict(AssetType.choices).get(name, "")


class BrokerageAccountType(models.TextChoices):
    BROKERAGE = 'BROKERAGE', 'Brokerage'
    IIS = 'IIS', 'Individual Investment Account'
    IRA = 'IRA', 'Individual Retirement Account'


class TransactionType(models.TextChoices):
    WASTE = 'WASTE', 'Waste'
    TRANSFER = 'TRANSFER', 'Transfer'
    REFILL = 'REFILL', 'Refill'
    CHANGING_BALANCE = 'CHANGING_BALANCE', 'Changing Balance'


class CommissionType(models.TextChoices):
    PERCENT = 'PERCENT', 'Percent'
    ABSOLUTE = 'ABSOLUTE', 'Absolute'


def get_transaction_type_label(name: str):
    return dict(TransactionType.choices).get(name, "")


class WasteCategory(models.TextChoices):
    PRODUCTS = 'PRODUCTS', 'Products'
    CAFE_AND_RESTAURANTS = 'CAFE_AND_RESTAURANTS', 'Cafe and restaurants'
    TRANSPORT = 'TRANSPORT', 'Transport'
    HCS = 'HCS', 'HCS'
    HOUSEHOLD = 'HOUSEHOLD', 'Household'
    PERSONAL = 'PERSONAL', 'Personal'
    LEISURE = 'LEISURE', 'Leisure'
    ENTERTAINMENT = 'ENTERTAINMENT', 'Entertainment'
    CLOTHING_AND_SHOES = 'CLOTHING_AND_SHOES', 'Clothing and shoes'
    SPORT = 'SPORT', 'Sport'
    HEALTH_AND_BEAUTY = 'HEALTH_AND_BEAUTY', 'Health and beauty'
    SUBSCRIPTIONS = 'SUBSCRIPTIONS', 'Subscriptions'
    TAXES_AND_PENALTIES = 'TAXES_AND_PENALTIES', 'Taxes and penalties'
    LEARNING = 'LEARNING', 'Learning'
    GIFTS = 'GIFTS', 'Gifts'
    TECHNIQUE = 'TECHNIQUE', 'Technique'
    TRAVELING = 'TRAVELING', 'Traveling'
    REALTY = 'REALTY', 'Realty'
    OTHER = 'OTHER_WASTE', 'Other waste'


class RefillCategory(models.TextChoices):
    SALARY = 'SALARY', 'Salary'
    BONUS = 'BONUS', 'Bonus'
    CASHBACK = 'CASHBACK', 'Cashback'
    INTEREST = 'INTEREST', 'Interest'
    SALE = 'SALE', 'Sale'
    INVESTMENT = 'INVESTMENT', 'Investment'
    OTHER = 'OTHER_REFILL', 'Other refill'


class CashbackCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    image = models.ImageField(upload_to='cashback_categories/', blank=True, null=True)
    waste_category = models.CharField(max_length=30, choices=WasteCategory.choices, blank=True, null=True, help_text='Optional link to waste category')
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return self.name


class BankCashbackCategory(models.Model):
    bank = models.ForeignKey(Bank, on_delete=models.CASCADE, related_name='cashback_categories')
    category = models.ForeignKey(CashbackCategory, on_delete=models.CASCADE, related_name='bank_categories')
    percent = models.DecimalField(max_digits=5, decimal_places=2)
    limit = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True, help_text='Monthly limit for this category')

    class Meta:
        unique_together = ('bank', 'category')
        ordering = ['category__name']

    def __str__(self):
        return f"{self.bank.name} - {self.category.name}: {self.percent}%"


class BankCashbackMonth(models.Model):
    bank = models.ForeignKey(Bank, on_delete=models.CASCADE, related_name='cashback_months')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='bank_cashback_months', blank=True, null=True)
    year = models.PositiveIntegerField()
    month = models.PositiveIntegerField()
    common_limit = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True, help_text='Common monthly limit for this bank')
    max_categories = models.PositiveIntegerField(default=None, blank=True, null=True, help_text='Max categories to select (defaults to bank limit)')

    class Meta:
        ordering = ['-year', '-month']
        constraints = [
            models.UniqueConstraint(
                fields=['bank', 'user', 'year', 'month'],
                condition=models.Q(user__isnull=False),
                name='uniq_bank_month_per_user',
            ),
            models.UniqueConstraint(
                fields=['bank', 'year', 'month'],
                condition=models.Q(user__isnull=True),
                name='uniq_bank_month_legacy',
            ),
        ]

    def __str__(self):
        return f"{self.bank.name} - {self.year}-{self.month:02d}"

    @property
    def categories(self):
        return BankCashbackCategory.objects.filter(bank=self.bank)

    @property
    def user_selections(self):
        return BankCashbackSelection.objects.filter(bank_cashback_month=self)

    def get_max_categories(self):
        return self.max_categories if self.max_categories else self.bank.cashback_categories_limit


class BankCashbackMonthCategory(models.Model):
    """Month-specific category configuration for a bank."""
    bank_cashback_month = models.ForeignKey(BankCashbackMonth, on_delete=models.CASCADE, related_name='month_categories')
    category = models.ForeignKey(CashbackCategory, on_delete=models.CASCADE)
    percent = models.DecimalField(max_digits=5, decimal_places=2)
    limit = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True, help_text='Monthly limit for this category')

    class Meta:
        unique_together = ('bank_cashback_month', 'category')
        ordering = ['category__name']

    def __str__(self):
        return f"{self.bank_cashback_month} - {self.category.name}: {self.percent}%"


class BankCashbackSelection(models.Model):
    bank_cashback_month = models.ForeignKey(BankCashbackMonth, on_delete=models.CASCADE, related_name='selections')
    bank_cashback_category = models.ForeignKey(BankCashbackCategory, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='bank_cashback_selections', blank=True, null=True)
    is_selected = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['bank_cashback_month', 'user', 'bank_cashback_category'],
                condition=models.Q(user__isnull=False),
                name='uniq_bank_selection_per_user',
            ),
            models.UniqueConstraint(
                fields=['bank_cashback_month', 'bank_cashback_category'],
                condition=models.Q(user__isnull=True),
                name='uniq_bank_selection_legacy',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.user_id is None and self.bank_cashback_month_id:
            self.user_id = self.bank_cashback_month.user_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.bank_cashback_month} - {self.bank_cashback_category}: {'selected' if self.is_selected else 'not selected'}"


class Asset(models.Model):
    objects = InheritanceManager()
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='%(class)s_assets')
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=20, choices=AssetType.choices)
    currency = models.CharField(max_length=3, default='RUB')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.get_type_display()}: {self.name}"

    @property
    def balance(self):
        return self.calculate_balance()

    def calculate_balance(self, at_time=None):
        if at_time is None:
            at_time = timezone.now()

        incoming = list(self.incoming_transactions.filter(
            date__lte=at_time
        ).select_related('to_asset'))
        outgoing = list(self.outgoing_transactions.filter(
            date__lte=at_time
        ).select_related('from_asset'))

        total_in = Decimal('0')
        total_out = Decimal('0')

        for t in incoming:
            if t.to_asset and t.to_asset.currency != t.currency and t.to_asset_rate and t.to_asset_rate != 0:
                amount = t.amount / t.to_asset_rate
            else:
                amount = t.amount
            total_in += amount

        for t in outgoing:
            if t.from_asset and t.from_asset.currency != t.currency and t.from_asset_rate and t.from_asset_rate != 0:
                amount = t.amount / t.from_asset_rate
            else:
                amount = t.amount
            if t.commission_rate and t.commission_rate != 0:
                if t.commission_type == CommissionType.ABSOLUTE:
                    commission = t.commission_rate
                else:
                    commission = amount * t.commission_rate / Decimal('100')
            else:
                commission = Decimal('0')
            total_out += amount + commission

        return total_in - total_out


RECENT_ASSETS_LIMIT = 3


class RecentAsset(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='recent_assets')
    asset = models.ForeignKey(Asset, on_delete=models.CASCADE, related_name='recent_usages')
    used_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-used_at', '-id']
        unique_together = ('user', 'asset')

    def __str__(self):
        return f"{self.user.username}: {self.asset.name}"

    @classmethod
    def record_usage(cls, user, asset_ids):
        for asset_id in asset_ids:
            if not asset_id:
                continue
            asset = Asset.objects.filter(pk=asset_id, user=user).first()
            if asset is None:
                continue
            cls.objects.update_or_create(
                user=user,
                asset=asset,
                defaults={'used_at': timezone.now()},
            )

        stale_ids = list(
            cls.objects.filter(user=user)
            .order_by('-used_at', '-id')
            .values_list('id', flat=True)[RECENT_ASSETS_LIMIT:]
        )
        if stale_ids:
            cls.objects.filter(id__in=stale_ids).delete()

    @classmethod
    def order_assets(cls, user, assets):
        assets = list(assets)
        recent_ids = list(
            cls.objects.filter(user=user)
            .order_by('-used_at', '-id')
            .values_list('asset_id', flat=True)
        )
        assets_by_id = {asset.pk: asset for asset in assets}
        ordered = [assets_by_id.pop(asset_id) for asset_id in recent_ids if asset_id in assets_by_id]
        ordered.extend(assets_by_id.values())
        return ordered


class CashAsset(Asset):
    location = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = 'Cash'
        verbose_name_plural = 'Cash'


class BankAsset(Asset):
    bank = models.ForeignKey(Bank, on_delete=models.SET_NULL, blank=True, null=True, related_name='%(class)s_assets')

    class Meta:
        abstract = True

    @property
    def bank_name(self):
        return self.bank.name if self.bank else ''


class CardAsset(BankAsset):
    last_4_digits = models.CharField(max_length=4, blank=True)

    class Meta:
        abstract = True


class DebitCardAsset(CardAsset):

    class Meta:
        verbose_name = 'Debit Card'
        verbose_name_plural = 'Debit Cards'


class BankInvestment(BankAsset):
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)

    class Meta:
        abstract = True


class DepositAsset(BankInvestment):
    term_months = models.PositiveIntegerField(blank=True, null=True)
    renewal_date = models.DateField(blank=True, null=True)
    is_capitalized = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'Deposit'
        verbose_name_plural = 'Deposits'


class SavingAccount(BankInvestment):
    class Meta:
        verbose_name = 'Saving Account'
        verbose_name_plural = 'Saving Accounts'


class CreditCardAsset(CardAsset):
    credit_limit = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True)
    grace_period_days = models.PositiveIntegerField(blank=True, null=True)
    billing_day = models.PositiveIntegerField(blank=True, null=True)

    class Meta:
        verbose_name = 'Credit Card'
        verbose_name_plural = 'Credit Cards'


class BrokerageAsset(Asset):
    broker_name = models.CharField(max_length=100, blank=True)
    account_number = models.CharField(max_length=50, blank=True)
    brokerage_account_type = models.CharField(
        max_length=20,
        choices=BrokerageAccountType.choices,
        blank=True
    )

    class Meta:
        verbose_name = 'Brokerage Account'
        verbose_name_plural = 'Brokerage Accounts'


class EWalletAsset(Asset):
    provider = models.ForeignKey(
        Provider,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='%(class)s_assets'
    )

    class Meta:
        verbose_name = 'E-Wallet'
        verbose_name_plural = 'E-Wallets'

    @property
    def provider_name(self):
        return self.provider.name if self.provider else ''


class Transaction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='transactions')
    type = models.CharField(max_length=20, choices=TransactionType.choices)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    currency = models.CharField(max_length=3, default='RUB')
    from_asset = models.ForeignKey(
        Asset,
        on_delete=models.PROTECT,
        related_name='outgoing_transactions',
        blank=True,
        null=True
    )
    from_asset_rate = models.DecimalField(max_digits=15, decimal_places=6, default=Decimal('1'))
    to_asset = models.ForeignKey(
        Asset,
        on_delete=models.PROTECT,
        related_name='incoming_transactions',
        blank=True,
        null=True
    )
    to_asset_rate = models.DecimalField(max_digits=15, decimal_places=6, default=Decimal('1'))
    commission_rate = models.DecimalField(max_digits=15, decimal_places=4, default=Decimal('0'))
    commission_type = models.CharField(
        max_length=10,
        choices=CommissionType.choices,
        default=CommissionType.PERCENT
    )
    category = models.CharField(max_length=30, choices=WasteCategory.choices + RefillCategory.choices, blank=True)
    description = models.TextField(blank=True)
    shopping_items = models.ManyToManyField(
        'ShoppingItem',
        blank=True,
        related_name='transactions',
    )
    exclude_from_stats = models.BooleanField(default=False)
    date = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f"{self.get_type_display()} - {self.amount} {self.currency}"
    
    def type_label(self):
        return get_transaction_type_label(self.type)

    @property
    def commission_amount(self) -> Decimal:
        if self.commission_rate is None or self.commission_rate == 0:
            return Decimal('0')
        if self.commission_type == CommissionType.ABSOLUTE:
            return self.commission_rate
        return self.amount * self.commission_rate / Decimal('100')

    @property
    def local_date(self):
        """Transaction date in the current timezone (not the stored UTC date)."""
        return timezone.localtime(self.date).date()


class InvitationCode(models.Model):
    code = models.CharField(max_length=32, unique=True)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_invitations')
    created_at = models.DateTimeField(auto_now_add=True)
    used_by = models.OneToOneField(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='used_invitation')
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        status = 'used' if self.used_by else 'available'
        return f"{self.code} ({status})"

    @property
    def is_used(self):
        return self.used_by is not None

    @classmethod
    def generate_code(cls, created_by):
        import secrets
        code = secrets.token_urlsafe(16)
        return cls.objects.create(code=code, created_by=created_by)


class ShoppingUnit(models.TextChoices):
    PIECE = 'PIECE', 'pcs'
    PACK = 'PACK', 'pack'
    KG = 'KG', 'kg'
    GRAM = 'GRAM', 'g'
    LITER = 'LITER', 'l'
    MILLILITER = 'MILLILITER', 'ml'


class Family(models.Model):
    """A group of existing users who can share selected shopping plans."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_families')
    invite_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'families'

    def __str__(self):
        return self.name

    @property
    def member_count(self):
        return self.memberships.count()

    @classmethod
    def for_user(cls, user):
        membership = getattr(user, 'family_membership', None)
        return membership.family if membership else None


class FamilyMembership(models.Model):
    family = models.ForeignKey(Family, on_delete=models.CASCADE, related_name='memberships')
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='family_membership')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['joined_at']

    def __str__(self):
        return f'{self.user.username} in {self.family.name}'


class ShoppingPlan(models.Model):
    """A named list of products a user is going to buy."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='shopping_plans')
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    is_family_shared = models.BooleanField(
        default=False,
        verbose_name='Share with family',
        help_text='Allow members of your family to view and edit this list.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    @property
    def item_count(self):
        return self.items.filter(is_archived=False).count()

    @property
    def completed_count(self):
        return self.items.filter(is_archived=False, is_done=True).count()

    @classmethod
    def accessible_to(cls, user):
        query = models.Q(user=user)
        family = Family.for_user(user)
        if family is not None:
            query |= models.Q(
                is_family_shared=True,
                user__family_membership__family=family,
            )
        return cls.objects.filter(query)


class ShoppingItem(models.Model):
    """A single product in a shopping plan."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(ShoppingPlan, on_delete=models.CASCADE, related_name='items')
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('1'))
    unit = models.CharField(max_length=16, choices=ShoppingUnit.choices, default=ShoppingUnit.PIECE)
    deadline = models.DateTimeField()
    photo = models.ImageField(upload_to='shopping_items/', blank=True, null=True)
    is_done = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['deadline', 'created_at']

    def __str__(self):
        return f'{self.name} ({self.quantity} {self.get_unit_display()})'

    @property
    def is_overdue(self):
        return not self.is_done and self.deadline < timezone.now()

    @classmethod
    def accessible_to(cls, user):
        return cls.objects.filter(plan__in=ShoppingPlan.accessible_to(user))

    @classmethod
    def selectable_for_user(cls, user):
        """Return cached shopping item options accessible to the user."""
        version = _shopping_cache_version()
        cache_key = f'shopping_items:options:{user.pk}:{version}'
        options = cache.get(cache_key)
        if options is None:
            items = (
                cls.accessible_to(user)
                .filter(is_archived=False)
                .select_related('plan')
                .order_by('plan__name', 'deadline', 'created_at')
            )
            options = [shopping_item_option_data(item) for item in items]
            cache.set(cache_key, options, SHOPPING_ITEMS_CACHE_TIMEOUT)
        return options


SHOPPING_ITEMS_CACHE_VERSION_KEY = 'shopping_items:cache_version'
SHOPPING_ITEMS_CACHE_TIMEOUT = 300


def _shopping_cache_version():
    version = cache.get(SHOPPING_ITEMS_CACHE_VERSION_KEY)
    if version is None:
        cache.add(SHOPPING_ITEMS_CACHE_VERSION_KEY, 1, None)
        version = cache.get(SHOPPING_ITEMS_CACHE_VERSION_KEY) or 1
    return version


def invalidate_shopping_items_cache():
    """Bump the cache version so all cached shopping item lists are refreshed."""
    try:
        cache.incr(SHOPPING_ITEMS_CACHE_VERSION_KEY)
    except ValueError:
        cache.set(SHOPPING_ITEMS_CACHE_VERSION_KEY, 1, None)


def shopping_item_option_data(item):
    label = f'{item} — {item.plan.name}'
    if item.is_done:
        label += ' · Bought'
    return {
        'id': str(item.pk),
        'name': item.name,
        'plan': item.plan.name,
        'label': label,
    }


@receiver([post_save, post_delete], sender=ShoppingItem)
@receiver([post_save, post_delete], sender=ShoppingPlan)
@receiver([post_save, post_delete], sender=FamilyMembership)
def _invalidate_shopping_items_on_change(sender, **kwargs):
    invalidate_shopping_items_cache()
