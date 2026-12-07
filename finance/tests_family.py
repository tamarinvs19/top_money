from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from finance.models import Family, FamilyMembership, ShoppingItem, ShoppingPlan, ShoppingUnit


def create_family(user, name='Smith family'):
    family = Family.objects.create(name=name, created_by=user)
    FamilyMembership.objects.create(family=family, user=user)
    return family


def deadline_input(deadline):
    return timezone.localtime(deadline).strftime('%Y-%m-%dT%H:%M')


class FamilyModelTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.other_user = User.objects.create_user(username='otheruser', password='testpass123')

    def test_family_for_user(self):
        family = create_family(self.user)

        self.assertEqual(Family.for_user(self.user), family)
        self.assertIsNone(Family.for_user(self.other_user))

    def test_family_member_count(self):
        family = create_family(self.user)
        FamilyMembership.objects.create(family=family, user=self.other_user)

        self.assertEqual(family.member_count, 2)

    def test_user_can_only_belong_to_one_family(self):
        first = create_family(self.user)
        second = Family.objects.create(name='Second family', created_by=self.other_user)

        with self.assertRaises(IntegrityError), transaction.atomic():
            FamilyMembership.objects.create(family=second, user=self.user)

    def test_deleting_family_deletes_memberships(self):
        family = create_family(self.user)

        family.delete()

        self.assertFalse(FamilyMembership.objects.filter(user=self.user).exists())


class FamilyViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.other_user = User.objects.create_user(username='otheruser', password='testpass123')
        self.third_user = User.objects.create_user(username='thirduser', password='testpass123')
        self.client.login(username='testuser', password='testpass123')

    def test_profile_has_family_link_and_create_form(self):
        response = self.client.get(reverse('profile'))

        self.assertContains(response, 'Family page')
        self.assertContains(response, reverse('family'))
        self.assertContains(response, 'Create family')
        self.assertContains(response, 'name="name"')

    def test_family_page_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse('family'))

        self.assertRedirects(response, f"{reverse('login')}?next={reverse('family')}")

    def test_family_page_without_family_shows_create_form(self):
        response = self.client.get(reverse('family'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Create a family group')
        self.assertContains(response, 'name="name"')

    def test_create_family(self):
        response = self.client.post(reverse('family_create'), {'name': 'Smith family'})

        self.assertRedirects(response, reverse('family'))
        family = Family.objects.get(name='Smith family')
        self.assertEqual(family.created_by, self.user)
        membership = FamilyMembership.objects.get(user=self.user)
        self.assertEqual(membership.family, family)

    def test_create_family_rejects_empty_name(self):
        response = self.client.post(reverse('family_create'), {'name': ''})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This field is required')
        self.assertFalse(Family.objects.filter(created_by=self.user).exists())

    def test_create_family_redirects_when_already_member(self):
        create_family(self.user)

        response = self.client.post(reverse('family_create'), {'name': 'Another family'})

        self.assertRedirects(response, reverse('family'))
        self.assertEqual(Family.objects.filter(created_by=self.user).count(), 1)
        self.assertEqual(FamilyMembership.objects.filter(user=self.user).count(), 1)

    def test_family_page_shows_members_and_invite_link(self):
        family = create_family(self.user)
        FamilyMembership.objects.create(family=family, user=self.other_user)

        response = self.client.get(reverse('family'))

        self.assertContains(response, 'Smith family')
        self.assertContains(response, 'testuser')
        self.assertContains(response, 'otheruser')
        self.assertContains(response, 'Owner')
        self.assertContains(response, reverse('family_join', args=[family.invite_token]))
        self.assertContains(response, 'Only users who already have an account')

    def test_profile_shows_family_after_creation(self):
        create_family(self.user)

        response = self.client.get(reverse('profile'))

        self.assertContains(response, 'Smith family')
        self.assertContains(response, 'Family page')

    def test_join_link_requires_login(self):
        family = create_family(self.other_user)
        join_url = reverse('family_join', args=[family.invite_token])
        self.client.logout()

        response = self.client.get(join_url)

        self.assertRedirects(response, f"{reverse('login')}?next={join_url}")

    def test_existing_user_can_join_family(self):
        family = create_family(self.other_user)
        join_url = reverse('family_join', args=[family.invite_token])

        response = self.client.get(join_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Join Smith family')

        response = self.client.post(join_url)
        self.assertRedirects(response, reverse('family'))
        membership = FamilyMembership.objects.get(user=self.user)
        self.assertEqual(membership.family, family)

    def test_joining_same_family_redirects(self):
        family = create_family(self.user)
        join_url = reverse('family_join', args=[family.invite_token])

        response = self.client.get(join_url)

        self.assertRedirects(response, reverse('family'))

    def test_user_cannot_join_another_family(self):
        current_family = create_family(self.user)
        other_family = create_family(self.other_user, name='Other family')
        join_url = reverse('family_join', args=[other_family.invite_token])

        response = self.client.get(join_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already a member')

        response = self.client.post(join_url)
        self.assertEqual(response.status_code, 200)
        membership = FamilyMembership.objects.get(user=self.user)
        self.assertEqual(membership.family, current_family)

    def test_invalid_family_invite_returns_404(self):
        response = self.client.get(
            reverse('family_join', args=['00000000-0000-0000-0000-000000000000'])
        )

        self.assertEqual(response.status_code, 404)

    def test_family_page_lists_shared_shopping_plans(self):
        family = create_family(self.user)
        ShoppingPlan.objects.create(
            user=self.other_user,
            name='Shared groceries',
            is_family_shared=True,
        )
        FamilyMembership.objects.create(family=family, user=self.other_user)

        response = self.client.get(reverse('family'))

        self.assertContains(response, 'Shared groceries')
        self.assertContains(response, 'Shared by otheruser')


class ShoppingFamilyAccessTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.owner = User.objects.create_user(username='owner', password='testpass123')
        self.member = User.objects.create_user(username='member', password='testpass123')
        self.outsider = User.objects.create_user(username='outsider', password='testpass123')
        self.family = create_family(self.owner)
        FamilyMembership.objects.create(family=self.family, user=self.member)
        self.other_family = create_family(self.outsider, name='Other family')

        self.deadline = timezone.now() + timedelta(days=1)
        self.shared_plan = ShoppingPlan.objects.create(
            user=self.owner,
            name='Shared groceries',
            is_family_shared=True,
        )
        self.private_plan = ShoppingPlan.objects.create(
            user=self.owner,
            name='Private groceries',
        )
        self.shared_item = ShoppingItem.objects.create(
            plan=self.shared_plan,
            name='Milk',
            quantity=Decimal('1'),
            unit=ShoppingUnit.LITER,
            deadline=self.deadline,
        )
        self.private_item = ShoppingItem.objects.create(
            plan=self.private_plan,
            name='Secret snack',
            deadline=self.deadline,
        )
        self.client.login(username='member', password='testpass123')

    def item_data(self, **overrides):
        data = {
            'name': 'Bread',
            'quantity': '2',
            'unit': ShoppingUnit.PACK,
            'deadline': deadline_input(self.deadline),
        }
        data.update(overrides)
        return data

    def test_member_sees_shared_plan_but_not_private_plan(self):
        response = self.client.get(reverse('shopping_plans'))

        self.assertContains(response, 'Shared groceries')
        self.assertContains(response, 'Shared by owner')
        self.assertNotContains(response, 'Private groceries')

    def test_member_can_view_shared_plan(self):
        response = self.client.get(reverse('shopping_plan_detail', args=[self.shared_plan.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Family shared')
        self.assertContains(response, 'Shared by owner')
        self.assertContains(response, 'Milk')

    def test_member_cannot_view_private_plan(self):
        response = self.client.get(reverse('shopping_plan_detail', args=[self.private_plan.pk]))

        self.assertEqual(response.status_code, 404)

    def test_member_can_add_item_to_shared_plan(self):
        response = self.client.post(
            reverse('shopping_item_add', args=[self.shared_plan.pk]),
            self.item_data(),
        )

        self.assertEqual(response.status_code, 302)
        item = ShoppingItem.objects.get(name='Bread')
        self.assertEqual(item.plan, self.shared_plan)

    def test_member_can_edit_shared_item(self):
        response = self.client.post(
            reverse('shopping_item_edit', args=[self.shared_item.pk]),
            self.item_data(name='Oat milk'),
        )

        self.assertEqual(response.status_code, 302)
        self.shared_item.refresh_from_db()
        self.assertEqual(self.shared_item.name, 'Oat milk')

    def test_member_can_toggle_shared_item(self):
        response = self.client.post(reverse('shopping_item_toggle', args=[self.shared_item.pk]))

        self.assertEqual(response.status_code, 302)
        self.shared_item.refresh_from_db()
        self.assertTrue(self.shared_item.is_done)

    def test_member_can_delete_shared_item(self):
        response = self.client.post(reverse('shopping_item_delete', args=[self.shared_item.pk]))

        self.assertRedirects(response, reverse('shopping_plan_detail', args=[self.shared_plan.pk]))
        self.assertFalse(ShoppingItem.objects.filter(pk=self.shared_item.pk).exists())

    def test_member_cannot_edit_or_delete_plan(self):
        edit_url = reverse('shopping_plan_edit', args=[self.shared_plan.pk])
        delete_url = reverse('shopping_plan_delete', args=[self.shared_plan.pk])

        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.client.get(delete_url).status_code, 404)
        self.assertEqual(self.client.post(delete_url).status_code, 404)
        self.assertTrue(ShoppingPlan.objects.filter(pk=self.shared_plan.pk).exists())

    def test_member_does_not_see_plan_controls(self):
        response = self.client.get(reverse('shopping_plan_detail', args=[self.shared_plan.pk]))

        self.assertNotContains(response, reverse('shopping_plan_edit', args=[self.shared_plan.pk]))
        self.assertNotContains(response, reverse('shopping_plan_delete', args=[self.shared_plan.pk]))

    def test_member_cannot_access_private_items(self):
        self.assertEqual(
            self.client.get(reverse('shopping_item_edit', args=[self.private_item.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('shopping_item_delete', args=[self.private_item.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('shopping_item_toggle', args=[self.private_item.pk])).status_code,
            404,
        )

    def test_outsider_cannot_access_shared_plan_or_items(self):
        self.client.login(username='outsider', password='testpass123')

        self.assertEqual(
            self.client.get(reverse('shopping_plan_detail', args=[self.shared_plan.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse('shopping_item_edit', args=[self.shared_item.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse('shopping_item_add', args=[self.shared_plan.pk])).status_code,
            404,
        )

    def test_owner_can_enable_family_access_when_creating_plan(self):
        self.client.login(username='owner', password='testpass123')

        response = self.client.post(reverse('shopping_plan_add'), {
            'name': 'New shared list',
            'description': '',
            'is_family_shared': 'on',
        })

        self.assertEqual(response.status_code, 302)
        plan = ShoppingPlan.objects.get(name='New shared list')
        self.assertTrue(plan.is_family_shared)

    def test_family_access_is_off_by_default(self):
        plan = ShoppingPlan.objects.create(user=self.owner, name='Default list')

        self.assertFalse(plan.is_family_shared)
