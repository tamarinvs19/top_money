from django import template

register = template.Library()

@register.filter
def get_item(dictionary, key):
    if dictionary:
        return dictionary.get(key)
    return None


@register.filter
def currency_symbol(currency):
    symbols = {
        'RUB': '₽',
        'USD': '$',
        'EUR': '€',
        'CNY': '¥',
    }
    return symbols.get(currency, currency)


@register.filter
def asset_type_short(asset_type):
    labels = {
        'CASH': 'Cash',
        'DEBIT_CARD': 'Debit',
        'CREDIT_CARD': 'Credit',
        'DEPOSIT': 'Deposit',
        'SAVING_ACCOUNT': 'Savings',
        'E_WALLET': 'Wallet',
        'BROKERAGE': 'Brokerage',
    }
    return labels.get(asset_type, asset_type)
