"""기준정보 이름이 바뀌면 FK로 이어진 구매 사양 줄의 글자를 따라 바꾼다 (2026-12-08 DB 재설계)"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from catalog.models import CpuSpec, ModelSpecLink, PartCode, ServerSlotSpec

WATCH = {CpuSpec: ('name',), PartCode: ('name',), ServerSlotSpec: ('model',), ModelSpecLink: ('model',)}


def _remember(sender, instance, **kwargs):
    fields = WATCH[sender]
    old = sender.objects.filter(pk=instance.pk).values(*fields).first() if instance.pk else None
    instance._before_rename = old or {}


def _follow(sender, instance, created, raw=False, **kwargs):
    if created or raw:
        return
    from .catalog_links import follow_rename
    follow_rename(instance, getattr(instance, '_before_rename', {}) or {})


for model in WATCH:
    receiver(pre_save, sender=model, dispatch_uid=f'catalog_rename_pre_{model.__name__}')(_remember)
    receiver(post_save, sender=model, dispatch_uid=f'catalog_rename_post_{model.__name__}')(_follow)
