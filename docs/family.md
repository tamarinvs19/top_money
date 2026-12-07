# Family Groups

Family groups let existing users share selected shopping plans.

## Rules

- A user can belong to one family at a time.
- A family is created by an authenticated user from the profile page or family
  page; the creator becomes its first member.
- A family has one reusable invitation link. The link requires login, so it can
  only be used by users who already have an account.
- Joining is confirmed on a separate page. A user who already belongs to
  another family cannot join a second one.
- Family members can access a shopping plan only when its owner enables
  `Share with family`.

## Models

### Family

| Field | Type | Description |
| --- | --- | --- |
| `id` | UUID | Primary key |
| `name` | CharField(100) | Family name |
| `created_by` | ForeignKey(User) | Creator/owner |
| `invite_token` | UUID | Unique reusable invitation token |
| `created_at` | DateTime | Creation timestamp |

### FamilyMembership

| Field | Type | Description |
| --- | --- | --- |
| `family` | ForeignKey(Family) | Family |
| `user` | OneToOneField(User) | Member; one family per user |
| `joined_at` | DateTime | Join timestamp |

## Routes

| URL | View | Purpose |
| --- | --- | --- |
| `/family/` | `family_detail` | Family page with members, invite link, and shared lists |
| `/family/create/` | `family_create` | Create a family and membership |
| `/family/join/<uuid:token>/` | `family_join` | Confirm and join via invitation link |

All routes require authentication. A user without a family sees the creation
form. The profile page contains a family summary, a creation form when needed,
and a link to the family page.

## Shared shopping lists

`ShoppingPlan.is_family_shared` enables access for members of the owner's
family. Family members can view the plan and manage its products, but only the
owner can edit or delete the plan itself.
