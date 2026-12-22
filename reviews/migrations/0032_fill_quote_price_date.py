from django.db import migrations


def fill(apps, schema_editor):
    """이미 올린 견적서의 단가 기준일: 파일 이름의 날짜 → 원본 파일이 만들어진 날짜 → 견적일 → 등록일"""
    from django.utils import timezone
    from reviews.quote_date import price_date
    Quote = apps.get_model("reviews", "Quote")
    for q in Quote.objects.filter(price_date__isnull=True):
        up = timezone.localdate(q.uploaded_at)
        try:
            with q.file.open("rb") as f:
                d, src = price_date(q.file_name, f, q.quote_date, up)
        except Exception:   # 원본 파일이 없거나 열 수 없음
            d, src = price_date(q.file_name, None, q.quote_date, up)
        Quote.objects.filter(pk=q.pk).update(price_date=d, price_date_src=src)


class Migration(migrations.Migration):

    dependencies = [
        ("reviews", "0031_quote_price_date"),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
