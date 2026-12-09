from decimal import Decimal

from django import forms
from django.utils.formats import get_format

from finance.models import Family, ShoppingItem, ShoppingPlan


class FamilyForm(forms.ModelForm):
    class Meta:
        model = Family
        fields = ['name']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'For example, Smith family',
                'autofocus': True,
            }),
        }


class ShoppingPlanForm(forms.ModelForm):
    class Meta:
        model = ShoppingPlan
        fields = ['name', 'description', 'is_family_shared']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'For example, Weekly groceries',
                'autofocus': True,
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Optional notes about this shopping plan',
            }),
            'is_family_shared': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class ShoppingItemForm(forms.ModelForm):
    deadline = forms.DateTimeField(
        label='Deadline',
        widget=forms.DateTimeInput(
            attrs={'class': 'form-control', 'type': 'datetime-local'},
            format='%Y-%m-%dT%H:%M',
        ),
        input_formats=list(get_format('DATETIME_INPUT_FORMATS')) + [
            '%Y-%m-%dT%H:%M:%S.%f%z',
            '%Y-%m-%dT%H:%M:%S%z',
            '%Y-%m-%dT%H:%M%z',
            '%Y-%m-%d %H:%M:%S.%f%z',
            '%Y-%m-%d %H:%M:%S%z',
            '%Y-%m-%d %H:%M%z',
        ],
    )

    class Meta:
        model = ShoppingItem
        fields = ['name', 'description', 'quantity', 'unit', 'deadline', 'photo']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'For example, Milk',
                'autofocus': True,
                'autocomplete': 'off',
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Optional details, brand, or note',
            }),
            'quantity': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0.01',
            }),
            'unit': forms.Select(attrs={'class': 'form-select'}),
            'photo': forms.ClearableFileInput(attrs={
                'class': 'form-control',
                'accept': 'image/*',
            }),
        }

    def clean_quantity(self):
        quantity = self.cleaned_data['quantity']
        if quantity <= Decimal('0'):
            raise forms.ValidationError('Quantity must be greater than zero.')
        return quantity
