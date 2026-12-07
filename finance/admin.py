from django.contrib import admin
from django.utils.html import format_html

from finance.models import (
    Bank,
    Family,
    FamilyMembership,
    InvitationCode,
    ShoppingItem,
    ShoppingPlan,
)


@admin.register(Bank)
class BankAdmin(admin.ModelAdmin):
    list_display = ['name', 'logo_preview', 'cashback_categories_limit']
    search_fields = ['name']
    fields = ['name', 'image', 'cashback_categories_limit']

    @admin.display(description='Logo')
    def logo_preview(self, obj):
        if not obj.image_url:
            return '-'
        return format_html(
            '<img src="{}" style="width: 32px; height: 32px; object-fit: contain; border-radius: 18.75%;" />',
            obj.image_url,
        )


@admin.register(InvitationCode)
class InvitationCodeAdmin(admin.ModelAdmin):
    list_display = ['code', 'created_by', 'created_at', 'used_by', 'used_at']
    list_filter = ['created_at', 'used_at']
    search_fields = ['code', 'created_by__username', 'used_by__username']
    readonly_fields = ['created_at']
    
    fieldsets = (
        (None, {'fields': ('code', 'created_by')}),
        ('Usage', {'fields': ('used_by', 'used_at')}),
    )
    
    actions = ['generate_invitation_codes']
    
    def generate_invitation_codes(self, request, queryset):
        for _ in queryset:
            InvitationCode.generate_code(request.user)
        self.message_user(request, f'{len(queryset)} new invitation code(s) generated.')
    generate_invitation_codes.short_description = 'Generate new invitation codes'
    
    def save_model(self, request, obj, form, change):
        if not change and not obj.code:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


class ShoppingItemInline(admin.TabularInline):
    model = ShoppingItem
    extra = 0
    fields = ['name', 'quantity', 'unit', 'deadline', 'is_done', 'photo']


@admin.register(ShoppingPlan)
class ShoppingPlanAdmin(admin.ModelAdmin):
    list_display = ['name', 'user', 'is_family_shared', 'items_count', 'created_at']
    list_filter = ['is_family_shared', 'created_at']
    search_fields = ['name', 'user__username']
    readonly_fields = ['created_at', 'updated_at']
    inlines = [ShoppingItemInline]

    @admin.display(description='Products')
    def items_count(self, obj):
        return obj.items.count()


class FamilyMembershipInline(admin.TabularInline):
    model = FamilyMembership
    extra = 0
    fields = ['user', 'joined_at']
    readonly_fields = ['joined_at']


@admin.register(Family)
class FamilyAdmin(admin.ModelAdmin):
    list_display = ['name', 'created_by', 'members_count', 'created_at']
    search_fields = ['name', 'created_by__username', 'memberships__user__username']
    readonly_fields = ['invite_token', 'created_at']
    inlines = [FamilyMembershipInline]

    @admin.display(description='Members')
    def members_count(self, obj):
        return obj.memberships.count()
