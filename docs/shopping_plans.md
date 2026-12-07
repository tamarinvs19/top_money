# Shopping Plans

Shopping plans let a user keep named lists of products to buy. Each product has
a text name, an optional note, a quantity with a unit, and a deadline.

## Models

### ShoppingPlan

| Field | Type | Description |
| --- | --- | --- |
| `id` | UUID | Primary key |
| `user` | ForeignKey(User) | Owner of the plan |
| `name` | CharField(200) | Plan name |
| `description` | TextField | Optional notes |
| `is_family_shared` | Boolean | Whether family members can access the plan |
| `created_at` | DateTime | Creation timestamp |
| `updated_at` | DateTime | Last update timestamp |

### ShoppingItem

| Field | Type | Description |
| --- | --- | --- |
| `id` | UUID | Primary key |
| `plan` | ForeignKey(ShoppingPlan) | Parent plan (cascade delete) |
| `name` | CharField(200) | Product text representation |
| `description` | TextField | Optional notes, brand, etc. |
| `quantity` | Decimal(10,2) | Amount, must be greater than zero |
| `unit` | Enum | `PIECE`, `PACK`, `KG`, `GRAM`, `LITER`, `MILLILITER` |
| `deadline` | DateTime | When the product should be bought |
| `photo` | ImageField | Optional product photo stored under `MEDIA_ROOT/shopping_items/` |
| `is_done` | Boolean | Whether the product is already bought |
| `created_at` | DateTime | Creation timestamp |
| `updated_at` | DateTime | Last update timestamp |

Items are ordered by deadline. A plan's products are deleted together with the
plan.

## Routes

| URL | View | Purpose |
| --- | --- | --- |
| `/shopping/` | `shopping_plans` | List plans with progress and next deadline |
| `/shopping/add/` | `shopping_plan_add` | Create a plan |
| `/shopping/<uuid>/` | `shopping_plan_detail` | Show plan products |
| `/shopping/<uuid>/edit/` | `shopping_plan_edit` | Edit a plan |
| `/shopping/<uuid>/delete/` | `shopping_plan_delete` | Confirm and delete a plan |
| `/shopping/<uuid>/item/add/` | `shopping_item_add` | Add a product |
| `/shopping/item/<uuid>/edit/` | `shopping_item_edit` | Edit a product |
| `/shopping/item/<uuid>/delete/` | `shopping_item_delete` | Confirm and delete a product |
| `/shopping/item/<uuid>/toggle/` | `shopping_item_toggle` | Mark a product as bought or not bought |

All routes require authentication. Plans and products are scoped to the
requesting user, plus family-shared plans when applicable; accessing an object
without access returns 404.

## Family access

- A plan owner can enable `Share with family` when creating or editing a plan.
- Family members can then open the plan, add products, and edit, delete, or
  toggle its products.
- Family members cannot edit or delete the plan itself; these actions remain
  owner-only.
- Users outside the owner's family never get access, even when the flag is on.
- The shopping plan list shows own plans plus shared plans from family members,
  with a family badge and the owner's username.

## Product form

- The deadline field has quick buttons for today and tomorrow at 08:00, 17:00,
  and 23:59. The buttons fill the `datetime-local` input in the browser's local
  time zone.
- The photo field is optional. A selected image is previewed before saving, and
  the saved photo is shown as a thumbnail in the plan and as the current photo
  on the edit form.
- Photos are served from `MEDIA_URL`; make sure `MEDIA_ROOT` is writable and
  media files are served in production.
