from datetime import timedelta
from decimal import Decimal
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from finance.models import (
    AssetType,
    DebitCardAsset,
    Family,
    FamilyMembership,
    ShoppingItem,
    ShoppingPlan,
    ShoppingUnit,
    Transaction,
    TransactionType,
)


def deadline_input(deadline):
    return timezone.localtime(deadline).strftime('%Y-%m-%dT%H:%M')


class ShoppingPlanModelTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.plan = ShoppingPlan.objects.create(
            user=self.user,
            name='Weekly groceries',
            description='Everything for the week',
        )

    def test_plan_str(self):
        self.assertEqual(str(self.plan), 'Weekly groceries')

    def test_item_str(self):
        item = ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            quantity=Decimal('2'),
            unit=ShoppingUnit.LITER,
            deadline=timezone.now() + timedelta(days=1),
        )
        self.assertEqual(str(item), 'Milk (2 l)')

    def test_default_quantity_and_unit(self):
        item = ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            deadline=timezone.now() + timedelta(days=1),
        )
        self.assertEqual(item.quantity, Decimal('1.00'))
        self.assertEqual(item.unit, ShoppingUnit.PIECE)
        self.assertFalse(item.is_done)

    def test_items_are_ordered_by_deadline(self):
        later = ShoppingItem.objects.create(
            plan=self.plan,
            name='Later',
            deadline=timezone.now() + timedelta(days=3),
        )
        sooner = ShoppingItem.objects.create(
            plan=self.plan,
            name='Sooner',
            deadline=timezone.now() + timedelta(days=1),
        )
        self.assertEqual(list(self.plan.items.all()), [sooner, later])

    def test_plan_counts(self):
        ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            deadline=timezone.now() + timedelta(days=1),
        )
        ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            is_done=True,
            deadline=timezone.now() + timedelta(days=1),
        )
        self.assertEqual(self.plan.item_count, 2)
        self.assertEqual(self.plan.completed_count, 1)

    def test_is_overdue(self):
        overdue = ShoppingItem.objects.create(
            plan=self.plan,
            name='Overdue milk',
            deadline=timezone.now() - timedelta(hours=1),
        )
        in_time = ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            deadline=timezone.now() + timedelta(hours=1),
        )
        done = ShoppingItem.objects.create(
            plan=self.plan,
            name='Already bought',
            is_done=True,
            deadline=timezone.now() - timedelta(hours=1),
        )
        self.assertTrue(overdue.is_overdue)
        self.assertFalse(in_time.is_overdue)
        self.assertFalse(done.is_overdue)

    def test_deleting_plan_deletes_items(self):
        ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            deadline=timezone.now() + timedelta(days=1),
        )
        self.plan.delete()
        self.assertEqual(ShoppingItem.objects.count(), 0)


class ShoppingPlanViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.other_user = User.objects.create_user(username='otheruser', password='testpass123')
        self.plan = ShoppingPlan.objects.create(user=self.user, name='Weekly groceries')
        self.other_plan = ShoppingPlan.objects.create(user=self.other_user, name='Other plan')
        self.deadline = timezone.now() + timedelta(days=2)
        self.item = ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            quantity=Decimal('1.5'),
            unit=ShoppingUnit.LITER,
            deadline=self.deadline,
        )
        self.client.login(username='testuser', password='testpass123')

    def test_shopping_plans_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('shopping_plans'))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('shopping_plans')}")

    def test_shopping_plans_lists_only_own_plans(self):
        response = self.client.get(reverse('shopping_plans'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Weekly groceries')
        self.assertNotContains(response, 'Other plan')

    def test_shopping_plans_shows_progress(self):
        ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            is_done=True,
            deadline=self.deadline,
        )
        response = self.client.get(reverse('shopping_plans'))
        self.assertContains(response, '2 products')
        self.assertContains(response, '1 bought')
        self.assertContains(response, 'Next deadline')

    def test_plan_detail_marks_overdue_items(self):
        ShoppingItem.objects.create(
            plan=self.plan,
            name='Expired milk',
            deadline=timezone.now() - timedelta(hours=1),
        )
        response = self.client.get(reverse('shopping_plan_detail', args=[self.plan.pk]))
        self.assertContains(response, 'Overdue')

    def test_plan_detail_shows_items(self):
        response = self.client.get(reverse('shopping_plan_detail', args=[self.plan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Milk')
        self.assertContains(response, '1.50 l')
        self.assertContains(response, 'Deadline')

    def test_item_form_has_deadline_presets(self):
        response = self.client.get(reverse('shopping_item_add', args=[self.plan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="btn btn-sm btn-outline-secondary deadline-preset"', count=6)
        self.assertContains(response, 'data-day-offset="0"', count=3)
        self.assertContains(response, 'data-day-offset="1"', count=3)
        self.assertContains(response, 'data-time="08:00"', count=2)
        self.assertContains(response, 'data-time="17:00"', count=2)
        self.assertContains(response, 'data-time="23:59"', count=2)

    def test_plan_add(self):
        response = self.client.post(reverse('shopping_plan_add'), {
            'name': 'Birthday party',
            'description': 'Snacks and drinks',
        })
        self.assertEqual(response.status_code, 302)
        plan = ShoppingPlan.objects.get(name='Birthday party')
        self.assertEqual(plan.user, self.user)
        self.assertRedirects(response, reverse('shopping_plan_detail', args=[plan.pk]))

    def test_plan_add_rejects_empty_name(self):
        response = self.client.post(reverse('shopping_plan_add'), {'name': ''})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ShoppingPlan.objects.filter(user=self.user).count(), 1)

    def test_plan_edit(self):
        response = self.client.post(reverse('shopping_plan_edit', args=[self.plan.pk]), {
            'name': 'Updated groceries',
            'description': 'Updated description',
        })
        self.assertEqual(response.status_code, 302)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.name, 'Updated groceries')
        self.assertEqual(self.plan.description, 'Updated description')

    def test_plan_delete_shows_confirmation_on_get(self):
        response = self.client.get(reverse('shopping_plan_delete', args=[self.plan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Weekly groceries')
        self.assertTrue(ShoppingPlan.objects.filter(pk=self.plan.pk).exists())

    def test_plan_delete_on_post(self):
        response = self.client.post(reverse('shopping_plan_delete', args=[self.plan.pk]))
        self.assertRedirects(response, reverse('shopping_plans'))
        self.assertFalse(ShoppingPlan.objects.filter(pk=self.plan.pk).exists())
        self.assertFalse(ShoppingItem.objects.filter(plan_id=self.plan.pk).exists())

    def test_plan_add_item(self):
        response = self.client.post(reverse('shopping_item_add', args=[self.plan.pk]), {
            'name': 'Bread',
            'description': 'Whole grain',
            'quantity': '2',
            'unit': ShoppingUnit.PACK,
            'deadline': deadline_input(self.deadline),
        })
        self.assertEqual(response.status_code, 302)
        item = ShoppingItem.objects.get(name='Bread')
        self.assertEqual(item.plan, self.plan)
        self.assertEqual(item.quantity, Decimal('2.00'))
        self.assertEqual(item.unit, ShoppingUnit.PACK)

    def test_plan_add_item_accepts_iso_deadline(self):
        response = self.client.post(reverse('shopping_item_add', args=[self.plan.pk]), {
            'name': 'Cheese',
            'quantity': '0.25',
            'unit': ShoppingUnit.KG,
            'deadline': self.deadline.isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        item = ShoppingItem.objects.get(name='Cheese')
        self.assertEqual(item.deadline, self.deadline)

    def test_plan_add_item_rejects_non_positive_quantity(self):
        response = self.client.post(reverse('shopping_item_add', args=[self.plan.pk]), {
            'name': 'Bread',
            'quantity': '0',
            'unit': ShoppingUnit.PACK,
            'deadline': deadline_input(self.deadline),
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ShoppingItem.objects.filter(name='Bread').exists())
        self.assertContains(response, 'Quantity must be greater than zero.')

    def test_plan_add_item_requires_deadline(self):
        response = self.client.post(reverse('shopping_item_add', args=[self.plan.pk]), {
            'name': 'Bread',
            'quantity': '2',
            'unit': ShoppingUnit.PACK,
            'deadline': '',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ShoppingItem.objects.filter(name='Bread').exists())

    def test_item_edit(self):
        response = self.client.post(reverse('shopping_item_edit', args=[self.item.pk]), {
            'name': 'Oat milk',
            'description': 'Unsweetened',
            'quantity': '2',
            'unit': ShoppingUnit.LITER,
            'deadline': deadline_input(self.deadline),
        })
        self.assertEqual(response.status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual(self.item.name, 'Oat milk')
        self.assertEqual(self.item.quantity, Decimal('2.00'))

    def test_item_delete_shows_confirmation_on_get(self):
        response = self.client.get(reverse('shopping_item_delete', args=[self.item.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Milk')
        self.assertTrue(ShoppingItem.objects.filter(pk=self.item.pk).exists())

    def test_item_delete_on_post(self):
        response = self.client.post(reverse('shopping_item_delete', args=[self.item.pk]))
        self.assertRedirects(response, reverse('shopping_plan_detail', args=[self.plan.pk]))
        self.assertFalse(ShoppingItem.objects.filter(pk=self.item.pk).exists())

    def test_item_toggle(self):
        response = self.client.post(reverse('shopping_item_toggle', args=[self.item.pk]))
        self.assertRedirects(response, reverse('shopping_plan_detail', args=[self.plan.pk]))
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_done)

        self.client.post(reverse('shopping_item_toggle', args=[self.item.pk]))
        self.item.refresh_from_db()
        self.assertFalse(self.item.is_done)

    def test_item_toggle_requires_post(self):
        response = self.client.get(reverse('shopping_item_toggle', args=[self.item.pk]))
        self.assertEqual(response.status_code, 405)

    def test_archive_bought_items_hides_them_from_plan(self):
        bought = ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            is_done=True,
            deadline=self.deadline,
        )

        response = self.client.post(
            reverse('shopping_plan_archive_bought', args=[self.plan.pk])
        )

        self.assertRedirects(response, reverse('shopping_plan_detail', args=[self.plan.pk]))
        bought.refresh_from_db()
        self.item.refresh_from_db()
        self.assertTrue(bought.is_archived)
        self.assertFalse(self.item.is_archived)

        response = self.client.get(reverse('shopping_plan_detail', args=[self.plan.pk]))
        self.assertNotContains(response, 'Bread')
        self.assertContains(response, 'Milk')
        self.assertContains(response, '0 of 1 bought')

    def test_archive_bought_requires_post(self):
        response = self.client.get(
            reverse('shopping_plan_archive_bought', args=[self.plan.pk])
        )
        self.assertEqual(response.status_code, 405)

    def test_other_user_cannot_archive_plan_items(self):
        response = self.client.post(
            reverse('shopping_plan_archive_bought', args=[self.other_plan.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_item_suggestions_return_archived_plan_items(self):
        archived = ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            description='Whole grain',
            quantity=Decimal('2'),
            unit=ShoppingUnit.PACK,
            is_done=True,
            is_archived=True,
            deadline=self.deadline,
        )
        ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread crumbs',
            deadline=self.deadline,
        )
        ShoppingItem.objects.create(
            plan=self.other_plan,
            name='Bread from another plan',
            is_archived=True,
            deadline=self.deadline,
        )

        response = self.client.get(
            reverse('shopping_item_suggestions', args=[self.plan.pk]),
            {'q': 'bre'},
        )

        self.assertEqual(response.status_code, 200)
        items = response.json()['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['id'], str(archived.pk))
        self.assertEqual(items[0]['name'], 'Bread')
        self.assertEqual(items[0]['description'], 'Whole grain')
        self.assertEqual(items[0]['quantity'], '2.00')
        self.assertEqual(items[0]['unit'], ShoppingUnit.PACK)
        self.assertTrue(items[0]['deadline'])

    def test_item_suggestions_require_two_characters(self):
        ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            is_archived=True,
            deadline=self.deadline,
        )

        response = self.client.get(
            reverse('shopping_item_suggestions', args=[self.plan.pk]),
            {'q': 'b'},
        )

        self.assertEqual(response.json()['items'], [])

    def test_item_suggestions_are_scoped_to_plan(self):
        response = self.client.get(
            reverse('shopping_item_suggestions', args=[self.other_plan.pk]),
            {'q': 'bread'},
        )
        self.assertEqual(response.status_code, 404)

    def test_item_form_has_history_suggestions(self):
        response = self.client.get(reverse('shopping_item_add', args=[self.plan.pk]))

        self.assertContains(response, 'id="itemSuggestions"')
        self.assertContains(response, 'name="source_item_id"')
        self.assertContains(
            response,
            reverse('shopping_item_suggestions', args=[self.plan.pk]),
        )

    def test_item_form_has_archive_picker(self):
        archived = ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            description='Whole grain',
            quantity=Decimal('2'),
            unit=ShoppingUnit.PACK,
            is_done=True,
            is_archived=True,
            deadline=self.deadline,
        )

        response = self.client.get(reverse('shopping_item_add', args=[self.plan.pk]))

        self.assertEqual(list(response.context['archived_items']), [archived])
        self.assertContains(response, 'id="archivePickerModal"')
        self.assertContains(response, 'Choose from archive')
        self.assertContains(response, 'archive-pick-item')
        self.assertContains(response, 'id="archive-templates-data"')
        self.assertContains(response, 'Whole grain')

    def test_other_user_cannot_access_plan(self):
        detail_url = reverse('shopping_plan_detail', args=[self.other_plan.pk])
        edit_url = reverse('shopping_plan_edit', args=[self.other_plan.pk])
        delete_url = reverse('shopping_plan_delete', args=[self.other_plan.pk])
        item_add_url = reverse('shopping_item_add', args=[self.other_plan.pk])

        self.assertEqual(self.client.get(detail_url).status_code, 404)
        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.client.get(delete_url).status_code, 404)
        self.assertEqual(self.client.get(item_add_url).status_code, 404)

    def test_other_user_cannot_access_item(self):
        other_item = ShoppingItem.objects.create(
            plan=self.other_plan,
            name='Other item',
            deadline=self.deadline,
        )
        edit_url = reverse('shopping_item_edit', args=[other_item.pk])
        delete_url = reverse('shopping_item_delete', args=[other_item.pk])
        toggle_url = reverse('shopping_item_toggle', args=[other_item.pk])

        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.client.get(delete_url).status_code, 404)
        self.assertEqual(self.client.post(toggle_url).status_code, 404)


class ShoppingPhotoTest(TestCase):
    PNG_BYTES = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
        b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
        b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
    )

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.plan = ShoppingPlan.objects.create(user=self.user, name='Weekly groceries')
        self.deadline = timezone.now() + timedelta(days=1)
        self.client.login(username='testuser', password='testpass123')
        self.media_root = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media_root)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, True)

    def item_data(self, **overrides):
        data = {
            'name': 'Milk',
            'quantity': '1',
            'unit': ShoppingUnit.LITER,
            'deadline': deadline_input(self.deadline),
        }
        data.update(overrides)
        return data

    def test_item_can_be_created_with_photo(self):
        upload = SimpleUploadedFile('milk.png', self.PNG_BYTES, content_type='image/png')
        response = self.client.post(
            reverse('shopping_item_add', args=[self.plan.pk]),
            self.item_data(photo=upload),
        )
        self.assertEqual(response.status_code, 302)
        item = ShoppingItem.objects.get(name='Milk')
        self.assertTrue(item.photo.name.startswith('shopping_items/'))

        response = self.client.get(reverse('shopping_plan_detail', args=[self.plan.pk]))
        self.assertContains(response, item.photo.url)
        self.assertContains(response, 'Photo of Milk')

    def test_item_photo_is_optional(self):
        response = self.client.post(
            reverse('shopping_item_add', args=[self.plan.pk]),
            self.item_data(),
        )
        self.assertEqual(response.status_code, 302)
        item = ShoppingItem.objects.get(name='Milk')
        self.assertFalse(item.photo)

    def test_item_from_archived_template_copies_photo(self):
        archived = ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            is_archived=True,
            is_done=True,
            deadline=self.deadline,
            photo=SimpleUploadedFile('milk.png', self.PNG_BYTES, content_type='image/png'),
        )

        response = self.client.post(
            reverse('shopping_item_add', args=[self.plan.pk]),
            self.item_data(name='Milk again', source_item_id=str(archived.pk)),
        )

        self.assertEqual(response.status_code, 302)
        item = ShoppingItem.objects.get(name='Milk again')
        self.assertEqual(item.photo.name, archived.photo.name)

    def test_invalid_photo_is_rejected(self):
        upload = SimpleUploadedFile('notes.txt', b'not an image', content_type='text/plain')
        response = self.client.post(
            reverse('shopping_item_add', args=[self.plan.pk]),
            self.item_data(photo=upload),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ShoppingItem.objects.filter(name='Milk').exists())
        self.assertContains(response, 'valid image')

    def test_edit_form_shows_saved_photo_preview(self):
        item = ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            deadline=self.deadline,
            photo=SimpleUploadedFile('milk.png', self.PNG_BYTES, content_type='image/png'),
        )
        response = self.client.get(reverse('shopping_item_edit', args=[item.pk]))
        self.assertContains(response, item.photo.url)
        self.assertContains(response, 'id="photoPreview"')
        self.assertContains(response, 'enctype="multipart/form-data"')

    def test_item_photo_can_be_replaced(self):
        item = ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            deadline=self.deadline,
            photo=SimpleUploadedFile('milk.png', self.PNG_BYTES, content_type='image/png'),
        )
        old_name = item.photo.name
        upload = SimpleUploadedFile('new-milk.png', self.PNG_BYTES, content_type='image/png')
        response = self.client.post(
            reverse('shopping_item_edit', args=[item.pk]),
            self.item_data(photo=upload),
        )
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertNotEqual(item.photo.name, old_name)
        self.assertTrue(item.photo.name.startswith('shopping_items/'))


class TransactionShoppingItemsTest(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.other_user = User.objects.create_user(username='otheruser', password='testpass123')
        self.asset = DebitCardAsset.objects.create(
            user=self.user,
            name='Main Card',
            type=AssetType.DEBIT_CARD,
            currency='RUB',
        )
        self.plan = ShoppingPlan.objects.create(user=self.user, name='Weekly groceries')
        self.deadline = timezone.now() + timedelta(days=1)
        self.item = ShoppingItem.objects.create(
            plan=self.plan,
            name='Milk',
            quantity=Decimal('1.5'),
            unit=ShoppingUnit.LITER,
            deadline=self.deadline,
        )
        self.bread = ShoppingItem.objects.create(
            plan=self.plan,
            name='Bread',
            quantity=Decimal('2'),
            unit=ShoppingUnit.PACK,
            deadline=self.deadline,
        )
        self.other_plan = ShoppingPlan.objects.create(
            user=self.other_user,
            name='Other plan',
        )
        self.other_item = ShoppingItem.objects.create(
            plan=self.other_plan,
            name='Secret snack',
            deadline=self.deadline,
        )
        self.client.login(username='testuser', password='testpass123')

    def transaction_data(self, **overrides):
        data = {
            'type': TransactionType.WASTE,
            'amount': '100',
            'currency': 'RUB',
            'category': 'OTHER_WASTE',
            'description': 'Groceries',
            'date': '2026-03-01',
            'from_asset': self.asset.pk,
        }
        data.update(overrides)
        return data

    def test_form_lists_accessible_shopping_items_with_select2(self):
        response = self.client.get(reverse('transaction_add'))

        self.assertContains(response, 'name="shopping_items"')
        self.assertContains(response, 'id="shoppingItemsSelect"')
        self.assertContains(response, "$('#shoppingItemsSelect').select2")
        self.assertContains(response, 'Milk')
        self.assertContains(response, 'Bread')
        self.assertContains(response, 'Weekly groceries')
        self.assertNotContains(response, 'Secret snack')

    def test_archived_items_are_not_offered(self):
        self.bread.is_archived = True
        self.bread.save()

        response = self.client.get(reverse('transaction_add'))

        self.assertContains(response, 'Milk')
        self.assertNotContains(response, 'Bread (2.00 pcs)')

    def test_add_transaction_attaches_selected_shopping_items(self):
        response = self.client.post(
            reverse('transaction_add'),
            self.transaction_data(shopping_items=[self.item.pk, self.bread.pk]),
        )

        self.assertEqual(response.status_code, 302)
        transaction = Transaction.objects.get(description='Groceries')
        self.assertEqual(
            set(transaction.shopping_items.values_list('pk', flat=True)),
            {self.item.pk, self.bread.pk},
        )
        self.assertEqual(
            set(self.item.transactions.values_list('pk', flat=True)),
            {transaction.pk},
        )

    def test_add_transaction_ignores_inaccessible_shopping_items(self):
        response = self.client.post(
            reverse('transaction_add'),
            self.transaction_data(shopping_items=[self.item.pk, self.other_item.pk]),
        )

        self.assertEqual(response.status_code, 302)
        transaction = Transaction.objects.get(description='Groceries')
        self.assertEqual(
            list(transaction.shopping_items.values_list('pk', flat=True)),
            [self.item.pk],
        )

    def test_edit_transaction_shows_and_updates_shopping_items(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50'),
            currency='RUB',
            from_asset=self.asset,
            date=timezone.now(),
        )
        transaction.shopping_items.set([self.item])

        response = self.client.get(reverse('transaction_edit', args=[transaction.pk]))
        self.assertContains(response, f'value="{self.item.pk}" selected')
        self.assertNotContains(response, f'value="{self.bread.pk}" selected')

        response = self.client.post(
            reverse('transaction_edit', args=[transaction.pk]),
            self.transaction_data(
                description='Updated groceries',
                shopping_items=[self.bread.pk],
            ),
        )

        self.assertEqual(response.status_code, 302)
        transaction.refresh_from_db()
        self.assertEqual(
            list(transaction.shopping_items.values_list('pk', flat=True)),
            [self.bread.pk],
        )

    def test_edit_transaction_ignores_inaccessible_shopping_items(self):
        transaction = Transaction.objects.create(
            user=self.user,
            type=TransactionType.WASTE,
            amount=Decimal('50'),
            currency='RUB',
            from_asset=self.asset,
            date=timezone.now(),
        )

        response = self.client.post(
            reverse('transaction_edit', args=[transaction.pk]),
            self.transaction_data(shopping_items=[self.other_item.pk]),
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(transaction.shopping_items.exists())

    def test_member_sees_shared_plan_items_but_not_private_items(self):
        family = Family.objects.create(name='Family', created_by=self.other_user)
        FamilyMembership.objects.create(family=family, user=self.other_user)
        FamilyMembership.objects.create(family=family, user=self.user)
        shared_plan = ShoppingPlan.objects.create(
            user=self.other_user,
            name='Shared list',
            is_family_shared=True,
        )
        shared_item = ShoppingItem.objects.create(
            plan=shared_plan,
            name='Shared cheese',
            deadline=self.deadline,
        )

        response = self.client.get(reverse('transaction_add'))
        self.assertContains(response, 'Shared cheese')
        self.assertContains(response, 'Shared list')
        self.assertNotContains(response, 'Secret snack')

        self.client.post(
            reverse('transaction_add'),
            self.transaction_data(shopping_items=[shared_item.pk, self.other_item.pk]),
        )
        transaction = Transaction.objects.get(description='Groceries')
        self.assertEqual(
            list(transaction.shopping_items.values_list('pk', flat=True)),
            [shared_item.pk],
        )

    def test_selectable_items_are_cached(self):
        options = ShoppingItem.selectable_for_user(self.user)
        self.assertEqual(len(options), 2)

        with self.assertNumQueries(0):
            cached_options = ShoppingItem.selectable_for_user(self.user)
        self.assertEqual(cached_options, options)

    def test_selectable_items_cache_is_invalidated_on_change(self):
        ShoppingItem.selectable_for_user(self.user)

        self.item.name = 'Oat milk'
        self.item.save()

        with self.assertNumQueries(1):
            options = ShoppingItem.selectable_for_user(self.user)
        labels = [option['label'] for option in options]
        self.assertTrue(any('Oat milk' in label for label in labels))
        self.assertFalse(any('Milk (' in label for label in labels))

    def test_selectable_items_cache_is_user_scoped(self):
        ShoppingItem.selectable_for_user(self.user)

        self.client.login(username='otheruser', password='testpass123')
        options = ShoppingItem.selectable_for_user(self.other_user)

        self.assertEqual([option['name'] for option in options], ['Secret snack'])

    def test_archiving_items_invalidates_selectable_cache(self):
        ShoppingItem.selectable_for_user(self.user)
        self.bread.is_done = True
        self.bread.save()

        self.client.post(reverse('shopping_plan_archive_bought', args=[self.plan.pk]))

        options = ShoppingItem.selectable_for_user(self.user)
        self.assertEqual([option['name'] for option in options], ['Milk'])
